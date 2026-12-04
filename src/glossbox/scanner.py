"""Library scanner. Read-only: it never changes, moves or deletes your files.

For each library it walks the folder tree, and for every supported file:
  * skips it if size and modified time are unchanged since the last scan,
  * otherwise reads metadata + cover and updates the index.
Files that have disappeared are removed from the index (never from disk).
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from glossbox import db
from glossbox.config import Settings
from glossbox.covers import delete_cover, save_cover
from glossbox.explain import explain
from glossbox.formats import FormatError, ItemMeta, format_for, read_file
from glossbox.pathhints import hints_from_path
from glossbox.reports import prune_reports, write_report

log = logging.getLogger(__name__)

# Folders that NAS systems and OSes create, never library content.
SKIP_DIRS = {"@eadir", "#recycle", "#snapshot", "@recycle", "$recycle.bin", "lost+found"}

META_FIELDS = (
    "title",
    "series",
    "issue",
    "volume",
    "year",
    "month",
    "release_date",
    "publisher",
    "summary",
    "page_count",
)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class ScanResult:
    library: str
    added: int = 0
    updated: int = 0
    removed: int = 0
    unchanged: int = 0
    errors: int = 0
    status: str = "ok"
    message: str | None = None
    started_at: str = ""
    duration_seconds: float = 0.0
    # (relative path, technical error, size in bytes) for files that failed to read
    failures: list[tuple[str, str, int]] = field(default_factory=list)
    removed_paths: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.removed or self.errors)


def merge_meta(embedded: ItemMeta, hints: ItemMeta) -> dict[str, object]:
    """Combine metadata from inside the file with hints from the folder layout.

    Order of trust: ComicInfo/OPF (written on purpose) > folder layout >
    PDF info dictionary (often left as junk by the tool that made the PDF).
    """
    strong = embedded.source in {"comicinfo", "opf"}
    merged: dict[str, object] = {}
    sources: list[str] = []
    for name in META_FIELDS:
        emb = getattr(embedded, name)
        hint = getattr(hints, name)
        if strong:
            value = emb if emb not in (None, "") else hint
        else:
            value = hint if hint not in (None, "") else emb
        merged[name] = value
    if embedded.source:
        sources.append(embedded.source)
    if any(getattr(hints, f) for f in META_FIELDS):
        sources.append("path")
    merged["meta_source"] = "+".join(sources) or None
    return merged


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, secs = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def iter_library_files(root: Path):
    """Yield supported files under root, relative paths in POSIX form."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIRS
        )
        for filename in sorted(filenames):
            if filename.startswith("."):
                continue
            full = Path(dirpath) / filename
            if format_for(full) is None:
                continue
            yield full, full.relative_to(root).as_posix()


class Scanner:
    """Runs scans. Only one scan runs at a time."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self.current: str | None = None

    @property
    def running(self) -> bool:
        return self._lock.locked()

    def scan_all(
        self, only_library: str | None = None, progress: Callable[[str], None] | None = None
    ) -> list[ScanResult] | None:
        """Scan every library (or one by name). Returns None if a scan is already running."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            conn = db.connect(self.settings.db_path)
            try:
                rows = conn.execute("SELECT * FROM libraries ORDER BY name").fetchall()
                results = []
                for lib in rows:
                    if only_library and lib["name"].lower() != only_library.lower():
                        continue
                    self.current = lib["name"]
                    result = self._scan_library(conn, lib, progress)
                    results.append(result)
                    if result.changed or result.status != "ok":
                        write_report(self.settings, result, Path(lib["path"]))
                prune_reports(self.settings)
                return results
            finally:
                self.current = None
                conn.close()
        finally:
            self._lock.release()

    def _scan_library(
        self,
        conn: sqlite3.Connection,
        lib: sqlite3.Row,
        progress: Callable[[str], None] | None,
    ) -> ScanResult:
        result = ScanResult(library=lib["name"], started_at=_now())
        clock = time.monotonic()
        root = Path(lib["path"])
        run_id = conn.execute(
            "INSERT INTO scan_runs (library_id, started_at) VALUES (?, ?)",
            (lib["id"], _now()),
        ).lastrowid
        conn.commit()
        log.info("Scanning library %r at %s", lib["name"], root)

        if not root.is_dir():
            # Most likely the NAS share is not mounted. Keep the index as-is.
            result.status = "failed"
            result.message = f"library folder {root} does not exist or is not a folder"
            log.error("%s: %s", lib["name"], result.message)
            result.duration_seconds = time.monotonic() - clock
            self._finish_run(conn, run_id, result)
            return result

        known = {
            row["rel_path"]: row
            for row in conn.execute(
                "SELECT id, rel_path, size, mtime, cover_file FROM items WHERE library_id = ?",
                (lib["id"],),
            )
        }
        seen: set[str] = set()
        batch = 0

        for full, rel in iter_library_files(root):
            seen.add(rel)
            try:
                stat = full.stat()
            except OSError as exc:
                log.warning("Cannot stat %s: %s", full, exc)
                result.errors += 1
                result.failures.append((rel, f"cannot read file information: {exc}", 0))
                continue
            existing = known.get(rel)
            if (
                existing
                and existing["size"] == stat.st_size
                and abs(existing["mtime"] - stat.st_mtime) < 0.001
            ):
                result.unchanged += 1
                continue

            self._index_file(conn, lib["id"], full, rel, stat, existing, result)
            if progress:
                progress(rel)
            batch += 1
            if batch >= 50:
                conn.commit()
                batch = 0
        conn.commit()

        missing = [rel for rel in known if rel not in seen]
        if missing and not seen:
            # An empty folder where we used to have files usually means an
            # unmounted or empty share. Do not wipe the index.
            result.status = "warning"
            result.message = (
                f"found no files but the index has {len(known)}; "
                "not removing anything (is the share mounted?)"
            )
            log.warning("%s: %s", lib["name"], result.message)
        else:
            for rel in missing:
                row = known[rel]
                delete_cover(self.settings.covers_dir, row["cover_file"])
                conn.execute("DELETE FROM items WHERE id = ?", (row["id"],))
                result.removed += 1
                result.removed_paths.append(rel)
            conn.commit()

        result.duration_seconds = time.monotonic() - clock
        self._finish_run(conn, run_id, result)
        log.info(
            "%s finished: %s added, %s updated, %s removed, %s unchanged, %s errors (%s)",
            lib["name"],
            f"{result.added:,}",
            f"{result.updated:,}",
            f"{result.removed:,}",
            f"{result.unchanged:,}",
            f"{result.errors:,}",
            format_duration(result.duration_seconds),
        )
        return result

    def _index_file(
        self,
        conn: sqlite3.Connection,
        library_id: int,
        full: Path,
        rel: str,
        stat: os.stat_result,
        existing: sqlite3.Row | None,
        result: ScanResult,
    ) -> None:
        fmt = format_for(full)
        hints = hints_from_path(rel)
        error = None
        try:
            embedded = read_file(full, self.settings.cover_width)
        except FormatError as exc:
            embedded, error = ItemMeta(), str(exc)
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the scan
            log.exception("Unexpected error reading %s", full)
            embedded, error = ItemMeta(), f"unexpected error: {exc}"

        fields = merge_meta(embedded, hints)
        values = {
            **fields,
            "library_id": library_id,
            "rel_path": rel,
            "format": fmt,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "error": error,
            "scanned_at": _now(),
        }
        columns = list(values)
        placeholders = ", ".join("?" for _ in columns)
        key_columns = {"library_id", "rel_path"}
        updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c not in key_columns)
        conn.execute(
            f"INSERT INTO items ({', '.join(columns)}) VALUES ({placeholders}) "  # noqa: S608
            f"ON CONFLICT (library_id, rel_path) DO UPDATE SET {updates}",
            [values[c] for c in columns],
        )
        item_id = conn.execute(
            "SELECT id FROM items WHERE library_id = ? AND rel_path = ?", (library_id, rel)
        ).fetchone()["id"]

        cover_file = None
        if embedded.cover is not None:
            try:
                cover_file = save_cover(
                    self.settings.covers_dir, item_id, embedded.cover, self.settings.cover_width
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not save cover for %s: %s", full, exc)
        elif existing is not None:
            delete_cover(self.settings.covers_dir, existing["cover_file"])
        conn.execute("UPDATE items SET cover_file = ? WHERE id = ?", (cover_file, item_id))

        if error:
            result.errors += 1
            result.failures.append((rel, error, stat.st_size))
            log.warning("Could not read %s - %s", rel, explain(error))
        if existing is None:
            result.added += 1
        else:
            result.updated += 1

    @staticmethod
    def _finish_run(conn: sqlite3.Connection, run_id: int, result: ScanResult) -> None:
        conn.execute(
            """
            UPDATE scan_runs SET finished_at = ?, added = ?, updated = ?, removed = ?,
                unchanged = ?, errors = ?, status = ?
            WHERE id = ?
            """,
            (
                _now(),
                result.added,
                result.updated,
                result.removed,
                result.unchanged,
                result.errors,
                result.status,
                run_id,
            ),
        )
        conn.commit()
