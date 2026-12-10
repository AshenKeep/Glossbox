"""Ways to browse a library. An admin picks, per library, which views, sort
options and filters are offered (Admin → Libraries); readers switch views with
the tabs, change the sort with the dropdown and narrow things with filters.

Views
  folders     The folders exactly as they are on disk: Time → 2020 → issues.
  titles      Grouped by the title stored in the files, then by year.
  series      Every folder that holds files is one series, at any depth.
  publishers  Publisher → its titles → years → issues.
  years       Year → everything released that year.
  issues      Every issue in one grid.

Sorting: a page is either a grid of groups (folders, titles, years,
publishers) or a list of issues. Lists of issues default to issue number when
the files have usable numbers, otherwise release date (oldest first). Grids of
groups default to release date, newest first. The reader's own choice is
remembered per library, view and kind of page (see app.py).

Filters narrow every view: publisher, year, genre, tag, story arc, character,
writer, artist and status. They are query parameters (f_publisher=Marvel...)
and are kept while moving between folders, views and pages.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from urllib.parse import urlencode

from glossbox import auth
from glossbox.formats.base import natural_key
from glossbox.layout import e

PER_PAGE = 60

VIEWS: dict[str, tuple[str, str]] = {
    "home": (
        "Home",
        "Shelves: what you're reading, the next issue of what you've been reading, "
        "what's new, and something to discover.",
    ),
    "folders": (
        "Folders",
        "Browse the folders exactly as they are laid out on your drive, "
        "for example Time → 2020 → each issue.",
    ),
    "titles": (
        "Titles",
        "Issues grouped by the title stored inside each file, then by year. "
        "Issues saved in the wrong folder still show up under the right title.",
    ),
    "series": (
        "Series folders",
        "Every folder that holds issues becomes its own series, however deep it sits. "
        "A year folder shows on its own, for example “2020”.",
    ),
    "publishers": (
        "Publishers",
        "Pick a publisher, then one of its titles, then a year. "
        "Uses the publisher stored in each file.",
    ),
    "years": ("Years", "Pick a year to see everything released that year."),
    "issues": ("All issues", "Every issue in the library in one big grid."),
}
DEFAULT_VIEW = "home"

# Home screen shelves, in the order they're shown. Admins choose which appear,
# per library (Admin → Libraries).
SHELVES: dict[str, tuple[str, str]] = {
    "continue": ("Continue reading", "Issues you've started but not finished."),
    "next": (
        "Continue series",
        "The next unread issue of each series or title you've been reading.",
    ),
    "recent": ("Recently added", "The newest files."),
    "recent_series": ("Recent series", "Series and titles that just got new issues."),
    "discover": ("Discover", "Issues picked at random that you haven't opened."),
    "again": ("Read again", "Issues you've finished."),
}

# The same descriptions with comic examples, for comic libraries.
COMIC_VIEW_HELP = {
    "folders": "Browse the folders exactly as they are laid out on your drive, "
    "for example DC Comics → Batman → each issue.",
    "titles": "Issues grouped by the series stored inside each file, for example "
    "Batman, then by year. Issues saved in the wrong folder still show up under the "
    "right series.",
    "series": "Every folder that holds issues becomes its own series, however deep it "
    "sits, for example “Batman Annual” inside Batman.",
    "publishers": "Pick a publisher, for example DC Comics, then one of its series, then "
    "a year. Uses the publisher stored in each file.",
    "years": "Pick a year to see everything released that year, for example every "
    "Superman issue from 1993.",
    "issues": "Every issue in the library in one big grid.",
}


def view_help(view: str, kind: str | None) -> str:
    """A view's description, with examples that fit the kind of library."""
    if kind == "comic" and view in COMIC_VIEW_HELP:
        return COMIC_VIEW_HELP[view]
    return VIEWS[view][1]


SORT_LABELS = {
    "number": "Issue number",
    "volume": "Volume, then issue number",
    "released-asc": "Release date, oldest first",
    "released": "Release date, newest first",
    "title": "Title stored in the file A–Z",
    "name": "Name A–Z",
    "name-desc": "Name Z–A",
    "publisher": "Publisher A–Z",
    "pages": "Page count, most first",
    "recent": "Recently added",
}
SORT_HELP = {
    "number": "The issue number stored in the file (lists of issues only).",
    "volume": "Volume first, then issue number. Useful for comics restarted as a new volume.",
    "released-asc": "Oldest release first: reading order.",
    "released": "Newest release first.",
    "title": "The title or series stored inside the file, rather than the file name.",
    "name": "File or folder name, A to Z.",
    "name-desc": "File or folder name, Z to A.",
    "publisher": "Publisher stored in the file, A to Z.",
    "pages": "Longest issues first (lists of issues only).",
    "recent": "Newest additions to the library first.",
}
ALL_SORTS = tuple(SORT_LABELS)
GROUP_SORTS = ("released", "released-asc", "name", "name-desc", "publisher", "recent")
ISSUE_SORTS = (
    "number",
    "volume",
    "released-asc",
    "released",
    "title",
    "name",
    "name-desc",
    "publisher",
    "pages",
    "recent",
)
LEVELS = ("groups", "issues")

FILTERS: dict[str, str] = {
    "publisher": "Publisher",
    "year": "Year",
    "genre": "Genre",
    "tag": "Tag",
    "story_arc": "Story arc",
    "character": "Character",
    "writer": "Writer",
    "artist": "Artist",
    "status": "Status",
}
FILTER_HELP = {
    "publisher": "Publisher stored in the file.",
    "year": "Release year.",
    "genre": "Genre from ComicInfo.",
    "tag": "Tags from ComicInfo, or keywords from a PDF.",
    "story_arc": "Story arc from ComicInfo.",
    "character": "Characters from ComicInfo.",
    "writer": "Writer from ComicInfo, or author from a PDF.",
    "artist": "Penciller, inker, colourist or cover artist from ComicInfo.",
    "status": "Reads fine, worth a look, or unreadable.",
}
ARTIST_FIELDS = ("penciller", "inker", "colorist", "cover_artist")
META_FILTERS = {"genre", "tag", "story_arc", "character", "writer"}
STATUS = {"ok": "Reads fine", "check": "Worth a look", "unreadable": "Unreadable"}
DEFAULT_FILTERS = {
    "comic": list(FILTERS),
    "magazine": ["publisher", "year", "tag", "writer", "status"],
}

MONTHS = (
    "January February March April May June July August September October November December"
).split()

TITLE_KEY = "COALESCE(NULLIF(series, ''), NULLIF(title, ''), rel_path)"
ITEM_COLS = (
    "id, rel_path, format, title, series, issue, volume, year, month, release_date, publisher, "
    "page_count, error, warning, added_at, cover_file IS NOT NULL AS has_cover"
)
_NUMBER = re.compile(r"^\s*#?\s*(\d+(?:\.\d+)?)")


# ---- per-library settings ------------------------------------------------------


def _key(lib_id: int) -> str:
    return f"library.{int(lib_id)}.views"


def default_config(kind: str = "comic") -> dict:
    return {
        "enabled": list(VIEWS),
        "default": DEFAULT_VIEW,
        "sorts": list(ALL_SORTS),
        "filters": list(DEFAULT_FILTERS.get(kind, DEFAULT_FILTERS["comic"])),
        "shelves": list(SHELVES),
    }


def view_config(conn: sqlite3.Connection, lib_id: int, kind: str = "comic") -> dict:
    """Views, default view, sort options and filters offered by a library."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_key(lib_id),)).fetchone()
    config = default_config(kind)
    if not row:
        return config
    try:
        saved = json.loads(row[0])
    except ValueError:
        return config
    if not isinstance(saved, dict):
        return config
    enabled = [v for v in saved.get("enabled", []) if v in VIEWS]
    default = saved.get("default")
    if "shelves" not in saved and enabled:
        # Saved before Home existed (0.3.0 and older): add Home and open it first.
        enabled = ["home", *enabled]
        default = "home"
    if enabled:
        config["enabled"] = enabled
    config["default"] = default if default in config["enabled"] else config["enabled"][0]
    if isinstance(saved.get("shelves"), list):
        config["shelves"] = [k for k in SHELVES if k in saved["shelves"]]
    if isinstance(saved.get("sorts"), list):
        sorts = [s for s in ALL_SORTS if s in saved["sorts"]]
        config["sorts"] = sorts or list(ALL_SORTS)
    if isinstance(saved.get("filters"), list):
        config["filters"] = [f for f in FILTERS if f in saved["filters"]]
    return config


def save_view_config(
    conn: sqlite3.Connection,
    lib_id: int,
    enabled: list[str],
    default: str,
    sorts: list[str] | None = None,
    filters: list[str] | None = None,
    kind: str = "comic",
    shelves: list[str] | None = None,
) -> dict:
    enabled = [v for v in VIEWS if v in enabled]
    if not enabled:
        raise ValueError("turn on at least one view")
    if default not in enabled:
        raise ValueError("the view that opens first must be one of the views that are on")
    current = view_config(conn, lib_id, kind)
    value = {
        "enabled": enabled,
        "default": default,
        "sorts": current["sorts"] if sorts is None else [s for s in ALL_SORTS if s in sorts],
        "filters": current["filters"] if filters is None else [f for f in FILTERS if f in filters],
        "shelves": current["shelves"] if shelves is None else [k for k in SHELVES if k in shelves],
    }
    if not value["sorts"]:
        raise ValueError("turn on at least one sort option")
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_key(lib_id), json.dumps(value)),
        )
    return view_config(conn, lib_id, kind)


def resolve_view(config: dict, requested: str | None, remembered: str | None) -> str:
    for candidate in (requested, remembered):
        if candidate in config["enabled"]:
            return candidate
    return config["default"]


# ---- filters ---------------------------------------------------------------------


def read_filters(params: dict[str, str], allowed: list[str]) -> dict[str, str]:
    """Pick the f_<name> query parameters that this library offers."""
    out = {}
    for name in allowed:
        value = (params.get(f"f_{name}") or "").strip()
        if not value:
            continue
        if name == "year" and not value.isdigit():
            continue
        if name == "status" and value not in STATUS:
            continue
        out[name] = value[:200]
    return out


def filter_sql(filters: dict[str, str]) -> tuple[str, list]:
    """SQL (starting with ' AND') and parameters for the active filters."""
    parts: list[str] = []
    params: list = []
    for name, value in filters.items():
        if name == "publisher":
            if value == "-":
                parts.append("COALESCE(publisher, '') = ''")
            else:
                parts.append("publisher = ? COLLATE NOCASE")
                params.append(value)
        elif name == "year":
            parts.append("COALESCE(year, 0) = ?")
            params.append(int(value))
        elif name == "status":
            parts.append(
                {
                    "ok": "error IS NULL AND warning IS NULL",
                    "check": "error IS NULL AND warning IS NOT NULL",
                    "unreadable": "error IS NOT NULL",
                }[value]
            )
        elif name == "artist":
            marks = ", ".join("?" for _ in ARTIST_FIELDS)
            parts.append(
                "EXISTS (SELECT 1 FROM item_meta m WHERE m.item_id = items.id "  # noqa: S608 - only ? marks
                f"AND m.field IN ({marks}) AND m.value = ? COLLATE NOCASE)"
            )
            params.extend([*ARTIST_FIELDS, value])
        elif name in META_FILTERS:
            parts.append(
                "EXISTS (SELECT 1 FROM item_meta m WHERE m.item_id = items.id "
                "AND m.field = ? AND m.value = ? COLLATE NOCASE)"
            )
            params.extend([name, value])
    # Only what the signed-in user may see (libraries, hidden folders, age).
    allowed, allowed_params = auth.access_sql()
    return ("".join(f" AND ({p})" for p in parts) + allowed, params + allowed_params)


def filter_options(conn: sqlite3.Connection, lib_id: int, names: list[str]) -> dict[str, list]:
    """Values (with counts) for each filter, from the whole library.

    A filter with no values (say, Character in a magazine library) is left out.
    """
    out: dict[str, list] = {}
    allowed, ap = auth.access_sql()
    allowed_i, ap_i = auth.access_sql("i")
    for name in names:
        if name == "publisher":
            rows = conn.execute(
                "SELECT publisher, COUNT(*) FROM items WHERE library_id = ? "  # noqa: S608
                f"AND COALESCE(publisher, '') <> ''{allowed} GROUP BY publisher COLLATE NOCASE "
                "ORDER BY publisher COLLATE NOCASE",
                (lib_id, *ap),
            ).fetchall()
        elif name == "year":
            rows = conn.execute(
                "SELECT year, COUNT(*) FROM items WHERE library_id = ? AND year IS NOT NULL"  # noqa: S608
                f"{allowed} GROUP BY year ORDER BY year DESC",
                (lib_id, *ap),
            ).fetchall()
        elif name == "status":
            counts = conn.execute(
                "SELECT SUM(error IS NULL AND warning IS NULL), "  # noqa: S608 - ? marks only
                "SUM(error IS NULL AND warning IS NOT NULL), SUM(error IS NOT NULL) "
                f"FROM items WHERE library_id = ?{allowed}",
                (lib_id, *ap),
            ).fetchone()
            rows = [(k, n) for k, n in zip(STATUS, counts, strict=True) if n]
        else:
            fields = ARTIST_FIELDS if name == "artist" else (name,)
            marks = ", ".join("?" for _ in fields)
            rows = conn.execute(
                "SELECT m.value, COUNT(DISTINCT m.item_id) FROM item_meta m "  # noqa: S608 - only ? marks
                f"JOIN items i ON i.id = m.item_id WHERE i.library_id = ? AND m.field IN ({marks})"
                f"{allowed_i} GROUP BY m.value COLLATE NOCASE ORDER BY m.value COLLATE NOCASE "
                "LIMIT 5000",
                (lib_id, *fields, *ap_i),
            ).fetchall()
        if rows and (name != "status" or len(rows) > 1):
            out[name] = [(str(v), n) for v, n in rows]
    return out


# ---- small helpers -------------------------------------------------------------


def _esc_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _years(y1: int | None, y2: int | None) -> str:
    if not y1 and not y2:
        return ""
    if y1 == y2 or not y1 or not y2:
        return str(y1 or y2)
    return f"{y1}–{y2}"


def _stem(rel_path: str) -> str:
    name = rel_path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name


def issue_number(row: dict) -> float | None:
    m = _NUMBER.match(str(row.get("issue") or ""))
    return float(m.group(1)) if m else None


def numbers_usable(rows: list[dict]) -> bool:
    """True when the issues carry numbers that put them in a clear order.

    Magazines named "03 - Time 2020-03" get issue "03" from the file name,
    which repeats every year; numbers that repeat are not used.
    """
    numbers = [(r.get("volume") or "", n) for r in rows if (n := issue_number(r)) is not None]
    plain = [n for _v, n in numbers]
    return bool(numbers) and len(plain) == len(set(plain))


def issue_label(row: dict, kind: str) -> str:
    """How an issue is named in a grid of one title's issues."""
    issue = str(row.get("issue") or "").strip()
    year = row.get("year")
    if kind == "magazine":
        if issue and not issue.isdigit():  # Summer, Spring, Special...
            return f"{issue} {year}" if year and str(year) not in issue else issue
        month = row.get("month")
        if month and 1 <= int(month) <= 12 and year:
            return f"{MONTHS[int(month) - 1]} {year}"
    elif issue:
        return f"#{issue}" if issue.isdigit() else issue
    return row.get("title") or _stem(row["rel_path"])


def _title_of(row: dict) -> str:
    return row.get("series") or row.get("title") or _stem(row["rel_path"])


def _cover(item_id: int | None, has_cover: bool, label: str, art: str | None = None) -> str:
    if art:
        return f"<img loading=lazy src='{e(art)}' alt=''>"
    if item_id and has_cover:
        return f"<img loading=lazy src='/api/v1/items/{int(item_id)}/cover' alt=''>"
    return f"<div class=nocover>{e(label)}</div>"


def _badge(row: dict) -> str:
    if row.get("error"):
        return "<span class='badge bad state'>Unreadable</span>"
    if row.get("warning"):
        return "<span class='badge warn state'>Check</span>"
    return ""


def tile_number(row: dict, kind: str) -> str:
    """The number in a tile's top corner: "#12" for a comic, the month for a
    magazine ("May 12"), or its issue when there's no month. Empty if none."""
    issue = str(row.get("issue") or "").strip()
    if kind == "magazine":
        month, year = row.get("month"), row.get("year")
        if month and 1 <= int(month) <= 12:
            return (
                f"{MONTHS[int(month) - 1][:3]} {str(year)[-2:]}"
                if year
                else MONTHS[int(month) - 1][:3]
            )
    if not issue:
        return ""
    if issue.isdigit():
        return f"#{int(issue)}"
    if _NUMBER.fullmatch(issue.lstrip("#")):
        return f"#{issue.lstrip('#')}"
    return issue if len(issue) <= 12 else ""


# Small icons on a tile (drawn on hover).
_TILE_ICONS = {
    "read": '<svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M2 5h6a4 4 0 0 1 4 4v11a3 3 0 0 0-3-3H2z"/>'
    '<path d="M22 5h-6a4 4 0 0 0-4 4v11a3 3 0 0 1 3-3h7z"/></svg>',
    "edit": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/></svg>',
}


def _item_tile(row: dict, label: str, sub: str = "", kind: str = "comic") -> str:
    """One issue. The cover opens the details pop-up; on hover it shows a
    select circle (top left), edit (top right), read (middle), the file type
    (bottom left) and a ⋮ menu (bottom right). A bar along the bottom shows
    the signed-in user's reading progress."""
    item_id = int(row["id"])
    number = tile_number(row, kind)
    user = auth.current()
    may_edit = user is None or user.may_edit
    # Reading progress along the bottom: green = finished, yellow = how far.
    progress, state = "", ""
    done = user.progress(item_id) if user is not None else None
    if done and done[2]:
        progress, state = "<span class='t-progress done'></span>", "finished"
    elif done and done[1]:
        pct = max(3, min(97, round(100 * done[0] / done[1])))
        progress = f"<span class=t-progress style='width:{pct}%'></span>"
        state = "reading"
    can_read = not row.get("error") and (row.get("page_count") or 0) > 0
    fmt = str(row.get("format") or "").lower()
    read = (
        f"<a class=t-read href='/read/{item_id}' title='Read' aria-label='Read {e(label)}'>"
        f"{_TILE_ICONS['read']}</a>"
        if can_read
        else ""
    )
    return (
        f"<div class=tile data-id='{item_id}' data-format='{e(fmt)}' data-read='{state}'>"
        f"<div class=cover>"
        f"<a class=cover-link href='/item/{item_id}' data-item='{item_id}' "
        f"title='{e(row['rel_path'])}' aria-label='{e(label)}'>"
        f"{_cover(item_id, row['has_cover'], label)}</a>"
        f"{f'<span class=t-num>{e(number)}</span>' if number else ''}{_badge(row)}"
        f"<button type=button class=t-sel data-select='{item_id}' title='Select' "
        f"aria-label='Select {e(label)}' aria-pressed=false></button>"
        + (
            f"<button type=button class=t-edit data-open-tab=edit data-id='{item_id}' title='Edit' "
            f"aria-label='Edit {e(label)}'>{_TILE_ICONS['edit']}</button>"
            if may_edit
            else ""
        )
        + f"{progress}"
        f"{read}"
        f"{f'<span class=t-fmt>{e(fmt)}</span>' if fmt else ''}"
        f"<button type=button class=t-more data-more='{item_id}' data-can-read='{int(can_read)}' "
        f"title='More' aria-label='More for {e(label)}'>⋮</button>"
        f"</div>"
        f"<a class=name href='/item/{item_id}' data-open='{item_id}'>{e(label)}</a>"
        f"<div class=sub>{e(sub)}</div></div>"
    )


def _group_tile(
    href: str, name: str, sub: str, cover_row: dict | None, n: int, art=None, menu=None
) -> str:
    count = f"<span class='badge count-badge'>{n:,}</span>" if n > 1 else ""
    if menu:
        count += (
            f"<button type=button class=tile-menu data-art-picker='{e(menu)}' "
            f"title='Change the preview' aria-label='Change the preview for {e(name)}'>⋮</button>"
        )
    cover = _cover(
        cover_row["id"] if cover_row else None,
        bool(cover_row and cover_row["has_cover"]),
        name,
        art,
    )
    return (
        f"<a class='tile group' href='{e(href)}' title='{e(name)}'>"
        f"<div class=cover>{cover}{count}</div>"
        f"<div class=name>{e(name)}</div><div class=sub>{e(sub)}</div></a>"
    )


def _release_key(r: dict) -> tuple:
    return (
        r.get("year") or 0,
        r.get("month") or 0,
        str(r.get("release_date") or ""),
        natural_key(r["rel_path"]),
    )


def _number_key(r: dict) -> tuple:
    n = issue_number(r)
    return (n is None, n or 0, _release_key(r))


def _better_cover(a: dict | None, b: dict) -> dict:
    """Prefer an item with a cover, then the newest release, as a group's cover."""
    if a is None:
        return b
    return (
        b
        if (bool(b["has_cover"]), _release_key(b)) > (bool(a["has_cover"]), _release_key(a))
        else a
    )


def sort_issues(rows: list[dict], sort: str, name_of: Callable[[dict], str]) -> list[dict]:
    if sort == "number":
        return sorted(rows, key=_number_key)
    if sort == "volume":
        return sorted(rows, key=lambda r: (natural_key(str(r.get("volume") or "")), _number_key(r)))
    if sort == "recent":
        return sorted(rows, key=lambda r: r.get("added_at") or "", reverse=True)
    if sort in ("released", "released-asc"):
        return sorted(rows, key=_release_key, reverse=sort == "released")
    if sort == "title":
        return sorted(rows, key=lambda r: (natural_key(_title_of(r)), _number_key(r)))
    if sort == "publisher":
        return sorted(
            rows,
            key=lambda r: (
                not r.get("publisher"),
                natural_key(r.get("publisher") or ""),
                natural_key(_title_of(r)),
                _number_key(r),
            ),
        )
    if sort == "pages":
        return sorted(rows, key=lambda r: (-(r.get("page_count") or 0), _release_key(r)))
    return sorted(
        rows,
        key=lambda r: (natural_key(name_of(r)), _release_key(r)),
        reverse=sort == "name-desc",
    )


def sort_groups(groups: list[dict], sort: str) -> list[dict]:
    """Groups are dicts with 'name', 'latest' (an item row), 'publisher' and 'added_at'."""
    if sort == "recent":
        return sorted(groups, key=lambda g: g["added_at"], reverse=True)
    if sort in ("released", "released-asc"):
        return sorted(groups, key=lambda g: _release_key(g["latest"]), reverse=sort == "released")
    if sort == "publisher":
        return sorted(
            groups,
            key=lambda g: (
                not g["publisher"],
                natural_key(g["publisher"] or ""),
                natural_key(g["name"]),
            ),
        )
    return sorted(groups, key=lambda g: natural_key(g["name"]), reverse=sort == "name-desc")


def _group(name: str, items: list[dict], **extra) -> dict:
    latest = max(items, key=_release_key)
    cover = None
    for r in items:
        cover = _better_cover(cover, r)
    years = [r["year"] for r in items if r["year"]]
    publishers = Counter(r["publisher"] for r in items if r.get("publisher"))
    return {
        "name": name,
        "items": items,
        "latest": latest,
        "cover": cover,
        "years": years,
        "publisher": publishers.most_common(1)[0][0] if publishers else None,
        "added_at": max((r["added_at"] or "") for r in items),
    } | extra


# ---- page frame: header, view tabs, sort, filters, pager ---------------------------


class Page:
    """Collects tiles and renders them with the shared library page frame.

    `requested_sort` is the ?sort= value (None if absent); `remembered` maps a
    level ("groups" / "issues") to the sort the reader last picked. After
    rendering, `chosen` holds (level, sort, explicit) so the app can remember
    an explicit choice.
    """

    def __init__(
        self,
        lib: dict,
        config: dict,
        view: str,
        requested_sort: str | None,
        page: int,
        q: str = "",
        remembered: dict[str, str] | None = None,
        filters: dict[str, str] | None = None,
        options: dict[str, list] | None = None,
    ):
        self.lib = lib
        self.config = config
        self.view = view
        self.requested_sort = requested_sort or None
        self.remembered = remembered or {}
        self.page = max(1, page)
        self.q = q.strip()
        self.filters = filters or {}
        self.options = options or {}
        self.sort = "released"
        self.chosen: tuple[str, str, bool] | None = None
        # Which folder, title, publisher or year this page shows ("" = the top
        # of the library). Sort choices are remembered per scope; a folder
        # without its own choice uses the nearest parent folder's, but never
        # the top level's.
        self.scope = ""

    def set_scope(self, scope: str) -> None:
        self.scope = scope.strip("/")

    # -- sorting

    def allowed_sorts(self, level: str) -> list[str]:
        level_sorts = ISSUE_SORTS if level == "issues" else GROUP_SORTS
        offered = [s for s in level_sorts if s in self.config.get("sorts", ALL_SORTS)]
        return offered or list(level_sorts)

    def pick_sort(self, level: str, issues: list[dict] | None = None) -> str:
        allowed = self.allowed_sorts(level)
        if self.requested_sort in allowed:
            self.sort = self.requested_sort
            self.chosen = (level, self.sort, True)
            return self.sort
        remembered = None
        other = "issues" if level == "groups" else "groups"
        for scope in scope_chain(self.scope):
            # A parent folder's choice also covers the folders and issues in
            # it (e.g. a magazine's sort carries into its year folders).
            levels = (level,) if scope == self.scope else (level, other)
            for lv in levels:
                value = self.remembered.get(f"{lv}_{scope_key(scope)}")
                if value in allowed:
                    remembered = value
                    break
            if remembered:
                break
        if remembered:
            self.sort = remembered
        else:
            magazine = self.lib.get("kind") == "magazine"
            if level == "issues" and not magazine and issues is not None and numbers_usable(issues):
                wanted = ("number", "released-asc")
            elif level == "issues":
                # Magazines: newest issue first. Comics without usable numbers: oldest first.
                wanted = ("released",) if magazine else ("released-asc",)
            else:
                wanted = ("released",)  # grids: newest first
            self.sort = next((s for s in wanted if s in allowed), allowed[0])
        self.chosen = (level, self.sort, False)
        return self.sort

    # -- links

    def filter_args(self, **overrides) -> dict:
        args = {f"f_{k}": v for k, v in self.filters.items()}
        args.update({f"f_{k}": v for k, v in overrides.items()})
        return args

    def url(self, **kw) -> str:
        args = {"view": self.view} | self.filter_args() | kw
        args = {k: v for k, v in args.items() if v not in ("", None)}
        if args.get("page") == 1:
            args.pop("page")
        return f"/library/{int(self.lib['id'])}?" + urlencode(args)

    def tabs(self) -> str:
        if len(self.config["enabled"]) < 2:
            return ""
        links = "".join(
            f"<a class='{'on' if v == self.view else ''}' href='{e(self.url(view=v))}' "
            f"title='{e(view_help(v, self.lib.get('kind')))}'>{e(VIEWS[v][0])}</a>"
            for v in self.config["enabled"]
        )
        return f"<nav class=tabs aria-label='Browse by'>{links}</nav>"

    # -- filters

    def _filter_label(self, name: str, value: str) -> str:
        if name == "status":
            return STATUS.get(value, value)
        if name == "publisher" and value == "-":
            return "No publisher"
        return value

    def filter_bar(self, keep: dict) -> str:
        offered = [n for n in self.config.get("filters", []) if n in self.options]
        if not offered and not self.filters:
            return ""
        chips = "".join(
            f"<a class=chip href='{e(self.url(**keep, **{f'f_{n}': ''}))}' "
            f"title='Remove this filter'>{e(FILTERS[n])}: <b>{e(self._filter_label(n, v))}</b> ✕</a>"
            for n, v in self.filters.items()
        )
        if len(self.filters) > 1:
            cleared = {f"f_{n}": "" for n in self.filters}
            chips += (
                f"<a class='chip clear' href='{e(self.url(**keep, **cleared))}'>Clear filters</a>"
            )
        fields = []
        for name in offered:
            current = self.filters.get(name, "")
            values = self.options[name]
            if name in ("year", "status") or len(values) <= 40:
                opts = "<option value=''>Any</option>" + "".join(
                    f"<option value='{e(v)}' {'selected' if v.lower() == current.lower() else ''}>"
                    f"{e(self._filter_label(name, v))} ({n:,})</option>"
                    for v, n in values
                )
                control = f"<select name='f_{name}' id='f_{name}'>{opts}</select>"
            else:
                listing = "".join(f"<option value='{e(v)}'>" for v, _n in values)
                control = (
                    f"<input type=text name='f_{name}' id='f_{name}' list='l_{name}' value='{e(current)}' "
                    f"placeholder='Any' autocomplete=off><datalist id='l_{name}'>{listing}</datalist>"
                )
            fields.append(
                f"<label class=field for='f_{name}' title='{e(FILTER_HELP[name])}'>"
                f"<span>{e(FILTERS[name])}</span>{control}</label>"
            )
        hidden = {"view": self.view} | keep
        if self.q:
            hidden["q"] = self.q
        hidden_inputs = "".join(
            f"<input type=hidden name='{e(k)}' value='{e(v)}'>"
            for k, v in hidden.items()
            if v not in ("", None) and not k.startswith("f_")
        )
        open_attr = " open" if self.filters else ""
        form = ""
        if fields:
            form = (
                f"<details class=filters{open_attr}><summary>Filters"
                f"{f' ({len(self.filters)})' if self.filters else ''}</summary>"
                f"<form method=get class=filter-form action='/library/{int(self.lib['id'])}'>"
                f"{hidden_inputs}{''.join(fields)}"
                "<div class=filter-actions><button class='btn primary' type=submit>Apply</button></div>"
                "</form></details>"
            )
        chip_row = f"<div class=chips>{chips}</div>" if chips else ""
        return f"<div class=filter-bar>{form}{chip_row}</div>"

    # -- page

    def render(
        self,
        tiles: list[str],
        *,
        title: str,
        pretitle: str,
        count_text: str,
        crumbs: list[tuple[str, str | None]] | None = None,
        hidden: dict | None = None,
        base_url: str | None = None,
        empty: str = "Nothing here yet. Run a scan from Admin → Status.",
        actions: str = "",
    ) -> str:
        level = self.chosen[0] if self.chosen else "groups"
        sorts = self.allowed_sorts(level)
        total = len(tiles)
        pages = max(1, math.ceil(total / PER_PAGE))
        page = min(self.page, pages)
        shown = tiles[(page - 1) * PER_PAGE : page * PER_PAGE]
        keep = dict(hidden or {})
        hidden = ({"view": self.view} if base_url is None else {}) | keep | self.filter_args()
        if self.q:
            hidden["q"] = self.q
        hidden_inputs = "".join(
            f"<input type=hidden name='{e(k)}' value='{e(v)}'>"
            for k, v in hidden.items()
            if v not in ("", None)
        )
        sort_opts = "".join(
            f"<option value='{k}' {'selected' if k == self.sort else ''}>{SORT_LABELS[k]}</option>"
            for k in sorts
        )

        def link(**kw) -> str:
            args = {k: v for k, v in (hidden | kw).items() if v not in ("", None)}
            if args.get("page") == 1:
                args.pop("page")
            base = base_url or f"/library/{int(self.lib['id'])}"
            return f"{base}?" + urlencode(args)

        clear = ""
        if self.q:
            clear = f"<a class=btn href='{e(link(q=''))}'>Clear search</a>"
        action = f" action='{e(base_url)}'" if base_url else ""
        sort_control = ""
        if len(sorts) > 1:
            sort_control = (
                f"<label class=muted for=sort>Sort</label>"
                f"<select id=sort name=sort onchange='this.form.submit()'>{sort_opts}</select>"
            )
        toolbar = (
            f"<form class=toolbar method=get{action}>{hidden_inputs}{sort_control}"
            f"<span class=sep></span>{clear}</form>"
        )
        pager = ""
        if pages > 1:
            nums = sorted({1, pages, *range(max(1, page - 2), min(pages, page + 2) + 1)})
            parts, prev = [], 0
            for n in nums:
                if n - prev > 1:
                    parts.append("<span class=muted>…</span>")
                href = link(page=n, sort=self.sort)
                parts.append(f"<a class='btn {'on' if n == page else ''}' href='{e(href)}'>{n}</a>")
                prev = n
            pager = f"<nav class=pager>{''.join(parts)}</nav>"
        crumb_html = ""
        if crumbs:
            # The path to this page, ending with this page itself, and a Back
            # button one level up (the last link in the path).
            bits = [
                f"<a href='{e(href)}'>{e(label)}</a>" if href else f"<span>{e(label)}</span>"
                for label, href in crumbs
            ]
            bits.append(f"<span class=here aria-current=page>{e(title)}</span>")
            up = next((href for _label, href in reversed(crumbs) if href), None)
            back = (
                f"<a class='btn back' href='{e(up)}' title='Up one level'>&larr; Back</a>"
                if up
                else ""
            )
            sep = "<span class=sep aria-hidden=true>›</span>"
            crumb_html = (
                f"<nav class=pathbar aria-label='Folder path'>{back}"
                f"<div class=crumbs>{sep.join(bits)}</div></nav>"
            )
        if not shown and self.filters:
            empty = "Nothing matches these filters."
        grid = (
            f"<div class=grid>{''.join(shown)}</div>"
            if shown
            else f"<div class='card empty'>{e(empty)}</div>"
        )
        filter_keep = keep if base_url is None else {}
        return f"""
  {crumb_html}
  <div class=page-header>
    <div><div class=pretitle>{e(pretitle)}</div><h1 class=page-title>{e(title)}</h1></div>
    <span class=grow></span><div class=muted>{e(count_text)}</div>{actions}
  </div>
  {self.tabs()}
  <div class=browse-tools>{toolbar}{self.filter_bar(filter_keep)}</div>
  {grid}
  {pager}
"""


def match_button(lib_id: int, rows: list[dict]) -> str:
    """ "Find metadata" for the series most of these issues belong to."""
    counts: dict[str, int] = {}
    years: dict[str, int] = {}
    for r in rows:
        name = r.get("series")
        if name:
            counts[name] = counts.get(name, 0) + 1
            if r.get("year"):
                years[name] = min(years.get(name, 9999), r["year"])
    if not counts:
        return ""
    name = max(counts, key=counts.get)
    if counts[name] * 2 < len(rows):
        return ""  # a mixed folder: no single series to match
    href = f"/library/{int(lib_id)}/metadata?" + urlencode(
        {"series": name, "year": years.get(name, "")}
    )
    return f"<a class=btn href='{e(href)}' title='Look this series up online'>Find metadata</a>"


def scope_chain(scope: str) -> list[str]:
    """Where to look for a remembered sort: this scope, then its parent
    folders, but not the top of the library (that has its own choice)."""
    if not scope:
        return [""]
    if ":" in scope.split("/", 1)[0]:
        return [scope]  # titles, publishers, years: no parents
    parts = scope.split("/")
    return ["/".join(parts[:i]) for i in range(len(parts), 0, -1)]


def scope_key(scope: str) -> str:
    """Short, cookie-safe name for a scope."""
    if not scope:
        return "root"
    return hashlib.sha1(scope.encode(), usedforsecurity=False).hexdigest()[:12]


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _items(conn: sqlite3.Connection, pg: Page, prefix: str = "", extra: str = "") -> list[dict]:
    sql = f"SELECT {ITEM_COLS}{extra} FROM items WHERE library_id = ?"  # noqa: S608 - fixed SQL
    params: list = [pg.lib["id"]]
    if prefix:
        sql += " AND rel_path LIKE ? ESCAPE '\\'"
        params.append(_esc_like(prefix) + "%")
    where, more = filter_sql(pg.filters)
    return [dict(r) for r in conn.execute(sql + where, params + more)]


def _lib_title(pg: Page) -> str:
    return f"{pg.lib['kind']} library"


# ---- search (any view) ------------------------------------------------------------


def _search(conn: sqlite3.Connection, pg: Page, prefix: str = "") -> str:
    rows = [
        r
        for r in _items(conn, pg, prefix)
        if any(pg.q.lower() in (r.get(f) or "").lower() for f in ("series", "title", "rel_path"))
    ]
    sort = pg.pick_sort("issues", rows)
    rows = sort_issues(rows, sort, lambda r: r["rel_path"])
    tiles = [
        _item_tile(r, _stem(r["rel_path"]), r["release_date"] or "", pg.lib["kind"]) for r in rows
    ]
    where = f" in {prefix.rstrip('/')}" if prefix else ""
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=_lib_title(pg),
        count_text=f"{_plural(len(rows), 'issue')} matching “{pg.q}”{where}",
        hidden={"path": prefix.rstrip("/")} if prefix else None,
        empty="Nothing matches. Try a different search.",
    )


# ---- folders ----------------------------------------------------------------------


def folders_page(
    conn: sqlite3.Connection,
    pg: Page,
    path: str = "",
    art_url: Callable[[str], str | None] = lambda _p: None,
    menu_url: Callable[[str], str | None] = lambda _p: None,
) -> str | None:
    path = path.strip("/")
    prefix = f"{path}/" if path else ""
    pg.set_scope(path)
    if pg.q:
        return _search(conn, pg, prefix)
    rows = _items(conn, pg, prefix)
    if path and not rows and not pg.filters:
        return None

    by_folder: dict[str, list[dict]] = {}
    files: list[dict] = []
    for r in rows:
        rest = r["rel_path"][len(prefix) :]
        if "/" in rest:
            by_folder.setdefault(rest.split("/", 1)[0], []).append(r)
        else:
            files.append(r)

    if by_folder:
        sort = pg.pick_sort("groups")
        folders = sort_groups([_group(n, items) for n, items in by_folder.items()], sort)
        file_sort = sort
    else:
        folders = []
        file_sort = pg.pick_sort("issues", files)
    files = sort_issues(files, file_sort, lambda r: _stem(r["rel_path"]))

    tiles = []
    for f in folders:
        sub_path = f"{prefix}{f['name']}"
        years = _years(min(f["years"]), max(f["years"])) if f["years"] else ""
        if years == f["name"]:  # a year folder: don't repeat its own name
            years = ""
        sub = _plural(len(f["items"]), "issue") + (f" · {years}" if years else "")
        tiles.append(
            _group_tile(
                pg.url(path=sub_path),
                f["name"],
                sub,
                f["cover"],
                len(f["items"]),
                art=art_url(sub_path),
                menu=menu_url(sub_path),
            )
        )
    for r in files:
        tiles.append(_item_tile(r, _stem(r["rel_path"]), r["release_date"] or "", pg.lib["kind"]))

    crumbs: list[tuple[str, str | None]] | None = None
    title = pg.lib["name"]
    if path:
        parts = path.split("/")
        crumbs = [(pg.lib["name"], pg.url(path=""))]
        for i, part in enumerate(parts[:-1]):
            crumbs.append((part, pg.url(path="/".join(parts[: i + 1]))))
        title = parts[-1]
    bits = []
    if folders:
        bits.append(_plural(len(folders), "folder"))
    if files:
        bits.append(_plural(len(files), "issue"))
    return pg.render(
        tiles,
        title=title,
        pretitle="Folder" if path else _lib_title(pg),
        count_text=" · ".join(bits),
        crumbs=crumbs,
        hidden={"path": path},
        actions=match_button(pg.lib["id"], files) if files and path else "",
    )


# ---- series folders ---------------------------------------------------------------


def series_folders_page(conn: sqlite3.Connection, pg: Page, path: str | None = None) -> str | None:
    if pg.q:
        return _search(conn, pg)
    groups: dict[str, list[dict]] = {}
    for r in _items(conn, pg):
        folder = r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""
        groups.setdefault(folder, []).append(r)

    if path is not None:  # one series: the files directly in that folder
        path = path.strip("/")
        pg.set_scope(path)
        items = groups.get(path)
        if not items and not pg.filters:
            return None
        items = items or []
        sort = pg.pick_sort("issues", items)
        items = sort_issues(items, sort, lambda r: _stem(r["rel_path"]))
        tiles = [
            _item_tile(r, _stem(r["rel_path"]), r["release_date"] or "", pg.lib["kind"])
            for r in items
        ]
        name = path.rsplit("/", 1)[-1] if path else pg.lib["name"]
        return pg.render(
            tiles,
            title=name,
            pretitle=f"Series · {path.rsplit('/', 1)[0]}" if "/" in path else "Series",
            count_text=_plural(len(items), "issue"),
            crumbs=[(pg.lib["name"], pg.url())],
            hidden={"path": path or "/"},
        )

    sort = pg.pick_sort("groups")
    entries = sort_groups(
        [
            _group(
                folder.rsplit("/", 1)[-1] if folder else f"{pg.lib['name']} (top folder)",
                items,
                folder=folder,
            )
            for folder, items in groups.items()
        ],
        sort,
    )
    tiles = []
    for x in entries:
        parent = x["folder"].rsplit("/", 1)[0] if "/" in x["folder"] else ""
        sub = (f"{parent} · " if parent else "") + _plural(len(x["items"]), "issue")
        tiles.append(
            _group_tile(
                pg.url(path=x["folder"] or "/"), x["name"], sub, x["cover"], len(x["items"])
            )
        )
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=_lib_title(pg),
        count_text=_plural(len(entries), "series", "series"),
    )


# ---- titles (also used inside a publisher) ------------------------------------------


def _title_tiles(pg: Page, rows: list[dict]) -> tuple[list[str], int]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["tkey"], []).append(r)
    sort = pg.pick_sort("groups")
    entries = sort_groups([_group(name, items) for name, items in groups.items()], sort)
    tiles = []
    for x in entries:
        span = _years(min(x["years"]), max(x["years"])) if x["years"] else ""
        n = len(x["items"])
        sub = _plural(n, "issue") + (f" · {span}" if span else "")
        if n == 1:
            tiles.append(_item_tile(x["items"][0], x["name"], sub, pg.lib["kind"]))
        else:
            href = title_url(pg.lib["id"], x["name"], filters=pg.filters)
            tiles.append(_group_tile(href, x["name"], sub, x["cover"], n))
    return tiles, len(entries)


def _title_noun(pg: Page) -> tuple[str, str]:
    return ("series", "series") if pg.lib["kind"] == "comic" else ("title", "titles")


def titles_page(conn: sqlite3.Connection, pg: Page) -> str:
    if pg.q:
        return _search(conn, pg)
    tiles, n = _title_tiles(pg, _items(conn, pg, extra=f", {TITLE_KEY} AS tkey"))
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=_lib_title(pg),
        count_text=_plural(n, *_title_noun(pg)),
    )


def title_url(lib_id: int, name: str, year: int | None = None, filters: dict | None = None) -> str:
    args: dict = {"name": name}
    if year is not None:
        args["year"] = year
    for k, v in (filters or {}).items():
        if k != "year":
            args[f"f_{k}"] = v
    return f"/library/{int(lib_id)}/series?" + urlencode(args)


def title_page(conn: sqlite3.Connection, pg: Page, name: str, year: int | None) -> str | None:
    pg.set_scope(f"title:{name}" + (f"|{year}" if year is not None else ""))
    """One title: its years (if it spans several), or the issues of one year."""
    where, more = filter_sql({k: v for k, v in pg.filters.items() if k != "year"})
    items = [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS} FROM items WHERE library_id = ? AND {TITLE_KEY} = ?{where}",  # noqa: S608
            (pg.lib["id"], name, *more),
        )
    ]
    if not items:
        return None
    lib_id = pg.lib["id"]
    base = f"/library/{int(lib_id)}/series"
    crumbs: list[tuple[str, str | None]] = [(pg.lib["name"], pg.url(view="titles"))]
    years = sorted({r["year"] or 0 for r in items})
    keep_filters = {k: v for k, v in pg.filters.items() if k != "year"}

    if year is None and len(years) > 1:
        sort = pg.pick_sort("groups")
        groups = [
            _group(
                str(y) if y else "Unknown year", [r for r in items if (r["year"] or 0) == y], y=y
            )
            for y in years
        ]
        tiles = [
            _group_tile(
                title_url(lib_id, name, g["y"], keep_filters),
                g["name"],
                _plural(len(g["items"]), "issue"),
                g["cover"],
                len(g["items"]),
            )
            for g in sort_groups(groups, sort)
        ]
        real = [y for y in years if y]
        span = _years(min(real), max(real)) if real else ""
        return pg.render(
            tiles,
            title=name,
            pretitle="Title",
            count_text=f"{_plural(len(years), 'year')} · {_plural(len(items), 'issue')}"
            + (f" · {span}" if span else ""),
            crumbs=crumbs,
            hidden={"name": name},
            base_url=base,
            actions=match_button(lib_id, items),
        )

    if year is not None:
        items = [r for r in items if (r["year"] or 0) == year]
        if not items:
            return None
        crumbs.append((name, title_url(lib_id, name, filters=keep_filters)))
    sort = pg.pick_sort("issues", items)
    items = sort_issues(items, sort, lambda r: issue_label(r, pg.lib["kind"]))
    tiles = [
        _item_tile(r, issue_label(r, pg.lib["kind"]), r["release_date"] or "", pg.lib["kind"])
        for r in items
    ]
    heading = name if year is None else (str(year) if year else "Unknown year")
    return pg.render(
        tiles,
        title=heading,
        pretitle=name if year is not None else "Title",
        count_text=_plural(len(items), "issue"),
        crumbs=crumbs,
        hidden={"name": name, "year": year if year is not None else ""},
        base_url=base,
        actions=match_button(lib_id, items),
    )


# ---- publishers ----------------------------------------------------------------------


def publishers_page(conn: sqlite3.Connection, pg: Page) -> str:
    """Publisher grid; with a publisher picked (f_publisher), its titles."""
    if pg.q:
        return _search(conn, pg)
    rows = _items(conn, pg, extra=f", {TITLE_KEY} AS tkey")
    if "publisher" in pg.filters:
        pg.set_scope(f"publisher:{pg.filters['publisher']}")
        tiles, n = _title_tiles(pg, rows)
        label = pg._filter_label("publisher", pg.filters["publisher"])
        others = {f"f_{k}": v for k, v in pg.filters.items() if k != "publisher"}
        return pg.render(
            tiles,
            title=label,
            pretitle="Publisher",
            count_text=f"{_plural(n, *_title_noun(pg))} · {_plural(len(rows), 'issue')}",
            crumbs=[(pg.lib["name"], pg.url(f_publisher="", **others))],
        )
    groups: dict[str, list[dict]] = {}
    names: dict[str, str] = {}
    for r in rows:
        key = (r["publisher"] or "").strip().lower()
        names.setdefault(key, (r["publisher"] or "").strip())
        groups.setdefault(key, []).append(r)
    sort = pg.pick_sort("groups")
    entries = sort_groups(
        [
            _group(names[k] or "No publisher", items, value=names[k] or "-")
            for k, items in groups.items()
        ],
        sort if sort != "publisher" else "name",
    )
    tiles = []
    for x in entries:
        titles = len({r["tkey"] for r in x["items"]})
        sub = f"{_plural(titles, *_title_noun(pg))} · {_plural(len(x['items']), 'issue')}"
        tiles.append(
            _group_tile(pg.url(f_publisher=x["value"]), x["name"], sub, x["cover"], len(x["items"]))
        )
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=_lib_title(pg),
        count_text=_plural(len(entries), "publisher"),
    )


# ---- years ------------------------------------------------------------------------------


def years_page(conn: sqlite3.Connection, pg: Page) -> str:
    """Year grid; with a year picked (f_year), everything released that year."""
    if pg.q:
        return _search(conn, pg)
    rows = _items(conn, pg, extra=f", {TITLE_KEY} AS tkey")
    kind = pg.lib["kind"]
    if "year" in pg.filters:
        pg.set_scope(f"year:{pg.filters['year']}")
        sort = pg.pick_sort("issues", rows)
        if sort in ("name", "name-desc"):
            rows.sort(
                key=lambda r: (natural_key(_title_of(r)), _number_key(r)),
                reverse=sort == "name-desc",
            )
        else:
            rows = sort_issues(rows, sort, _title_of)
        tiles = [_item_tile(r, _title_of(r), issue_label(r, kind), kind) for r in rows]
        year = int(pg.filters["year"])
        others = {f"f_{k}": v for k, v in pg.filters.items() if k != "year"}
        return pg.render(
            tiles,
            title=str(year) if year else "Unknown year",
            pretitle="Year",
            count_text=_plural(len(rows), "issue"),
            crumbs=[(pg.lib["name"], pg.url(f_year="", **others))],
        )
    groups: dict[int, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["year"] or 0, []).append(r)
    sort = pg.pick_sort("groups")
    entries = [_group(str(y) if y else "Unknown year", items, y=y) for y, items in groups.items()]
    if sort in ("name", "released"):
        entries.sort(key=lambda g: g["y"], reverse=sort == "released")
    elif sort in ("name-desc", "released-asc"):
        entries.sort(key=lambda g: g["y"], reverse=sort == "name-desc")
    else:
        entries = sort_groups(entries, sort)
    tiles = []
    for x in entries:
        titles = len({r["tkey"] for r in x["items"]})
        sub = f"{_plural(titles, *_title_noun(pg))} · {_plural(len(x['items']), 'issue')}"
        tiles.append(
            _group_tile(pg.url(f_year=x["y"]), x["name"], sub, x["cover"], len(x["items"]))
        )
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=_lib_title(pg),
        count_text=_plural(len(entries), "year"),
    )


# ---- all issues -----------------------------------------------------------------------


def issues_page(conn: sqlite3.Connection, pg: Page) -> str:
    if pg.q:
        return _search(conn, pg)
    rows = _items(conn, pg, extra=f", {TITLE_KEY} AS tkey")
    sort = pg.pick_sort("issues", rows)
    if sort in ("name", "name-desc"):
        rows.sort(
            key=lambda r: (natural_key(r["tkey"]), _release_key(r)), reverse=sort == "name-desc"
        )
    elif sort == "number":
        rows.sort(key=lambda r: (natural_key(r["tkey"]), _number_key(r)))
    else:
        rows = sort_issues(rows, sort, lambda r: r["rel_path"])
    kind = pg.lib["kind"]
    tiles = [
        _item_tile(
            r,
            r["tkey"] if "/" not in r["tkey"] else _stem(r["tkey"]),
            issue_label(r, kind) if r["series"] or r["title"] else (r["release_date"] or ""),
            kind,
        )
        for r in rows
    ]
    return pg.render(
        tiles, title=pg.lib["name"], pretitle=_lib_title(pg), count_text=_plural(len(rows), "issue")
    )


# ---- where an item sits, matching the view the reader browses with -------------------


def item_crumbs(item: dict, lib: dict, view: str) -> list[tuple[str, str]]:
    base = f"/library/{int(lib['id'])}"
    crumbs = [(lib["name"], f"{base}?view={view}")]
    rel_dir = item["rel_path"].rsplit("/", 1)[0] if "/" in item["rel_path"] else ""
    name = item.get("series") or item.get("title") or item["rel_path"]
    if view == "folders" and rel_dir:
        parts = rel_dir.split("/")
        for i, part in enumerate(parts):
            crumbs.append(
                (
                    part,
                    f"{base}?" + urlencode({"view": "folders", "path": "/".join(parts[: i + 1])}),
                )
            )
    elif view == "series" and rel_dir:
        crumbs.append(
            (
                rel_dir.rsplit("/", 1)[-1],
                f"{base}?" + urlencode({"view": "series", "path": rel_dir}),
            )
        )
    elif view == "titles":
        crumbs.append((name, title_url(lib["id"], name)))
        crumbs.append(
            (
                str(item["year"]) if item.get("year") else "Unknown year",
                title_url(lib["id"], name, item.get("year") or 0),
            )
        )
    elif view == "publishers":
        publisher = item.get("publisher") or ""
        crumbs.append(
            (
                publisher or "No publisher",
                f"{base}?" + urlencode({"view": "publishers", "f_publisher": publisher or "-"}),
            )
        )
        crumbs.append((name, title_url(lib["id"], name)))
    elif view == "years":
        year = item.get("year") or 0
        crumbs.append(
            (
                str(year) if year else "Unknown year",
                f"{base}?" + urlencode({"view": "years", "f_year": year}),
            )
        )
    return crumbs


def item_meta(conn: sqlite3.Connection, item_id: int) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for field, value in conn.execute(
        "SELECT field, value FROM item_meta WHERE item_id = ? ORDER BY rowid", (item_id,)
    ):
        out.setdefault(field, []).append(value)
    return out
