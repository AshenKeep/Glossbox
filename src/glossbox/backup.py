"""Backups of the database (and optionally the cover thumbnails).

A backup is one zip file in GLOSSBOX_BACKUP_DIR (default /backups):

    glossbox-backup-20261204-030000.zip
      glossbox.db      consistent snapshot, taken with SQLite's online backup
                       API, so it is safe while Glossbox is running and scanning
      manifest.json    Glossbox version, schema version, when, item counts
      art/...          pictures you chose: issue covers and folder previews
      covers/...       only if GLOSSBOX_BACKUP_INCLUDE_COVERS=true

Covers are left out by default: a rescan rebuilds them, and they can run to
tens of thousands of files. Accounts, library access and reading progress live
only in the database, which is why the database is the part that matters.

A backup can also be uploaded (Backups page, or the first-time setup page of a
new instance): it is checked with check_backup() and kept in the backup folder
as glossbox-backup-<time>-uploaded.zip before it is restored.

Backups are written under a temporary name and renamed when complete, so a
half-written file (for example if the NAS drops mid-copy) is never mistaken
for a good backup.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from glossbox import __version__, db
from glossbox.config import Settings

log = logging.getLogger(__name__)

PREFIX = "glossbox-backup-"
SUFFIX = ".zip"


class BackupError(Exception):
    pass


@dataclass
class BackupInfo:
    path: Path
    size: int
    created: datetime

    @property
    def name(self) -> str:
        return self.path.name


def backup_dir_ok(settings: Settings) -> bool:
    return settings.backup_dir.is_dir() and os.access(settings.backup_dir, os.W_OK)


def list_backups(settings: Settings) -> list[BackupInfo]:
    folder = settings.backup_dir
    if not folder.is_dir():
        return []
    found = []
    for path in folder.glob(f"{PREFIX}*{SUFFIX}"):
        try:
            st = path.stat()
        except OSError:
            continue
        found.append(BackupInfo(path, st.st_size, datetime.fromtimestamp(st.st_mtime, UTC)))
    return sorted(found, key=lambda b: b.name, reverse=True)


def latest_backup(settings: Settings) -> BackupInfo | None:
    backups = list_backups(settings)
    return backups[0] if backups else None


def resolve_backup(settings: Settings, name: str) -> Path:
    """Map a requested backup name to a real file in the backup folder."""
    if (
        not name.startswith(PREFIX)
        or not name.endswith(SUFFIX)
        or "/" in name
        or "\\" in name
        or ".." in name
    ):
        raise BackupError(f"not a Glossbox backup name: {name!r}")
    path = settings.backup_dir / name
    if not path.is_file():
        raise BackupError(f"no backup called {name!r}")
    return path


def _snapshot_db(db_path: Path, target: Path) -> None:
    src = sqlite3.connect(db_path, timeout=30)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def create_backup(settings: Settings) -> BackupInfo:
    """Write a new backup and prune old ones. Raises BackupError on failure."""
    if not settings.db_path.is_file():
        raise BackupError(f"no database at {settings.db_path} yet")
    folder = settings.backup_dir
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"cannot create backup folder {folder}: {exc}") from exc
    if not os.access(folder, os.W_OK):
        raise BackupError(
            f"backup folder {folder} is not writable by this user (uid {os.getuid()})"
        )

    clock = time.monotonic()
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")  # local time (TZ)
    final = folder / f"{PREFIX}{stamp}{SUFFIX}"
    partial = folder / f".{final.name}.partial"

    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "glossbox.db"
        try:
            _snapshot_db(settings.db_path, snapshot)
        except sqlite3.Error as exc:
            raise BackupError(f"could not snapshot the database: {exc}") from exc

        conn = sqlite3.connect(snapshot)
        try:
            counts = {
                "libraries": conn.execute("SELECT COUNT(*) FROM libraries").fetchone()[0],
                "items": conn.execute("SELECT COUNT(*) FROM items").fetchone()[0],
                "users": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            }
            schema = int(conn.execute("PRAGMA user_version").fetchone()[0])
        finally:
            conn.close()

        manifest = {
            "app": "glossbox",
            "glossbox_version": __version__,
            "schema_version": schema,
            "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "created_local": datetime.now().astimezone().isoformat(timespec="seconds"),
            "includes_covers": settings.backup_include_covers,
            "counts": counts,
        }

        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("manifest.json", json.dumps(manifest, indent=2))
                zf.write(snapshot, "glossbox.db")
                if settings.art_dir.is_dir():
                    for pic in settings.art_dir.rglob("*.jpg"):
                        zf.write(
                            pic,
                            "art/" + pic.relative_to(settings.art_dir).as_posix(),
                            compress_type=zipfile.ZIP_STORED,
                        )
                if settings.backup_include_covers and settings.covers_dir.is_dir():
                    for cover in settings.covers_dir.rglob("*.jpg"):
                        # JPEGs are already compressed; store them as-is.
                        zf.write(
                            cover,
                            "covers/" + cover.relative_to(settings.covers_dir).as_posix(),
                            compress_type=zipfile.ZIP_STORED,
                        )
            partial.replace(final)
        except OSError as exc:
            partial.unlink(missing_ok=True)
            raise BackupError(f"could not write {final}: {exc}") from exc

    info = BackupInfo(final, final.stat().st_size, datetime.now(UTC))
    removed = prune_backups(settings)
    log.info(
        "Backup written: %s (%s, %s items%s, %.1fs)%s",
        final.name,
        _size(info.size),
        f"{counts['items']:,}",
        ", with covers" if settings.backup_include_covers else "",
        time.monotonic() - clock,
        f"; removed {removed} old backup(s)" if removed else "",
    )
    return info


def prune_backups(settings: Settings) -> int:
    """Keep the newest GLOSSBOX_BACKUP_KEEP backups; delete the rest."""
    removed = 0
    for old in list_backups(settings)[settings.backup_keep :]:
        try:
            old.path.unlink()
            removed += 1
        except OSError as exc:
            log.warning("Could not delete old backup %s: %s", old.name, exc)
    # Leftover partial files from an interrupted backup.
    for partial in settings.backup_dir.glob(f".{PREFIX}*{SUFFIX}.partial"):
        try:
            if time.time() - partial.stat().st_mtime > 3600:
                partial.unlink()
        except OSError:
            pass
    return removed


MAX_UPLOAD = 4 * 1024**3  # 4 GB: plenty for a database with cover thumbnails
_MEMBER_FOLDERS = ("covers/", "art/")


def check_backup(path: Path, label: str = "") -> dict:
    """Check a zip is a Glossbox backup this version can restore; return its
    manifest. Raises BackupError with a plain reason otherwise."""
    label = label or path.name
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BackupError(f"{label} is not a valid zip: {exc}") from exc
    with zf:
        names = set(zf.namelist())
        if "glossbox.db" not in names or "manifest.json" not in names:
            raise BackupError(f"{label} is not a Glossbox backup (missing glossbox.db or manifest)")
        strays = [
            n
            for n in names
            if n not in ("glossbox.db", "manifest.json") and not n.startswith(_MEMBER_FOLDERS)
        ]
        if strays:
            raise BackupError(f"{label} has files a Glossbox backup doesn't: {strays[0]!r}")
        try:
            manifest = json.loads(zf.read("manifest.json"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BackupError(f"{label} has an unreadable manifest: {exc}") from exc
        if manifest.get("schema_version", 0) > len(db.MIGRATIONS):
            raise BackupError(
                f"{label} was made by a newer Glossbox (schema "
                f"v{manifest.get('schema_version')}); upgrade Glossbox before restoring it"
            )
        if zf.testzip() is not None:
            raise BackupError(f"{label} is damaged (CRC check failed)")
        with zf.open("glossbox.db") as head:
            if head.read(16) != b"SQLite format 3\x00":
                raise BackupError(f"{label} doesn't hold a database")
    return manifest


def upload_target(settings: Settings) -> Path:
    """A temporary file in the backup folder for an upload to be written to."""
    if not backup_dir_ok(settings):
        raise BackupError(f"the backup folder {settings.backup_dir} is missing or not writable")
    fd, tmp_name = tempfile.mkstemp(prefix=".upload-", suffix=".tmp", dir=settings.backup_dir)
    os.close(fd)
    return Path(tmp_name)


def adopt_upload(settings: Settings, tmp: Path) -> str:
    """Check an uploaded file (written to `tmp` by the caller) and keep it as
    glossbox-backup-<time>-uploaded.zip; return that name. The file is
    deleted if it isn't a Glossbox backup this version can restore."""
    try:
        size = tmp.stat().st_size
        if size == 0:
            raise BackupError("the uploaded file is empty")
        if size > MAX_UPLOAD:
            raise BackupError("the file is larger than 4 GB")
        check_backup(tmp, "The uploaded file")
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        name = f"{PREFIX}{stamp}-uploaded{SUFFIX}"
        tmp.replace(settings.backup_dir / name)
    finally:
        tmp.unlink(missing_ok=True)
    log.info("Backup uploaded: %s (%s)", name, _size(size))
    return name


def restore_backup(settings: Settings, name: str) -> Path:
    """Restore a backup into the config folder. Glossbox must not be running.

    The current database is kept as glossbox.db.before-restore-<time> rather
    than deleted. Returns the path of that kept copy (or the db path if there
    was no database before).
    """
    path = resolve_backup(settings, name)
    manifest = check_backup(path)
    with zipfile.ZipFile(path) as zf:
        settings.config_dir.mkdir(parents=True, exist_ok=True)
        kept = settings.db_path
        if settings.db_path.exists():
            stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
            kept = settings.db_path.with_name(f"glossbox.db.before-restore-{stamp}")
            settings.db_path.replace(kept)
        for extra in ("glossbox.db-wal", "glossbox.db-shm"):
            (settings.config_dir / extra).unlink(missing_ok=True)

        with zf.open("glossbox.db") as src, settings.db_path.open("wb") as dst:
            shutil.copyfileobj(src, dst)

        for folder, base in (("covers", settings.covers_dir), ("art", settings.art_dir)):
            for member in zf.namelist():
                if not member.startswith(folder + "/") or member.endswith("/"):
                    continue
                rel = Path(member).relative_to(folder)
                if ".." in rel.parts or rel.is_absolute():
                    continue
                target = base / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)

    log.info("Restored %s (made by Glossbox %s)", name, manifest.get("glossbox_version"))
    return kept


def _size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


class BackupRunner:
    """Runs backups one at a time, on demand or on a schedule."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self.last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._lock.locked()

    def run(self) -> BackupInfo | None:
        """Make a backup now. Returns None if one is already running or it failed."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            info = create_backup(self.settings)
            self.last_error = None
            return info
        except BackupError as exc:
            self.last_error = str(exc)
            log.error("Backup failed: %s", exc)
            return None
        finally:
            self._lock.release()

    def due(self) -> bool:
        hours = self.settings.backup_interval_hours
        if hours <= 0 or not self.settings.db_path.is_file():
            return False
        latest = latest_backup(self.settings)
        if latest is None:
            return True
        age = (datetime.now(UTC) - latest.created).total_seconds()
        return age >= hours * 3600
