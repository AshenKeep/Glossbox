"""Online metadata: searching, applying, undoing, and the background matcher.

Auto-matching only applies a match when it is certain (see base.certain).
Everything else goes to the review list on Admin → Metadata.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from glossbox import db
from glossbox.metadata import sidecar, store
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
MAX_RATE_WAIT = 3600  # seconds the matcher will sleep for a rate limit before re-checking


def query_for(item: dict) -> Query:
    return Query(
        series=item.get("series") or "",
        issue=item.get("issue") or "",
        year=item.get("year"),
        month=item.get("month"),
        title=item.get("title") or "",
        publisher=item.get("publisher") or "",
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
        self.is_paused = is_paused or (lambda: False)
        enabled = set(settings.metadata_sources)
        self.all: dict[str, Source] = {cls.name: cls(settings) for cls in SOURCE_CLASSES}
        self.sources: dict[str, Source] = {n: s for n, s in self.all.items() if n in enabled}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._series_cache: dict[tuple[str, str], dict[str, str]] = {}
        self.state: dict = {"status": "idle", "current": None, "waiting_until": None, "error": None}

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
        self, kind: str, query: Query, names: list[str] | None = None
    ) -> tuple[dict[str, list[Candidate]], dict[str, str]]:
        results: dict[str, list[Candidate]] = {}
        errors: dict[str, str] = {}
        for source in self.for_kind(kind):
            if names and source.name not in names:
                continue
            try:
                results[source.name] = rank(query, source.search(query))[:15]
            except SourceError as exc:
                errors[source.name] = str(exc)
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
    ) -> int:
        if not item_ids:
            return 0
        conn = self._conn()
        try:
            verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
            conn.executemany(
                f"{verb} INTO match_queue (item_id, status, pin_source, pin_series) "  # noqa: S608
                "VALUES (?, 'pending', ?, ?)",
                [(i, pin_source, pin_series) for i in item_ids],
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
                "SELECT q.item_id, q.pin_source, q.pin_series, i.*, l.kind AS lib_kind "
                "FROM match_queue q JOIN items i ON i.id = q.item_id "
                "JOIN libraries l ON l.id = i.library_id "
                "WHERE q.status = 'pending' ORDER BY q.updated_at, q.item_id LIMIT 1"
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            if self.is_paused():  # a backup restore is running
                self.state.update(status="paused", current=None)
                self._stop.wait(10)
                continue
            item = None
            try:
                item = self._next()
            except Exception:  # noqa: BLE001
                log.exception("Metadata matcher could not read its queue")
            if item is None:
                self.state.update(status="idle", current=None, waiting_until=None)
                self._wake.wait(60)
                self._wake.clear()
                continue
            self.state.update(status="working", current=item["rel_path"], error=None)
            try:
                self.process(item)
            except RateLimited as exc:
                wait = min(MAX_RATE_WAIT, max(5.0, exc.retry_after or 60.0))
                self.state.update(
                    status="waiting", waiting_until=time.time() + wait, error=str(exc)
                )
                log.info("Metadata matcher waiting %ds: %s", wait, exc)
                self._stop.wait(wait)
                self.state.update(waiting_until=None)
            except Exception as exc:  # noqa: BLE001 - keep the matcher alive
                log.warning("Metadata match failed for %s: %s", item.get("rel_path"), exc)
                self._mark(item["item_id"], "error", note=str(exc))

    def _mark(self, item_id: int, status: str, candidates=None, note: str | None = None) -> None:
        conn = self._conn()
        try:
            conn.execute(
                "UPDATE match_queue SET status = ?, candidates = ?, note = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE item_id = ?",
                (status, json.dumps(candidates) if candidates else None, note, item_id),
            )
            conn.commit()
        finally:
            conn.close()

    def process(self, item: dict) -> str:
        """Match one queued item. Returns the outcome: matched, review, none."""
        item_id = item["item_id"]
        if item.get("pin_source") and item.get("pin_series"):
            return self._process_pinned(item)
        query = query_for(item)
        if not (query.series or query.title):
            self._mark(item_id, "none", note="no series or title to search for")
            return "none"
        order = AUTO_ORDER.get(item["lib_kind"], ())
        sources = [self.sources[n] for n in order if n in self.sources and self.sources[n].ready]
        if not sources:
            self._mark(item_id, "error", note="no metadata source is set up for this library")
            return "none"
        pool: list[Candidate] = []
        errors: list[str] = []
        for source in sources:
            try:
                ranked = rank(query, source.search(query))
            except RateLimited:
                raise
            except SourceError as exc:
                errors.append(str(exc))
                continue
            best = certain(ranked)
            if best is not None:
                self._apply_record(item_id, source, best.source_id, "auto", best.score)
                return "matched"
            pool.extend(c for c in ranked[:4] if c.score >= MIN_REVIEW_SCORE)
        pool.sort(key=lambda c: c.score, reverse=True)
        if pool:
            self._mark(
                item_id,
                "review",
                [c.to_dict() for c in pool[:MAX_REVIEW_CANDIDATES]],
                note="; ".join(errors) or None,
            )
            return "review"
        self._mark(item_id, "error" if errors else "none", note="; ".join(errors) or None)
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
        item_id = item["item_id"]
        source = self.get(item["pin_source"])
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
            return "none"
        self._apply_record(item_id, source, source_id, "series", 100)
        return "matched"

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
