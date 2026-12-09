"""Actions on several issues at once (the bar that appears when tiles are
selected): edit them together and download them as one zip."""

from __future__ import annotations

import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

from glossbox.layout import e

MAX_SELECTED = 500  # most issues one action takes
CHUNK = 1024 * 1024

# Fields that make sense to set on many issues at once (not title, issue
# number or release date, which differ per issue).
BULK_FIELDS = (
    ("series", "Series", "wide"),
    ("volume", "Volume", ""),
    ("year", "Year", ""),
    ("publisher", "Publisher", ""),
    ("imprint", "Imprint", ""),
    ("book_format", "Format", ""),
    ("age_rating", "Age rating", ""),
    ("language", "Language", ""),
)


def parse_ids(text: str | list[int]) -> list[int]:
    """ "12,15,9" (or a list) -> [12, 15, 9], without repeats, at most MAX_SELECTED."""
    raw = text if isinstance(text, list) else str(text).split(",")
    ids: list[int] = []
    for value in raw:
        value = str(value).strip()
        if value.isdigit() and int(value) not in ids:
            ids.append(int(value))
    if not ids:
        raise ValueError("nothing selected")
    if len(ids) > MAX_SELECTED:
        raise ValueError(f"select at most {MAX_SELECTED} issues at a time")
    return ids


def bulk_edit_form(ids: list[int], list_fields: tuple[tuple[str, str], ...]) -> str:
    fields = "".join(
        f"<label class='{cls}'>{label}<input name='{name}' value=''"
        f"{' inputmode=numeric' if name == 'year' else ''}></label>"
        for name, label, cls in BULK_FIELDS
    )
    lists = "".join(
        f"<label>{label}<input name='list:{name}' value='' data-chips "
        f"placeholder='Type a name and press Enter'></label>"
        for name, label in list_fields
    )
    n = len(ids)
    return f"""
<h2>Edit {n:,} issue{"s" if n != 1 else ""} together</h2>
<form class='edit-form bulk-edit' data-ids='{e(",".join(str(i) for i in ids))}'>
  <p class=muted>Only what you fill in is changed; empty fields are left as they are on each
  issue. Like edits on one issue, these win over the file and online matches and stay after
  rescans.</p>
  <div class=edit-grid>{fields}</div>
  <div class=edit-grid>{lists}</div>
  <fieldset class=lists-mode><legend>Names and tags</legend>
    <label class=inline><input type=radio name=lists_mode value=add checked>
      Add to what each issue has</label>
    <label class=inline><input type=radio name=lists_mode value=replace>
      Replace what each issue has</label>
  </fieldset>
  <div class='actions edit-actions'>
    <span class=grow></span>
    <span class='muted edit-status'></span>
    <button class='btn primary' type=submit name=close value=1>Save &amp; Close</button>
  </div>
</form>"""


def merged_lists(
    current: dict[str, list[str]], new: dict[str, list[str]], replace: bool
) -> dict[str, list[str]]:
    """The lists to save on one issue: the new names added to (or replacing)
    what it has. Lists left empty in the form aren't touched."""
    out: dict[str, list[str]] = {}
    for name, values in new.items():
        values = [v.strip() for v in values if v.strip()]
        if not values:
            continue
        if replace:
            out[name] = values
        else:
            have = list(current.get(name, []))
            lower = {v.lower() for v in have}
            out[name] = have + [v for v in values if v.lower() not in lower]
    return out


class _Sink:
    """Collects what zipfile writes so it can be sent while the zip is made."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []
        self.pos = 0

    def write(self, data: bytes) -> int:
        self.parts.append(bytes(data))
        self.pos += len(data)
        return len(data)

    def tell(self) -> int:
        return self.pos

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = b"".join(self.parts)
        self.parts.clear()
        return data


def zip_stream(files: list[tuple[Path, str]]) -> Iterator[bytes]:
    """A zip of the files, made while it downloads (nothing is written to
    disk, and memory stays at about one chunk). Files are stored, not
    compressed: comics and PDFs are compressed already. (path, name in zip)."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for path, name in files:
            try:
                stat = path.stat()
                handle = open(path, "rb")  # noqa: SIM115 - closed below, after streaming
            except OSError:
                continue  # gone since the page was shown; leave it out
            when = time.localtime(stat.st_mtime)[:6]
            info = zipfile.ZipInfo(name, when if when[0] >= 1980 else (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.file_size = stat.st_size
            with handle, zf.open(info, "w", force_zip64=True) as out:
                while chunk := handle.read(CHUNK):
                    out.write(chunk)
                    yield sink.take()
            yield sink.take()
    yield sink.take()
