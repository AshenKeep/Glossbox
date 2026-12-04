"""Show times in the local time zone (the TZ environment variable).

Times are stored in UTC (the database, scan runs) and shown in local time
everywhere a person reads them: log lines, scan reports, web pages, file
names of reports and backups. With TZ unset the container's zone is UTC.
"""

from __future__ import annotations

from datetime import UTC, datetime


def now_local() -> datetime:
    return datetime.now().astimezone()


def zone_name() -> str:
    """Short zone name and offset, e.g. 'AWST (UTC+08:00)'."""
    now = now_local()
    offset = now.strftime("%z")
    pretty = f"UTC{offset[:3]}:{offset[3:]}" if offset else "UTC"
    name = now.tzname() or ""
    return f"{name} ({pretty})" if name and name != "UTC" else pretty


def parse_utc(value: str | None) -> datetime | None:
    """Parse '2026-12-04T13:11:13Z' (or with an offset) into an aware datetime."""
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def local(value: str | datetime | None, seconds: bool = False) -> str:
    """Format a UTC timestamp (string or datetime) in local time, with the zone."""
    dt = parse_utc(value) if isinstance(value, str) or value is None else value
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    fmt = "%Y-%m-%d %H:%M:%S %Z" if seconds else "%Y-%m-%d %H:%M %Z"
    return dt.astimezone().strftime(fmt).strip()


def stamp(dt: datetime | None = None) -> str:
    """Local time for file names: 2026-12-04_213300."""
    return (dt or now_local()).astimezone().strftime("%Y-%m-%d_%H%M%S")
