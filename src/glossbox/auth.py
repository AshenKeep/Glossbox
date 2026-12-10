"""Logins: passwords, sessions, who may see what, and the sign-in slow-down.

Roles: one **owner** (the first admin, made on the setup page; other admins
can't delete, disable, demote it or change its password), **admins** (see
every library and the admin pages) and **users** (only the libraries they're
given, within their limits).

Passwords are stored only as a scrypt hash (Python's standard library, no
extra dependency). Sessions are random tokens in a cookie; the database only
keeps a SHA-256 of each token, so a copy of the database (or a backup) can't
be used to sign in. Every request is checked by `install()`'s middleware, which
puts the signed-in user in a context variable that the pages and queries read
through `current()`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import sys
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from glossbox import db

log = logging.getLogger("glossbox")

COOKIE = "glossbox_session"
CSRF_HEADER = "x-csrf-token"
MIN_PASSWORD = 8
MAX_PASSWORD = 256
USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,63}")

# scrypt: 2^15 x 8 x 128 bytes = 32 MB of memory and about 0.1 s per check.
_N, _R, _P = 2**15, 8, 1
_MAXMEM = 64 * 1024 * 1024


# ---- passwords ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=_MAXMEM, dklen=32
    )
    b64 = base64.b64encode
    return f"scrypt${_N}${_R}${_P}${b64(salt).decode()}${b64(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        expected = base64.b64decode(digest)
        got = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            maxmem=_MAXMEM,
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


# Checked against a made-up hash when the username doesn't exist, so a wrong
# username takes as long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def password_problem(password: str, username: str = "") -> str | None:
    """Why a new password can't be used, or None."""
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(password) > MAX_PASSWORD:
        return f"Use at most {MAX_PASSWORD} characters."
    if username and password.strip().lower() == username.strip().lower():
        return "The password can't be the same as the username."
    return None


def username_problem(username: str) -> str | None:
    if not USERNAME.fullmatch(username):
        return (
            "Use 1–64 letters, digits, dots, dashes, underscores or @, "
            "starting with a letter or digit."
        )
    return None


# ---- age ratings ---------------------------------------------------------------------------

# Levels for the per-user cap, lowest first. A user with a cap sees issues
# rated at or below it.
AGE_LEVELS: list[tuple[str, str]] = [
    ("everyone", "Everyone"),
    ("ten", "Everyone 10+ / PG"),
    ("teen", "Teen"),
    ("mature", "Mature (M, MA15+, 17+)"),
    ("adult", "Adults only (18+)"),
]
_LEVEL_RANK = {key: i for i, (key, _label) in enumerate(AGE_LEVELS)}

# ComicInfo AgeRating values (and common variants) -> rank. Anything else,
# "Unknown", "Rating Pending" or empty counts as unrated.
_RATING_RANK = {
    "everyone": 0,
    "early childhood": 0,
    "kids to adults": 0,
    "g": 0,
    "all ages": 0,
    "everyone 10+": 1,
    "pg": 1,
    "teen": 2,
    "teen+": 2,
    "t": 2,
    "t+": 2,
    "m": 3,
    "ma15+": 3,
    "mature": 3,
    "mature 17+": 3,
    "adults only 18+": 4,
    "r18+": 4,
    "x18+": 4,
    "adult": 4,
    "explicit": 4,
}


def rating_rank(value: str | None) -> int | None:
    """The rank of an issue's age rating, or None when it's unrated."""
    if not value:
        return None
    return _RATING_RANK.get(value.strip().lower())


def _rank_sql(column: str) -> str:
    whens = " ".join(
        f"WHEN '{name}' THEN {rank}" for name, rank in _RATING_RANK.items() if "'" not in name
    )
    return f"(CASE LOWER(TRIM(COALESCE({column}, ''))) {whens} ELSE NULL END)"


# ---- the signed-in user --------------------------------------------------------------------


@dataclass
class User:
    id: int
    username: str
    role: str
    is_owner: bool = False
    can_download: bool = True
    can_edit: bool = False
    max_age_rating: str | None = None
    show_unrated: bool = True
    libraries: frozenset[int] = frozenset()  # for non-admins: the ones they may see
    hidden: dict[int, list[str]] = field(default_factory=dict)  # library id -> folders
    csrf: str = ""
    via: str = "session"  # "session", "basic" or "test"
    db_path: Path | None = None
    _progress: dict[int, tuple[int, int, bool]] | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def may_edit(self) -> bool:
        return self.is_admin or self.can_edit

    @property
    def may_download(self) -> bool:
        return self.is_admin or self.can_download

    def sees_library(self, library_id: int) -> bool:
        return self.is_admin or int(library_id) in self.libraries

    def sees_item(self, item: dict) -> bool:
        """May this user open this issue (library, hidden folders, age cap)?"""
        if self.is_admin:
            return True
        lib = int(item["library_id"])
        if lib not in self.libraries:
            return False
        rel = str(item.get("rel_path") or "")
        for folder in self.hidden.get(lib, []):
            if rel == folder or rel.startswith(folder + "/"):
                return False
        if self.max_age_rating:
            rank = rating_rank(item.get("age_rating"))
            if rank is None:
                return self.show_unrated
            return rank <= _LEVEL_RANK.get(self.max_age_rating, len(AGE_LEVELS))
        return True

    def sees_folder(self, library_id: int, path: str) -> bool:
        if self.is_admin:
            return True
        path = path.strip("/")
        for folder in self.hidden.get(int(library_id), []):
            if path == folder or path.startswith(folder + "/"):
                return False
        return True

    def progress(self, item_id: int) -> tuple[int, int, bool] | None:
        """(page, pages, finished) for an issue, or None if never opened."""
        if self._progress is None:
            self._progress = {}
            if self.db_path is not None:
                conn = db.connect(self.db_path)
                try:
                    for r in conn.execute(
                        "SELECT item_id, page, pages, finished FROM reading_progress "
                        "WHERE user_id = ?",
                        (self.id,),
                    ):
                        self._progress[int(r[0])] = (int(r[1]), int(r[2]), bool(r[3]))
                finally:
                    conn.close()
        return self._progress.get(int(item_id))


CURRENT: ContextVar[User | None] = ContextVar("glossbox_user", default=None)


def current() -> User | None:
    return CURRENT.get()


def access_sql(alias: str = "") -> tuple[str, list]:
    """ " AND (...)" limiting an items query to what the signed-in user may
    see, with its parameters. Empty for admins (and outside a request)."""
    user = current()
    if user is None or user.is_admin:
        return "", []
    col = (alias + ".") if alias else ""
    parts: list[str] = []
    params: list = []
    libs = sorted(user.libraries)
    if not libs:
        return " AND 0", []
    parts.append(f"{col}library_id IN ({', '.join('?' * len(libs))})")
    params.extend(libs)
    for lib, folders in user.hidden.items():
        for folder in folders:
            parts.append(
                f"NOT ({col}library_id = ? AND ({col}rel_path = ? "
                f"OR {col}rel_path LIKE ? ESCAPE '\\'))"
            )
            params.extend([lib, folder, _esc_like(folder) + "/%"])
    if user.max_age_rating:
        cap = _LEVEL_RANK.get(user.max_age_rating, len(AGE_LEVELS))
        rank = _rank_sql(f"{col}age_rating")
        unrated = "1" if user.show_unrated else "0"
        parts.append(f"(CASE WHEN {rank} IS NULL THEN {unrated} ELSE {rank} <= {int(cap)} END)")
    return "".join(f" AND ({p})" for p in parts), params


def _esc_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def load_user(
    conn: sqlite3.Connection,
    user_id: int,
    *,
    csrf: str = "",
    via: str = "session",
    db_path: Path | None = None,
) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None or row["disabled"]:
        return None
    libs = frozenset(
        int(r[0])
        for r in conn.execute("SELECT library_id FROM user_libraries WHERE user_id = ?", (user_id,))
    )
    hidden: dict[int, list[str]] = {}
    for r in conn.execute(
        "SELECT library_id, path FROM user_hidden_folders WHERE user_id = ? ORDER BY path",
        (user_id,),
    ):
        hidden.setdefault(int(r[0]), []).append(str(r[1]))
    return User(
        id=int(row["id"]),
        username=row["username"],
        role=row["role"],
        is_owner=bool(row["is_owner"]),
        can_download=bool(row["can_download"]),
        can_edit=bool(row["can_edit"]),
        max_age_rating=row["max_age_rating"],
        show_unrated=bool(row["show_unrated"]),
        libraries=libs,
        hidden=hidden,
        csrf=csrf,
        via=via,
        db_path=db_path,
    )


def any_users(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


# ---- sessions ------------------------------------------------------------------------------


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(conn: sqlite3.Connection, user_id: int, days: int, client: str = "") -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    with conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, csrf, expires_at, last_seen, client) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                _token_hash(token),
                user_id,
                secrets.token_urlsafe(24),
                _iso(now + timedelta(days=days)),
                _iso(now),
                client[:200],
            ),
        )
        conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_iso(now), user_id))
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (_iso(now),))
    return token


def session_user(conn: sqlite3.Connection, token: str, db_path: Path) -> User | None:
    row = conn.execute(
        "SELECT user_id, csrf, expires_at, last_seen FROM sessions WHERE token_hash = ?",
        (_token_hash(token),),
    ).fetchone()
    if row is None:
        return None
    now = datetime.now(UTC)
    if row["expires_at"] < _iso(now):
        with conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        return None
    # Note the last use at most every few minutes (keeps writes down).
    if not row["last_seen"] or row["last_seen"] < _iso(now - timedelta(minutes=5)):
        with conn:
            conn.execute(
                "UPDATE sessions SET last_seen = ? WHERE token_hash = ?",
                (_iso(now), _token_hash(token)),
            )
    return load_user(conn, int(row["user_id"]), csrf=row["csrf"], db_path=db_path)


def end_session(conn: sqlite3.Connection, token: str) -> None:
    with conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def end_all_sessions(conn: sqlite3.Connection, user_id: int) -> int:
    with conn:
        return conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount


# ---- signing in, and its slow-down -----------------------------------------------------------


class Throttle:
    """Wrong passwords: after 5 for one name from one address within 15
    minutes, that pair waits 15 minutes; after 30 from one address, the
    address waits. Kept in memory (a restart clears it)."""

    WINDOW = 15 * 60
    PER_NAME = 5
    PER_ADDRESS = 30

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fails: dict[tuple[str, str], list[float]] = {}

    def _recent(self, key: tuple[str, str], now: float) -> list[float]:
        times = [t for t in self._fails.get(key, []) if now - t < self.WINDOW]
        if times:
            self._fails[key] = times
        else:
            self._fails.pop(key, None)
        return times

    def blocked(self, address: str, username: str) -> bool:
        now = time.monotonic()
        with self._lock:
            return (
                len(self._recent((address, username.lower()), now)) >= self.PER_NAME
                or len(self._recent((address, ""), now)) >= self.PER_ADDRESS
            )

    def failed(self, address: str, username: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._fails.setdefault((address, username.lower()), []).append(now)
            self._fails.setdefault((address, ""), []).append(now)

    def succeeded(self, address: str, username: str) -> None:
        with self._lock:
            self._fails.pop((address, username.lower()), None)


THROTTLE = Throttle()


def check_login(conn: sqlite3.Connection, username: str, password: str) -> sqlite3.Row | None:
    """The user row when the name and password are right and the account is
    enabled; None otherwise (always taking about as long)."""
    row = conn.execute(
        "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username.strip(),)
    ).fetchone()
    if row is None:
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, row["password_hash"]) or row["disabled"]:
        return None
    return row


# ---- users ------------------------------------------------------------------------------------


def create_user(
    conn: sqlite3.Connection, username: str, password: str, role: str, *, owner: bool = False
) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, role, is_owner, password_changed_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (username.strip(), hash_password(password), role, int(owner), _iso(datetime.now(UTC))),
        )
    return int(cur.lastrowid)


def set_password(conn: sqlite3.Connection, user_id: int, password: str) -> None:
    with conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
            (hash_password(password), _iso(datetime.now(UTC)), user_id),
        )


# ---- owner recovery ---------------------------------------------------------------------------


def make_recovery_link(conn: sqlite3.Connection) -> str:
    """A new single-use token for resetting the owner's password, valid one
    hour. Older unused ones stop working."""
    token = secrets.token_urlsafe(32)
    with conn:
        conn.execute("DELETE FROM recovery_links")
        conn.execute(
            "INSERT INTO recovery_links (token_hash, expires_at) VALUES (?, ?)",
            (_token_hash(token), _iso(datetime.now(UTC) + timedelta(hours=1))),
        )
    return token


def recovery_valid(conn: sqlite3.Connection, token: str) -> bool:
    row = conn.execute(
        "SELECT expires_at, used FROM recovery_links WHERE token_hash = ?", (_token_hash(token),)
    ).fetchone()
    return bool(row) and not row["used"] and row["expires_at"] >= _iso(datetime.now(UTC))


def use_recovery(conn: sqlite3.Connection, token: str) -> bool:
    with conn:
        return (
            conn.execute(
                "UPDATE recovery_links SET used = 1 WHERE token_hash = ? AND used = 0 "
                "AND expires_at >= ?",
                (_token_hash(token), _iso(datetime.now(UTC))),
            ).rowcount
            == 1
        )


def announce_recovery(db_path: Path, write: Callable[[str], None] | None = None) -> None:
    """GLOSSBOX_RECOVERY=true: print a reset link for the owner to the console
    only (docker compose logs), not the log files, so other admins can't
    pick it up from the Logs page."""
    out = write or (lambda text: print(text, file=sys.stderr, flush=True))
    conn = db.connect(db_path)
    try:
        if not conn.execute("SELECT 1 FROM users WHERE is_owner = 1").fetchone():
            out("GLOSSBOX_RECOVERY is on, but there is no owner yet: open Glossbox to set one up.")
            return
        token = make_recovery_link(conn)
    finally:
        conn.close()
    out(
        "\n"
        "==================== Glossbox owner recovery ====================\n"
        "Open this address within 1 hour to set a new owner password\n"
        "(use your server's address; it works once):\n\n"
        f"    http://<your-glossbox-address>/recover/{token}\n\n"
        "Then set GLOSSBOX_RECOVERY=false in .env and restart.\n"
        "=================================================================\n"
    )
    log.warning(
        "GLOSSBOX_RECOVERY is on: an owner reset link was printed to the container's console "
        "(docker compose logs glossbox). Turn it off in .env once you're back in."
    )
