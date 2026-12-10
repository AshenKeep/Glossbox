"""The item (issue) details page. Library browsing lives in browse.py."""

from __future__ import annotations

from urllib.parse import urlencode

from glossbox import auth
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


# Extra metadata shown on the issue, and the filter each one links to.
META_ROWS = (
    ("writer", "Writer", "writer"),
    ("penciller", "Penciller", "artist"),
    ("inker", "Inker", "artist"),
    ("colorist", "Colourist", "artist"),
    ("letterer", "Letterer", None),
    ("cover_artist", "Cover artist", "artist"),
    ("editor", "Editor", None),
    ("genre", "Genre", "genre"),
    ("tag", "Tags", "tag"),
    ("story_arc", "Story arc", "story_arc"),
    ("character", "Characters", "character"),
    ("team", "Teams", None),
    ("location", "Locations", None),
    ("issn", "ISSN", None),
    ("country", "Country", None),
    ("website", "Website", None),
)

SOURCE_LABELS = {
    "metron": "Metron",
    "comicvine": "Comic Vine",
    "gcd": "Grand Comics Database",
    "wikidata": "Wikidata",
    "internetarchive": "Internet Archive",
    "googlebooks": "Google Books",
    "manual": "Edited by hand",
}


def _links_row(links: list[dict]) -> str:
    """Links to the online records an issue is matched to (also the credit
    some sites ask for)."""
    if not links:
        return ""
    parts = []
    for link in links:
        label = SOURCE_LABELS.get(link["source"], link["source"])
        if link.get("url"):
            parts.append(
                f"<a href='{e(link['url'])}' target=_blank rel='noopener noreferrer'>{e(label)} ↗</a>"
            )
        else:
            parts.append(e(label))
    return f"<dt>Online records</dt><dd>{' · '.join(parts)}</dd>"


def _details(
    item: dict,
    lib: dict,
    crumbs_list: list[tuple[str, str]],
    back_url: str,
    meta: dict[str, list[str]] | None = None,
    filters: list[str] | None = None,
    links: list[dict] | None = None,
) -> str:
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

    meta = meta or {}
    offered = set(filters or [])
    lib_url = f"/library/{int(lib['id'])}?"

    def prop(label: str, value: object) -> str:
        return f"<dt>{label}</dt><dd>{e(value)}</dd>" if value not in (None, "") else ""

    def linked(label: str, values: list[str], filt: str | None) -> str:
        if not values:
            return ""
        if filt and filt in offered:
            parts = [
                f"<a class=meta-link href='{e(lib_url + urlencode({f'f_{filt}': v}))}' "
                f"title='Show everything with this {e(label.lower())}'>{e(v)}</a>"
                for v in values
            ]
        else:
            parts = [e(v) for v in values]
        return f"<dt>{label}</dt><dd>{', '.join(parts)}</dd>"

    year = item.get("year")
    released = item.get("release_date") or year
    released_html = ""
    if released:
        if year and "year" in offered:
            released_html = (
                f"<dt>Released</dt><dd><a class=meta-link href='{e(lib_url + urlencode({'f_year': year}))}'"
                f" title='Everything released in {year}'>{e(released)}</a></dd>"
            )
        else:
            released_html = prop("Released", released)
    publisher = item.get("publisher")
    extra_rows = "".join(
        linked(label, meta.get(field, []), filt) for field, label, filt in META_ROWS
    )

    props = "".join(
        [
            prop("Series", series),
            prop("Issue", item.get("issue")),
            prop("Volume", item.get("volume")),
            released_html,
            linked("Publisher", [publisher] if publisher else [], "publisher"),
            prop("Imprint", item.get("imprint")),
            extra_rows,
            prop("Format", item.get("book_format")),
            prop("Age rating", item.get("age_rating")),
            prop("Language", item.get("language")),
            prop("Pages", item.get("page_count")),
            prop("File type", (item.get("format") or "").upper()),
            prop("Size", _size(item.get("size"))),
            prop("File", item["rel_path"]),
            prop("Added", local(item.get("added_at"))),
            prop("Last scanned", local(item.get("scanned_at"))),
            prop("Metadata from", item.get("meta_source")),
            _links_row(links or []),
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
    user = auth.current()
    download_btn = (
        f"<a class='btn lg' href='/item/{item_id}/download'>{ICONS['download']} Download</a>"
        if user is None or user.may_download
        else ""
    )
    match_btn = (
        f"<button class='btn lg' type=button data-goto-tab=match>{ICONS['search']} Find metadata</button>"
        if user is None or user.may_edit
        else ""
    )
    progress_html = _progress_line(item_id, user)
    return f"""
  <div class=detail>
    <div>{cover}</div>
    <div class=stack>
      <div><div class=crumbs>{crumbs}</div>
        <h1 class=page-title>{e(title)}</h1></div>
      {alerts}
      <div class=actions>{read_btn}
        {download_btn}{match_btn}
      </div>
      {progress_html}
      {summary}
      <div class=card><div class=card-body><dl class=props>{props}</dl></div></div>
    </div>
  </div>
"""


def item_page(
    item: dict,
    lib: dict,
    crumbs_list: list[tuple[str, str]],
    meta: dict[str, list[str]] | None = None,
    filters: list[str] | None = None,
    links: list[dict] | None = None,
    wrap=None,
) -> str:
    """The full page for an issue (direct links). Back goes to its folder."""
    folder_url = crumbs_list[-1][1]
    back = f"<a class=btn href='{e(folder_url)}'>&larr; Back to {e(crumbs_list[-1][0])}</a>"
    details = _details(item, lib, crumbs_list, f"/item/{int(item['id'])}", meta, filters, links)
    return f"<div class=toolbar>{back}</div>{wrap(details) if wrap else details}"


def item_panel(
    item: dict,
    lib: dict,
    crumbs_list: list[tuple[str, str]],
    meta: dict[str, list[str]] | None = None,
    filters: list[str] | None = None,
    links: list[dict] | None = None,
    wrap=None,
) -> str:
    """The issue details for the pop-up. The page fills in the Read button's way back."""
    details = _details(item, lib, crumbs_list, crumbs_list[-1][1], meta, filters, links)
    return wrap(details) if wrap else details


def _progress_line(item_id: int, user: auth.User | None) -> str:
    """Where the signed-in user is in this issue, with Mark read / unread."""
    if user is None:
        return ""
    done = user.progress(item_id)
    if done and done[2]:
        text, mark = "Finished", ("Mark as unread", "false")
    elif done:
        text, mark = f"Read to page {done[0]} of {done[1]}", ("Mark as read", "true")
    else:
        text, mark = "Not started", ("Mark as read", "true")
    return (
        f"<div class='actions progress-line'><span class=muted>{e(text)}</span>"
        f"<button class=btn type=button data-mark-read='{item_id}' data-finished={mark[1]}>"
        f"{mark[0]}</button></div>"
    )
