"""The item (issue) details page. Library browsing lives in browse.py."""

from __future__ import annotations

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


def item_page(item: dict, lib: dict, crumbs_list: list[tuple[str, str]]) -> str:
    series = item.get("series")
    crumbs = " / ".join(f"<a href='{e(href)}'>{e(label)}</a>" for label, href in crumbs_list) + " /"
    title = item.get("title") or item["rel_path"].rsplit("/", 1)[-1]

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
    can_read = not item.get("error") and (item.get("page_count") or 0) > 0
    read_btn = (
        f"<a class='btn primary lg' href='/read/{int(item['id'])}'>{ICONS['read']} Read</a>"
        if can_read
        else "<button class='btn lg' disabled>Can't be read</button>"
    )
    cover = (
        f"<img class=big-cover src='/api/v1/items/{int(item['id'])}/cover' alt=''>"
        if item.get("cover_file")
        else "<div class='big-cover' style='display:grid;place-items:center'>"
        "<span class=muted>No cover</span></div>"
    )
    summary = f"<p>{e(item['summary'])}</p>" if item.get("summary") else ""
    return f"""
  <div class=crumbs>{crumbs}</div>
  <div class=detail>
    <div>{cover}</div>
    <div class=stack>
      <div><div class=pretitle>{e(lib["name"])}</div><h1 class=page-title>{e(title)}</h1></div>
      {alerts}
      <div class=actions>{read_btn}
        <a class='btn lg' href='/item/{int(item["id"])}/download'>{ICONS["download"]} Download</a>
      </div>
      {summary}
      <div class=card><div class=card-body><dl class=props>{props}</dl></div></div>
    </div>
  </div>
"""
