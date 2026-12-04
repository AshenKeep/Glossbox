"""Library browsing pages: series grid, issues of a series, item details.

Layout follows Audiobookshelf: pick a library in the top bar, then browse its
series (magazine titles, comic series) as a grid of covers. A series with a
single item links straight to that item.
"""

from __future__ import annotations

import math
import sqlite3
from urllib.parse import quote, urlencode

from glossbox.formats.base import natural_key
from glossbox.layout import ICONS, e
from glossbox.timefmt import local

PER_PAGE = 60
SORTS = {
    "name": ("Name", "skey COLLATE NOCASE ASC"),
    "recent": ("Recently added", "last_added DESC, skey COLLATE NOCASE"),
    "year": ("Newest year", "y2 DESC, skey COLLATE NOCASE"),
}
SERIES_KEY = "COALESCE(NULLIF(series, ''), NULLIF(title, ''), rel_path)"


def _size(n: int | None) -> str:
    size = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _cover(item_id: int | None, has_cover: bool, label: str) -> str:
    if item_id and has_cover:
        return f"<img loading=lazy src='/api/v1/items/{int(item_id)}/cover' alt=''>"
    return f"<div class=nocover>{e(label)}</div>"


def _years(y1: int | None, y2: int | None) -> str:
    if not y1 and not y2:
        return ""
    if y1 == y2 or not y1 or not y2:
        return str(y1 or y2)
    return f"{y1}–{y2}"


def _issue_label(row: dict) -> str:
    issue = row.get("issue")
    if issue:
        return issue if not str(issue).isdigit() else f"#{issue}"
    return row.get("title") or row["rel_path"].rsplit("/", 1)[-1]


# ---- library: series grid --------------------------------------------------


def library_page(
    conn: sqlite3.Connection, lib: dict, q: str = "", sort: str = "name", page: int = 1
) -> str:
    sort = sort if sort in SORTS else "name"
    page = max(1, page)
    like = f"%{q.strip()}%" if q.strip() else None
    where = "library_id = ?"
    params: list = [lib["id"]]
    if like:
        where += " AND (series LIKE ? OR title LIKE ? OR rel_path LIKE ?)"
        params += [like, like, like]

    base = f"""
        WITH s AS (
            SELECT id, {SERIES_KEY} AS skey, year, month, rel_path, added_at,
                   cover_file IS NOT NULL AS has_cover
            FROM items WHERE {where}
        ),
        ranked AS (
            SELECT *,
                ROW_NUMBER() OVER (PARTITION BY skey
                    ORDER BY has_cover DESC, year DESC, month DESC, rel_path DESC) AS rn,
                COUNT(*) OVER (PARTITION BY skey) AS n,
                MAX(added_at) OVER (PARTITION BY skey) AS last_added,
                MIN(year) OVER (PARTITION BY skey) AS y1,
                MAX(year) OVER (PARTITION BY skey) AS y2
            FROM s
        )
    """  # noqa: S608 - only fixed SQL fragments are interpolated
    count_sql = base + "SELECT COUNT(*) FROM ranked WHERE rn = 1"  # noqa: S608
    total = conn.execute(count_sql, params).fetchone()[0]
    pages = max(1, math.ceil(total / PER_PAGE))
    page = min(page, pages)
    # ORDER BY comes from the fixed SORTS table, never from user text.
    order = SORTS[sort][1]
    page_sql = base + f"SELECT * FROM ranked WHERE rn = 1 ORDER BY {order} LIMIT ? OFFSET ?"  # noqa: S608
    rows = [dict(r) for r in conn.execute(page_sql, [*params, PER_PAGE, (page - 1) * PER_PAGE])]

    tiles = []
    for r in rows:
        if r["n"] == 1:
            href = f"/item/{int(r['id'])}"
        else:
            href = f"/library/{int(lib['id'])}/series?" + urlencode({"name": r["skey"]})
        count = f"<span class='badge count-badge'>{r['n']:,}</span>" if r["n"] > 1 else ""
        tiles.append(
            f"<a class=tile href='{e(href)}' title='{e(r['skey'])}'>"
            f"<div class=cover>{_cover(r['id'], r['has_cover'], r['skey'])}{count}</div>"
            f"<div class=name>{e(r['skey'])}</div>"
            f"<div class=sub>{e(_years(r['y1'], r['y2']))}</div></a>"
        )

    def link(**kw) -> str:
        args = {"q": q, "sort": sort, "page": page} | kw
        args = {k: v for k, v in args.items() if v not in ("", None)}
        return f"/library/{int(lib['id'])}?" + urlencode(args)

    sort_opts = "".join(
        f"<option value='{k}' {'selected' if k == sort else ''}>{label}</option>"
        for k, (label, _) in SORTS.items()
    )
    noun = "series" if lib["kind"] == "comic" else "titles"
    heading = f"{total:,} {noun}" + (f" matching “{e(q)}”" if like else "")
    toolbar = (
        "<form class=toolbar method=get>"
        f"<input type=hidden name=q value='{e(q)}'>"
        f"<label class=muted for=sort>Sort</label><select id=sort name=sort "
        f"onchange='this.form.submit()'>{sort_opts}</select>"
        "<span class=sep></span>"
        + (f"<a class=btn href='/library/{int(lib['id'])}'>Clear search</a>" if like else "")
        + "</form>"
    )
    pager = ""
    if pages > 1:
        nums = sorted({1, pages, *range(max(1, page - 2), min(pages, page + 2) + 1)})
        parts, prev = [], 0
        for n in nums:
            if n - prev > 1:
                parts.append("<span class=muted>…</span>")
            parts.append(
                f"<a class='btn {'on' if n == page else ''}' href='{e(link(page=n))}'>{n}</a>"
            )
            prev = n
        pager = f"<nav class=pager>{''.join(parts)}</nav>"

    grid = (
        f"<div class=grid>{''.join(tiles)}</div>"
        if tiles
        else "<div class='card empty'>Nothing here yet."
        + (" Try a different search." if like else " Run a scan from Admin → Status.")
        + "</div>"
    )
    return f"""
  <div class=page-header>
    <div><div class=pretitle>{e(lib["kind"])} library</div>
    <h1 class=page-title>{e(lib["name"])}</h1></div>
    <span class=grow></span><div class=muted>{heading}</div>
  </div>
  {toolbar}
  {grid}
  {pager}
"""


# ---- series: its issues -------------------------------------------------------


def series_items(conn: sqlite3.Connection, lib_id: int, name: str) -> list[dict]:
    rows = [
        dict(r)
        for r in conn.execute(
            f"""SELECT id, rel_path, title, series, issue, volume, year, month, release_date,
                       error, warning, cover_file IS NOT NULL AS has_cover
                FROM items WHERE library_id = ? AND {SERIES_KEY} = ?""",  # noqa: S608
            (lib_id, name),
        )
    ]
    rows.sort(
        key=lambda r: (
            r["year"] or 0,
            r["month"] or 0,
            natural_key(str(r["issue"] or "")),
            natural_key(r["rel_path"]),
        )
    )
    return rows


def series_page(conn: sqlite3.Connection, lib: dict, name: str) -> str | None:
    rows = series_items(conn, lib["id"], name)
    if not rows:
        return None
    tiles = []
    for r in rows:
        badge = ""
        if r["error"]:
            badge = "<span class='badge bad corner'>Unreadable</span>"
        elif r["warning"]:
            badge = "<span class='badge warn corner'>Check</span>"
        sub = r["release_date"] or (str(r["year"]) if r["year"] else "")
        label = _issue_label(r)
        tiles.append(
            f"<a class=tile href='/item/{int(r['id'])}' title='{e(r['rel_path'])}'>"
            f"<div class=cover>{_cover(r['id'], r['has_cover'], label)}{badge}</div>"
            f"<div class=name>{e(label)}</div><div class=sub>{e(sub)}</div></a>"
        )
    years = [r["year"] for r in rows if r["year"]]
    span = _years(min(years), max(years)) if years else ""
    return f"""
  <div class=crumbs><a href='/library/{int(lib["id"])}'>{e(lib["name"])}</a> /</div>
  <div class=page-header>
    <div><div class=pretitle>Series</div><h1 class=page-title>{e(name)}</h1></div>
    <span class=grow></span>
    <div class=muted>{len(rows):,} {"issue" if len(rows) == 1 else "issues"}{" · " + span if span else ""}</div>
  </div>
  <div class=grid>{"".join(tiles)}</div>
"""


# ---- item details -------------------------------------------------------------


def item_page(item: dict, lib: dict) -> str:
    series = item.get("series")
    series_name = series or item.get("title") or item["rel_path"]
    crumbs = f"<a href='/library/{int(lib['id'])}'>{e(lib['name'])}</a> / "
    crumbs += (
        f"<a href='/library/{int(lib['id'])}/series?{urlencode({'name': series_name})}'>"
        f"{e(series_name)}</a> /"
    )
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


def series_link(lib_id: int, name: str) -> str:
    return f"/library/{int(lib_id)}/series?name={quote(name)}"
