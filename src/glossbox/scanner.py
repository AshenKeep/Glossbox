"""Library scanner. Read-only: it never changes, moves or deletes your files.

For each library it walks the folder tree, and for every supported file:
  * skips it if size and modified time are unchanged since the last scan,
  * otherwise reads metadata + cover and updates the index.
Files that have disappeared are removed from the index (never from disk).
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from glossbox import db
from glossbox.config import Settings
from glossbox.covers import delete_cover, save_cover
from glossbox.explain import explain
from glossbox.formats import FormatError, ItemMeta, format_for, read_file
from glossbox.formats.base import parse_comicinfo
from glossbox.metadata import store as meta_store
from glossbox.pathhints import hints_from_path
from glossbox.reports import prune_reports, write_report

log = logging.getLogger(__name__)

SCAN_MODES = ("normal", "full", "retry-failed")
PROGRESS_LOG_SECONDS = 120  # write a progress line to the log this often
MODE_LABELS = {"normal": "Scan", "full": "Full rescan", "retry-failed": "Retry failed files"}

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
    mode: str = "normal"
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
    # (relative path, warning) for files read successfully but needing attention
    warnings: list[tuple[str, str]] = field(default_factory=list)
    removed_paths: list[str] = field(default_factory=list)
    added_paths: list[str] = field(default_factory=list)
    moved: int = 0
    moved_paths: list[tuple[str, str]] = field(default_factory=list)
    # Library-wide state after the scan (not only the files read this time):
    # items, unreadable [(rel, error, size)], warnings [(rel, warning)].
    totals: dict = field(default_factory=dict)
    # Items added by this scan (read without error), for automatic matching.
    new_ids: list[int] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(
            self.added or self.updated or self.removed or self.moved or self.errors or self.warnings
        )


# Bump when the scanner starts storing new metadata.
# v2: a normal scan re-read, once, files with ComicInfo or PDF info inside.
# v3: issue numbers from comic-style file names ("Saga 001 (2012)"); filled in
#     from the name alone for files already indexed, without reading them.
# v4: series names from folders lose ordering numbers ("01. Batman" -> "Batman")
#     and "Annual" subfolders become "<series> Annual"; also from the name alone.
# v5: "Title - 2012-05" and "Title - May 2012" names: the first part is the
#     title, not an issue number; month names read. Also from the name alone.
# v6: folder names lose years, volumes, issue ranges and zero-padded ordering
#     numbers ("01 Smallville - Season 11 01-69 (2012-2013)" -> "Smallville -
#     Season 11", year 2012); "Name #1 - Subtitle" is a comic issue, not issue
#     "Name #1". Also from the name alone.
# v7: "<series> - Trades" / "(Collection)" folders name the series without
#     that suffix ("The Boys - Trades" -> "The Boys"). Also from the name alone.
META_VERSION = 7

# Move detection: fingerprints of files indexed before 0.2.4 are filled in a
# few at a time on normal scans (each needs a small read of the file).
FINGERPRINT_BACKFILL = 1000
FINGERPRINT_BYTES = 16 * 1024
EMBEDDED_ONLY = ("imprint", "age_rating", "language", "book_format")


def needs_refresh(existing: sqlite3.Row) -> bool:
    """True if an unchanged file must be read again to fill in newer fields."""
    source = existing["meta_source"] or ""
    return (existing["meta_version"] or 1) < 2 and ("comicinfo" in source or "pdf-info" in source)


def needs_name_refresh(existing: sqlite3.Row) -> bool:
    """True if only the file name needs looking at again (no file read)."""
    return (existing["meta_version"] or 1) < META_VERSION


def refresh_from_name(conn: sqlite3.Connection, existing: sqlite3.Row, rel: str) -> None:
    """Update what the path says, without reading the file. Used once after
    upgrading, for files already in the library. Issue, volume and year are
    only filled where empty; the series is replaced when it came from the
    folders (not from metadata inside the file or a .xml next to it)."""
    hints = hints_from_path(rel)
    source = existing["meta_source"] or ""
    from_path = not any(s in source for s in ("comicinfo", "opf", "sidecar"))
    if from_path:
        # Everything came from the path, so the newer reading of it replaces it.
        conn.execute(
            "UPDATE items SET issue = ?, volume = COALESCE(?, volume), year = COALESCE(?, year), "
            "month = COALESCE(?, month), release_date = COALESCE(?, release_date), "
            "series = COALESCE(?, series), meta_version = ? WHERE id = ?",
            (
                hints.issue,
                hints.volume,
                hints.year,
                hints.month,
                hints.release_date,
                hints.series,
                META_VERSION,
                existing["id"],
            ),
        )
    else:
        conn.execute(
            "UPDATE items SET issue = COALESCE(issue, ?), volume = COALESCE(volume, ?), "
            "year = COALESCE(year, ?), series = COALESCE(series, ?), meta_version = ? WHERE id = ?",
            (hints.issue, hints.volume, hints.year, hints.series, META_VERSION, existing["id"]),
        )
    meta_store.reapply(conn, existing["id"])


def fingerprint(full: Path, size: int) -> str | None:
    """Hash of a file's size, first and last 16 KB: enough to tell files apart
    and recognise one that moved, without reading it all."""
    try:
        with open(full, "rb") as handle:
            head = handle.read(FINGERPRINT_BYTES)
            tail = b""
            if size > FINGERPRINT_BYTES * 2:
                handle.seek(size - FINGERPRINT_BYTES)
                tail = handle.read(FINGERPRINT_BYTES)
    except OSError:
        return None
    digest = hashlib.sha1(usedforsecurity=False)
    digest.update(str(size).encode())
    digest.update(head)
    digest.update(tail)
    return digest.hexdigest()


def find_moves(
    missing: list[sqlite3.Row],
    new_files: list[tuple[Path, str, os.stat_result]],
) -> list[tuple[sqlite3.Row, Path, str, os.stat_result]]:
    """Pair index entries whose file vanished with new files that are the same
    file somewhere else. Size must match; then the fingerprint decides if the
    old entry has one, else the modified time (and the file name if two still
    fit). Anything unclear is left alone (treated as removed + new)."""
    by_size: dict[int, list[sqlite3.Row]] = {}
    for row in missing:
        by_size.setdefault(row["size"], []).append(row)
    used: set[int] = set()
    moves = []
    for full, rel, stat in new_files:
        candidates = [r for r in by_size.get(stat.st_size, []) if r["id"] not in used]
        if not candidates:
            continue
        with_fp = [r for r in candidates if r["fingerprint"]]
        fp = fingerprint(full, stat.st_size) if with_fp else None
        if fp:
            fitting = [r for r in with_fp if r["fingerprint"] == fp]
        else:
            fitting = [
                r
                for r in candidates
                if not r["fingerprint"] and abs(r["mtime"] - stat.st_mtime) < 1
            ]
        if len(fitting) > 1:
            name = PurePosixPath(rel).name
            fitting = [r for r in fitting if PurePosixPath(r["rel_path"]).name == name]
        if len(fitting) == 1:
            used.add(fitting[0]["id"])
            moves.append((fitting[0], full, rel, stat))
    return moves


def merge_meta(embedded: ItemMeta, hints: ItemMeta) -> dict[str, object]:
    """Combine metadata from inside the file with hints from the folder layout.

    Order of trust: ComicInfo/OPF (written on purpose) > folder layout >
    PDF info dictionary (often left as junk by the tool that made the PDF).
    """
    strong = embedded.source in {"comicinfo", "opf", "sidecar"}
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
    for name in EMBEDDED_ONLY:
        merged[name] = getattr(embedded, name)
    merged["meta_source"] = "+".join(sources) or None
    return merged


def read_sidecar(full: Path, embedded: ItemMeta) -> ItemMeta:
    """Use a ComicInfo-style "<name>.xml" next to the file, if there is one.

    Only for files without metadata inside; fills fields the file left empty.
    """
    path = full.with_suffix(".xml")
    try:
        if not path.is_file() or path.stat().st_size > 1_000_000:
            return embedded
        side, _cover = parse_comicinfo(path.read_bytes())
    except OSError:
        return embedded
    if not any(getattr(side, f) for f in META_FIELDS) and not side.extra:
        return embedded
    for name in (*META_FIELDS, *EMBEDDED_ONLY):
        if getattr(side, name) not in (None, ""):
            setattr(embedded, name, getattr(side, name))
    for name, values in side.extra.items():
        embedded.extra[name] = values
    embedded.source = "sidecar"
    return embedded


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
    """Yield (full path, relative POSIX path, stat or OSError) for supported files.

    Each file is stat'ed right after its folder is listed. On a network share
    (CIFS/SMB) the folder listing brings the file details with it and the
    client caches them briefly, so checking straight away is much cheaper
    than listing everything first and coming back to each file later.
    """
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
            try:
                info: os.stat_result | OSError = full.stat()
            except OSError as exc:
                info = exc
            yield full, full.relative_to(root).as_posix(), info


def library_totals(conn: sqlite3.Connection, library_id: int) -> dict:
    """The whole library's state, for the report: not just this scan's files."""
    items = conn.execute(
        "SELECT COUNT(*) FROM items WHERE library_id = ?", (library_id,)
    ).fetchone()[0]
    unreadable = [
        (r["rel_path"], r["error"], r["size"])
        for r in conn.execute(
            "SELECT rel_path, error, size FROM items WHERE library_id = ? AND error IS NOT NULL "
            "ORDER BY rel_path",
            (library_id,),
        )
    ]
    warnings = [
        (r["rel_path"], r["warning"])
        for r in conn.execute(
            "SELECT rel_path, warning FROM items WHERE library_id = ? AND error IS NULL "
            "AND warning IS NOT NULL ORDER BY rel_path",
            (library_id,),
        )
    ]
    return {"items": items, "unreadable": unreadable, "warnings": warnings}


ETA_WINDOW = 180  # seconds of recent progress used for the time-left estimate


class Scanner:
    """Runs scans. Each library scans on its own thread, so several libraries
    can scan at once; the same library never scans twice at the same time.
    A restore pauses everything (see pause/resume)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._guard = threading.Lock()
        self._active: dict[str, dict] = {}  # library name -> progress
        self._paused = False
        # Called with (library id, new item ids) after a library scan.
        self.on_new_items: Callable[[int, list[int]], None] | None = None

    # -- state

    @property
    def running(self) -> bool:
        return bool(self._active)

    def running_libraries(self) -> list[str]:
        return sorted(self._active)

    def pause(self) -> bool:
        """Stop new scans from starting. False (and no pause) if any scan is running."""
        with self._guard:
            if self._active or self._paused:
                return False
            self._paused = True
            return True

    def resume(self) -> None:
        with self._guard:
            self._paused = False

    @property
    def paused(self) -> bool:
        return self._paused

    def _claim(self, names: list[str], mode: str) -> list[str]:
        with self._guard:
            if self._paused:
                return []
            claimed = [n for n in names if n not in self._active]
            now = time.monotonic()
            for n in claimed:
                self._active[n] = {
                    "library": n,
                    "mode": mode,
                    "done": 0,
                    "total": 0,
                    "read": 0,
                    "started": now,
                    "counting": True,
                    "samples": deque([(now, 0)]),
                }
            return claimed

    def _release(self, name: str) -> None:
        with self._guard:
            self._active.pop(name, None)

    # -- progress

    @staticmethod
    def _estimate(p: dict) -> float | None:
        """Seconds left, from how fast the last few minutes went.

        Skipped (unchanged) files take milliseconds and files that need reading
        take much longer, so an average since the start swings about; recent
        speed follows the kind of files being met now.
        """
        done, total = p["done"], p["total"]
        if p.get("counting") or total <= done:
            return None
        samples = p["samples"]
        t0, d0 = samples[0]
        t1, d1 = samples[-1]
        if t1 - t0 < 20 or d1 <= d0:
            elapsed = time.monotonic() - p["started"]
            if done < 20 or elapsed < 10:
                return None
            return elapsed / done * (total - done)
        return (t1 - t0) / (d1 - d0) * (total - done)

    def _tick(self, p: dict, done: int) -> None:
        p["done"] = done
        now = time.monotonic()
        samples = p["samples"]
        if now - samples[-1][0] >= 5:
            samples.append((now, done))
            while len(samples) > 2 and now - samples[0][0] > ETA_WINDOW:
                samples.popleft()

    def progress(self) -> list[dict]:
        """Where each running scan is up to (empty when idle)."""
        out = []
        for p in list(self._active.values()):
            done, total = p["done"], p["total"]
            eta = self._estimate(p)
            out.append(
                {
                    "library": p["library"],
                    "mode": p["mode"],
                    "done": done,
                    "total": total,
                    "read": p["read"],
                    "percent": round(done / total * 100, 1) if total else 0.0,
                    "elapsed_seconds": round(time.monotonic() - p["started"]),
                    "eta_seconds": round(eta) if eta is not None else None,
                    "counting": p.get("counting", False),
                }
            )
        return sorted(out, key=lambda x: x["library"].lower())

    def _log_progress(self, name: str) -> None:
        p = next((x for x in self.progress() if x["library"] == name), None)
        if not p:
            return
        left = f", about {format_duration(p['eta_seconds'])} left" if p["eta_seconds"] else ""
        log.info(
            "%s: %s / %s files (%s%%, %s read)%s",
            p["library"],
            f"{p['done']:,}",
            f"{p['total']:,}",
            p["percent"],
            f"{p['read']:,}",
            left,
        )

    # -- running

    def scan_all(
        self,
        only_library: str | None = None,
        progress: Callable[[str], None] | None = None,
        mode: str = "normal",
    ) -> list[ScanResult] | None:
        """Scan every library (or one by name), each on its own thread, and wait.

        Returns None if nothing could start (all requested libraries already
        scanning, or scans paused for a restore). Libraries already scanning
        are skipped.

        mode:
          normal        new and changed files only (unchanged files are skipped)
          full          re-read every file, as if the index were empty
          retry-failed  re-read only files that failed last time (plus new/changed files)
        """
        libs = self._claim_libraries(only_library, mode)
        if libs is None:
            return None
        return self._run_claimed(libs, mode, progress)

    def start(self, only_library: str | None = None, mode: str = "normal") -> list[str] | None:
        """Mark the libraries as scanning now, then scan them in the background.

        Returns the libraries started, or None if none could start.
        """
        libs = self._claim_libraries(only_library, mode)
        if not libs:
            return None
        threading.Thread(
            target=self._run_claimed, args=(libs, mode, None), name="scan-start", daemon=True
        ).start()
        return [lib["name"] for lib in libs]

    def _claim_libraries(self, only_library: str | None, mode: str) -> list[dict] | None:
        if mode not in SCAN_MODES:
            raise ValueError(f"unknown scan mode {mode!r}; use one of {sorted(SCAN_MODES)}")
        conn = db.connect(self.settings.db_path)
        try:
            rows = [
                dict(r)
                for r in conn.execute("SELECT * FROM libraries ORDER BY name").fetchall()
                if not only_library or r["name"].lower() == only_library.lower()
            ]
        finally:
            conn.close()
        if not rows:
            return [] if only_library is None else None
        claimed = set(self._claim([r["name"] for r in rows], mode))
        if not claimed:
            return None
        for r in rows:
            if r["name"] not in claimed:
                log.info("%s is already being scanned; skipping it", r["name"])
        return [r for r in rows if r["name"] in claimed]

    def _run_claimed(
        self, libs: list[dict], mode: str, progress: Callable[[str], None] | None
    ) -> list[ScanResult]:
        results: dict[str, ScanResult] = {}

        def run(lib: dict) -> None:
            c = db.connect(self.settings.db_path)
            try:
                result = self._scan_library(c, lib, progress, mode)
                results[lib["name"]] = result
                if result.changed or result.status != "ok":
                    write_report(self.settings, result, Path(lib["path"]))
            except Exception:  # noqa: BLE001 - one library must not stop the others
                log.exception("Scan of %s failed", lib["name"])
            finally:
                c.close()
                self._release(lib["name"])

        threads = [
            threading.Thread(target=run, args=(lib,), name=f"scan-{lib['name']}", daemon=True)
            for lib in libs
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        prune_reports(self.settings)
        return [results[r["name"]] for r in libs if r["name"] in results]

    def _scan_library(
        self,
        conn: sqlite3.Connection,
        lib: sqlite3.Row,
        progress: Callable[[str], None] | None,
        mode: str = "normal",
    ) -> ScanResult:
        result = ScanResult(library=lib["name"], started_at=_now(), mode=mode)
        clock = time.monotonic()
        root = Path(lib["path"])
        run_id = conn.execute(
            "INSERT INTO scan_runs (library_id, started_at, mode) VALUES (?, ?, ?)",
            (lib["id"], _now(), mode),
        ).lastrowid
        conn.commit()
        log.info(
            "Scanning library %r at %s%s",
            lib["name"],
            root,
            "" if mode == "normal" else f" ({MODE_LABELS[mode].lower()})",
        )

        if not root.is_dir():
            # Most likely the NAS share is not mounted. Keep the index as-is.
            result.status = "failed"
            result.message = f"library folder {root} does not exist or is not a folder"
            log.error("%s: %s", lib["name"], result.message)
            result.totals = library_totals(conn, lib["id"])
            result.duration_seconds = time.monotonic() - clock
            self._finish_run(conn, run_id, result)
            return result

        known = {
            row["rel_path"]: row
            for row in conn.execute(
                "SELECT id, rel_path, size, mtime, cover_file, error, meta_source, meta_version, "
                "fingerprint FROM items "
                "WHERE library_id = ?",
                (lib["id"],),
            )
        }
        seen: set[str] = set()
        moved_to: set[str] = set()

        # List everything first (checking each file as its folder is listed) so
        # progress can show "x of y".
        p = self._active.get(lib["name"]) or {
            "library": lib["name"],
            "mode": mode,
            "done": 0,
            "total": 0,
            "read": 0,
            "started": time.monotonic(),
            "counting": True,
            "samples": deque([(time.monotonic(), 0)]),
        }
        files = list(iter_library_files(root))
        now = time.monotonic()
        p.update(total=len(files), counting=False, started=now, samples=deque([(now, 0)]))
        next_log = now + PROGRESS_LOG_SECONDS

        # Files that moved or were renamed within the library keep their entry.
        listed = {rel for _full, rel, st in files if not isinstance(st, OSError)}
        missing_rows = [row for rel, row in known.items() if rel not in listed]
        if missing_rows and listed:
            new_files = [
                (full, rel, st)
                for full, rel, st in files
                if rel not in known and not isinstance(st, OSError)
            ]
            for row, _full, rel, _st in find_moves(missing_rows, new_files):
                conn.execute("UPDATE items SET rel_path = ? WHERE id = ?", (rel, row["id"]))
                moved_row = conn.execute(
                    "SELECT id, rel_path, size, mtime, cover_file, error, meta_source, "
                    "meta_version, fingerprint FROM items WHERE id = ?",
                    (row["id"],),
                ).fetchone()
                del known[row["rel_path"]]
                known[rel] = moved_row
                result.moved += 1
                result.moved_paths.append((row["rel_path"], rel))
                moved_to.add(rel)
            conn.commit()
            if result.moved:
                log.info("%s: %s file(s) moved or renamed", lib["name"], f"{result.moved:,}")
        backfill = FINGERPRINT_BACKFILL

        for done, (full, rel, stat) in enumerate(files, start=1):
            self._tick(p, done)
            if time.monotonic() >= next_log:
                self._log_progress(lib["name"])
                next_log = time.monotonic() + PROGRESS_LOG_SECONDS
            seen.add(rel)
            if isinstance(stat, OSError):
                log.warning("Cannot stat %s: %s", full, stat)
                result.errors += 1
                result.failures.append((rel, f"cannot read file information: {stat}", 0))
                continue
            existing = known.get(rel)
            unchanged = (
                existing is not None
                and existing["size"] == stat.st_size
                and abs(existing["mtime"] - stat.st_mtime) < 0.001
            )
            if rel in moved_to:
                # Same file, new place: re-read it so the folder-based details
                # (series, year...) follow the new path. Its entry, cover and
                # online matches stay.
                self._index_file(conn, lib["id"], full, rel, stat, existing, result, moved=True)
                conn.commit()
                p["read"] += 1
                continue
            if unchanged and mode == "normal" and not needs_refresh(existing):
                if needs_name_refresh(existing):
                    refresh_from_name(conn, existing, rel)
                    conn.commit()
                if not existing["fingerprint"] and backfill > 0:
                    backfill -= 1
                    conn.execute(
                        "UPDATE items SET fingerprint = ? WHERE id = ?",
                        (fingerprint(full, stat.st_size), existing["id"]),
                    )
                    if backfill % 100 == 0:
                        conn.commit()
                result.unchanged += 1
                continue
            if unchanged and mode == "retry-failed" and not existing["error"]:
                result.unchanged += 1
                continue

            self._index_file(conn, lib["id"], full, rel, stat, existing, result)
            # Commit each file straight away: the slow part (reading the file)
            # then never happens while this scan holds the database's write
            # lock, so other libraries scanning at the same time aren't blocked.
            conn.commit()
            p["read"] += 1
            if progress:
                progress(rel)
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

        result.totals = library_totals(conn, lib["id"])
        result.duration_seconds = time.monotonic() - clock
        self._finish_run(conn, run_id, result)
        # The very first scan of a library adds everything; that isn't "new
        # files", so it isn't queued (Admin → Metadata can match it on request).
        if result.new_ids and self.on_new_items is not None and known:
            try:
                self.on_new_items(int(lib["id"]), list(result.new_ids))
            except Exception:  # noqa: BLE001 - matching must never break a scan
                log.exception("Could not queue new files for metadata matching")
        log.info(
            "%s finished: %s added, %s updated, %s moved, %s removed, %s unchanged, %s errors (%s)",
            lib["name"],
            f"{result.added:,}",
            f"{result.updated:,}",
            f"{result.moved:,}",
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
        moved: bool = False,
    ) -> None:
        hints = hints_from_path(rel)
        error = None
        try:
            embedded = read_file(full, self.settings.cover_width)
        except FormatError as exc:
            embedded, error = ItemMeta(), str(exc)
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the scan
            log.exception("Unexpected error reading %s", full)
            embedded, error = ItemMeta(), f"unexpected error: {exc}"

        if not error and embedded.source not in ("comicinfo", "opf"):
            embedded = read_sidecar(full, embedded)
        fields = merge_meta(embedded, hints)
        values = {
            **fields,
            "library_id": library_id,
            "rel_path": rel,
            "format": embedded.format or format_for(full),
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "error": error,
            "warning": embedded.warning,
            "meta_version": META_VERSION,
            "scanned_at": _now(),
            "fingerprint": fingerprint(full, stat.st_size),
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
        if cover_file is None and (self.settings.art_dir / "items" / f"{item_id}.jpg").is_file():
            cover_file = "override"  # no cover inside, but one was chosen for it
        conn.execute("UPDATE items SET cover_file = ? WHERE id = ?", (cover_file, item_id))
        conn.execute("DELETE FROM item_meta WHERE item_id = ?", (item_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO item_meta (item_id, field, value) VALUES (?, ?, ?)",
            [(item_id, name, v) for name, values in embedded.extra.items() for v in values],
        )
        # Online details chosen earlier go back on top of what the file says.
        meta_store.reapply(conn, item_id)

        if embedded.warning and not error:
            result.warnings.append((rel, embedded.warning))
            log.warning("Read %s with a warning - %s", rel, embedded.warning)
        if error:
            result.errors += 1
            result.failures.append((rel, error, stat.st_size))
            log.warning("Could not read %s - %s", rel, explain(error))
        if moved:
            pass  # counted when the move was found
        elif existing is None:
            result.added += 1
            result.added_paths.append(rel)
            if not error:
                result.new_ids.append(item_id)
        else:
            result.updated += 1

    def reindex_item(self, item_id: int) -> bool:
        """Re-read one file now (used after removing online details)."""
        conn = db.connect(self.settings.db_path)
        try:
            row = conn.execute(
                "SELECT i.*, l.path AS lib_path FROM items i "
                "JOIN libraries l ON l.id = i.library_id WHERE i.id = ?",
                (item_id,),
            ).fetchone()
            if row is None:
                return False
            full = Path(row["lib_path"]) / row["rel_path"]
            try:
                stat = full.stat()
            except OSError:
                return False
            result = ScanResult(library="")
            self._index_file(conn, row["library_id"], full, row["rel_path"], stat, row, result)
            conn.commit()
            return True
        finally:
            conn.close()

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
