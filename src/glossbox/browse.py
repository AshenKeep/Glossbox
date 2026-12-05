"""Ways to browse a library. An admin picks which ones each library offers and
which one opens first (Admin → Libraries); readers switch with the tabs.

  folders  The folders exactly as they are on disk: Time → 2020 → issues.
           Folder art (folder.jpg, cover.jpg...) is used if present,
           otherwise a cover from inside the folder.
  titles   Grouped by the title stored in the files (ComicInfo, PDF info,
           the file name), then by year. A misfiled issue still lands with
           its title.
  series   Every folder that holds files is one series, at any depth, so
           Time/2020 shows as a series called "2020".
  issues   Every issue in one grid.

Sorting: a page is either a grid of groups (folders, titles, years) or a list
of issues. Lists of issues default to issue number when the files have
usable numbers, otherwise release date (oldest first, i.e. reading order).
Grids of groups default to release date, newest first. The reader's own choice
is remembered per library, view and kind of page (see app.py).
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Callable
from urllib.parse import urlencode

from glossbox.formats.base import natural_key
from glossbox.layout import e

PER_PAGE = 60

VIEWS: dict[str, tuple[str, str]] = {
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
    "issues": ("All issues", "Every issue in the library in one big grid."),
}
DEFAULT_VIEW = "folders"

SORT_LABELS = {
    "number": "Issue number",
    "released-asc": "Release date, oldest first",
    "released": "Release date, newest first",
    "name": "Name A–Z",
    "name-desc": "Name Z–A",
    "recent": "Recently added",
}
GROUP_SORTS = ("released", "released-asc", "name", "name-desc", "recent")
ISSUE_SORTS = ("number", "released-asc", "released", "name", "name-desc", "recent")
LEVELS = ("groups", "issues")

MONTHS = (
    "January February March April May June July August September October November December"
).split()

TITLE_KEY = "COALESCE(NULLIF(series, ''), NULLIF(title, ''), rel_path)"
ITEM_COLS = (
    "id, rel_path, title, series, issue, volume, year, month, release_date, error, warning, "
    "added_at, cover_file IS NOT NULL AS has_cover"
)
_NUMBER = re.compile(r"^\s*#?\s*(\d+(?:\.\d+)?)")


# ---- per-library settings ------------------------------------------------------


def _key(lib_id: int) -> str:
    return f"library.{int(lib_id)}.views"


def view_config(conn: sqlite3.Connection, lib_id: int) -> dict:
    """{'enabled': [...], 'default': '...'} for a library (all views on by default)."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_key(lib_id),)).fetchone()
    config = {"enabled": list(VIEWS), "default": DEFAULT_VIEW}
    if row:
        try:
            saved = json.loads(row[0])
            enabled = [v for v in saved.get("enabled", []) if v in VIEWS]
            if enabled:
                config["enabled"] = enabled
            if saved.get("default") in config["enabled"]:
                config["default"] = saved["default"]
            else:
                config["default"] = config["enabled"][0]
        except (ValueError, AttributeError):
            pass
    return config


def save_view_config(conn: sqlite3.Connection, lib_id: int, enabled: list[str], default: str):
    enabled = [v for v in VIEWS if v in enabled]
    if not enabled:
        raise ValueError("turn on at least one view")
    if default not in enabled:
        raise ValueError("the default view must be one of the views that are on")
    value = json.dumps({"enabled": enabled, "default": default})
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_key(lib_id), value),
        )


def resolve_view(config: dict, requested: str | None, remembered: str | None) -> str:
    for candidate in (requested, remembered):
        if candidate in config["enabled"]:
            return candidate
    return config["default"]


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
    numbers = [n for n in (issue_number(r) for r in rows) if n is not None]
    return bool(numbers) and len(numbers) == len(set(numbers))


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


def _cover(item_id: int | None, has_cover: bool, label: str, art: str | None = None) -> str:
    if art:
        return f"<img loading=lazy src='{e(art)}' alt=''>"
    if item_id and has_cover:
        return f"<img loading=lazy src='/api/v1/items/{int(item_id)}/cover' alt=''>"
    return f"<div class=nocover>{e(label)}</div>"


def _badge(row: dict) -> str:
    if row.get("error"):
        return "<span class='badge bad corner'>Unreadable</span>"
    if row.get("warning"):
        return "<span class='badge warn corner'>Check</span>"
    return ""


def _item_tile(row: dict, label: str, sub: str = "") -> str:
    item_id = int(row["id"])
    return (
        f"<a class=tile href='/item/{item_id}' data-item='{item_id}' title='{e(row['rel_path'])}'>"
        f"<div class=cover>{_cover(item_id, row['has_cover'], label)}{_badge(row)}</div>"
        f"<div class=name>{e(label)}</div><div class=sub>{e(sub)}</div></a>"
    )


def _group_tile(href: str, name: str, sub: str, cover_row: dict | None, n: int, art=None) -> str:
    count = f"<span class='badge count-badge'>{n:,}</span>" if n > 1 else ""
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
        return sorted(
            rows,
            key=lambda r: (
                issue_number(r) is None,
                issue_number(r) or 0,
                _release_key(r),
            ),
        )
    if sort == "recent":
        return sorted(rows, key=lambda r: r.get("added_at") or "", reverse=True)
    if sort in ("released", "released-asc"):
        return sorted(rows, key=_release_key, reverse=sort == "released")
    return sorted(
        rows,
        key=lambda r: (natural_key(name_of(r)), _release_key(r)),
        reverse=sort == "name-desc",
    )


def sort_groups(groups: list[dict], sort: str) -> list[dict]:
    """Groups are dicts with 'name', 'latest' (an item row) and 'added_at'."""
    if sort == "recent":
        return sorted(groups, key=lambda g: g["added_at"], reverse=True)
    if sort in ("released", "released-asc"):
        return sorted(groups, key=lambda g: _release_key(g["latest"]), reverse=sort == "released")
    return sorted(groups, key=lambda g: natural_key(g["name"]), reverse=sort == "name-desc")


def _group(name: str, items: list[dict], **extra) -> dict:
    latest = max(items, key=_release_key)
    cover = None
    for r in items:
        cover = _better_cover(cover, r)
    years = [r["year"] for r in items if r["year"]]
    return {
        "name": name,
        "items": items,
        "latest": latest,
        "cover": cover,
        "years": years,
        "added_at": max((r["added_at"] or "") for r in items),
    } | extra


# ---- page frame: header, view tabs, sort, pager ---------------------------------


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
    ):
        self.lib = lib
        self.config = config
        self.view = view
        self.requested_sort = requested_sort or None
        self.remembered = remembered or {}
        self.page = max(1, page)
        self.q = q.strip()
        self.sort = "released"
        self.chosen: tuple[str, str, bool] | None = None

    def pick_sort(self, level: str, issues: list[dict] | None = None) -> str:
        allowed = ISSUE_SORTS if level == "issues" else GROUP_SORTS
        if self.requested_sort in allowed:
            self.sort = self.requested_sort
            self.chosen = (level, self.sort, True)
            return self.sort
        remembered = self.remembered.get(level)
        if remembered in allowed:
            self.sort = remembered
        elif level == "issues":
            self.sort = (
                "number" if issues is not None and numbers_usable(issues) else "released-asc"
            )
        else:
            self.sort = "released"
        self.chosen = (level, self.sort, False)
        return self.sort

    def url(self, **kw) -> str:
        args = {"view": self.view} | kw
        args = {k: v for k, v in args.items() if v not in ("", None)}
        if args.get("page") == 1:
            args.pop("page")
        return f"/library/{int(self.lib['id'])}?" + urlencode(args)

    def tabs(self) -> str:
        if len(self.config["enabled"]) < 2:
            return ""
        links = "".join(
            f"<a class='{'on' if v == self.view else ''}' href='{e(self.url(view=v))}' "
            f"title='{e(VIEWS[v][1])}'>{e(VIEWS[v][0])}</a>"
            for v in self.config["enabled"]
        )
        return f"<nav class=tabs aria-label='Browse by'>{links}</nav>"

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
    ) -> str:
        level = self.chosen[0] if self.chosen else "groups"
        sorts = ISSUE_SORTS if level == "issues" else GROUP_SORTS
        total = len(tiles)
        pages = max(1, math.ceil(total / PER_PAGE))
        page = min(self.page, pages)
        shown = tiles[(page - 1) * PER_PAGE : page * PER_PAGE]
        hidden = ({"view": self.view} if base_url is None else {}) | (hidden or {})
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
            keep = {k: v for k, v in hidden.items() if k != "q"}
            clear = f"<a class=btn href='{e(link(**keep, q=''))}'>Clear search</a>"
        action = f" action='{e(base_url)}'" if base_url else ""
        toolbar = (
            f"<form class=toolbar method=get{action}>{hidden_inputs}"
            f"<label class=muted for=sort>Sort</label>"
            f"<select id=sort name=sort onchange='this.form.submit()'>{sort_opts}</select>"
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
            bits = [
                f"<a href='{e(href)}'>{e(label)}</a>" if href else f"<span>{e(label)}</span>"
                for label, href in crumbs
            ]
            crumb_html = f"<div class=crumbs>{' / '.join(bits)}</div>"
        grid = (
            f"<div class=grid>{''.join(shown)}</div>"
            if shown
            else f"<div class='card empty'>{e(empty)}</div>"
        )
        return f"""
  {crumb_html}
  <div class=page-header>
    <div><div class=pretitle>{e(pretitle)}</div><h1 class=page-title>{e(title)}</h1></div>
    <span class=grow></span><div class=muted>{e(count_text)}</div>
  </div>
  {self.tabs()}
  {toolbar}
  {grid}
  {pager}
"""


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _items(conn: sqlite3.Connection, lib_id: int, prefix: str = "", extra: str = "") -> list[dict]:
    sql = f"SELECT {ITEM_COLS}{extra} FROM items WHERE library_id = ?"  # noqa: S608 - fixed SQL
    params: list = [lib_id]
    if prefix:
        sql += " AND rel_path LIKE ? ESCAPE '\\'"
        params.append(_esc_like(prefix) + "%")
    return [dict(r) for r in conn.execute(sql, params)]


# ---- search (any view) ------------------------------------------------------------


def _search(conn: sqlite3.Connection, pg: Page, prefix: str = "") -> str:
    like = f"%{_esc_like(pg.q)}%"
    sql = (
        f"SELECT {ITEM_COLS} FROM items WHERE library_id = ? "  # noqa: S608 - fixed columns
        "AND (series LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\' OR rel_path LIKE ? ESCAPE '\\')"
    )
    params: list = [pg.lib["id"], like, like, like]
    if prefix:
        sql += " AND rel_path LIKE ? ESCAPE '\\'"
        params.append(_esc_like(prefix) + "%")
    rows = [dict(r) for r in conn.execute(sql, params)]
    sort = pg.pick_sort("issues", rows)
    rows = sort_issues(rows, sort, lambda r: r["rel_path"])
    tiles = [_item_tile(r, _stem(r["rel_path"]), r["release_date"] or "") for r in rows]
    where = f" in {prefix.rstrip('/')}" if prefix else ""
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=f"{pg.lib['kind']} library",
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
) -> str | None:
    path = path.strip("/")
    prefix = f"{path}/" if path else ""
    if pg.q:
        return _search(conn, pg, prefix)
    rows = _items(conn, pg.lib["id"], prefix)
    if path and not rows:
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
            )
        )
    for r in files:
        tiles.append(_item_tile(r, _stem(r["rel_path"]), r["release_date"] or ""))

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
        pretitle="Folder" if path else f"{pg.lib['kind']} library",
        count_text=" · ".join(bits),
        crumbs=crumbs,
        hidden={"path": path},
    )


# ---- series folders ---------------------------------------------------------------


def series_folders_page(conn: sqlite3.Connection, pg: Page, path: str | None = None) -> str | None:
    if pg.q:
        return _search(conn, pg)
    groups: dict[str, list[dict]] = {}
    for r in _items(conn, pg.lib["id"]):
        folder = r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""
        groups.setdefault(folder, []).append(r)

    if path is not None:  # one series: the files directly in that folder
        path = path.strip("/")
        items = groups.get(path)
        if not items:
            return None
        sort = pg.pick_sort("issues", items)
        items = sort_issues(items, sort, lambda r: _stem(r["rel_path"]))
        tiles = [_item_tile(r, _stem(r["rel_path"]), r["release_date"] or "") for r in items]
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
        pretitle=f"{pg.lib['kind']} library",
        count_text=_plural(len(entries), "series", "series"),
    )


# ---- titles from metadata ------------------------------------------------------------


def titles_page(conn: sqlite3.Connection, pg: Page) -> str:
    if pg.q:
        return _search(conn, pg)
    groups: dict[str, list[dict]] = {}
    for r in _items(conn, pg.lib["id"], extra=f", {TITLE_KEY} AS tkey"):
        groups.setdefault(r["tkey"], []).append(r)
    sort = pg.pick_sort("groups")
    entries = sort_groups([_group(name, items) for name, items in groups.items()], sort)
    tiles = []
    for x in entries:
        span = _years(min(x["years"]), max(x["years"])) if x["years"] else ""
        n = len(x["items"])
        sub = _plural(n, "issue") + (f" · {span}" if span else "")
        if n == 1:
            r = x["items"][0]
            tiles.append(_item_tile(r, x["name"], sub))
        else:
            tiles.append(
                _group_tile(title_url(pg.lib["id"], x["name"]), x["name"], sub, x["cover"], n)
            )
    noun = ("series", "series") if pg.lib["kind"] == "comic" else ("title", "titles")
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=f"{pg.lib['kind']} library",
        count_text=_plural(len(entries), *noun),
    )


def title_url(lib_id: int, name: str, year: int | None = None) -> str:
    args: dict = {"name": name}
    if year is not None:
        args["year"] = year
    return f"/library/{int(lib_id)}/series?" + urlencode(args)


def title_page(conn: sqlite3.Connection, pg: Page, name: str, year: int | None) -> str | None:
    """One title: its years (if it spans several), or the issues of one year."""
    items = [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS} FROM items WHERE library_id = ? AND {TITLE_KEY} = ?",  # noqa: S608
            (pg.lib["id"], name),
        )
    ]
    if not items:
        return None
    lib_id = pg.lib["id"]
    base = f"/library/{int(lib_id)}/series"
    crumbs: list[tuple[str, str | None]] = [(pg.lib["name"], pg.url(view="titles"))]
    years = sorted({r["year"] or 0 for r in items})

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
                title_url(lib_id, name, g["y"]),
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
        )

    if year is not None:
        items = [r for r in items if (r["year"] or 0) == year]
        if not items:
            return None
        crumbs.append((name, title_url(lib_id, name)))
    sort = pg.pick_sort("issues", items)
    items = sort_issues(items, sort, lambda r: issue_label(r, pg.lib["kind"]))
    tiles = [_item_tile(r, issue_label(r, pg.lib["kind"]), r["release_date"] or "") for r in items]
    heading = name if year is None else (str(year) if year else "Unknown year")
    return pg.render(
        tiles,
        title=heading,
        pretitle=name if year is not None else "Title",
        count_text=_plural(len(items), "issue"),
        crumbs=crumbs,
        hidden={"name": name, "year": year if year is not None else ""},
        base_url=base,
    )


# ---- all issues ---------------------------------------------------------------------


def issues_page(conn: sqlite3.Connection, pg: Page) -> str:
    if pg.q:
        return _search(conn, pg)
    rows = _items(conn, pg.lib["id"], extra=f", {TITLE_KEY} AS tkey")
    sort = pg.pick_sort("issues", rows)
    if sort in ("name", "name-desc"):
        rows.sort(
            key=lambda r: (natural_key(r["tkey"]), _release_key(r)), reverse=sort == "name-desc"
        )
    elif sort == "number":
        rows.sort(
            key=lambda r: (
                natural_key(r["tkey"]),
                issue_number(r) is None,
                issue_number(r) or 0,
                _release_key(r),
            )
        )
    else:
        rows = sort_issues(rows, sort, lambda r: r["rel_path"])
    kind = pg.lib["kind"]
    tiles = [
        _item_tile(
            r,
            r["tkey"] if "/" not in r["tkey"] else _stem(r["tkey"]),
            issue_label(r, kind) if r["series"] or r["title"] else (r["release_date"] or ""),
        )
        for r in rows
    ]
    return pg.render(
        tiles,
        title=pg.lib["name"],
        pretitle=f"{pg.lib['kind']} library",
        count_text=_plural(len(rows), "issue"),
    )


# ---- where an item sits, matching the view the reader browses with -------------------


def item_crumbs(item: dict, lib: dict, view: str) -> list[tuple[str, str]]:
    base = f"/library/{int(lib['id'])}"
    crumbs = [(lib["name"], f"{base}?view={view}")]
    rel_dir = item["rel_path"].rsplit("/", 1)[0] if "/" in item["rel_path"] else ""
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
        name = item.get("series") or item.get("title") or item["rel_path"]
        crumbs.append((name, title_url(lib["id"], name)))
        crumbs.append(
            (
                str(item["year"]) if item.get("year") else "Unknown year",
                title_url(lib["id"], name, item.get("year") or 0),
            )
        )
    return crumbs
