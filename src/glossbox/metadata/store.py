"""Saving fetched metadata into the database, undoing it, and re-applying it
after a file is re-read by a scan.

The database is the main store. An applied record is kept in item_external,
so a later scan that re-reads the file (for example after it changed) puts
the online details back on top of what is inside the file.
"""

from __future__ import annotations

import json
import sqlite3

from glossbox.metadata.base import RECORD_FIELDS, Record

# Never taken from a source: the page count must match the actual file.
SKIP_FIELDS = {"page_count"}
INT_FIELDS = {"year", "month"}

SITE_URLS = {
    "metron": "https://metron.cloud/issue/{}/",
    "comicvine": "https://comicvine.gamespot.com/issue/4000-{}/",
    "gcd": "https://www.comics.org/issue/{}/",
}

TITLE_LEVEL = {"wikidata"}  # sources whose records cover every issue of a title
MANUAL = "manual"  # details typed in by hand on the issue's Edit tab
# Order records are put back after a re-read: hand edits always win.
_ORDER = {"title": 0, "issue": 1, MANUAL: 2}


def _rank(source: str) -> int:
    if source == MANUAL:
        return _ORDER[MANUAL]
    return _ORDER["title"] if source in TITLE_LEVEL else _ORDER["issue"]


def _value(name: str, value):
    if name in INT_FIELDS:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return str(value).strip() if value is not None else None


def apply_to_item(conn: sqlite3.Connection, item_id: int, record: Record) -> None:
    """Write a record's fields, lists and links onto one item."""
    sets, params = [], []
    for name in RECORD_FIELDS:
        if name in SKIP_FIELDS or name not in record.fields:
            continue
        value = _value(name, record.fields[name])
        if value in (None, ""):
            continue
        sets.append(f"{name} = ?")
        params.append(value)
    row = conn.execute("SELECT meta_source FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        return
    sources = [s for s in (row["meta_source"] or "").split("+") if s]
    if record.source not in sources:
        sources.append(record.source)
    sets.append("meta_source = ?")
    params.append("+".join(sources))
    conn.execute(
        f"UPDATE items SET {', '.join(sets)} WHERE id = ?",  # noqa: S608 - names from RECORD_FIELDS
        [*params, item_id],
    )
    for field, values in record.extra.items():
        if not values:
            continue
        conn.execute("DELETE FROM item_meta WHERE item_id = ? AND field = ?", (item_id, field))
        conn.executemany(
            "INSERT OR IGNORE INTO item_meta (item_id, field, value) VALUES (?, ?, ?)",
            [(item_id, field, str(v)) for v in values[:200]],
        )
    links = {} if record.source == MANUAL else {record.source: (record.source_id, record.url)}
    for source, source_id in record.links.items():
        template = SITE_URLS.get(source)
        links.setdefault(source, (source_id, template.format(source_id) if template else ""))
    for source, (source_id, url) in links.items():
        conn.execute(
            "INSERT INTO item_links (item_id, source, source_id, url) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (item_id, source) DO UPDATE SET source_id = excluded.source_id, "
            "url = excluded.url",
            (item_id, source, str(source_id), url),
        )


def save(
    conn: sqlite3.Connection,
    item_ids: list[int],
    record: Record,
    method: str,
    score: int | None = None,
) -> None:
    """Apply a record to items and remember it. An issue-level record replaces
    any other issue-level record on the same item (one issue = one match)."""
    data = json.dumps(record.to_dict())
    for item_id in item_ids:
        if _rank(record.source) == _ORDER["issue"]:
            keep = (*TITLE_LEVEL, MANUAL)
            conn.execute(
                "DELETE FROM item_external WHERE item_id = ? AND source != ? AND source NOT IN "  # noqa: S608
                f"({', '.join('?' for _ in keep)})",
                (item_id, record.source, *keep),
            )
        conn.execute(
            "INSERT INTO item_external (item_id, source, source_id, method, score, data) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (item_id, source) DO UPDATE SET "
            "source_id = excluded.source_id, method = excluded.method, score = excluded.score, "
            "data = excluded.data, applied_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')",
            (item_id, record.source, record.source_id, method, score, data),
        )
        if _rank(record.source) == _ORDER["issue"]:
            # Hand edits stay on top of a new match.
            apply_to_item(conn, item_id, record)
            reapply_manual(conn, item_id)
        else:
            apply_to_item(conn, item_id, record)
        if record.source != MANUAL:
            conn.execute("DELETE FROM match_queue WHERE item_id = ?", (item_id,))


def reapply(conn: sqlite3.Connection, item_id: int) -> None:
    """Put saved online details back after the file was re-read.
    Title-level records first, so issue-level details win where both set a field."""
    rows = conn.execute(
        "SELECT source, data FROM item_external WHERE item_id = ?", (item_id,)
    ).fetchall()
    rows = sorted(rows, key=lambda r: _rank(r["source"]))
    for row in rows:
        try:
            apply_to_item(conn, item_id, Record.from_dict(json.loads(row["data"])))
        except (ValueError, TypeError):
            continue


def reapply_manual(conn: sqlite3.Connection, item_id: int) -> None:
    row = conn.execute(
        "SELECT data FROM item_external WHERE item_id = ? AND source = ?", (item_id, MANUAL)
    ).fetchone()
    if row:
        apply_to_item(conn, item_id, Record.from_dict(json.loads(row["data"])))


def manual_record(conn: sqlite3.Connection, item_id: int) -> Record | None:
    row = conn.execute(
        "SELECT data FROM item_external WHERE item_id = ? AND source = ?", (item_id, MANUAL)
    ).fetchone()
    return Record.from_dict(json.loads(row["data"])) if row else None


def remove(conn: sqlite3.Connection, item_id: int, source: str | None = None) -> int:
    """Forget online details (one source or all). The caller re-reads the file
    so the item goes back to what the file and folder say. Returns rows removed."""
    if source:
        n = conn.execute(
            "DELETE FROM item_external WHERE item_id = ? AND source = ?", (item_id, source)
        ).rowcount
        conn.execute("DELETE FROM item_links WHERE item_id = ? AND source = ?", (item_id, source))
    else:
        n = conn.execute("DELETE FROM item_external WHERE item_id = ?", (item_id,)).rowcount
        conn.execute("DELETE FROM item_links WHERE item_id = ?", (item_id,))
    return n


def links(conn: sqlite3.Connection, item_id: int) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT l.source, l.source_id, l.url, e.method, e.score, e.applied_at "
            "FROM item_links l LEFT JOIN item_external e "
            "ON e.item_id = l.item_id AND e.source = l.source "
            "WHERE l.item_id = ? ORDER BY e.applied_at IS NULL, l.source",
            (item_id,),
        )
    ]


def matched_sources(conn: sqlite3.Connection, item_id: int) -> list[str]:
    return [
        r["source"]
        for r in conn.execute("SELECT source FROM item_external WHERE item_id = ?", (item_id,))
    ]


# -- per-library metadata settings --------------------------------------------


def library_settings(conn: sqlite3.Connection, library_id: int, default_auto: bool) -> dict:
    row = conn.execute(
        "SELECT value FROM settings WHERE key = ?", (f"library.{int(library_id)}.metadata",)
    ).fetchone()
    config = {"auto": default_auto, "sidecar": False}
    if row:
        try:
            saved = json.loads(row["value"])
            config.update({k: bool(saved[k]) for k in ("auto", "sidecar") if k in saved})
        except (ValueError, TypeError):
            pass
    return config


def save_library_settings(
    conn: sqlite3.Connection, library_id: int, auto: bool, sidecar: bool
) -> dict:
    value = {"auto": bool(auto), "sidecar": bool(sidecar)}
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (f"library.{int(library_id)}.metadata", json.dumps(value)),
    )
    conn.commit()
    return value
