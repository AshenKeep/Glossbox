"""Online metadata: searching, applying, undoing, and the background matcher.

Auto-matching only applies a match when it is certain (see base.certain).
Everything else goes to the review list on Admin → Metadata.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from glossbox import db
from glossbox.metadata import covers, covertext, sidecar, store
from glossbox.metadata.base import (
    Candidate,
    Query,
    Record,
    SeriesCandidate,
    Source,
    certain,
    norm_issue,
    rank,
)
from glossbox.metadata.comics import GCD, ComicVine, Metron
from glossbox.metadata.http import RateLimited, SourceError
from glossbox.metadata.magazines import GoogleBooks, InternetArchive, Wikidata

log = logging.getLogger("glossbox.metadata")

SOURCE_CLASSES: tuple[type[Source], ...] = (
    Metron,
    ComicVine,
    GCD,
    Wikidata,
    InternetArchive,
    GoogleBooks,
)
# Order sources are tried in when auto-matching, per library kind.
AUTO_ORDER = {
    "comic": ("metron", "comicvine", "gcd"),
    "magazine": ("internetarchive", "googlebooks"),
    "book": ("googlebooks",),
}
MAX_REVIEW_CANDIDATES = 8
MIN_REVIEW_SCORE = 50  # weaker results aren't worth showing in the review list
ACTIVITY_SIZE = 40  # entries kept for the "recent activity" list


def _iso(seconds_from_now: float = 0.0) -> str:
    when = datetime.now(UTC) + timedelta(seconds=seconds_from_now)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def query_for(item: dict) -> Query:
    return Query(
        series=item.get("series") or "",
        issue=item.get("issue") or "",
        year=item.get("year"),
        month=item.get("month"),
        title=item.get("title") or "",
        publisher=item.get("publisher") or "",
        kind=item.get("lib_kind") or item.get("kind") or "",
    )


class Metadata:
    def __init__(
        self,
        settings,
        reindex: Callable[[int], None] | None = None,
        is_paused: Callable[[], bool] | None = None,
    ):
        self.settings = settings
        self.reindex = reindex
        if os.environ.get("GLOSSBOX_METRON_USERNAME") or os.environ.get("GLOSSBOX_METRON_PASSWORD"):
            log.warning(
                "GLOSSBOX_METRON_USERNAME/PASSWORD are no longer used: Metron now signs in "
                "with GLOSSBOX_METRON_API_TOKEN (metron.cloud → your profile → API Tokens)"
            )
        self.is_paused = is_paused or (lambda: False)
        enabled = set(settings.metadata_sources)
        self.all: dict[str, Source] = {cls.name: cls(settings) for cls in SOURCE_CLASSES}
        self.sources: dict[str, Source] = {n: s for n, s in self.all.items() if n in enabled}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._series_cache: dict[tuple[str, str], dict[str, str]] = {}
        self.state: dict = {
            "status": "idle",
            "current": None,
            "source": None,
            "waiting_until": None,
            "error": None,
        }
        self.activity: deque = deque(maxlen=ACTIVITY_SIZE)
        self._summary = {"review": 0, "none": 0, "error": 0, "since": time.monotonic()}
        self._errors_logged: dict[str, float] = {}
        self.run: dict = self._new_run()

    # -- sources --------------------------------------------------------------

    def get(self, name: str) -> Source:
        source = self.sources.get(name)
        if source is None:
            raise SourceError(f"{name} is not switched on (GLOSSBOX_METADATA_SOURCES)")
        return source

    def for_kind(self, kind: str, *, issue_level: bool | None = None) -> list[Source]:
        out = [s for s in self.sources.values() if kind in s.kinds and s.ready]
        if issue_level is not None:
            out = [s for s in out if s.issue_level == issue_level]
        return out

    def series_sources(self, kind: str) -> list[Source]:
        """Sources that can look up a whole series / title."""
        return [s for s in self.for_kind(kind) if type(s).search_series is not Source.search_series]

    # -- searching ------------------------------------------------------------

    def search(
        self,
        kind: str,
        query: Query,
        names: list[str] | None = None,
        cover: Path | None = None,
    ) -> tuple[dict[str, list[Candidate]], dict[str, str]]:
        """Search the sites. With `cover` (the file's own cover), the best few
        results' covers are compared with it and their scores adjusted."""
        results: dict[str, list[Candidate]] = {}
        errors: dict[str, str] = {}
        query.kind = query.kind or kind
        for source in self.for_kind(kind):
            if names and source.name not in names:
                continue
            try:
                ranked = rank(query, source.search(query))
                if cover is not None and covers.compare(cover, ranked, limit=5):
                    ranked = rank(query, ranked)
                results[source.name] = ranked[:15]
            except SourceError as exc:
                errors[source.name] = str(exc)
                self._log_site_error(str(exc))
            except Exception as exc:  # noqa: BLE001 - one source must not break the page
                log.exception("%s search failed", source.label)
                errors[source.name] = f"unexpected error: {exc}"
        return results, errors

    def search_series(
        self, kind: str, name: str, year: int | None, names: list[str] | None = None
    ) -> tuple[dict[str, list[SeriesCandidate]], dict[str, str]]:
        from glossbox.metadata.base import similarity

        results: dict[str, list[SeriesCandidate]] = {}
        errors: dict[str, str] = {}
        for source in self.series_sources(kind):
            if names and source.name not in names:
                continue
            try:
                found = source.search_series(name, year)
                for s in found:
                    s.score = round(100 * similarity(name, s.name))
                    if year and s.year_began:
                        s.score -= min(30, 3 * abs(s.year_began - year))
                results[source.name] = sorted(found, key=lambda s: s.score, reverse=True)[:15]
            except SourceError as exc:
                errors[source.name] = str(exc)
                self._log_site_error(str(exc))
            except Exception as exc:  # noqa: BLE001
                log.exception("%s series search failed", source.label)
                errors[source.name] = f"unexpected error: {exc}"
        return results, errors

    # -- applying -------------------------------------------------------------

    def _conn(self):
        return db.connect(self.settings.db_path)

    def apply(
        self, item_id: int, source_name: str, source_id: str, method: str = "manual", score=None
    ) -> list[int]:
        """Fetch a record and apply it. Title-level records go on every issue
        of the same title in the library. Returns the item ids changed."""
        source = self.get(source_name)
        record = (
            source.series_record(source_id) if not source.issue_level else source.fetch(source_id)
        )
        conn = self._conn()
        try:
            item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if item is None:
                raise SourceError("that issue is no longer in the library")
            if source.issue_level:
                targets = [item_id]
            else:
                targets = self._title_items(conn, item["library_id"], item["series"]) or [item_id]
                method = "series"
            store.save(conn, targets, record, method, score)
            conn.commit()
        finally:
            conn.close()
        self.write_sidecars(targets)
        log.info("Applied %s %s to %d issue(s) (%s)", source.label, source_id, len(targets), method)
        return targets

    def apply_title(self, library_id: int, series: str, source_name: str, source_id: str) -> int:
        """Apply a title-level record (Wikidata) to every issue of a title."""
        source = self.get(source_name)
        record = source.series_record(source_id)
        conn = self._conn()
        try:
            targets = self._title_items(conn, library_id, series)
            store.save(conn, targets, record, "series")
            conn.commit()
        finally:
            conn.close()
        self.write_sidecars(targets)
        return len(targets)

    @staticmethod
    def _title_items(conn, library_id: int, series: str | None) -> list[int]:
        if not series:
            return []
        return [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM items WHERE library_id = ? AND series = ? COLLATE NOCASE",
                (library_id, series),
            )
        ]

    # -- the file's own cover and the words on it ----------------------------

    def cover_path(self, item: dict) -> Path | None:
        """The file's cover picture (a chosen replacement wins)."""
        from glossbox import art

        override = art.item_override(self.settings.art_dir, item.get("item_id") or item["id"])
        if override.is_file():
            return override
        name = item.get("cover_file")
        if name and name != "override":
            path = self.settings.covers_dir / name
            return path if path.is_file() else None
        return None

    def cover_words(self, item: dict) -> tuple[str, str]:
        """(method, text) read from the cover; read once, then kept."""
        item_id = item.get("item_id") or item["id"]
        conn = self._conn()
        try:
            hit = covertext.cached(conn, item_id)
            if hit:
                return hit
            lib = conn.execute(
                "SELECT path FROM libraries WHERE id = ?", (item["library_id"],)
            ).fetchone()
            if lib is None:
                return "none", ""
            started = time.monotonic()
            method, text = covertext.read(
                Path(lib["path"]) / item["rel_path"], self.settings.metadata_ocr
            )
            covertext.store(conn, item_id, method, text)
            if method == "ocr":
                found = covertext.hints(text, item.get("year"))
                if found.get("month"):
                    date = f"found {found['year']}-{found['month']:02d}"
                elif found.get("year"):
                    date = f"found {found['year']}"
                else:
                    date = "no date found"
                issue = f", issue {found['issue']}" if found.get("issue") else ""
                log.info(
                    "Read the cover of %s with OCR in %.1fs: %s%s",
                    item["rel_path"],
                    time.monotonic() - started,
                    date,
                    issue,
                )
            return method, text
        finally:
            conn.close()

    def fill_from_cover(self, item: dict, query: Query) -> str | None:
        """For a magazine missing its month or year, use the words on its cover.
        Returns how they were read ("pdf", "ocr") if they helped."""
        if query.kind != "magazine" or (query.year and query.month):
            return None
        if not str(item.get("rel_path", "")).lower().endswith(".pdf"):
            return None
        method, text = self.cover_words(item)
        found = covertext.hints(text, query.year) if text else {}
        if not found:
            return None
        query.year = query.year or found.get("year")
        query.month = query.month or found.get("month")
        query.issue = query.issue or found.get("issue", "")
        return method

    def save_edit(self, item_id: int, fields: dict, lists: dict[str, list[str]]) -> dict:
        """Save what was typed on the Edit tab. Only fields that differ from
        what the issue shows now are kept as hand edits (so a later match can
        still fill the rest); an emptied field drops its hand edit."""
        from glossbox.browse import item_meta

        conn = self._conn()
        try:
            item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if item is None:
                raise SourceError("that issue is no longer in the library")
            current_lists = item_meta(conn, item_id)
            old = store.manual_record(conn, item_id)
            keep_fields = dict(old.fields) if old else {}
            keep_lists = dict(old.extra) if old else {}
            dropped = False
            for name, value in fields.items():
                value = (value or "").strip()
                now = "" if item[name] is None else str(item[name])
                if value == now:
                    continue
                if value:
                    keep_fields[name] = value
                elif name in keep_fields:
                    keep_fields.pop(name)
                    dropped = True
            for name, values in lists.items():
                values = [v.strip() for v in values if v.strip()]
                if values == current_lists.get(name, []):
                    continue
                if values:
                    keep_lists[name] = values
                elif name in keep_lists:
                    keep_lists.pop(name)
                    dropped = True
            if keep_fields or keep_lists:
                record = Record(
                    source=store.MANUAL, source_id="manual", fields=keep_fields, extra=keep_lists
                )
                store.save(conn, [item_id], record, "manual")
            else:
                store.remove(conn, item_id, store.MANUAL)
            conn.commit()
        finally:
            conn.close()
        if dropped and self.reindex:
            self.reindex(item_id)  # put back what the file or a match says
        self.write_sidecars([item_id])
        return {"fields": sorted(keep_fields), "lists": sorted(keep_lists)}

    def undo(self, item_id: int, source: str | None = None) -> None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT i.rel_path, l.path, l.id AS lib FROM items i "
                "JOIN libraries l ON l.id = i.library_id WHERE i.id = ?",
                (item_id,),
            ).fetchone()
            store.remove(conn, item_id, source)
            conn.commit()
            remaining = store.matched_sources(conn, item_id)
        finally:
            conn.close()
        if row is not None and not remaining:
            sidecar.remove(Path(row["path"]) / row["rel_path"])
        if self.reindex:
            self.reindex(item_id)
        if remaining:
            self.write_sidecars([item_id])

    # -- sidecars -------------------------------------------------------------

    def write_sidecars(self, item_ids: list[int]) -> list[str]:
        """Write .xml files for items in libraries that have them switched on."""
        errors: list[str] = []
        if not item_ids:
            return errors
        conn = self._conn()
        try:
            settings_cache: dict[int, dict] = {}
            for item_id in item_ids:
                item = conn.execute(
                    "SELECT i.*, l.path AS lib_path FROM items i "
                    "JOIN libraries l ON l.id = i.library_id WHERE i.id = ?",
                    (item_id,),
                ).fetchone()
                if item is None:
                    continue
                lib_id = item["library_id"]
                if lib_id not in settings_cache:
                    settings_cache[lib_id] = store.library_settings(
                        conn, lib_id, self.settings.metadata_auto
                    )
                if not settings_cache[lib_id]["sidecar"]:
                    continue
                from glossbox.browse import item_meta

                path = Path(item["lib_path"]) / item["rel_path"]
                error = sidecar.write(
                    path, dict(item), item_meta(conn, item_id), store.links(conn, item_id)
                )
                if error:
                    errors.append(error)
                    if len(errors) >= 20:
                        break
        finally:
            conn.close()
        return errors

    # -- queue / review list --------------------------------------------------

    def enqueue(
        self,
        item_ids: list[int],
        pin_source: str | None = None,
        pin_series: str | None = None,
        *,
        replace: bool = True,
        first: bool = False,
    ) -> int:
        """Queue files for matching. first=True puts them at the front of the
        queue (Quick Match, Match selected)."""
        if not item_ids:
            return 0
        conn = self._conn()
        try:
            verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
            # The queue runs in updated_at order; an early time goes first.
            stamp = "1970-01-01T00:00:00Z" if first else _iso()
            conn.executemany(
                f"{verb} INTO match_queue (item_id, status, pin_source, pin_series, updated_at) "  # noqa: S608
                "VALUES (?, 'pending', ?, ?, ?)",
                [(i, pin_source, pin_series, stamp) for i in item_ids],
            )
            conn.commit()
        finally:
            conn.close()
        self._wake.set()
        return len(item_ids)

    def new_items(self, library_id: int, item_ids: list[int]) -> None:
        """Called by the scanner with newly added items."""
        if not item_ids or not self.settings.metadata_auto:
            return
        conn = self._conn()
        try:
            lib = conn.execute("SELECT kind FROM libraries WHERE id = ?", (library_id,)).fetchone()
            config = store.library_settings(conn, library_id, self.settings.metadata_auto)
        finally:
            conn.close()
        if lib is None or not config["auto"] or not self.for_kind(lib["kind"], issue_level=True):
            return
        n = self.enqueue(item_ids, replace=False)
        log.info("Queued %d new file(s) for automatic metadata matching", n)

    def queue_unmatched(self, library_id: int) -> int:
        conn = self._conn()
        try:
            ids = [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM items WHERE library_id = ? AND error IS NULL "
                    "AND id NOT IN (SELECT item_id FROM item_external) "
                    "AND id NOT IN (SELECT item_id FROM match_queue WHERE status IN "
                    "('review', 'skipped'))",
                    (library_id,),
                )
            ]
        finally:
            conn.close()
        return self.enqueue(ids, replace=True)

    def skip(self, item_id: int) -> None:
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE match_queue SET status = 'skipped', candidates = NULL, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE item_id = ?",
                (item_id,),
            )
            conn.commit()
        finally:
            conn.close()

    def clear_queue(self, status: str) -> int:
        conn = self._conn()
        try:
            n = conn.execute("DELETE FROM match_queue WHERE status = ?", (status,)).rowcount
            conn.commit()
            return n
        finally:
            conn.close()

    def counts(self) -> dict[str, int]:
        conn = self._conn()
        try:
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM match_queue GROUP BY status")
            out = {r["status"]: r["n"] for r in rows}
            out["matched"] = conn.execute(
                "SELECT COUNT(DISTINCT item_id) FROM item_external"
            ).fetchone()[0]
            return out
        finally:
            conn.close()

    # -- background matcher ---------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="metadata-matcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _next(self) -> dict | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT q.item_id, q.pin_source, q.pin_series, q.tried, "
                "q.candidates AS saved_candidates, i.*, l.kind AS lib_kind "
                "FROM match_queue q JOIN items i ON i.id = q.item_id "
                "JOIN libraries l ON l.id = i.library_id "
                "WHERE q.status = 'pending' AND (q.next_try IS NULL OR q.next_try <= ?) "
                "ORDER BY q.next_try IS NOT NULL, q.updated_at, q.item_id LIMIT 1",
                (_iso(),),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    @staticmethod
    def _new_run() -> dict:
        return {"started": time.time(), "done": 0, "matched": 0, "review": 0, "none": 0, "error": 0}

    def _earliest_retry(self) -> str | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT MIN(next_try) FROM match_queue "
                "WHERE status = 'pending' AND next_try IS NOT NULL"
            ).fetchone()
            return row[0] if row else None
        finally:
            conn.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            if self.is_paused():  # a backup restore is running
                self.state.update(status="paused", current=None, source=None)
                self._stop.wait(10)
                continue
            item = None
            try:
                item = self._next()
            except Exception:  # noqa: BLE001
                log.exception("Metadata matcher could not read its queue")
            if item is None:
                retry = None
                try:
                    retry = self._earliest_retry()
                except Exception:  # noqa: BLE001
                    log.exception("Metadata matcher could not read its queue")
                if retry:
                    # Everything left is waiting for a site to allow requests again.
                    when = datetime.strptime(retry, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
                    wait = max(1.0, (when - datetime.now(UTC)).total_seconds())
                    self.state.update(
                        status="waiting", current=None, source=None, waiting_until=when.timestamp()
                    )
                    self._wake.wait(min(wait, 60))
                else:
                    self.state.update(status="idle", current=None, source=None, waiting_until=None)
                    self._wake.wait(60)
                self._wake.clear()
                continue
            if self.state.get("status") == "idle":
                self.run = self._new_run()
            self.state.update(
                status="working", current=item["rel_path"], waiting_until=None, error=None
            )
            try:
                outcome = self.process(item)
            except Exception as exc:  # noqa: BLE001 - keep the matcher alive
                log.warning("Metadata match failed for %s: %s", item.get("rel_path"), exc)
                self._mark(item["item_id"], "error", note=str(exc))
                self._record(item, "error", note=str(exc))
                continue
            if outcome == "waiting":
                self._stop.wait(0.2)  # let other files have a turn

    def _log_site_error(self, message: str) -> None:
        """A site refused or failed: say so, but the same message at most once an hour."""
        key = message[:200]
        last = self._errors_logged.get(key)
        if last is None or time.monotonic() - last > 3600:
            self._errors_logged[key] = time.monotonic()
            log.warning("Metadata lookup problem: %s", message)

    def _log_outcome(self, item: dict, outcome: str, source, note, score) -> None:
        """One log line per automatic match; the rest as a summary every 10
        minutes; a site's error message at most once an hour."""
        if outcome == "matched":
            log.info("Matched %s on %s (score %s)", item.get("rel_path"), source, score)
        elif outcome in self._summary:
            self._summary[outcome] += 1
        if outcome == "error" and note:
            self._log_site_error(note)
        due = time.monotonic() - self._summary["since"] > 600
        if due and any(self._summary[k] for k in ("review", "none", "error")):
            log.info(
                "Matcher, last 10 min: %s to review, %s with no match, %s errors",
                self._summary["review"],
                self._summary["none"],
                self._summary["error"],
            )
            self._summary.update(review=0, none=0, error=0, since=time.monotonic())

    def _record(
        self,
        item: dict,
        outcome: str,
        source: str | None = None,
        note: str | None = None,
        score=None,
    ):
        """Remember what happened, for the recent activity list."""
        self.activity.appendleft(
            {
                "at": time.time(),
                "item_id": item.get("item_id"),
                "rel_path": item.get("rel_path"),
                "outcome": outcome,
                "source": source,
                "score": score,
                "note": note,
            }
        )
        if outcome in ("matched", "review", "none", "error"):
            self.run["done"] += 1
            self.run[outcome] += 1
            self._log_outcome(item, outcome, source, note, score)

    def _defer(
        self, item: dict, seconds: float, pool: list[Candidate], tried: set[str], note: str
    ) -> None:
        """Park a file until a site that is cooling down can be asked again."""
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE match_queue SET status = 'pending', next_try = ?, tried = ?, "
                "candidates = ?, note = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
                "WHERE item_id = ?",
                (
                    _iso(seconds),
                    json.dumps(sorted(tried)),
                    json.dumps([c.to_dict() for c in pool]) if pool else None,
                    note,
                    item["item_id"],
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _mark(self, item_id: int, status: str, candidates=None, note: str | None = None) -> None:
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE match_queue SET status = ?, candidates = ?, note = ?, next_try = NULL, "
                "tried = NULL, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
                "WHERE item_id = ?",
                (status, json.dumps(candidates) if candidates else None, note, item_id),
            )
            conn.commit()
        finally:
            conn.close()

    def process(self, item: dict) -> str:
        """Match one queued item. Returns matched, review, none or waiting.

        A site that is cooling down is skipped, not waited for: the other sites
        are still asked, and if none gives a certain match the file is parked
        until that site is back (the rest of the queue keeps moving)."""
        item_id = item["item_id"]
        if item.get("pin_source") and item.get("pin_series"):
            return self._process_pinned(item)
        query = query_for(item)
        self.fill_from_cover(item, query)
        own_cover = self.cover_path(item)
        if not (query.series or query.title):
            self._mark(item_id, "none", note="no series or title to search for")
            self._record(item, "none", note="no series or title to search for")
            return "none"
        order = AUTO_ORDER.get(item["lib_kind"], ())
        sources = [self.sources[n] for n in order if n in self.sources and self.sources[n].ready]
        if not sources:
            note = "no metadata source is set up for this kind of library"
            self._mark(item_id, "error", note=note)
            self._record(item, "error", note=note)
            return "none"
        tried: set[str] = set(_load(item.get("tried"), []))
        pool: list[Candidate] = [
            Candidate.from_dict(c) for c in _load(item.get("saved_candidates"), [])
        ]
        errors: list[str] = []
        waits: dict[str, float] = {}
        for source in sources:
            if source.name in tried:
                continue
            if source.cooldown() > 0:
                waits[source.label] = source.cooldown()
                continue
            self.state["source"] = source.label
            try:
                ranked = rank(query, source.search(query))
            except RateLimited as exc:
                waits[source.label] = source.cooldown() or exc.retry_after or 60.0
                continue
            except SourceError as exc:
                errors.append(str(exc))
                self._log_site_error(str(exc))
                tried.add(source.name)
                continue
            tried.add(source.name)
            best = certain(ranked)
            # Compare covers when it is close, and double-check a magazine's
            # "certain" match (same name and month can still be another edition).
            unsure = best is None and ranked and ranked[0].score >= MIN_REVIEW_SCORE
            if (unsure or (best is not None and query.kind == "magazine")) and covers.compare(
                own_cover, ranked, limit=3
            ):
                ranked = rank(query, ranked)
                best = certain(ranked)
            if best is not None:
                try:
                    self._apply_record(item_id, source, best.source_id, "auto", best.score)
                except RateLimited as exc:
                    tried.discard(source.name)  # ask again once it is back
                    waits[source.label] = source.cooldown() or exc.retry_after or 60.0
                    continue
                self._record(item, "matched", source.label, score=best.score)
                return "matched"
            pool.extend(c for c in ranked[:4] if c.score >= MIN_REVIEW_SCORE)
        self.state["source"] = None
        if waits:
            name, seconds = min(waits.items(), key=lambda kv: kv[1])
            note = f"waiting for {name}"
            self._defer(item, seconds, pool, tried, note)
            self._record(item, "waiting", name, note=f"back in {int(seconds) + 1} s")
            return "waiting"
        pool.sort(key=lambda c: c.score, reverse=True)
        note = "; ".join(errors) or None
        if pool:
            self._mark(
                item_id, "review", [c.to_dict() for c in pool[:MAX_REVIEW_CANDIDATES]], note=note
            )
            self._record(item, "review", note=f"{len(pool)} possible match(es)")
            return "review"
        status = "error" if errors else "none"
        self._mark(item_id, status, note=note)
        self._record(item, status, note=note)
        return "none"

    def _apply_record(self, item_id, source: Source, source_id: str, method: str, score=None):
        record: Record = source.fetch(source_id)
        conn = self._conn()
        try:
            store.save(conn, [item_id], record, method, score)
            conn.commit()
        finally:
            conn.close()
        self.write_sidecars([item_id])

    def _process_pinned(self, item: dict) -> str:
        source = self.get(item["pin_source"])
        try:
            return self._pinned(item, source)
        except RateLimited as exc:
            seconds = source.cooldown() or exc.retry_after or 60.0
            self._defer(item, seconds, [], set(), f"waiting for {source.label}")
            self._record(item, "waiting", source.label, note=f"{source.label} is paused")
            return "waiting"

    def _pinned(self, item: dict, source: Source) -> str:
        item_id = item["item_id"]
        if source.cooldown() > 0:
            raise RateLimited(source.label, source.cooldown())
        key = (source.name, item["pin_series"])
        if key not in self._series_cache:
            self._series_cache[key] = source.series_issues(item["pin_series"])
            if len(self._series_cache) > 50:
                self._series_cache.pop(next(iter(self._series_cache)))
        mapping = self._series_cache[key]
        number = norm_issue(item.get("issue"))
        source_id = mapping.get(number)
        if not source_id:
            note = (
                f"no issue {item.get('issue')} in that series on {source.label}"
                if number
                else "this file has no issue number"
            )
            self._mark(item_id, "none", note=note)
            self._record(item, "none", source.label, note=note)
            return "none"
        self._apply_record(item_id, source, source_id, "series", 100)
        self._record(item, "matched", source.label, score=100)
        return "matched"

    def status(self, up_next: int = 10) -> dict:
        """Everything the live matcher panel shows."""
        conn = self._conn()
        try:
            now = _iso()
            pending = conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN next_try > ? THEN 1 ELSE 0 END) "
                "FROM match_queue WHERE status = 'pending'",
                (now,),
            ).fetchone()
            nxt = conn.execute(
                "SELECT q.item_id, q.next_try, q.note, i.rel_path, l.name AS library "
                "FROM match_queue q JOIN items i ON i.id = q.item_id "
                "JOIN libraries l ON l.id = i.library_id WHERE q.status = 'pending' "
                "ORDER BY q.next_try IS NOT NULL AND q.next_try > ?, q.next_try, q.updated_at, "
                "q.item_id LIMIT ?",
                (now, up_next),
            ).fetchall()
        finally:
            conn.close()
        total, deferred = pending[0] or 0, pending[1] or 0
        run = dict(self.run)
        elapsed = max(1.0, time.time() - run["started"])
        eta = None
        ready = total - deferred
        if run["done"] >= 5 and ready > 0 and self.state.get("status") == "working":
            eta = round(ready / (run["done"] / elapsed))
        done_pct = (
            round(100 * run["done"] / (run["done"] + total), 1) if (run["done"] + total) else 100.0
        )
        sources = []
        for source in self.all.values():
            entry = {
                "name": source.name,
                "label": source.label,
                "enabled": source.name in self.sources,
                "ready": source.ready,
                "missing": source.missing(),
            }
            if source.name in self.sources and source.ready:
                entry |= source.pace_status()
            sources.append(entry)
        state = {k: v for k, v in self.state.items() if k != "error"}
        return {
            "matcher": state,
            "pending": total,
            "deferred": deferred,
            "run": run | {"percent": done_pct, "eta_seconds": eta},
            "sources": sources,
            "activity": list(self.activity),
            "up_next": [
                {
                    "item_id": r["item_id"],
                    "rel_path": r["rel_path"],
                    "library": r["library"],
                    "next_try": r["next_try"] if r["next_try"] and r["next_try"] > now else None,
                    "note": r["note"],
                }
                for r in nxt
            ],
        }

    def review_count(self) -> int:
        conn = self._conn()
        try:
            return conn.execute(
                "SELECT COUNT(*) FROM match_queue WHERE status IN ('review', 'none', 'error')"
            ).fetchone()[0]
        finally:
            conn.close()

    def review_list(self, limit: int = 50, offset: int = 0) -> list[dict]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT q.*, i.rel_path, i.series, i.issue, i.year, i.title, i.library_id, "
                "l.name AS library FROM match_queue q JOIN items i ON i.id = q.item_id "
                "JOIN libraries l ON l.id = i.library_id "
                "WHERE q.status IN ('review', 'none', 'error') "
                "ORDER BY q.status = 'review' DESC, q.updated_at DESC, q.item_id LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            row = dict(r)
            try:
                row["candidates"] = [
                    Candidate.from_dict(c) for c in json.loads(row["candidates"] or "[]")
                ]
            except (ValueError, TypeError):
                row["candidates"] = []
            out.append(row)
        return out

    def recent(self, limit: int = 30) -> list[dict]:
        conn = self._conn()
        try:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT e.item_id, e.source, e.source_id, e.method, e.score, e.applied_at, "
                    "i.rel_path, i.library_id, l.name AS library FROM item_external e "
                    "JOIN items i ON i.id = e.item_id JOIN libraries l ON l.id = i.library_id "
                    "WHERE e.method != 'series' OR e.source NOT IN ('wikidata') "
                    "ORDER BY e.applied_at DESC LIMIT ?",
                    (limit,),
                )
            ]
        finally:
            conn.close()


def _load(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default
