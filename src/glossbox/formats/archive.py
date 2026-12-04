"""Comic archive readers: zip (CBZ), RAR (CBR), 7z (CB7) and tar (CBT).

- zip: Python's built-in zipfile.
- RAR, 7z, tar: libarchive (the library behind bsdtar) first.
- Anything libarchive cannot open or decode (for example older "solid" RAR
  files) falls back to The Unarchiver's command-line tools, called directly:
  `lsar` to list the contents and `unar` to stream single files out. Both are
  LGPL.

When the fallback was needed, `lsar -t` checks every file in the archive, so
partly damaged archives are still indexed but flagged with a warning.

If the cover page itself is damaged, the next pages are tried in order and the
first that decodes becomes the cover (with a warning saying so).

The same sources (`open_source`) serve pages to the web reader.

Nothing is extracted to disk: only the files asked for are read into memory.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import zipfile
from collections.abc import Iterable
from pathlib import Path

from PIL import Image

from glossbox.formats.base import (
    MAX_COVER_BYTES,
    FormatError,
    ItemMeta,
    is_image_name,
    natural_key,
    parse_comicinfo,
)

COVER_CANDIDATES = 6  # how many pages to try before giving up on a cover
COMICINFO_LIMIT = 1024 * 1024
LSAR_TIMEOUT = 120  # seconds to list an archive
UNAR_TIMEOUT = 120  # seconds to pull one file out
TEST_TIMEOUT = 600  # seconds to integrity-check a whole archive


# ---- helpers ---------------------------------------------------------------


def page_names(names: Iterable[str]) -> list[str]:
    """Image files in reading order (natural sort: page2 before page10)."""
    return sorted((n for n in names if is_image_name(n)), key=natural_key)


def _comicinfo_name(names: Iterable[str]) -> str | None:
    for name in names:
        if name.rsplit("/", 1)[-1].lower() == "comicinfo.xml":
            return name
    return None


def _cover_candidates(pages: list[str], cover_index: int | None) -> list[str]:
    if not pages:
        return []
    first = cover_index if cover_index is not None and 0 <= cover_index < len(pages) else 0
    ordered = [pages[first]] + [p for i, p in enumerate(pages) if i != first]
    return ordered[:COVER_CANDIDATES]


def _decode(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img.load()
    return img.convert("RGB")


# ---- sources: one interface over zip, libarchive and unar ---------------------


class ArchiveSource:
    """List an archive's files and read some of them."""

    kind = "base"

    def names(self) -> list[str]:
        raise NotImplementedError

    def sizes(self) -> dict[str, int]:
        return {}

    def read_many(self, wanted: list[str], limit: int) -> dict[str, bytes | Exception]:
        """Read several files. Each value is the bytes or the error for that file."""
        raise NotImplementedError

    def read(self, name: str, limit: int) -> bytes:
        result = self.read_many([name], limit).get(name)
        if isinstance(result, Exception):
            raise FormatError(str(result)) from result
        if not result:
            raise FormatError(f"{name} could not be read")
        return result


class ZipSource(ArchiveSource):
    kind = "zip"

    def __init__(self, path: Path):
        self.path = path
        try:
            with zipfile.ZipFile(path) as zf:
                self._infos = {i.filename: i.file_size for i in zf.infolist() if not i.is_dir()}
        except (zipfile.BadZipFile, OSError) as exc:
            raise FormatError(f"cannot open zip: {exc}") from exc

    def names(self) -> list[str]:
        return list(self._infos)

    def sizes(self) -> dict[str, int]:
        return dict(self._infos)

    def read_many(self, wanted: list[str], limit: int) -> dict[str, bytes | Exception]:
        out: dict[str, bytes | Exception] = {}
        with zipfile.ZipFile(self.path) as zf:
            for name in wanted:
                if self._infos.get(name, 0) > limit:
                    out[name] = FormatError("file inside the archive is unreasonably large")
                    continue
                try:
                    out[name] = zf.read(name)
                except (zipfile.BadZipFile, RuntimeError, OSError, KeyError) as exc:
                    out[name] = exc
        return out


class LibarchiveSource(ArchiveSource):
    kind = "libarchive"

    def __init__(self, path: Path):
        import libarchive  # imported here so the app starts even if libarchive is missing

        self.path = path
        self._libarchive = libarchive
        with libarchive.file_reader(str(path)) as archive:
            self._sizes = {e.pathname: (e.size or 0) for e in archive if e.isfile}

    def names(self) -> list[str]:
        return list(self._sizes)

    def sizes(self) -> dict[str, int]:
        return dict(self._sizes)

    def read_many(self, wanted: list[str], limit: int) -> dict[str, bytes | Exception]:
        # Archives are read as a stream, so collect everything wanted in one pass.
        remaining = set(wanted)
        out: dict[str, bytes | Exception] = {}
        try:
            with self._libarchive.file_reader(str(self.path)) as archive:
                for entry in archive:
                    if entry.pathname not in remaining:
                        continue
                    if entry.size and entry.size > limit:
                        out[entry.pathname] = FormatError(
                            "file inside the archive is unreasonably large"
                        )
                    else:
                        out[entry.pathname] = b"".join(entry.get_blocks())
                    remaining.discard(entry.pathname)
                    if not remaining:
                        break
        except Exception as exc:  # noqa: BLE001 - a broken stream fails everything left
            for name in remaining:
                out[name] = exc
        return out


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(  # noqa: S603 - fixed tool names, path passed as one argument
            args, capture_output=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise FormatError(f"{args[0]} is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise FormatError(f"{args[0]} took longer than {timeout}s") from exc


def _unar_list(path: Path) -> list[dict]:
    proc = _run(["lsar", "-j", "--", str(path)], LSAR_TIMEOUT)
    try:
        data = json.loads(proc.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise FormatError(f"lsar output was not readable: {exc}") from exc
    entries = data.get("lsarContents")
    if proc.returncode != 0 or entries is None:
        msg = proc.stderr.decode("utf-8", "replace").strip() or "archive format not recognised"
        raise FormatError(f"lsar could not list it: {msg}")
    return [
        e for e in entries if not e.get("XADIsDirectory") and "XADIndex" in e and "XADFileName" in e
    ]


def _unar_extract(path: Path, index: int, limit: int) -> bytes:
    proc = _run(["unar", "-q", "-o", "-", "-i", "--", str(path), str(index)], UNAR_TIMEOUT)
    if proc.returncode != 0 or not proc.stdout:
        msg = proc.stderr.decode("utf-8", "replace").strip() or f"exit code {proc.returncode}"
        raise FormatError(f"unar could not extract entry {index}: {msg}")
    if len(proc.stdout) > limit:
        raise FormatError("file inside the archive is unreasonably large")
    return proc.stdout


class UnarSource(ArchiveSource):
    kind = "unar"

    def __init__(self, path: Path):
        self.path = path
        entries = _unar_list(path)
        if not entries:
            raise FormatError("lsar found no files inside")
        self._entries = {e["XADFileName"]: e for e in entries}

    def names(self) -> list[str]:
        return list(self._entries)

    def sizes(self) -> dict[str, int]:
        return {n: int(e.get("XADFileSize", 0) or 0) for n, e in self._entries.items()}

    def read_many(self, wanted: list[str], limit: int) -> dict[str, bytes | Exception]:
        out: dict[str, bytes | Exception] = {}
        for name in wanted:
            entry = self._entries.get(name)
            if entry is None:
                out[name] = FormatError(f"{name} is not in the archive")
                continue
            if int(entry.get("XADFileSize", 0) or 0) > limit:
                out[name] = FormatError("file inside the archive is unreasonably large")
                continue
            try:
                out[name] = _unar_extract(self.path, entry["XADIndex"], limit)
            except FormatError as exc:
                out[name] = exc
        return out


def open_source(path: Path, fmt: str) -> ArchiveSource:
    """Open an archive for reading pages: zip directly, others libarchive then unar."""
    if fmt == "cbz":
        return ZipSource(path)
    try:
        return LibarchiveSource(path)
    except Exception:  # noqa: BLE001 - fall back to unar for anything libarchive can't list
        return UnarSource(path)


# ---- scanning: metadata + cover --------------------------------------------


def _read_from_source(source: ArchiveSource) -> ItemMeta:
    names = source.names()
    pages = page_names(names)
    meta, cover_index = ItemMeta(), None

    ci = _comicinfo_name(names)
    if ci and source.sizes().get(ci, 0) < COMICINFO_LIMIT:
        data = source.read_many([ci], COMICINFO_LIMIT).get(ci)
        if isinstance(data, bytes) and data:
            meta, cover_index = parse_comicinfo(data)

    if not pages:
        raise FormatError("archive contains no images")
    if not meta.page_count:
        meta.page_count = len(pages)

    candidates = _cover_candidates(pages, cover_index)
    fetched = source.read_many(candidates, MAX_COVER_BYTES)
    first_problem: str | None = None
    for position, name in enumerate(candidates):
        data = fetched.get(name)
        try:
            if isinstance(data, Exception):
                raise data
            if not data:
                raise FormatError("page is empty")
            meta.cover = _decode(data)
        except Exception as exc:  # noqa: BLE001 - try the next page
            if first_problem is None:
                first_problem = str(exc)
            continue
        if position > 0:
            page_no = pages.index(name) + 1
            meta.warning = (
                f"The cover page ({candidates[0].rsplit('/', 1)[-1]}) is damaged "
                f"({first_problem}); page {page_no} is used as the cover instead."
            )
        return meta
    if first_problem and "unreasonably large" in first_problem:
        raise FormatError("cover image is unreasonably large")
    raise FormatError(f"cover image could not be decoded: {first_problem}")


def read_cbz(path: Path) -> ItemMeta:
    return _read_from_source(ZipSource(path))


def _read_with_libarchive(path: Path) -> ItemMeta:
    return _read_from_source(LibarchiveSource(path))


def read_with_unar(path: Path) -> ItemMeta:
    """Read any archive The Unarchiver understands, using lsar + unar."""
    return _read_from_source(UnarSource(path))


_TEST_SUMMARY = re.compile(rb"(\d+) passed, (\d+) failed")


def integrity_warning(path: Path) -> str | None:
    """Run `lsar -t`. Returns a warning if any files inside fail their checksum."""
    try:
        proc = _run(["lsar", "-t", "--", str(path)], TEST_TIMEOUT)
    except FormatError as exc:
        return f"could not run the integrity check: {exc}"
    match = _TEST_SUMMARY.search(proc.stdout)
    if not match:
        return None
    passed, failed = int(match.group(1)), int(match.group(2))
    if failed:
        return (
            f"{failed} of {passed + failed} files inside failed their checksum "
            "(partly damaged); some pages may not display. Re-download if possible."
        )
    return None


def _join(*parts: str | None) -> str | None:
    text = " ".join(p for p in parts if p)
    return text or None


def read_libarchive(path: Path) -> ItemMeta:
    """RAR, 7z and tar: libarchive first, then lsar/unar if libarchive fails."""
    try:
        return _read_with_libarchive(path)
    except FormatError as first_error:
        # Too-large covers won't get better with another reader; everything
        # else (no images seen, undecodable cover) is worth a second opinion.
        if "unreasonably large" in str(first_error):
            raise
        libarchive_problem: Exception = first_error
    except Exception as exc:  # noqa: BLE001 - libarchive raises its own types
        libarchive_problem = exc
    try:
        meta = read_with_unar(path)
    except FormatError as second_error:
        if "archive contains no images" in str(second_error):
            # unar read the archive fine; there simply are no pages in it.
            raise
        raise FormatError(
            f"cannot read archive (libarchive: {libarchive_problem}; unar: {second_error})"
        ) from second_error
    meta.warning = _join(integrity_warning(path), meta.warning)
    return meta
