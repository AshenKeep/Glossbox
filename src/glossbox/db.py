"""SQLite database: schema, migrations and small helpers.

The database is an index (a cache) of what is on disk. The files in your
library folders stay the source of truth: delete the database and a rescan
rebuilds it. Only things that do not live in the files (users, which
libraries each user may see, settings) would need restoring from a backup.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from pathlib import Path

from glossbox.config import LibrarySpec

# Each entry upgrades the schema by one version. Never edit an entry once it
# has shipped; add a new one instead.
MIGRATIONS: list[str] = [
    # v1: initial schema
    """
    CREATE TABLE libraries (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
        path        TEXT NOT NULL,
        kind        TEXT NOT NULL DEFAULT 'magazine'
                    CHECK (kind IN ('magazine', 'comic', 'book')),
        created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );

    CREATE TABLE items (
        id            INTEGER PRIMARY KEY,
        library_id    INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
        rel_path      TEXT NOT NULL,
        format        TEXT NOT NULL,
        size          INTEGER NOT NULL,
        mtime         REAL NOT NULL,
        title         TEXT,
        series        TEXT,
        issue         TEXT,
        volume        TEXT,
        year          INTEGER,
        month         INTEGER,
        release_date  TEXT,
        publisher     TEXT,
        summary       TEXT,
        page_count    INTEGER,
        cover_file    TEXT,
        meta_source   TEXT,
        error         TEXT,
        added_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
        scanned_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
        UNIQUE (library_id, rel_path)
    );
    CREATE INDEX idx_items_series ON items (library_id, series, year, month);
    CREATE INDEX idx_items_added ON items (added_at);

    CREATE TABLE users (
        id             INTEGER PRIMARY KEY,
        username       TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash  TEXT NOT NULL,
        role           TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
        created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );

    -- Which libraries a normal user may see. Admins see everything.
    CREATE TABLE user_libraries (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        library_id  INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
        PRIMARY KEY (user_id, library_id)
    );

    CREATE TABLE scan_runs (
        id           INTEGER PRIMARY KEY,
        library_id   INTEGER REFERENCES libraries(id) ON DELETE CASCADE,
        started_at   TEXT NOT NULL,
        finished_at  TEXT,
        added        INTEGER NOT NULL DEFAULT 0,
        updated      INTEGER NOT NULL DEFAULT 0,
        removed      INTEGER NOT NULL DEFAULT 0,
        unchanged    INTEGER NOT NULL DEFAULT 0,
        errors       INTEGER NOT NULL DEFAULT 0,
        status       TEXT NOT NULL DEFAULT 'running'
    );

    CREATE TABLE settings (
        key    TEXT PRIMARY KEY,
        value  TEXT NOT NULL
    );
    """,
    # v2: warnings for files that were read but need attention (partly damaged,
    # wrong extension), and the kind of scan that ran.
    """
    ALTER TABLE items ADD COLUMN warning TEXT;
    ALTER TABLE scan_runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'normal';
    """,
    # v3: more metadata. Single values as columns; lists (creators, genres,
    # tags, story arcs, characters...) in item_meta. meta_version lets a normal
    # scan re-read files that carry embedded metadata once, to fill these in.
    """
    ALTER TABLE items ADD COLUMN imprint TEXT;
    ALTER TABLE items ADD COLUMN age_rating TEXT;
    ALTER TABLE items ADD COLUMN language TEXT;
    ALTER TABLE items ADD COLUMN book_format TEXT;
    ALTER TABLE items ADD COLUMN meta_version INTEGER NOT NULL DEFAULT 1;
    CREATE TABLE item_meta (
        item_id  INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        field    TEXT NOT NULL,
        value    TEXT NOT NULL,
        PRIMARY KEY (item_id, field, value)
    );
    CREATE INDEX item_meta_lookup ON item_meta (field, value);
    CREATE INDEX items_publisher ON items (library_id, publisher);
    CREATE INDEX items_year ON items (library_id, year);
    """,
    # v4: online metadata. item_links = which record on which site an issue is
    # matched to. item_external = the record that was applied (kept so it is
    # re-applied after the file is re-read). match_queue = auto-match work and
    # the review list.
    """
    CREATE TABLE item_links (
        item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        source      TEXT NOT NULL,
        source_id   TEXT NOT NULL,
        url         TEXT,
        PRIMARY KEY (item_id, source)
    );
    CREATE TABLE item_external (
        item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        source      TEXT NOT NULL,
        source_id   TEXT NOT NULL,
        method      TEXT NOT NULL DEFAULT 'manual' CHECK (method IN ('manual', 'auto', 'series')),
        score       INTEGER,
        data        TEXT NOT NULL,
        applied_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
        PRIMARY KEY (item_id, source)
    );
    CREATE TABLE match_queue (
        item_id     INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
        status      TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'review', 'none', 'error', 'skipped')),
        pin_source  TEXT,
        pin_series  TEXT,
        candidates  TEXT,
        note        TEXT,
        updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    CREATE INDEX match_queue_status ON match_queue (status);
    """,
    # v5: a queued file can wait for a site's cool-down without holding up the
    # rest. next_try = not before this time; tried = sites already asked, so
    # their results (kept in candidates) aren't fetched twice.
    """
    ALTER TABLE match_queue ADD COLUMN next_try TEXT;
    ALTER TABLE match_queue ADD COLUMN tried TEXT;
    CREATE INDEX match_queue_next ON match_queue (status, next_try);
    """,
    # v6: a small content fingerprint (hash of the size, start and end of the
    # file) so a moved or renamed file can be recognised as the same file.
    """
    ALTER TABLE items ADD COLUMN fingerprint TEXT;
    CREATE INDEX items_size ON items (library_id, size);
    """,
    # v7: words read from a file's cover (PDF text or OCR), read once and kept,
    # used to fill in a missing date or issue number when matching.
    """
    CREATE TABLE item_text (
        item_id  INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
        method   TEXT NOT NULL,
        text     TEXT NOT NULL,
        read_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
    );
    """,
    # v8: logins. The users tables from v1 get the owner flag, a disabled flag
    # and per-user limits; sessions (only a hash of each token is stored),
    # folders hidden from a user, single-use recovery links, and per-user
    # reading progress.
    """
    ALTER TABLE users ADD COLUMN is_owner INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN max_age_rating TEXT;
    ALTER TABLE users ADD COLUMN show_unrated INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE users ADD COLUMN can_download INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE users ADD COLUMN can_edit INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE users ADD COLUMN last_login_at TEXT;
    ALTER TABLE users ADD COLUMN password_changed_at TEXT;
    CREATE UNIQUE INDEX users_one_owner ON users (is_owner) WHERE is_owner = 1;

    CREATE TABLE sessions (
        token_hash  TEXT PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        csrf        TEXT NOT NULL,
        created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
        expires_at  TEXT NOT NULL,
        last_seen   TEXT,
        client      TEXT
    );
    CREATE INDEX sessions_user ON sessions (user_id);

    CREATE TABLE user_hidden_folders (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        library_id  INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
        path        TEXT NOT NULL,
        PRIMARY KEY (user_id, library_id, path)
    );

    CREATE TABLE recovery_links (
        token_hash  TEXT PRIMARY KEY,
        expires_at  TEXT NOT NULL,
        used        INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE reading_progress (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        page        INTEGER NOT NULL DEFAULT 0,
        pages       INTEGER NOT NULL DEFAULT 0,
        finished    INTEGER NOT NULL DEFAULT 0,
        updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
        PRIMARY KEY (user_id, item_id)
    );
    CREATE INDEX reading_progress_item ON reading_progress (item_id);
    """,
    # v9: OCR moved from ocrs to RapidOCR, which reads photo covers far better.
    # Forget what OCR read (or failed to read) before, so scanned covers are
    # read once more with the new engine. Text from inside PDFs is kept.
    """
    DELETE FROM item_text WHERE method IN ('ocr', 'none');
    """,
]


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a connection. Use one connection per thread."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection) -> int:
    """Bring the schema up to date. Returns the final version."""
    current = schema_version(conn)
    if current > len(MIGRATIONS):
        raise RuntimeError(
            f"Database schema v{current} is newer than this Glossbox "
            f"(knows up to v{len(MIGRATIONS)}). Upgrade Glossbox or restore a backup."
        )
    for version in range(current, len(MIGRATIONS)):
        with conn:
            conn.executescript(MIGRATIONS[version])
            conn.execute(f"PRAGMA user_version = {version + 1}")
    return schema_version(conn)


def sync_libraries(conn: sqlite3.Connection, specs: Iterable[LibrarySpec]) -> None:
    """Add libraries listed in GLOSSBOX_LIBRARIES, and update their path/kind.

    Libraries that are no longer listed are left alone (with their items), so a
    typo in the environment never wipes an index. The admin page will manage
    libraries in a later step.
    """
    with conn:
        for spec in specs:
            conn.execute(
                """
                INSERT INTO libraries (name, path, kind) VALUES (?, ?, ?)
                ON CONFLICT (name) DO UPDATE SET path = excluded.path, kind = excluded.kind
                """,
                (spec.name, str(spec.path), spec.kind),
            )
