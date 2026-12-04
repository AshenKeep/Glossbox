"""Web app.

Step 1 exposes a status page at "/", a health check and a small read-only
JSON API so you can see what the scanner found. There is NO LOGIN yet: run it
on a trusted test network only. Login, the admin pages and OPDS arrive in the
next steps.

Glossbox serves plain HTTP. HTTPS is the job of a reverse proxy in front of it
(for example Pangolin or Traefik).
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from glossbox import __version__, backup, backuppages, db, logpages, statuspage
from glossbox.backup import BackupRunner
from glossbox.config import Settings
from glossbox.scanner import SCAN_MODES, Scanner

log = logging.getLogger(__name__)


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
    scheduler = Scheduler(settings, scanner, backups)
    restore_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_scheduler:
            scheduler.start()
        yield
        scheduler.stop()

    app = FastAPI(title="Glossbox", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.scanner = scanner
    app.state.backups = backups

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
                "<p><span class='st st-failed'>Backups cannot be written</span> "
                "Check the backups mount. <a href='/backups'>Details</a></p>"
            )
        if backups.last_error:
            return (
                "<p><span class='st st-failed'>Last backup failed</span> "
                f"{escape(backups.last_error)} <a href='/backups'>Details</a></p>"
            )
        latest = backup.latest_backup(settings)
        if latest is None:
            return "<p class=muted>No backups yet. <a href='/backups'>Backups</a></p>"
        hours = (datetime.now(UTC) - latest.created).total_seconds() / 3600
        age = f"{hours * 60:.0f} minutes" if hours < 1 else f"{hours:.0f} hours"
        stale = settings.backup_interval_hours and hours > settings.backup_interval_hours * 2
        badge = "<span class='st st-warning'>overdue</span> " if stale else ""
        return f"<p class=muted>{badge}Last backup {age} ago. <a href='/backups'>Backups</a></p>"

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> HTMLResponse:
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
            SELECT l.name AS library, i.rel_path, i.error, i.size
            FROM items i JOIN libraries l ON l.id = i.library_id
            WHERE i.error IS NOT NULL ORDER BY l.name, i.rel_path LIMIT 200
            """
        )
        page = statuspage.render(
            version=__version__,
            scan_running=scanner.running,
            scanning_library=scanner.current,
            libraries=libraries,
            last_scans=last_runs,
            recent=recent,
            errors=errors,
            backup_note=backup_note(),
        )
        return HTMLResponse(page)

    def file_logging_ok() -> bool:
        return settings.log_dir.is_dir() and os.access(settings.log_dir, os.W_OK)

    @app.get("/logs", response_class=HTMLResponse, include_in_schema=False)
    def logs_index() -> HTMLResponse:
        return HTMLResponse(logpages.render_index(settings.log_dir, __version__, file_logging_ok()))

    @app.get("/logs/view", response_class=HTMLResponse, include_in_schema=False)
    def logs_view(file: str, lines: int = 2000, problems: bool = False) -> HTMLResponse:
        lines = lines if lines in logpages.TAIL_CHOICES else 2000
        try:
            page = logpages.render_view(settings.log_dir, file, __version__, lines, problems)
        except logpages.LogNotFound:
            raise HTTPException(status_code=404, detail="log file not found") from None
        return HTMLResponse(page)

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
        return HTMLResponse(
            backuppages.render_index(
                settings,
                __version__,
                backup.list_backups(settings),
                backup.backup_dir_ok(settings),
                backups.running or restore_lock.locked(),
                backups.last_error,
            )
        )

    @app.get("/backups/restore", response_class=HTMLResponse, include_in_schema=False)
    def backups_restore_page(file: str) -> HTMLResponse:
        try:
            return HTMLResponse(backuppages.render_restore(settings, __version__, file))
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

    @app.post("/api/v1/backups/restore")
    def backup_restore(body: RestoreRequest) -> dict:
        name = body.file
        if body.confirm != "RESTORE":
            raise HTTPException(status_code=400, detail='confirm must be "RESTORE"')
        try:
            backup.resolve_backup(settings, name)
        except backup.BackupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if not restore_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="a restore is already in progress")
        # Pause scans and backups for the duration.
        if not scanner._lock.acquire(blocking=False):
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
            finally:
                conn.close()
            log.warning("Restored backup %s (previous database kept as %s)", name, kept.name)
            return {"restored": name, "safety_backup": safety.name, "previous_db": kept.name}
        finally:
            scanner._lock.release()
            restore_lock.release()

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/api/v1/stats")
    def stats() -> dict:
        libraries, last_runs = library_stats()
        return {
            "version": __version__,
            "scan_running": scanner.running,
            "scanning_library": scanner.current,
            "scan_mode": scanner.current_mode,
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
        rows = query("SELECT cover_file FROM items WHERE id = ?", (item_id,))
        if not rows or not rows[0]["cover_file"]:
            raise HTTPException(status_code=404, detail="no cover")
        path = settings.covers_dir / rows[0]["cover_file"]
        if not path.is_file():
            raise HTTPException(status_code=404, detail="cover file missing; rescan to rebuild")
        return FileResponse(path, media_type="image/jpeg")

    @app.post("/api/v1/scan", status_code=202)
    def start_scan(library: str | None = None, mode: str = "normal") -> dict:
        """mode: normal (new/changed files), full (re-read everything) or
        retry-failed (re-read files that failed last time)."""
        if mode not in SCAN_MODES:
            raise HTTPException(
                status_code=400, detail=f"mode must be one of: {', '.join(SCAN_MODES)}"
            )
        if scanner.running or restore_lock.locked():
            raise HTTPException(status_code=409, detail="a scan or restore is already running")
        threading.Thread(
            target=scanner.scan_all,
            kwargs={"only_library": library, "mode": mode},
            daemon=True,
        ).start()
        return {"status": "started", "library": library, "mode": mode}

    return app
