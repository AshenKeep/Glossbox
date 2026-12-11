"""Web app.

Step 1 exposes a status page at "/", a health check and a small read-only
JSON API so you can see what the scanner found. There is NO LOGIN yet: run it
on a trusted test network only. Login, the admin pages and OPDS arrive in the
next steps.

Glossbox serves plain HTTP. HTTPS is the job of a reverse proxy in front of it
(for example Pangolin or Traefik).
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from glossbox import (
    __version__,
    art,
    artpages,
    auth,
    backup,
    backuppages,
    browse,
    db,
    home,
    layout,
    librarypages,
    logpages,
    metadatapages,
    reader,
    selection,
    statuspage,
    ui,
    userpages,
)
from glossbox.backup import BackupRunner
from glossbox.config import Settings
from glossbox.metadata import store as meta_store
from glossbox.metadata.base import Query as MetaQuery
from glossbox.metadata.http import SourceError
from glossbox.metadata.service import Metadata
from glossbox.pages import PageError, PageService
from glossbox.scanner import SCAN_MODES, Scanner

log = logging.getLogger(__name__)


MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".cbz": "application/vnd.comicbook+zip",
    ".cbr": "application/vnd.comicbook-rar",
    ".cb7": "application/x-cb7",
    ".cbt": "application/x-cbt",
    ".epub": "application/epub+zip",
}


class ViewSettings(BaseModel):
    enabled: list[str]
    default: str
    sorts: list[str] | None = None
    filters: list[str] | None = None
    shelves: list[str] | None = None


# Folder art files, checked in this order (the usual media-server names).
FOLDER_ART = ("folder.jpg", "folder.png", "cover.jpg", "cover.png", "poster.jpg", "poster.png")
FOLDER_ART_TTL = 600  # seconds to remember whether a folder has art
LIB_COOKIE = "glossbox_library"
COOKIE_AGE = 365 * 24 * 3600


EDITABLE_FIELDS = {
    "title",
    "series",
    "issue",
    "volume",
    "year",
    "month",
    "release_date",
    "publisher",
    "imprint",
    "book_format",
    "age_rating",
    "language",
    "summary",
}
EDITABLE_LISTS = {
    "writer",
    "penciller",
    "inker",
    "colorist",
    "letterer",
    "cover_artist",
    "editor",
    "genre",
    "tag",
    "story_arc",
    "character",
    "team",
    "location",
}


class EditBody(BaseModel):
    fields: dict[str, str] = {}
    lists: dict[str, list[str]] = {}


class BulkEditBody(BaseModel):
    ids: list[int]
    fields: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    lists_mode: str = "add"


class SelectionBody(BaseModel):
    ids: list[int]


class PictureLink(BaseModel):
    url: str


class FolderArtChoice(BaseModel):
    path: str = ""
    mode: str
    item_id: int | None = None
    url: str | None = None


class MetadataPick(BaseModel):
    source: str
    source_id: str
    score: int | None = None


class MetadataRemove(BaseModel):
    source: str | None = None


class SeriesPick(BaseModel):
    series: str
    source: str
    source_id: str


class MetadataSettings(BaseModel):
    auto: bool
    sidecar: bool


class QueueClear(BaseModel):
    status: str


class RestoreRequest(BaseModel):
    file: str
    confirm: str = ""


class Scheduler:
    """Runs a scan on start-up (optional) and then every N minutes, and makes a
    backup whenever the newest one is older than GLOSSBOX_BACKUP_INTERVAL_HOURS."""

    BACKUP_CHECK_SECONDS = 600

    def __init__(self, settings: Settings, scanner: Scanner, backups: BackupRunner):
        self.settings = settings
        self.scanner = scanner
        self.backups = backups
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="scan-scheduler", daemon=True)
        self._thread.start()
        threading.Thread(target=self._run_backups, name="backup-scheduler", daemon=True).start()

    def _run_backups(self) -> None:
        # Small delay so a start-up scan gets going first.
        if self._stop.wait(60):
            return
        while True:
            try:
                if self.backups.due() and not self.scanner.running:
                    self.backups.run()
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                log.exception("Scheduled backup failed")
            if self._stop.wait(self.BACKUP_CHECK_SECONDS):
                return

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        if self.settings.scan_on_start:
            self._scan()
        interval = self.settings.scan_interval_minutes * 60
        if interval <= 0:
            return
        while not self._stop.wait(interval):
            self._scan()

    def _scan(self) -> None:
        try:
            if self.scanner.scan_all() is None:
                log.info("Scheduled scan skipped: a scan is already running")
        except Exception:  # noqa: BLE001 - keep the scheduler alive
            log.exception("Scheduled scan failed")


def create_app(settings: Settings, start_scheduler: bool = True) -> FastAPI:
    conn = db.connect(settings.db_path)
    try:
        db.migrate(conn)
        db.sync_libraries(conn, settings.libraries)
    finally:
        conn.close()
    settings.covers_dir.mkdir(parents=True, exist_ok=True)

    scanner = Scanner(settings)
    backups = BackupRunner(settings)
    page_service = PageService(settings.page_cache_dir, settings.page_cache_mb)
    scheduler = Scheduler(settings, scanner, backups)
    restore_lock = threading.Lock()
    metadata = Metadata(settings, reindex=scanner.reindex_item, is_paused=lambda: scanner.paused)
    scanner.on_new_items = metadata.new_items

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_scheduler:
            scheduler.start()
            metadata.start()
        yield
        scheduler.stop()
        metadata.stop()

    app = FastAPI(title="Glossbox", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.scanner = scanner
    app.state.backups = backups
    app.state.metadata = metadata
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    # Every request: signed in? allowed? (see userpages.py)
    userpages.install(app, settings)

    def query(sql: str, params: tuple = ()) -> list[dict]:
        c = db.connect(settings.db_path)
        try:
            return [dict(r) for r in c.execute(sql, params).fetchall()]
        finally:
            c.close()

    def library_stats() -> tuple[list[dict], list[dict]]:
        libraries = query(
            """
            SELECT l.id, l.name, l.kind, l.path,
                   COUNT(i.id) AS items,
                   SUM(CASE WHEN i.error IS NOT NULL THEN 1 ELSE 0 END) AS errors,
                   SUM(CASE WHEN i.warning IS NOT NULL THEN 1 ELSE 0 END) AS warnings,
                   SUM(CASE WHEN i.cover_file IS NOT NULL THEN 1 ELSE 0 END) AS with_cover
            FROM libraries l LEFT JOIN items i ON i.library_id = l.id
            GROUP BY l.id ORDER BY l.name
            """
        )
        last_runs = query(
            """
            SELECT l.name AS library, r.started_at, r.finished_at, r.added, r.updated,
                   r.removed, r.unchanged, r.errors, r.status
            FROM scan_runs r JOIN libraries l ON l.id = r.library_id
            WHERE r.id IN (SELECT MAX(id) FROM scan_runs GROUP BY library_id)
            ORDER BY l.name
            """
        )
        return libraries, last_runs

    def backup_note() -> str:
        from datetime import UTC, datetime
        from html import escape

        if not backup.backup_dir_ok(settings):
            return (
                "<span class='badge bad'>Backups cannot be written</span> "
                "Check the backups mount. <a href='/backups'>Details</a>"
            )
        if backups.last_error:
            return (
                "<span class='badge bad'>Last backup failed</span> "
                f"{escape(backups.last_error)} <a href='/backups'>Details</a>"
            )
        latest = backup.latest_backup(settings)
        if latest is None:
            return "No backups yet. <a href='/backups'>Backups</a>"
        hours = (datetime.now(UTC) - latest.created).total_seconds() / 3600
        age = f"{hours * 60:.0f} minutes" if hours < 1 else f"{hours:.0f} hours"
        stale = settings.backup_interval_hours and hours > settings.backup_interval_hours * 2
        badge = "<span class='badge warn'>overdue</span> " if stale else ""
        return f"{badge}Last backup {age} ago. <a href='/backups'>Backups</a>"

    def nav_libraries() -> list[dict]:
        """The libraries the signed-in user may open, with their issue counts."""
        allowed, params = auth.access_sql("i")
        rows = query(
            f"""
            SELECT l.id, l.name, l.kind, COUNT(i.id) AS items
            FROM libraries l LEFT JOIN items i ON i.library_id = l.id{allowed}
            GROUP BY l.id ORDER BY l.name
            """,  # noqa: S608 - fixed SQL with ? marks
            tuple(params),
        )
        user = auth.current()
        return [r for r in rows if user is None or user.sees_library(r["id"])]

    def wrap(title: str, body: str, **kw) -> HTMLResponse:
        return HTMLResponse(layout.page(title, body, libraries=nav_libraries(), **kw))

    def get_library(library_id: int) -> dict:
        rows = query("SELECT * FROM libraries WHERE id = ?", (library_id,))
        user = auth.current()
        if not rows or (user is not None and not user.sees_library(library_id)):
            raise HTTPException(status_code=404, detail="no such library")
        return rows[0]

    def get_item(item_id: int) -> dict:
        """One issue, if the signed-in user may see it (404 otherwise, so a
        hidden issue looks the same as a missing one)."""
        rows = query("SELECT * FROM items WHERE id = ?", (item_id,))
        user = auth.current()
        if not rows or (user is not None and not user.sees_item(rows[0])):
            raise HTTPException(status_code=404, detail="no such item")
        return rows[0]

    # Sign in, setup, recovery, Account, Admin → Users, reading progress.
    userpages.register(app, settings, wrap, get_item)

    def item_path(item: dict) -> Path:
        lib = get_library(item["library_id"])
        root = Path(lib["path"]).resolve()
        path = (root / item["rel_path"]).resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(status_code=404, detail="file not found on disk")
        return path

    art_cache: dict[tuple[int, str], tuple[float, Path | None]] = {}

    def folder_art(lib: dict, rel_dir: str) -> Path | None:
        """folder.jpg (or similar) in a library folder, if there is one."""
        key = (int(lib["id"]), rel_dir)
        hit = art_cache.get(key)
        if hit and time.monotonic() - hit[0] < FOLDER_ART_TTL:
            return hit[1]
        root = Path(lib["path"]).resolve()
        folder = (root / rel_dir).resolve()
        found = None
        if folder == root or root in folder.parents:
            for name in FOLDER_ART:
                candidate = folder / name
                try:
                    if candidate.is_file():
                        found = candidate
                        break
                except OSError:
                    break
        if len(art_cache) > 5000:
            art_cache.clear()
        art_cache[key] = (time.monotonic(), found)
        return found

    def view_cookie(lib_id: int) -> str:
        return f"glossbox_view_{int(lib_id)}"

    def remember(response: Response, lib_id: int, view: str | None = None) -> Response:
        response.set_cookie(LIB_COOKIE, str(int(lib_id)), max_age=COOKIE_AGE, samesite="lax")
        if view:
            response.set_cookie(view_cookie(lib_id), view, max_age=COOKIE_AGE, samesite="lax")
        return response

    def sort_cookie(lib_id: int, view: str, level: str, scope: str = "") -> str:
        return f"glossbox_sort_{int(lib_id)}_{view}_{level}_{browse.scope_key(scope)}"

    def remembered_sorts(request: Request, lib_id: int, view: str) -> dict[str, str]:
        """Every remembered sort for this library and view, keyed "level_scopekey"."""
        prefix = f"glossbox_sort_{int(lib_id)}_{view}_"
        return {
            name[len(prefix) :]: value
            for name, value in request.cookies.items()
            if name.startswith(prefix) and name.count("_") >= 5
        }

    def remember_sort(response: Response, pg: browse.Page) -> Response:
        if pg.chosen and pg.chosen[2]:
            level, sort, _ = pg.chosen
            response.set_cookie(
                sort_cookie(pg.lib["id"], pg.view, level, pg.scope),
                sort,
                max_age=COOKIE_AGE,
                samesite="lax",
            )
        return response

    def lib_config(lib_id: int) -> dict:
        lib = get_library(lib_id)
        c = db.connect(settings.db_path)
        try:
            return browse.view_config(c, lib_id, lib["kind"])
        finally:
            c.close()

    def make_page(
        request: Request,
        lib: dict,
        config: dict,
        view: str,
        sort: str | None,
        page: int,
        q: str,
        conn,
    ) -> browse.Page:
        filters = browse.read_filters(dict(request.query_params), config["filters"])
        options = browse.filter_options(conn, lib["id"], config["filters"])
        return browse.Page(
            lib,
            config,
            view,
            sort,
            page,
            q,
            remembered_sorts(request, lib["id"], view),
            filters,
            options,
        )

    @app.get("/", include_in_schema=False)
    def index(request: Request) -> Response:
        libs = nav_libraries()
        if not libs:
            user = auth.current()
            if user is None or user.is_admin:
                return RedirectResponse("/admin", status_code=302)
            return wrap(
                "No libraries",
                "<h1>No libraries yet</h1><p>Your account hasn't been given any libraries. "
                "Ask an admin to add some under Admin → Users.</p>",
            )
        wanted = request.cookies.get(LIB_COOKIE, "")
        ids = {str(int(lib["id"])) for lib in libs}
        target = wanted if wanted in ids else str(int(libs[0]["id"]))
        # Opening Glossbox (or clicking the logo) shows that library's Home.
        if "home" in lib_config(int(target))["enabled"]:
            return RedirectResponse(f"/library/{target}?view=home", status_code=302)
        return RedirectResponse(f"/library/{target}", status_code=302)

    @app.get("/library/{library_id}", response_class=HTMLResponse, include_in_schema=False)
    def library_view(
        request: Request,
        library_id: int,
        view: str | None = None,
        path: str | None = None,
        q: str = "",
        sort: str | None = None,
        page: int = Query(1, ge=1),
    ) -> Response:
        lib = get_library(library_id)
        config = lib_config(library_id)
        chosen = browse.resolve_view(config, view, request.cookies.get(view_cookie(library_id)))

        c0 = db.connect(settings.db_path)
        try:
            choices = art.all_folder_choices(c0, library_id)
        finally:
            c0.close()

        def art_url(rel_dir: str) -> str | None:
            choice = choices.get(art.path_key(rel_dir))
            if choice:
                return f"/library/{int(lib['id'])}/folder-art?" + urlencode(
                    {"path": rel_dir, "v": art.choice_version(choice)}
                )
            if folder_art(lib, rel_dir) is None:
                return None
            return f"/library/{int(lib['id'])}/folder-art?" + urlencode({"path": rel_dir})

        def menu_url(rel_dir: str) -> str:
            return f"/library/{int(lib['id'])}/folder-art/picker?" + urlencode({"path": rel_dir})

        c = db.connect(settings.db_path)
        try:
            pg = make_page(request, lib, config, chosen, sort, page, q, c)
            shelf = request.query_params.get("shelf", "")
            if chosen == "home" and not q:
                body = home.shelf_page(c, pg, shelf) if shelf else home.home_page(c, pg)
            elif chosen == "home":
                body = browse.issues_page(c, pg)  # a search from Home searches every issue
            elif chosen == "folders":
                body = browse.folders_page(c, pg, path or "", art_url, menu_url)
            elif chosen == "series":
                body = browse.series_folders_page(c, pg, None if path is None else path)
            elif chosen == "titles":
                body = browse.titles_page(c, pg)
            elif chosen == "publishers":
                body = browse.publishers_page(c, pg)
            elif chosen == "years":
                body = browse.years_page(c, pg)
            else:
                body = browse.issues_page(c, pg)
        finally:
            c.close()
        if body is None:
            raise HTTPException(status_code=404, detail="no such folder")
        title = lib["name"] if not path else f"{path.strip('/').rsplit('/', 1)[-1]} · {lib['name']}"
        response = wrap(title, body, current_library=lib, search=q)
        return remember_sort(remember(response, library_id, chosen), pg)

    def cover_path(item_id: int, cover_file: str | None) -> Path | None:
        override = art.item_override(settings.art_dir, item_id)
        if override.is_file():
            return override
        if cover_file and cover_file != "override":
            path = settings.covers_dir / cover_file
            return path if path.is_file() else None
        return None

    def folder_picture(
        lib: dict, rel_dir: str, mode: str, choice: dict | None = None
    ) -> Path | None:
        """The picture a folder shows for a preview choice (None = nothing to show)."""
        conn = db.connect(settings.db_path)
        try:
            if mode == "auto":
                found = folder_art(lib, rel_dir)
                if found:
                    return found
                mode = "latest"
            if mode == "image":
                pic = art.folder_image(settings.art_dir, lib["id"], rel_dir)
                return pic if pic.is_file() else None
            if mode == "issue" and choice and choice.get("item_id"):
                row = conn.execute(
                    "SELECT * FROM items WHERE id = ?", (int(choice["item_id"]),)
                ).fetchone()
                user = auth.current()
                if row and (user is None or user.sees_item(dict(row))):
                    return cover_path(row["id"], row["cover_file"])
                mode = "latest"  # that issue is hidden from this user
            rows = art.folder_items(conn, lib["id"], rel_dir)
            if not rows:
                return None
            if mode == "first":
                rows = list(reversed(rows))
            if mode == "collage":
                paths = [p for p in (cover_path(r["id"], r["cover_file"]) for r in rows[:4]) if p]
                if not paths:
                    return None
                stamp = hashlib.sha1(
                    "|".join(f"{p}:{p.stat().st_mtime}" for p in paths).encode(),
                    usedforsecurity=False,
                ).hexdigest()[:16]
                target = settings.config_dir / "cache" / "folder-art" / f"{lib['id']}-{stamp}.jpg"
                if not target.is_file():
                    art.collage(paths, target)
                return target
            return cover_path(rows[0]["id"], rows[0]["cover_file"])
        finally:
            conn.close()

    @app.get("/library/{library_id}/folder-art", include_in_schema=False)
    def folder_art_file(
        library_id: int, path: str = "", preview: str | None = None
    ) -> FileResponse:
        """A folder's preview picture, as chosen (or a preview of one choice)."""
        lib = get_library(library_id)
        rel_dir = path.strip("/")
        user = auth.current()
        if user is not None and not user.sees_folder(library_id, rel_dir):
            raise HTTPException(status_code=404, detail="no picture for this folder")
        c = db.connect(settings.db_path)
        try:
            choice = art.get_folder_choice(c, library_id, rel_dir)
        finally:
            c.close()
        mode = preview if preview in art.FOLDER_MODES else choice["mode"]
        picture = folder_picture(lib, rel_dir, mode, choice)
        if picture is None:
            raise HTTPException(status_code=404, detail="no picture for this folder")
        if mode != "collage":
            picture = art.portrait_card(picture, settings.config_dir / "cache" / "folder-art")
        return FileResponse(
            picture,
            media_type="image/jpeg" if picture.suffix == ".jpg" else None,
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @app.get("/library/{library_id}/series", response_class=HTMLResponse, include_in_schema=False)
    def title_view(
        request: Request,
        library_id: int,
        name: str,
        year: int | None = None,
        sort: str | None = None,
        page: int = Query(1, ge=1),
    ) -> Response:
        lib = get_library(library_id)
        config = lib_config(library_id)
        c = db.connect(settings.db_path)
        try:
            pg = make_page(request, lib, config, "titles", sort, page, "", c)
            body = browse.title_page(c, pg, name, year)
        finally:
            c.close()
        if body is None:
            raise HTTPException(status_code=404, detail="no such title")
        return remember_sort(remember(wrap(name, body, current_library=lib), library_id), pg)

    @app.get("/item/{item_id}/panel", response_class=HTMLResponse, include_in_schema=False)
    def item_panel(request: Request, item_id: int) -> HTMLResponse:
        """The issue details as a fragment, for the pop-up over the grid."""
        item = get_item(item_id)
        lib = get_library(item["library_id"])
        config = lib_config(lib["id"])
        view = browse.resolve_view(config, None, request.cookies.get(view_cookie(lib["id"])))
        crumbs = browse.item_crumbs(item, lib, view)
        return HTMLResponse(
            ui.item_panel(
                item,
                lib,
                crumbs,
                item_meta(item_id),
                config["filters"],
                item_links(item_id),
                wrap=lambda details: tabbed(item, lib, details),
            )
        )

    @app.get("/item/{item_id}", response_class=HTMLResponse, include_in_schema=False)
    def item_view(request: Request, item_id: int) -> Response:
        item = get_item(item_id)
        lib = get_library(item["library_id"])
        config = lib_config(lib["id"])
        view = browse.resolve_view(config, None, request.cookies.get(view_cookie(lib["id"])))
        crumbs = browse.item_crumbs(item, lib, view)
        title = item.get("title") or item["rel_path"].rsplit("/", 1)[-1]
        body = ui.item_page(
            item,
            lib,
            crumbs,
            item_meta(item_id),
            config["filters"],
            item_links(item_id),
            wrap=lambda details: tabbed(item, lib, details),
        )
        return remember(wrap(title, body, current_library=lib), lib["id"])

    def tabbed(item: dict, lib: dict, details_html: str) -> str:
        """Details, Edit, Cover and Match tabs for an issue."""
        item_id = int(item["id"])
        c = db.connect(settings.db_path)
        try:
            manual = meta_store.manual_record(c, item_id)
        finally:
            c.close()
        edited = set(manual.fields) | set(manual.extra) if manual else set()
        sources = [s for s in metadata.sources.values() if lib["kind"] in s.kinds]
        query = " ".join(
            str(x)
            for x in (item.get("series") or item.get("title"), item.get("issue"), item.get("year"))
            if x
        )
        return artpages.tabs(
            item,
            details_html,
            artpages.edit_tab(item, item_meta(item_id), edited),
            artpages.cover_tab(
                item, art.item_override(settings.art_dir, item_id).is_file(), sources, query
            ),
            artpages.match_tab(item, lib, sources, item_links(item_id), ui.SOURCE_LABELS),
        )

    # -- issue: edit, cover, match (inside the tabs) ----------------------------------

    @app.post("/api/v1/items/{item_id}/edit")
    def edit_item(item_id: int, body: EditBody) -> dict:
        get_item(item_id)
        fields = {k: v for k, v in body.fields.items() if k in EDITABLE_FIELDS}
        lists = {k: v for k, v in body.lists.items() if k in EDITABLE_LISTS}
        for name in ("year", "month"):
            value = (fields.get(name) or "").strip()
            if value and not value.isdigit():
                raise HTTPException(status_code=400, detail=f"{name} must be a number")
        try:
            return metadata.save_edit(item_id, fields, lists)
        except SourceError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    @app.post("/api/v1/items/{item_id}/quick-match")
    def quick_match(item_id: int) -> dict:
        """Put this issue at the front of the matcher queue."""
        get_item(item_id)
        metadata.enqueue([item_id], first=True)
        return {"queued": 1}

    @app.post("/api/v1/items/{item_id}/rescan")
    def rescan_item(item_id: int) -> dict:
        """Read this one file again now."""
        get_item(item_id)
        if not scanner.reindex_item(item_id):
            raise HTTPException(status_code=404, detail="the file is no longer on disk")
        return {"rescanned": 1}

    # -- several issues at once (the selection bar) -----------------------------------

    def selected(ids: list[int] | str) -> list[int]:
        try:
            wanted = selection.parse_ids(ids)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        c = db.connect(settings.db_path)
        try:
            marks = ",".join("?" * len(wanted))
            allowed, params = auth.access_sql()  # only issues this user may see
            found = {
                r["id"]
                for r in c.execute(
                    f"SELECT id FROM items WHERE id IN ({marks}){allowed}",  # noqa: S608 - ? marks only
                    [*wanted, *params],
                )
            }
        finally:
            c.close()
        return [i for i in wanted if i in found]

    @app.get("/items/bulk-edit", response_class=HTMLResponse, include_in_schema=False)
    def bulk_edit_form(ids: str = "") -> HTMLResponse:
        chosen = selected(ids)
        lists = tuple((k, v) for k, v in artpages.EDIT_LISTS)
        return HTMLResponse(selection.bulk_edit_form(chosen, lists))

    @app.post("/api/v1/items/bulk-edit")
    def bulk_edit(body: BulkEditBody) -> dict:
        chosen = selected(body.ids)
        allowed = {name for name, _label, _cls in selection.BULK_FIELDS}
        fields = {
            k: v.strip() for k, v in body.fields.items() if k in allowed and (v or "").strip()
        }
        if fields.get("year") and not fields["year"].isdigit():
            raise HTTPException(status_code=400, detail="year must be a number")
        lists = {k: v for k, v in body.lists.items() if k in EDITABLE_LISTS}
        replace = body.lists_mode == "replace"
        if not fields and not any(v for v in lists.values()):
            raise HTTPException(status_code=400, detail="fill in at least one field")
        for item_id in chosen:
            merged = selection.merged_lists(item_meta(item_id), lists, replace)
            try:
                metadata.save_edit(item_id, fields, merged)
            except SourceError:
                continue  # removed meanwhile
        log.info(
            "Edited %d issue(s) together: %s",
            len(chosen),
            ", ".join(sorted(fields) + sorted(k for k, v in lists.items() if v)),
        )
        return {"edited": len(chosen)}

    @app.post("/api/v1/items/match")
    def match_selected(body: SelectionBody) -> dict:
        chosen = selected(body.ids)
        return {"queued": metadata.enqueue(chosen, first=True)}

    @app.get("/items/download", include_in_schema=False)
    def download_selected(ids: str = "") -> StreamingResponse:
        chosen = selected(ids)
        files = []
        for item_id in chosen:
            item = get_item(item_id)
            try:
                files.append((item_path(item), item["rel_path"]))
            except HTTPException:
                continue
        if not files:
            raise HTTPException(status_code=404, detail="none of those files are on disk")
        name = f"glossbox-{len(files)}-files.zip"
        log.info("Download of %d selected file(s) as %s", len(files), name)
        return StreamingResponse(
            selection.zip_stream(files),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    def set_item_cover(item_id: int, data: bytes) -> dict:
        get_item(item_id)
        try:
            art.save_image(data, art.item_override(settings.art_dir, item_id), max_side=1200)
        except art.ArtError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        c = db.connect(settings.db_path)
        try:
            c.execute(
                "UPDATE items SET cover_file = 'override' WHERE id = ? AND cover_file IS NULL",
                (item_id,),
            )
            c.commit()
        finally:
            c.close()
        return {"cover": "chosen"}

    @app.post("/api/v1/items/{item_id}/cover")
    def item_cover_from_link(item_id: int, body: PictureLink) -> dict:
        try:
            data = art.fetch_image(body.url)
        except art.ArtError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return set_item_cover(item_id, data)

    @app.post("/api/v1/items/{item_id}/cover/upload")
    async def item_cover_upload(item_id: int, request: Request) -> dict:
        data = await request.body()
        return set_item_cover(item_id, data)

    @app.post("/api/v1/items/{item_id}/cover/reset")
    def item_cover_reset(item_id: int) -> dict:
        get_item(item_id)
        art.item_override(settings.art_dir, item_id).unlink(missing_ok=True)
        c = db.connect(settings.db_path)
        try:
            c.execute(
                "UPDATE items SET cover_file = NULL WHERE id = ? AND cover_file = 'override'",
                (item_id,),
            )
            c.commit()
        finally:
            c.close()
        return {"cover": "from the file"}

    @app.get("/item/{item_id}/cover-search", response_class=HTMLResponse, include_in_schema=False)
    def item_cover_search(item_id: int, q: str = "", source: str = "") -> HTMLResponse:
        item = get_item(item_id)
        lib = get_library(item["library_id"])
        pictures = cover_pictures(
            lib["kind"], q or item.get("series") or "", [source] if source else None
        )
        return HTMLResponse(
            artpages.picture_grid(pictures, f"/api/v1/items/{item_id}/cover", "panel:cover")
        )

    def cover_pictures(kind: str, q: str, names: list[str] | None) -> list[dict]:
        """Covers from the metadata sites for a search like "Saga 12 2014"."""
        words = q.strip()
        match = re.match(r"^(.*?)(?:\s+#?(\d+[A-Za-z.]*))?(?:\s+\(?((?:19|20)\d{2})\)?)?$", words)
        series, issue, year = (
            (match.group(1), match.group(2), match.group(3)) if match else (words, None, None)
        )
        results, errors = metadata.search(
            kind,
            MetaQuery(series=series or words, issue=issue or "", year=int(year) if year else None),
            names or [s.name for s in metadata.for_kind(kind, issue_level=True)],
        )
        pictures = []
        for source_name, cands in results.items():
            label = metadata.sources[source_name].label
            for cand in cands:
                if cand.cover_url:
                    pictures.append({"url": cand.cover_url, "label": f"{cand.label} · {label}"})
        if not pictures and errors:
            raise HTTPException(status_code=502, detail="; ".join(errors.values()))
        return pictures

    @app.get("/item/{item_id}/match-results", response_class=HTMLResponse, include_in_schema=False)
    def item_match_results(
        item_id: int,
        series: str = "",
        issue: str = "",
        year: str = "",
        month: str | None = None,
        source: list[str] = Query(default=[]),  # noqa: B008
    ) -> HTMLResponse:
        item = get_item(item_id)
        lib = get_library(item["library_id"])
        sources = [s for s in metadata.sources.values() if lib["kind"] in s.kinds]
        query = MetaQuery(
            series=series.strip(),
            issue=issue.strip(),
            year=_int_or_none(year.strip()),
            month=_month_or(month, item.get("month")),
            kind=lib["kind"],
        )
        metadata.fill_from_cover(item, query)
        results, errors = metadata.search(
            lib["kind"], query, source or None, cover=metadata.cover_path(item)
        )
        return HTMLResponse(artpages.match_results(item_id, sources, results, errors))

    # -- folders: preview picker ----------------------------------------------------------

    @app.get(
        "/library/{library_id}/folder-art/picker",
        response_class=HTMLResponse,
        include_in_schema=False,
    )
    def folder_art_picker(library_id: int, path: str = "") -> HTMLResponse:
        lib = get_library(library_id)
        rel_dir = path.strip("/")
        c = db.connect(settings.db_path)
        try:
            choice = art.get_folder_choice(c, library_id, rel_dir)
            issues = [dict(r) for r in art.folder_items(c, library_id, rel_dir)]
        finally:
            c.close()
        name = rel_dir.rsplit("/", 1)[-1] or lib["name"]
        from glossbox.pathhints import clean_folder_name

        return HTMLResponse(
            artpages.folder_picker(
                lib,
                rel_dir,
                choice,
                issues,
                clean_folder_name(name),
                folder_art(lib, rel_dir) is not None,
            )
        )

    @app.get(
        "/library/{library_id}/folder-art/search",
        response_class=HTMLResponse,
        include_in_schema=False,
    )
    def folder_art_search(
        library_id: int, path: str = "", q: str = "", type: str = "covers"
    ) -> HTMLResponse:  # noqa: A002
        lib = get_library(library_id)
        rel_dir = path.strip("/")
        post = f"/api/v1/libraries/{library_id}/folder-art"
        extra = {"path": rel_dir, "mode": "image"}
        if type == "logos":
            pictures = []
            problems = []
            for name in ("wikidata", "comicvine"):
                source = metadata.sources.get(name)
                if source is None or not source.ready:
                    continue
                try:
                    pictures += source.logos(q)
                except SourceError as exc:
                    problems.append(str(exc))
            if not pictures and problems:
                raise HTTPException(status_code=502, detail="; ".join(problems))
        else:
            pictures = cover_pictures(lib["kind"], q, None)
        return HTMLResponse(artpages.picture_grid(pictures, post, "art", extra))

    def set_folder_picture(library_id: int, rel_dir: str, data: bytes) -> dict:
        try:
            art.save_image(data, art.folder_image(settings.art_dir, library_id, rel_dir))
        except art.ArtError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        c = db.connect(settings.db_path)
        try:
            art.set_folder_choice(c, library_id, rel_dir, {"mode": "image", "saved": time.time()})
        finally:
            c.close()
        return {"mode": "image"}

    @app.post("/api/v1/libraries/{library_id}/folder-art")
    def folder_art_choose(library_id: int, body: FolderArtChoice) -> dict:
        get_library(library_id)
        rel_dir = body.path.strip("/")
        if body.mode not in art.FOLDER_MODES:
            raise HTTPException(status_code=400, detail="unknown preview choice")
        if body.mode == "image":
            if not body.url:
                raise HTTPException(status_code=400, detail="which picture? give a url")
            try:
                data = art.fetch_image(body.url)
            except art.ArtError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            return set_folder_picture(library_id, rel_dir, data)
        choice: dict = {"mode": body.mode}
        if body.mode == "issue":
            if not body.item_id:
                raise HTTPException(status_code=400, detail="which issue? give item_id")
            choice["item_id"] = int(body.item_id)
        c = db.connect(settings.db_path)
        try:
            art.set_folder_choice(c, library_id, rel_dir, choice)
        finally:
            c.close()
        if body.mode == "auto":
            art.folder_image(settings.art_dir, library_id, rel_dir).unlink(missing_ok=True)
        return choice

    @app.post("/api/v1/libraries/{library_id}/folder-art/upload")
    async def folder_art_upload(library_id: int, request: Request, path: str = "") -> dict:
        get_library(library_id)
        return set_folder_picture(library_id, path.strip("/"), await request.body())

    def item_meta(item_id: int) -> dict[str, list[str]]:
        c = db.connect(settings.db_path)
        try:
            return browse.item_meta(c, item_id)
        finally:
            c.close()

    def item_links(item_id: int) -> list[dict]:
        c = db.connect(settings.db_path)
        try:
            return meta_store.links(c, item_id)
        finally:
            c.close()

    # -- online metadata ------------------------------------------------------

    def _int_or_none(value: str | None) -> int | None:
        try:
            return int(value) if value not in (None, "") else None
        except ValueError:
            return None

    def _month_or(value: str | None, fallback: int | None) -> int | None:
        """The month picked on a Match form (empty = any month); when the form
        didn't send one, the issue's own month."""
        if value is None:
            return fallback
        month = _int_or_none(value.strip())
        return month if month is not None and 1 <= month <= 12 else None

    @app.get("/item/{item_id}/metadata", response_class=HTMLResponse, include_in_schema=False)
    def item_metadata(
        item_id: int,
        series: str | None = None,
        issue: str | None = None,
        year: str | None = None,
        month: str | None = None,
        source: list[str] = Query(default=[]),  # noqa: B008
        go: str | None = None,
    ) -> Response:
        item = get_item(item_id)
        lib = get_library(item["library_id"])
        sources = [s for s in metadata.sources.values() if lib["kind"] in s.kinds]
        form = {
            "series": (item.get("series") or item.get("title") or "") if series is None else series,
            "issue": (item.get("issue") or "") if issue is None else issue,
            "year": str(item.get("year") or "") if year is None else year,
            "month": str(item.get("month") or "") if month is None else month,
        }
        picked = source or [s.name for s in sources if s.ready and s.issue_level]
        results, errors = None, {}
        if go:
            search_query = MetaQuery(
                series=form["series"].strip(),
                issue=form["issue"].strip(),
                year=_int_or_none(form["year"].strip()),
                month=_month_or(form["month"], None),
                kind=lib["kind"],
            )
            metadata.fill_from_cover(item, search_query)
            results, errors = metadata.search(
                lib["kind"], search_query, picked, cover=metadata.cover_path(item)
            )
        body = metadatapages.item_page(
            item, lib, sources, picked, form, results, errors, item_links(item_id), ui.SOURCE_LABELS
        )
        return remember(wrap("Find metadata", body, current_library=lib), lib["id"])

    @app.post("/api/v1/items/{item_id}/metadata")
    def apply_metadata(item_id: int, body: MetadataPick) -> dict:
        get_item(item_id)
        try:
            changed = metadata.apply(item_id, body.source, body.source_id, "manual", body.score)
        except SourceError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from None
        return {"applied": len(changed), "items": changed[:50]}

    @app.post("/api/v1/items/{item_id}/metadata/remove")
    def remove_metadata(item_id: int, body: MetadataRemove) -> dict:
        get_item(item_id)
        metadata.undo(item_id, body.source)
        return {"removed": True}

    @app.post("/api/v1/items/{item_id}/metadata/skip")
    def skip_metadata(item_id: int) -> dict:
        get_item(item_id)
        metadata.skip(item_id)
        return {"skipped": True}

    @app.get("/library/{library_id}/metadata", response_class=HTMLResponse, include_in_schema=False)
    def series_metadata(
        library_id: int,
        series: str = "",
        year: str = "",
        source: list[str] = Query(default=[]),  # noqa: B008
        go: str | None = None,  # noqa: ARG001 - sent by the form's button
    ) -> Response:
        lib = get_library(library_id)
        if not series.strip():
            raise HTTPException(status_code=400, detail="which series? add ?series=Name")
        sources = metadata.series_sources(lib["kind"])
        picked = source or [s.name for s in sources]
        counts = query(
            "SELECT COUNT(*) AS n, SUM(CASE WHEN id IN (SELECT item_id FROM item_external) "
            "THEN 1 ELSE 0 END) AS matched FROM items WHERE library_id = ? "
            "AND series = ? COLLATE NOCASE",
            (library_id, series),
        )[0]
        # Search straight away (one request per source); the form searches again.
        results, errors = metadata.search_series(
            lib["kind"], series.strip(), _int_or_none(year.strip()), picked
        )
        body = metadatapages.series_page(
            lib,
            series,
            year,
            counts["n"] or 0,
            counts["matched"] or 0,
            sources,
            picked,
            results,
            errors,
        )
        return remember(wrap(f"Match {series}", body, current_library=lib), library_id)

    @app.post("/api/v1/libraries/{library_id}/metadata/series")
    def apply_series(library_id: int, body: SeriesPick) -> dict:
        get_library(library_id)
        try:
            source = metadata.get(body.source)
            if not source.issue_level:
                n = metadata.apply_title(library_id, body.series, body.source, body.source_id)
                return {"applied": n, "queued": 0}
        except SourceError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from None
        ids = [
            r["id"]
            for r in query(
                "SELECT id FROM items WHERE library_id = ? AND series = ? COLLATE NOCASE "
                "AND error IS NULL",
                (library_id, body.series),
            )
        ]
        if not ids:
            raise HTTPException(status_code=404, detail="no issues of that series in this library")
        return {"applied": 0, "queued": metadata.enqueue(ids, body.source, body.source_id)}

    @app.post("/api/v1/libraries/{library_id}/metadata/queue")
    def queue_library(library_id: int) -> dict:
        get_library(library_id)
        return {"queued": metadata.queue_unmatched(library_id)}

    @app.put("/api/v1/libraries/{library_id}/metadata/settings")
    def metadata_settings(library_id: int, body: MetadataSettings) -> dict:
        get_library(library_id)
        c = db.connect(settings.db_path)
        try:
            return meta_store.save_library_settings(c, library_id, body.auto, body.sidecar)
        finally:
            c.close()

    @app.post("/api/v1/metadata/queue/clear")
    def clear_queue(body: QueueClear) -> dict:
        if body.status not in ("none", "error", "skipped"):
            raise HTTPException(status_code=400, detail="status must be none, error or skipped")
        return {"cleared": metadata.clear_queue(body.status)}

    @app.get("/api/v1/metadata")
    def metadata_status() -> dict:
        return {
            "sources": [
                {
                    "name": s.name,
                    "label": s.label,
                    "enabled": s.name in metadata.sources,
                    "ready": s.ready,
                    "missing": s.missing(),
                    "kinds": list(s.kinds),
                }
                for s in metadata.all.values()
            ],
            "auto": settings.metadata_auto,
            "queue": metadata.counts(),
            "matcher": {k: v for k, v in metadata.state.items() if k != "error"}
            | {"note": metadata.state.get("error")},
        }

    @app.get("/api/v1/metadata/status")
    def metadata_live() -> dict:
        """Live matcher status: progress, each site's pause and usage,
        recent activity and the next files."""
        return metadata.status()

    @app.get("/admin/metadata", response_class=HTMLResponse, include_in_schema=False)
    def metadata_admin(page: int = 1) -> HTMLResponse:
        page = max(1, page)
        per_page = 50
        libs = query("SELECT * FROM libraries ORDER BY name")
        c = db.connect(settings.db_path)
        try:
            lib_settings = {
                int(lib["id"]): meta_store.library_settings(c, lib["id"], settings.metadata_auto)
                for lib in libs
            }
        finally:
            c.close()
        body = metadatapages.admin_page(
            list(metadata.all.values()),
            set(metadata.sources),
            libs,
            lib_settings,
            metadata.counts(),
            dict(metadata.state),
            metadata.review_list(per_page, (page - 1) * per_page),
            metadata.recent(),
            ui.SOURCE_LABELS,
            settings.metadata_auto,
            metadata.review_count(),
            page,
            per_page,
            __version__,
            ocr_note(),
        )

        return wrap("Metadata", body, active="/admin/metadata")

    def ocr_note() -> str:
        from glossbox.metadata.covertext import ocr_engine
        from glossbox.resources import summary

        limits, warning = summary(settings.metadata_ocr)
        if not settings.metadata_ocr:
            note = "Reading scanned covers (OCR) is off (GLOSSBOX_METADATA_OCR=false)."
        elif not ocr_engine():
            note = (
                "Reading scanned covers (OCR) is on, but RapidOCR or its models "
                "aren't installed here."
            )
        else:
            note = (
                "Magazines without a date in their name: the date is read from the text inside "
                "the PDF, or from a scanned cover with OCR (RapidOCR)."
            )
        note += f" Container: {limits}."
        if warning:
            note += f" <strong>{warning}</strong>"
        return note

    # -- admin: library settings ---------------------------------------------

    @app.get("/admin/libraries", response_class=HTMLResponse, include_in_schema=False)
    def libraries_admin() -> HTMLResponse:
        libs = query("SELECT * FROM libraries ORDER BY name")
        configs = {int(lib["id"]): lib_config(lib["id"]) for lib in libs}
        c = db.connect(settings.db_path)
        try:
            available = {
                int(lib["id"]): set(browse.filter_options(c, lib["id"], list(browse.FILTERS)))
                for lib in libs
            }
        finally:
            c.close()
        body = librarypages.render(libs, configs, available)
        return wrap("Libraries", body, active="/admin/libraries")

    @app.get("/api/v1/libraries")
    def list_libraries() -> list[dict]:
        libs = query("SELECT id, name, kind, path FROM libraries ORDER BY name")
        return [lib | {"views": lib_config(lib["id"])} for lib in libs]

    @app.put("/api/v1/libraries/{library_id}/views")
    def set_views(library_id: int, body: ViewSettings) -> dict:
        lib = get_library(library_id)
        c = db.connect(settings.db_path)
        try:
            return browse.save_view_config(
                c,
                library_id,
                body.enabled,
                body.default,
                body.sorts,
                body.filters,
                lib["kind"],
                body.shelves,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            c.close()

    @app.get("/item/{item_id}/download", include_in_schema=False)
    def item_download(item_id: int) -> FileResponse:
        item = get_item(item_id)
        path = item_path(item)
        return FileResponse(
            path,
            filename=path.name,
            media_type=MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream"),
        )

    @app.get("/read/{item_id}", response_class=HTMLResponse, include_in_schema=False)
    def read_view(item_id: int, back: str | None = None) -> HTMLResponse:
        item = get_item(item_id)
        if item.get("error"):
            raise HTTPException(status_code=409, detail="this file can't be read")
        path = item_path(item)
        try:
            count = page_service.page_count(item, path)
        except PageError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if count < 1:
            raise HTTPException(status_code=409, detail="no pages found")
        # Only same-site paths are accepted as the way back, never another site.
        safe_back = back if back and back.startswith("/") and not back.startswith("//") else None
        if safe_back and ("\\" in safe_back or "\n" in safe_back or "\r" in safe_back):
            safe_back = None
        user = auth.current()
        start = 1
        if user is not None:
            done = user.progress(item_id)
            if done and not done[2]:
                start = done[0]  # where they stopped (a finished issue opens at the start)
        return HTMLResponse(
            reader.render(
                item,
                count,
                safe_back or f"/item/{int(item['id'])}",
                start=start,
                csrf=user.csrf if user else "",
            )
        )

    @app.get("/api/v1/items/{item_id}/pages")
    def item_pages(item_id: int) -> dict:
        item = get_item(item_id)
        try:
            count = page_service.page_count(item, item_path(item))
        except PageError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return {"id": item_id, "format": item["format"], "count": count}

    @app.get("/api/v1/items/{item_id}/pages/{page_no}")
    def item_page_image(item_id: int, page_no: int, w: int | None = None, rot: int = 0) -> Response:
        """Page `page_no` (1-based) as a JPEG, scaled to about `w` pixels wide,
        turned clockwise by `rot` degrees (0, 90, 180 or 270)."""
        item = get_item(item_id)
        path = item_path(item)
        try:
            data = page_service.get(item, path, page_no - 1, w, rot)
        except PageError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return Response(
            data,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
    def admin_status() -> HTMLResponse:
        libraries, last_runs = library_stats()
        recent = query(
            """
            SELECT id, rel_path, title, series, issue, year, release_date,
                   cover_file IS NOT NULL AS has_cover
            FROM items WHERE error IS NULL
            ORDER BY added_at DESC, id DESC LIMIT 24
            """
        )
        errors = query(
            """
            SELECT i.id, l.name AS library, i.rel_path, i.error, i.size
            FROM items i JOIN libraries l ON l.id = i.library_id
            WHERE i.error IS NOT NULL ORDER BY l.name, i.rel_path LIMIT 200
            """
        )
        page = statuspage.render(
            version=__version__,
            scans=scanner.progress(),
            libraries=libraries,
            last_scans=last_runs,
            recent=recent,
            errors=errors,
            backup_note=backup_note(),
        )
        return wrap("Status", page, active="/admin")

    def file_logging_ok() -> bool:
        return settings.log_dir.is_dir() and os.access(settings.log_dir, os.W_OK)

    @app.get("/logs", response_class=HTMLResponse, include_in_schema=False)
    def logs_index() -> HTMLResponse:
        body = logpages.render_index(settings.log_dir, __version__, file_logging_ok())
        return wrap("Logs", body, active="/logs")

    @app.get("/logs/view", response_class=HTMLResponse, include_in_schema=False)
    def logs_view(file: str, lines: int = 2000, problems: bool = False) -> HTMLResponse:
        lines = lines if lines in logpages.TAIL_CHOICES else 2000
        try:
            page = logpages.render_view(settings.log_dir, file, __version__, lines, problems)
        except logpages.LogNotFound:
            raise HTTPException(status_code=404, detail="log file not found") from None
        return wrap(file, page, active="/logs")

    @app.get("/logs/download", include_in_schema=False)
    def logs_download(file: str) -> Response:
        try:
            path = logpages.resolve(settings.log_dir, file)
        except logpages.LogNotFound:
            raise HTTPException(status_code=404, detail="log file not found") from None
        # Send a snapshot read into memory, not a streamed file: today's log
        # keeps growing (this very request adds a line), and streaming a file
        # that grows after its size was sent breaks the download.
        return Response(
            path.read_bytes(),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
        )

    @app.get("/logs/download-all", include_in_schema=False)
    def logs_download_all() -> Response:
        data = logpages.build_zip(settings.log_dir)
        return Response(
            data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{logpages.zip_name()}"'},
        )

    # ---- backups -----------------------------------------------------------

    @app.get("/backups", response_class=HTMLResponse, include_in_schema=False)
    def backups_index() -> HTMLResponse:
        body = backuppages.render_index(
            settings,
            __version__,
            backup.list_backups(settings),
            backup.backup_dir_ok(settings),
            backups.running or restore_lock.locked(),
            backups.last_error,
        )
        return wrap("Backups", body, active="/backups")

    @app.get("/backups/restore", response_class=HTMLResponse, include_in_schema=False)
    def backups_restore_page(file: str) -> HTMLResponse:
        try:
            body = backuppages.render_restore(settings, __version__, file)
            return wrap("Restore", body, active="/backups")
        except backup.BackupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    @app.get("/backups/download", include_in_schema=False)
    def backups_download(file: str) -> FileResponse:
        try:
            path = backup.resolve_backup(settings, file)
        except backup.BackupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return FileResponse(path, media_type="application/zip", filename=path.name)

    @app.get("/api/v1/backups")
    def backups_list() -> dict:
        return {
            "folder": str(settings.backup_dir),
            "folder_writable": backup.backup_dir_ok(settings),
            "running": backups.running,
            "last_error": backups.last_error,
            "backups": [
                {"file": b.name, "size": b.size, "created": b.created.isoformat()}
                for b in backup.list_backups(settings)
            ],
        }

    @app.post("/api/v1/backup")
    def backup_now() -> dict:
        if restore_lock.locked():
            raise HTTPException(status_code=409, detail="a restore is in progress")
        if backups.running:
            raise HTTPException(status_code=409, detail="a backup is already running")
        info = backups.run()
        if info is None:
            raise HTTPException(status_code=500, detail=backups.last_error or "backup failed")
        return {"file": info.name, "size": info.size}

    def run_restore(name: str) -> dict:
        """Restore a backup from the backup folder while Glossbox runs: scans
        paused, a safety backup of the current state made first."""
        try:
            backup.resolve_backup(settings, name)
        except backup.BackupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if not restore_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="a restore is already in progress")
        # Pause scans for the duration.
        if not scanner.pause():
            restore_lock.release()
            raise HTTPException(status_code=409, detail="a scan is running; try again after it")
        try:
            # Safety net first: a backup of the current state, so the restore can be undone.
            safety = backups.run()
            if safety is None:
                raise HTTPException(
                    status_code=500,
                    detail="could not make a safety backup first, so nothing was restored: "
                    + (backups.last_error or "unknown error"),
                )
            try:
                kept = backup.restore_backup(settings, name)
            except backup.BackupError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            conn = db.connect(settings.db_path)
            try:
                db.migrate(conn)  # bring an older backup's schema up to date
                db.sync_libraries(conn, settings.libraries)
                accounts = auth.any_users(conn)
            finally:
                conn.close()
            log.warning("Restored backup %s (previous database kept as %s)", name, kept.name)
            return {
                "restored": name,
                "safety_backup": safety.name,
                "previous_db": kept.name,
                "accounts": accounts,
            }
        finally:
            scanner.resume()
            restore_lock.release()

    async def receive_backup(request: Request) -> str:
        """Write an uploaded backup (the request body) into the backup folder
        and check it; return its name."""
        try:
            tmp = backup.upload_target(settings)
        except backup.BackupError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        size = 0
        try:
            with tmp.open("wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > backup.MAX_UPLOAD:
                        raise HTTPException(status_code=413, detail="the file is larger than 4 GB")
                    out.write(chunk)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        try:
            return await run_in_threadpool(backup.adopt_upload, settings, tmp)
        except backup.BackupError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @app.post("/api/v1/backups/restore")
    def backup_restore(body: RestoreRequest) -> dict:
        if body.confirm != "RESTORE":
            raise HTTPException(status_code=400, detail='confirm must be "RESTORE"')
        return run_restore(body.file)

    @app.post("/api/v1/backups/upload")
    async def backup_upload(request: Request) -> dict:
        """Upload a backup file (the request body is the zip). It is checked and
        kept in the backup folder; restore it from its Restore page."""
        name = await receive_backup(request)
        return {"file": name}

    @app.post("/setup/restore", include_in_schema=False)
    async def setup_restore(request: Request) -> dict:
        """First-time setup on a new instance: restore an uploaded backup
        instead of creating an owner. Only while there are no accounts."""

        def has_accounts() -> bool:
            c = db.connect(settings.db_path)
            try:
                return auth.any_users(c)
            finally:
                c.close()

        if await run_in_threadpool(has_accounts):
            raise HTTPException(status_code=403, detail="Glossbox is already set up; sign in")
        name = await receive_backup(request)
        if await run_in_threadpool(has_accounts):  # someone set it up meanwhile
            raise HTTPException(status_code=403, detail="Glossbox is already set up; sign in")
        result = await run_in_threadpool(run_restore, name)
        log.warning("First-time setup: restored the uploaded backup %s", name)
        return result

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        # Browsers ask for /favicon.ico regardless; a PNG works in all current ones.
        return FileResponse(
            Path(__file__).parent / "static" / "favicon-32.png",
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=604800"},
        )

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/api/v1/stats")
    def stats() -> dict:
        libraries, last_runs = library_stats()
        return {
            "version": __version__,
            "scan_running": scanner.running,
            "scanning": scanner.running_libraries(),
            "progress": scanner.progress(),
            "libraries": libraries,
            "last_scans": last_runs,
        }

    @app.get("/api/v1/items")
    def items(
        library: str | None = None,
        errors_only: bool = False,
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict:
        where, params = [], []
        if library:
            where.append("l.name = ? COLLATE NOCASE")
            params.append(library)
        if errors_only:
            where.append("i.error IS NOT NULL")
        allowed, allowed_params = auth.access_sql("i")
        if allowed:
            where.append(allowed.removeprefix(" AND "))
            params = [*params, *allowed_params]
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = query(
            f"""
            SELECT i.id, l.name AS library, i.rel_path, i.format, i.size, i.title, i.series,
                   i.issue, i.volume, i.year, i.month, i.release_date, i.publisher,
                   i.page_count, i.meta_source, i.error, i.cover_file IS NOT NULL AS has_cover,
                   i.added_at, i.scanned_at
            FROM items i JOIN libraries l ON l.id = i.library_id
            {clause}
            ORDER BY l.name, i.series, i.year, i.month, i.rel_path
            LIMIT ? OFFSET ?
            """,  # noqa: S608 - clause is built from fixed strings only
            (*params, limit, offset),
        )
        return {"items": rows, "limit": limit, "offset": offset}

    @app.get("/api/v1/items/{item_id}/cover")
    def cover(item_id: int) -> FileResponse:
        get_item(item_id)  # 404 unless the signed-in user may see it
        override = art.item_override(settings.art_dir, item_id)
        if override.is_file():
            return FileResponse(
                override, media_type="image/jpeg", headers={"Cache-Control": "no-cache"}
            )
        rows = query("SELECT cover_file FROM items WHERE id = ?", (item_id,))
        if not rows or not rows[0]["cover_file"]:
            raise HTTPException(status_code=404, detail="no cover")
        path = settings.covers_dir / rows[0]["cover_file"]
        if not path.is_file():
            raise HTTPException(status_code=404, detail="cover file missing; rescan to rebuild")
        return FileResponse(path, media_type="image/jpeg")

    @app.post("/api/v1/scan", status_code=202)
    def start_scan(library: str | None = None, mode: str = "normal") -> dict:
        """Scan every library (each on its own thread, at the same time) or one
        library by name.

        mode: normal (new/changed files), full (re-read everything) or
        retry-failed (re-read files that failed last time)."""
        if mode not in SCAN_MODES:
            raise HTTPException(
                status_code=400, detail=f"mode must be one of: {', '.join(SCAN_MODES)}"
            )
        if restore_lock.locked() or scanner.paused:
            raise HTTPException(status_code=409, detail="a restore is running")
        if library is not None and not any(
            lib["name"].lower() == library.lower() for lib in nav_libraries()
        ):
            raise HTTPException(status_code=404, detail="no such library")
        started = scanner.start(only_library=library, mode=mode)
        if started is None:
            raise HTTPException(status_code=409, detail="already scanning")
        return {"status": "started", "libraries": started, "mode": mode}

    return app
