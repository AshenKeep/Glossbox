"""A library's Home tab: shelves of covers, like Audiobookshelf's home screen.

Shelves (admins choose which appear, per library; see browse.SHELVES):
continue reading, continue series (the next unread issue), recently added,
recent series, discover (random unopened issues) and read again. Everything
is limited to what the signed-in user may see, and the reading shelves use
their own reading progress. Each shelf title opens the whole list.
"""

from __future__ import annotations

import sqlite3
from urllib.parse import urlencode

from glossbox import auth
from glossbox.browse import (
    ITEM_COLS,
    SHELVES,
    TITLE_KEY,
    Page,
    _cover,
    _item_tile,
    _number_key,
    _plural,
    _release_key,
    _stem,
    issue_label,
    numbers_usable,
    title_url,
)
from glossbox.layout import e

ON_SHELF = 20  # covers per shelf on Home
FULL_LIST = 200  # most covers on a shelf's own page


def _user_id() -> int:
    user = auth.current()
    return user.id if user is not None and user.via != "test" else -1


def _progress_items(conn, lib_id: int, finished: int, limit: int) -> list[dict]:
    allowed, more = auth.access_sql()
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS}, {TITLE_KEY} AS tkey FROM items "  # noqa: S608 - fixed SQL, ? marks
            "JOIN reading_progress rp ON rp.item_id = items.id AND rp.user_id = ? "
            f"WHERE library_id = ? AND rp.finished = ?{allowed} "
            "ORDER BY rp.updated_at DESC LIMIT ?",
            [_user_id(), lib_id, finished, *more, limit],
        )
    ]


def continue_reading(conn, lib_id: int, limit: int) -> list[dict]:
    return _progress_items(conn, lib_id, 0, limit)


def read_again(conn, lib_id: int, limit: int) -> list[dict]:
    return _progress_items(conn, lib_id, 1, limit)


def recently_added(conn, lib_id: int, limit: int) -> list[dict]:
    allowed, more = auth.access_sql()
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS}, {TITLE_KEY} AS tkey FROM items "  # noqa: S608 - fixed SQL, ? marks
            f"WHERE library_id = ?{allowed} ORDER BY added_at DESC, id DESC LIMIT ?",
            [lib_id, *more, limit],
        )
    ]


def discover(conn, lib_id: int, limit: int) -> list[dict]:
    allowed, more = auth.access_sql()
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS}, {TITLE_KEY} AS tkey FROM items "  # noqa: S608 - fixed SQL, ? marks
            "WHERE library_id = ? AND error IS NULL AND NOT EXISTS (SELECT 1 FROM reading_progress "
            f"rp WHERE rp.user_id = ? AND rp.item_id = items.id){allowed} "
            "ORDER BY RANDOM() LIMIT ?",
            [lib_id, _user_id(), *more, limit],
        )
    ]


def continue_series(conn, lib_id: int, kind: str, limit: int) -> list[dict]:
    """For each series or title with a finished issue (most recently read
    first): the first issue after the furthest one finished that isn't
    finished yet. A series whose next issue is already started is left out
    (it's on Continue reading)."""
    uid = _user_id()
    allowed, more = auth.access_sql()
    keys = [
        r[0]
        for r in conn.execute(
            f"SELECT {TITLE_KEY} AS tkey, MAX(rp.updated_at) AS seen FROM items "  # noqa: S608
            "JOIN reading_progress rp ON rp.item_id = items.id AND rp.user_id = ? "
            f"WHERE library_id = ? AND rp.finished = 1{allowed} GROUP BY tkey ORDER BY seen DESC "
            "LIMIT ?",
            [uid, lib_id, *more, limit * 3],
        )
    ]
    progress = {
        int(r[0]): bool(r[1])
        for r in conn.execute(
            "SELECT item_id, finished FROM reading_progress WHERE user_id = ?", (uid,)
        )
    }
    out: list[dict] = []
    for key in keys:
        issues = [
            dict(r)
            for r in conn.execute(
                f"SELECT {ITEM_COLS}, {TITLE_KEY} AS tkey FROM items "  # noqa: S608
                f"WHERE library_id = ? AND {TITLE_KEY} = ?{allowed}",
                [lib_id, key, *more],
            )
        ]
        if kind != "magazine" and numbers_usable(issues):
            issues.sort(key=_number_key)
        else:
            issues.sort(key=_release_key)
        last_done = max((i for i, r in enumerate(issues) if progress.get(int(r["id"]))), default=-1)
        following = [r for r in issues[last_done + 1 :] if not progress.get(int(r["id"]))]
        if following and int(following[0]["id"]) not in progress:
            out.append(following[0])
        if len(out) >= limit:
            break
    return out


def recent_series(conn, lib_id: int, limit: int) -> list[dict]:
    """Series and titles by their newest file: name, issue count and the
    newest issue with a cover (for the picture)."""
    allowed, more = auth.access_sql()
    groups = [
        dict(r)
        for r in conn.execute(
            f"SELECT {TITLE_KEY} AS tkey, COUNT(*) AS n, MAX(added_at) AS last FROM items "  # noqa: S608
            f"WHERE library_id = ?{allowed} GROUP BY tkey ORDER BY last DESC LIMIT ?",
            [lib_id, *more, limit],
        )
    ]
    for g in groups:
        row = conn.execute(
            f"SELECT {ITEM_COLS} FROM items WHERE library_id = ? AND {TITLE_KEY} = ?{allowed} "  # noqa: S608
            "ORDER BY cover_file IS NULL, added_at DESC LIMIT 1",
            [lib_id, g["tkey"], *more],
        ).fetchone()
        g["cover"] = dict(row) if row else None
    return groups


# ---- drawing ---------------------------------------------------------------------------------


def _name(tkey: str) -> str:
    return _stem(tkey) if "/" in tkey else tkey


def _issue_tiles(rows: list[dict], kind: str) -> list[str]:
    return [
        _item_tile(
            r,
            _name(r["tkey"]),
            issue_label(r, kind) if r["series"] or r["title"] else (r["release_date"] or ""),
            kind,
        )
        for r in rows
    ]


def _series_tiles(groups: list[dict], lib_id: int) -> list[str]:
    tiles = []
    for g in groups:
        name = _name(g["tkey"])
        row = g["cover"]
        cover = _cover(row["id"] if row else None, bool(row and row["has_cover"]), name)
        backdrop = (
            f"<span class=backdrop style=\"background-image:url('/api/v1/items/{int(row['id'])}/cover')\"></span>"
            if row and row["has_cover"]
            else ""
        )
        count = f"<span class='badge count-badge'>{int(g['n']):,}</span>"
        tiles.append(
            f"<a class='tile group wide' href='{e(title_url(lib_id, g['tkey']))}' title='{e(name)}'>"
            f"<div class=cover>{backdrop}<span class=front>{cover}</span>{count}</div>"
            f"<div class=name>{e(name)}</div>"
            f"<div class=sub>{e(_plural(int(g['n']), 'issue'))}</div></a>"
        )
    return tiles


def _shelf_tiles(conn, pg: Page, key: str, limit: int) -> list[str]:
    lib_id, kind = int(pg.lib["id"]), pg.lib["kind"]
    if key == "continue":
        return _issue_tiles(continue_reading(conn, lib_id, limit), kind)
    if key == "next":
        return _issue_tiles(continue_series(conn, lib_id, kind, limit), kind)
    if key == "recent":
        return _issue_tiles(recently_added(conn, lib_id, limit), kind)
    if key == "recent_series":
        return _series_tiles(recent_series(conn, lib_id, min(limit, 60)), lib_id)
    if key == "discover":
        return _issue_tiles(discover(conn, lib_id, limit), kind)
    if key == "again":
        return _issue_tiles(read_again(conn, lib_id, limit), kind)
    return []


def _shelf_url(pg: Page, key: str) -> str:
    return f"/library/{int(pg.lib['id'])}?" + urlencode({"view": "home", "shelf": key})


def home_page(conn: sqlite3.Connection, pg: Page) -> str:
    sections = []
    for key in pg.config.get("shelves", list(SHELVES)):
        tiles = _shelf_tiles(conn, pg, key, ON_SHELF)
        if not tiles:
            continue
        title, help_text = SHELVES[key]
        wide = " wide-row" if key == "recent_series" else ""
        sections.append(
            f"<section class=shelf aria-label='{e(title)}'>"
            f"<div class=shelf-head><h2><a href='{e(_shelf_url(pg, key))}' title='{e(help_text)} "
            f"Click for the whole list.'>{e(title)}</a></h2><span class=grow></span>"
            "<button type=button class='icon-btn shelf-arrow' data-dir=-1 aria-label='Scroll left' "
            "hidden>&#8249;</button>"
            "<button type=button class='icon-btn shelf-arrow' data-dir=1 aria-label='Scroll right' "
            "hidden>&#8250;</button></div>"
            f"<div class='grid shelf-row{wide}'>{''.join(tiles)}</div></section>"
        )
    if not sections:
        body = (
            "<div class='card empty'>Nothing here yet. Once the library has been scanned, "
            "new issues show up here, and what you read fills the other shelves.</div>"
        )
    else:
        body = "".join(sections)
    return f"""
  <div class=page-header>
    <div><div class=pretitle>{e(pg.lib["kind"])} library</div><h1 class=page-title>{e(pg.lib["name"])}</h1></div>
  </div>
  {pg.tabs()}
  <div class=shelves>{body}</div>
"""


def shelf_page(conn: sqlite3.Connection, pg: Page, key: str) -> str | None:
    """One shelf's whole list (up to FULL_LIST covers)."""
    if key not in SHELVES or key not in pg.config.get("shelves", list(SHELVES)):
        return None
    tiles = _shelf_tiles(conn, pg, key, FULL_LIST)
    title, help_text = SHELVES[key]
    home = _shelf_url(pg, "").replace("&shelf=", "")
    unit = "series" if key == "recent_series" else "issue"
    count = _plural(len(tiles), unit, "series" if unit == "series" else None)
    grid = (
        f"<div class=grid>{''.join(tiles)}</div>"
        if tiles
        else "<div class='card empty'>Nothing on this shelf yet.</div>"
    )
    return f"""
  <nav class=pathbar aria-label='Folder path'><a class='btn back' href='{e(home)}' title='Back to Home'>&larr; Back</a>
    <div class=crumbs><a href='{e(home)}'>{e(pg.lib["name"])}</a><span class=sep aria-hidden=true>›</span>
    <span class=here aria-current=page>{e(title)}</span></div></nav>
  <div class=page-header>
    <div><div class=pretitle>Home</div><h1 class=page-title>{e(title)}</h1></div>
    <span class=grow></span><div class=muted>{e(count)}</div>
  </div>
  <p class=muted>{e(help_text)}</p>
  {pg.tabs()}
  {grid}
"""
