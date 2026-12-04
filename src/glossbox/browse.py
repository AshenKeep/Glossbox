"""Ways to browse a library. An admin picks which ones each library offers and
which one opens first (Admin → Libraries); readers switch with the tabs.

  folders  The folders exactly as they are on disk: Playboy → 1985 → issues.
           Like Ubooquity. Folder art (folder.jpg, cover.jpg...) is used if
           present, otherwise a cover from inside the folder.
  titles   Grouped by title / series from the files' metadata (ComicInfo,
           PDF info, the file name), then by year. Like Kavita's series and
           Audiobookshelf's Series page; a misfiled issue still lands with
           its title.
  series   Every folder that holds files is one series, at any depth. Like
           Komga, so Playboy/1985 shows as a series called "1985".
  issues   Every issue in one grid, A–Z, newest added or newest released.
           Like Audiobookshelf's Library page.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Callable
from urllib.parse import urlencode

from glossbox.formats.base import natural_key
from glossbox.layout import e

PER_PAGE = 60

VIEWS: dict[str, tuple[str, str]] = {
    "folders": ("Folders", "The folders exactly as they are on disk, like Ubooquity."),
    "titles": (
        "Titles",
        "Grouped by title or series from the files' metadata, then by year, "
        "like Kavita and Audiobookshelf's Series page.",
    ),
    "series": (
        "Series folders",
        "Every folder that holds files is a series, at any depth, like Komga.",
    ),
    "issues": ("All issues", "Every issue in one grid, like Audiobookshelf's Library page."),
}
DEFAULT_VIEW = "folders"

SORTS = {
    "name": "Name A–Z",
    "name-desc": "Name Z–A",
    "recent": "Recently added",
    "released": "Newest release",
}

MONTHS = (
    "January February March April May June July August September October November December"
).split()

TITLE_KEY = "COALESCE(NULLIF(series, ''), NULLIF(title, ''), rel_path)"
ITEM_COLS = (
    "id, rel_path, title, series, issue, year, month, release_date, error, warning, "
    "added_at, cover_file IS NOT NULL AS has_cover"
)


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
    return (
        f"<a class=tile href='/item/{int(row['id'])}' title='{e(row['rel_path'])}'>"
        f"<div class=cover>{_cover(row['id'], row['has_cover'], label)}{_badge(row)}</div>"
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


def _better_cover(a: dict | None, b: dict) -> dict:
    """Prefer an item with a cover, then the newest release, as a group's cover."""
    if a is None:
        return b

    def rank(r: dict) -> tuple:
        return (bool(r["has_cover"]), r["year"] or 0, r["month"] or 0, natural_key(r["rel_path"]))

    return b if rank(b) > rank(a) else a


def _release_key(r: dict) -> tuple:
    return (r.get("year") or 0, r.get("month") or 0, natural_key(r["rel_path"]))


def _sort_items(rows: list[dict], sort: str, name_of: Callable[[dict], str]) -> list[dict]:
    if sort == "recent":
        return sorted(rows, key=lambda r: r.get("added_at") or "", reverse=True)
    if sort == "released":
        return sorted(rows, key=_release_key, reverse=True)
    return sorted(rows, key=lambda r: natural_key(name_of(r)), reverse=sort == "name-desc")


# ---- page frame: header, view tabs, sort, pager ---------------------------------


class Page:
    """Collects tiles and renders them with the shared library page frame."""

    def __init__(self, lib: dict, config: dict, view: str, sort: str, page: int, q: str = ""):
        self.lib = lib
        self.config = config
        self.view = view
        self.sort = sort if sort in SORTS else "name"
        self.page = max(1, page)
        self.q = q.strip()

    def url(self, **kw) -> str:
        args = {"view": self.view, "sort": self.sort} | kw
        args = {k: v for k, v in args.items() if v not in ("", None)}
        if args.get("sort") == "name":
            args.pop("sort")
        if args.get("page") == 1:
            args.pop("page")
        return f"/library/{int(self.lib['id'])}?" + urlencode(args)

    def tabs(self) -> str:
        if len(self.config["enabled"]) < 2:
            return ""
        links = "".join(
            f"<a class='{'on' if v == self.view else ''}' href='{e(self.url(view=v, sort=self.sort))}' "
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
        sorts: tuple[str, ...] = tuple(SORTS),
        empty: str = "Nothing here yet. Run a scan from Admin → Status.",
    ) -> str:
        total = len(tiles)
        pages = max(1, math.ceil(total / PER_PAGE))
        page = min(self.page, pages)
        shown = tiles[(page - 1) * PER_PAGE : page * PER_PAGE]
        hidden = {"view": self.view} | (hidden or {})
        if self.q:
            hidden["q"] = self.q
        hidden_inputs = "".join(
            f"<input type=hidden name='{e(k)}' value='{e(v)}'>" for k, v in hidden.items() if v
        )
        sort_opts = "".join(
            f"<option value='{k}' {'selected' if k == self.sort else ''}>{SORTS[k]}</option>"
            for k in sorts
        )
        clear = ""
        if self.q:
            keep = {k: v for k, v in hidden.items() if k != "q"}
            clear = f"<a class=btn href='{e(self.url(**keep))}'>Clear search</a>"
        toolbar = (
            f"<form class=toolbar method=get>{hidden_inputs}"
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
                href = self.url(**hidden, page=n)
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
    rows = _sort_items(rows, pg.sort, lambda r: r["rel_path"])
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


# ---- folders (Ubooquity) ------------------------------------------------------------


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
    sql = f"SELECT {ITEM_COLS} FROM items WHERE library_id = ?"  # noqa: S608 - fixed columns
    params: list = [pg.lib["id"]]
    if prefix:
        sql += " AND rel_path LIKE ? ESCAPE '\\'"
        params.append(_esc_like(prefix) + "%")
    rows = [dict(r) for r in conn.execute(sql, params)]
    if path and not rows:
        return None

    folders: dict[str, dict] = {}
    files: list[dict] = []
    for r in rows:
        rest = r["rel_path"][len(prefix) :]
        if "/" in rest:
            name = rest.split("/", 1)[0]
            f = folders.setdefault(
                name, {"name": name, "n": 0, "cover": None, "added_at": "", "years": []}
            )
            f["n"] += 1
            f["cover"] = _better_cover(f["cover"], r)
            f["added_at"] = max(f["added_at"], r["added_at"] or "")
            if r["year"]:
                f["years"].append(r["year"])
        else:
            files.append(r)

    folder_list = list(folders.values())
    if pg.sort == "recent":
        folder_list.sort(key=lambda f: f["added_at"], reverse=True)
    elif pg.sort == "released":
        folder_list.sort(key=lambda f: _release_key(f["cover"]), reverse=True)
    else:
        folder_list.sort(key=lambda f: natural_key(f["name"]), reverse=pg.sort == "name-desc")
    files = _sort_items(files, pg.sort, lambda r: _stem(r["rel_path"]))

    tiles = []
    for f in folder_list:
        sub_path = f"{prefix}{f['name']}"
        years = _years(min(f["years"]), max(f["years"])) if f["years"] else ""
        if years == f["name"]:  # a year folder: don't repeat its own name
            years = ""
        sub = _plural(f["n"], "issue") + (f" · {years}" if years else "")
        tiles.append(
            _group_tile(
                pg.url(path=sub_path), f["name"], sub, f["cover"], f["n"], art=art_url(sub_path)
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
    if folder_list:
        bits.append(_plural(len(folder_list), "folder"))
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


# ---- series folders (Komga) ------------------------------------------------------------


def series_folders_page(conn: sqlite3.Connection, pg: Page, path: str | None = None) -> str | None:
    if pg.q:
        return _search(conn, pg)
    rows = [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS} FROM items WHERE library_id = ?",  # noqa: S608
            (pg.lib["id"],),
        )
    ]
    groups: dict[str, list[dict]] = {}
    for r in rows:
        folder = r["rel_path"].rsplit("/", 1)[0] if "/" in r["rel_path"] else ""
        groups.setdefault(folder, []).append(r)

    if path is not None:  # one series: the files directly in that folder
        path = path.strip("/")
        items = groups.get(path)
        if not items:
            return None
        items = _sort_items(items, pg.sort, lambda r: _stem(r["rel_path"]))
        tiles = [_item_tile(r, _stem(r["rel_path"]), r["release_date"] or "") for r in items]
        name = path.rsplit("/", 1)[-1] if path else pg.lib["name"]
        return pg.render(
            tiles,
            title=name,
            pretitle=f"Series · {path.rsplit('/', 1)[0]}" if "/" in path else "Series",
            count_text=_plural(len(items), "issue"),
            crumbs=[(pg.lib["name"], pg.url())],
            hidden={"path": path},
        )

    entries = []
    for folder, items in groups.items():
        cover = None
        for r in items:
            cover = _better_cover(cover, r)
        entries.append(
            {
                "folder": folder,
                "name": folder.rsplit("/", 1)[-1] if folder else f"{pg.lib['name']} (top folder)",
                "items": items,
                "cover": cover,
                "added_at": max((r["added_at"] or "") for r in items),
            }
        )
    if pg.sort == "recent":
        entries.sort(key=lambda x: x["added_at"], reverse=True)
    elif pg.sort == "released":
        entries.sort(key=lambda x: _release_key(x["cover"]), reverse=True)
    else:
        entries.sort(
            key=lambda x: (natural_key(x["name"]), natural_key(x["folder"])),
            reverse=pg.sort == "name-desc",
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


# ---- titles from metadata (Kavita / Audiobookshelf series) ---------------------------------


def _title_rows(conn: sqlite3.Connection, lib_id: int) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in conn.execute(
        f"SELECT {ITEM_COLS}, {TITLE_KEY} AS tkey FROM items WHERE library_id = ?",  # noqa: S608
        (lib_id,),
    ):
        groups.setdefault(r["tkey"], []).append(dict(r))
    return groups


def titles_page(conn: sqlite3.Connection, pg: Page) -> str:
    if pg.q:
        return _search(conn, pg)
    entries = []
    for name, items in _title_rows(conn, pg.lib["id"]).items():
        cover = None
        for r in items:
            cover = _better_cover(cover, r)
        years = [r["year"] for r in items if r["year"]]
        entries.append(
            {
                "name": name,
                "items": items,
                "cover": cover,
                "years": years,
                "added_at": max((r["added_at"] or "") for r in items),
            }
        )
    if pg.sort == "recent":
        entries.sort(key=lambda x: x["added_at"], reverse=True)
    elif pg.sort == "released":
        entries.sort(key=lambda x: _release_key(x["cover"]), reverse=True)
    else:
        entries.sort(key=lambda x: natural_key(x["name"]), reverse=pg.sort == "name-desc")
    tiles = []
    for x in entries:
        span = _years(min(x["years"]), max(x["years"])) if x["years"] else ""
        n = len(x["items"])
        if n == 1:
            href = f"/item/{int(x['items'][0]['id'])}"
        else:
            href = title_url(pg.lib["id"], x["name"])
        sub = _plural(n, "issue") + (f" · {span}" if span else "")
        tiles.append(_group_tile(href, x["name"], sub, x["cover"], n))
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
    kind = pg.lib["kind"]
    years = sorted({r["year"] or 0 for r in items})
    crumbs: list[tuple[str, str | None]] = [(pg.lib["name"], pg.url(view="titles"))]
    sorts = ("released", "name", "name-desc", "recent")

    if year is None and len(years) > 1:
        tiles = []
        order = sorted(years, reverse=pg.sort in ("released", "name-desc"))
        for y in order:
            in_year = [r for r in items if (r["year"] or 0) == y]
            cover = None
            for r in in_year:
                cover = _better_cover(cover, r)
            label = str(y) if y else "Unknown year"
            tiles.append(
                _group_tile(
                    title_url(lib_id, name, y),
                    label,
                    _plural(len(in_year), "issue"),
                    cover,
                    len(in_year),
                )
            )
        span = _years(min(y for y in years if y), max(years)) if any(years) else ""
        return pg.render(
            tiles,
            title=name,
            pretitle="Title",
            count_text=f"{_plural(len(years), 'year')} · {_plural(len(items), 'issue')}"
            + (f" · {span}" if span else ""),
            crumbs=crumbs,
            hidden={"name": name},
            sorts=sorts,
        )

    if year is not None:
        items = [r for r in items if (r["year"] or 0) == year]
        if not items:
            return None
        crumbs.append((name, title_url(lib_id, name)))
    if pg.sort in ("name", "name-desc"):
        items.sort(
            key=lambda r: (
                r["month"] or 0,
                natural_key(str(r["issue"] or "")),
                natural_key(r["rel_path"]),
            ),
            reverse=pg.sort == "name-desc",
        )
        items.sort(key=lambda r: r["year"] or 0, reverse=pg.sort == "name-desc")
    else:
        items = _sort_items(items, pg.sort, lambda r: r["rel_path"])
    tiles = [_item_tile(r, issue_label(r, kind), r["release_date"] or "") for r in items]
    heading = name if year is None else (str(year) if year else "Unknown year")
    return pg.render(
        tiles,
        title=heading,
        pretitle=name if year is not None else "Title",
        count_text=_plural(len(items), "issue"),
        crumbs=crumbs,
        hidden={"name": name, "year": year if year is not None else ""},
        sorts=sorts,
    )


# ---- all issues (Audiobookshelf library) ------------------------------------------------


def issues_page(conn: sqlite3.Connection, pg: Page) -> str:
    if pg.q:
        return _search(conn, pg)
    rows = [
        dict(r)
        for r in conn.execute(
            f"SELECT {ITEM_COLS}, {TITLE_KEY} AS tkey FROM items WHERE library_id = ?",  # noqa: S608
            (pg.lib["id"],),
        )
    ]
    if pg.sort in ("name", "name-desc"):
        rows.sort(
            key=lambda r: (natural_key(r["tkey"]), _release_key(r)),
            reverse=pg.sort == "name-desc",
        )
    else:
        rows = _sort_items(rows, pg.sort, lambda r: r["rel_path"])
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


# ---- breadcrumbs for an item, matching the view the reader browses with -------------------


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
