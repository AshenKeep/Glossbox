"""The item (issue) details page. Library browsing lives in browse.py."""

from __future__ import annotations

from urllib.parse import urlencode

from glossbox.layout import ICONS, e
from glossbox.timefmt import local


def _size(n: int | None) -> str:
    size = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


# ---- item details -------------------------------------------------------------


def _details(item: dict, lib: dict, crumbs_list: list[tuple[str, str]], back_url: str) -> str:
    """Cover, title, alerts, actions and properties, shared by the page and the pop-up."""
    series = item.get("series")
    crumbs = " / ".join(f"<a href='{e(href)}'>{e(label)}</a>" for label, href in crumbs_list)
    title = item.get("title") or item["rel_path"].rsplit("/", 1)[-1].rsplit(".", 1)[0]

    alerts = ""
    if item.get("error"):
        from glossbox.explain import explain

        alerts += (
            f"<div class='alert bad'><b>This file can't be read.</b> {e(explain(item['error']))}"
            f"<br><small>{e(item['error'])}</small></div>"
        )
    if item.get("warning"):
        alerts += f"<div class='alert warn'><b>Worth a look:</b> {e(item['warning'])}</div>"

    def prop(label: str, value: object) -> str:
        return f"<dt>{label}</dt><dd>{e(value)}</dd>" if value not in (None, "") else ""

    props = "".join(
        [
            prop("Series", series),
            prop("Issue", item.get("issue")),
            prop("Volume", item.get("volume")),
            prop("Released", item.get("release_date") or item.get("year")),
            prop("Publisher", item.get("publisher")),
            prop("Pages", item.get("page_count")),
            prop("Format", (item.get("format") or "").upper()),
            prop("Size", _size(item.get("size"))),
            prop("File", item["rel_path"]),
            prop("Added", local(item.get("added_at"))),
            prop("Last scanned", local(item.get("scanned_at"))),
            prop("Metadata from", item.get("meta_source")),
        ]
    )
    item_id = int(item["id"])
    can_read = not item.get("error") and (item.get("page_count") or 0) > 0
    read_href = f"/read/{item_id}?" + urlencode({"back": back_url})
    read_btn = (
        f"<a class='btn primary lg read-btn' href='{e(read_href)}'>{ICONS['read']} Read</a>"
        if can_read
        else "<button class='btn lg' disabled>Can't be read</button>"
    )
    cover = (
        f"<img class=big-cover src='/api/v1/items/{item_id}/cover' alt=''>"
        if item.get("cover_file")
        else "<div class='big-cover' style='display:grid;place-items:center'>"
        "<span class=muted>No cover</span></div>"
    )
    summary = f"<p>{e(item['summary'])}</p>" if item.get("summary") else ""
    return f"""
  <div class=detail>
    <div>{cover}</div>
    <div class=stack>
      <div><div class=crumbs>{crumbs}</div>
        <h1 class=page-title>{e(title)}</h1></div>
      {alerts}
      <div class=actions>{read_btn}
        <a class='btn lg' href='/item/{item_id}/download'>{ICONS["download"]} Download</a>
      </div>
      {summary}
      <div class=card><div class=card-body><dl class=props>{props}</dl></div></div>
    </div>
  </div>
"""


def item_page(item: dict, lib: dict, crumbs_list: list[tuple[str, str]]) -> str:
    """The full page for an issue (direct links). Back goes to its folder."""
    folder_url = crumbs_list[-1][1]
    back = f"<a class=btn href='{e(folder_url)}'>&larr; Back to {e(crumbs_list[-1][0])}</a>"
    details = _details(item, lib, crumbs_list, f"/item/{int(item['id'])}")
    return f"<div class=toolbar>{back}</div>{details}"


def item_panel(item: dict, lib: dict, crumbs_list: list[tuple[str, str]]) -> str:
    """The issue details for the pop-up. The page fills in the Read button's way back."""
    return _details(item, lib, crumbs_list, crumbs_list[-1][1])
