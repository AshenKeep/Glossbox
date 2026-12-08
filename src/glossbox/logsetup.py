"""Logging: readable lines on the console and in a daily log file.

Files (under GLOSSBOX_LOG_DIR, default /logs):
  glossbox.log              today's log (times in local time, from TZ)
  glossbox.log.2026-12-03   earlier days (kept for GLOSSBOX_LOG_RETENTION_DAYS)
  scans/                    one report per scan that found changes or errors

Noise that helps nobody is kept out: image-library debug chatter, Docker's
health checks and cover-image requests.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

FORMAT = "%(asctime)s  %(levelname)-7s  %(component)-6s  %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S"
LOG_FILE = "glossbox.log"

# logger name prefix -> short label shown in each line
_COMPONENTS = {
    "glossbox.scanner": "SCAN",
    "glossbox.reports": "SCAN",
    "glossbox.backup": "BACKUP",
    "glossbox.metadata": "META",
    "glossbox.app": "APP",
    "glossbox": "APP",
    "uvicorn.access": "WEB",
    "uvicorn": "WEB",
}

# Third-party loggers that are far too chatty below WARNING.
_NOISY = ("PIL", "pypdfium2", "libarchive", "multipart", "asyncio", "httpx", "httpcore")

# Request paths never written to the access log: health checks, and the
# status page's progress polling (every 2 seconds during a scan) and the
# metadata matcher panel's (every 3 seconds while Admin → Metadata is open).
_QUIET_PATHS = ("/healthz", "/favicon.ico", "/api/v1/stats", "/api/v1/metadata/status")


class _ComponentFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "component"):
            label = "OTHER"
            for prefix, name in _COMPONENTS.items():
                if record.name == prefix or record.name.startswith(prefix + "."):
                    label = name
                    break
            record.component = label
        return True


class _QuietAccessFilter(logging.Filter):
    """Drop health checks and cover thumbnails from uvicorn's access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "uvicorn.access":
            return True
        args = record.args if isinstance(record.args, tuple) else ()
        path = str(args[2]) if len(args) > 2 else ""
        path = path.split("?", 1)[0]
        if path in _QUIET_PATHS:
            return False
        return not (path.startswith("/api/v1/items/") and path.endswith("/cover"))


def setup_logging(level: str, log_dir: Path | None, retention_days: int = 14) -> Path | None:
    """Configure logging. Returns the log file path, or None if file logging is off."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = logging.Formatter(FORMAT, DATEFMT)
    filters: list[logging.Filter] = [_ComponentFilter(), _QuietAccessFilter()]

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    for f in filters:
        console.addFilter(f)
    root.addHandler(console)

    for name in _NOISY:
        logging.getLogger(name).setLevel(logging.WARNING)
    # uvicorn's loggers should flow into ours instead of printing their own way.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True

    log_file = None
    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "scans").mkdir(exist_ok=True)
            if not os.access(log_dir, os.W_OK):
                raise PermissionError(f"{log_dir} is not writable")
            log_file = log_dir / LOG_FILE
            file_handler = logging.handlers.TimedRotatingFileHandler(
                log_file,
                when="midnight",
                backupCount=retention_days,
                encoding="utf-8",
                utc=False,  # rotate at local midnight (TZ)
            )
            file_handler.setFormatter(formatter)
            for f in filters:
                file_handler.addFilter(f)
            root.addHandler(file_handler)
        except OSError as exc:
            log_file = None
            logging.getLogger("glossbox").error(
                "Cannot write log files to %s (%s). Logging to the console only. "
                "Check the folder exists and is writable by uid 1000.",
                log_dir,
                exc,
            )
    return log_file
