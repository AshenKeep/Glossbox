"""Settings, read from environment variables.

Every setting has a GLOSSBOX_ prefix. See .env.example for the full list
with explanations.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(ValueError):
    """Raised when an environment variable has an invalid value."""


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} must be at least {minimum}, got {value}")
    return value


@dataclass(frozen=True)
class LibrarySpec:
    """A library defined in GLOSSBOX_LIBRARIES."""

    name: str
    path: Path
    kind: str = "magazine"


VALID_KINDS = {"magazine", "comic", "book"}


def parse_libraries(raw: str) -> list[LibrarySpec]:
    """Parse GLOSSBOX_LIBRARIES.

    Format: entries separated by ``;``. Each entry is ``Name=/path`` or
    ``Name=/path=kind`` where kind is magazine, comic or book.
    Example: ``Magazines=/library/magazines;Comics=/library/comics=comic``
    """
    specs: list[LibrarySpec] = []
    seen: set[str] = set()
    for entry in raw.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        parts = [p.strip() for p in entry.split("=")]
        if len(parts) not in (2, 3) or not parts[0] or not parts[1]:
            raise ConfigError(
                f"GLOSSBOX_LIBRARIES entry {entry!r} must look like Name=/path or Name=/path=kind"
            )
        name, path = parts[0], parts[1]
        kind = parts[2].lower() if len(parts) == 3 else "magazine"
        if kind not in VALID_KINDS:
            raise ConfigError(
                f"Library {name!r} has kind {kind!r}; use one of {sorted(VALID_KINDS)}"
            )
        if name.lower() in seen:
            raise ConfigError(f"Library name {name!r} is listed twice")
        if not path.startswith("/"):
            raise ConfigError(f"Library {name!r} path must be absolute, got {path!r}")
        seen.add(name.lower())
        specs.append(LibrarySpec(name=name, path=Path(path), kind=kind))
    return specs


@dataclass(frozen=True)
class Settings:
    config_dir: Path
    libraries: list[LibrarySpec] = field(default_factory=list)
    host: str = "0.0.0.0"
    port: int = 8080
    log_level: str = "info"
    scan_on_start: bool = True
    scan_interval_minutes: int = 60
    cover_width: int = 600
    log_dir: Path = Path("/logs")
    log_retention_days: int = 14
    backup_dir: Path = Path("/backups")
    backup_interval_hours: int = 24
    backup_keep: int = 7
    backup_include_covers: bool = False
    page_cache_mb: int = 1024
    # Online metadata. Secrets are kept out of repr() so they never reach logs.
    metadata_sources: tuple[str, ...] = (
        "metron",
        "comicvine",
        "gcd",
        "wikidata",
        "internetarchive",
        "googlebooks",
    )
    metadata_auto: bool = True
    metadata_ocr: bool = True
    metron_api_token: str = field(default="", repr=False)
    comicvine_api_key: str = field(default="", repr=False)
    gcd_username: str = field(default="", repr=False)
    gcd_password: str = field(default="", repr=False)
    google_books_api_key: str = field(default="", repr=False)
    # Logins
    session_days: int = 30
    recovery: bool = False
    trusted_proxies: str = ""

    @property
    def db_path(self) -> Path:
        return self.config_dir / "glossbox.db"

    @property
    def covers_dir(self) -> Path:
        return self.config_dir / "covers"

    @property
    def art_dir(self) -> Path:
        """Chosen pictures: replacement issue covers and folder previews."""
        return self.config_dir / "art"

    @property
    def page_cache_dir(self) -> Path:
        return self.config_dir / "cache" / "pages"

    @property
    def scan_reports_dir(self) -> Path:
        return self.log_dir / "scans"

    @classmethod
    def from_env(cls) -> Settings:
        log_level = os.environ.get("GLOSSBOX_LOG_LEVEL", "info").strip().lower() or "info"
        if log_level not in {"debug", "info", "warning", "error"}:
            raise ConfigError(
                f"GLOSSBOX_LOG_LEVEL must be debug, info, warning or error, got {log_level!r}"
            )
        return cls(
            config_dir=Path(os.environ.get("GLOSSBOX_CONFIG_DIR", "/config")),
            libraries=parse_libraries(os.environ.get("GLOSSBOX_LIBRARIES", "")),
            host=os.environ.get("GLOSSBOX_HOST", "0.0.0.0").strip() or "0.0.0.0",
            port=_int("GLOSSBOX_PORT", 8080, minimum=1),
            log_level=log_level,
            scan_on_start=_bool("GLOSSBOX_SCAN_ON_START", True),
            scan_interval_minutes=_int("GLOSSBOX_SCAN_INTERVAL_MINUTES", 60, minimum=0),
            cover_width=_int("GLOSSBOX_COVER_WIDTH", 600, minimum=100),
            log_dir=Path(os.environ.get("GLOSSBOX_LOG_DIR", "/logs").strip() or "/logs"),
            log_retention_days=_int("GLOSSBOX_LOG_RETENTION_DAYS", 14, minimum=1),
            backup_dir=Path(
                os.environ.get("GLOSSBOX_BACKUP_DIR", "/backups").strip() or "/backups"
            ),
            backup_interval_hours=_int("GLOSSBOX_BACKUP_INTERVAL_HOURS", 24, minimum=0),
            backup_keep=_int("GLOSSBOX_BACKUP_KEEP", 7, minimum=1),
            backup_include_covers=_bool("GLOSSBOX_BACKUP_INCLUDE_COVERS", False),
            page_cache_mb=_int("GLOSSBOX_PAGE_CACHE_MB", 1024, minimum=0),
            metadata_sources=tuple(
                s.strip().lower()
                for s in os.environ.get(
                    "GLOSSBOX_METADATA_SOURCES",
                    "metron,comicvine,gcd,wikidata,internetarchive,googlebooks",
                ).split(",")
                if s.strip()
            ),
            metadata_auto=_bool("GLOSSBOX_METADATA_AUTO", True),
            metadata_ocr=_bool("GLOSSBOX_METADATA_OCR", True),
            metron_api_token=os.environ.get("GLOSSBOX_METRON_API_TOKEN", "").strip(),
            comicvine_api_key=os.environ.get("GLOSSBOX_COMICVINE_API_KEY", "").strip(),
            gcd_username=os.environ.get("GLOSSBOX_GCD_USERNAME", "").strip(),
            gcd_password=os.environ.get("GLOSSBOX_GCD_PASSWORD", ""),
            google_books_api_key=os.environ.get("GLOSSBOX_GOOGLE_BOOKS_API_KEY", "").strip(),
            session_days=_int("GLOSSBOX_SESSION_DAYS", 30, minimum=1),
            recovery=_bool("GLOSSBOX_RECOVERY", False),
            trusted_proxies=os.environ.get("GLOSSBOX_TRUSTED_PROXIES", "").strip(),
        )
