"""Command line: `glossbox serve`, `glossbox scan`, `glossbox stats`."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from glossbox import __version__, db
from glossbox.config import ConfigError, Settings
from glossbox.logsetup import setup_logging


def _prepare(settings: Settings) -> None:
    conn = db.connect(settings.db_path)
    try:
        db.migrate(conn)
        db.sync_libraries(conn, settings.libraries)
    finally:
        conn.close()
    settings.covers_dir.mkdir(parents=True, exist_ok=True)


def cmd_serve(settings: Settings, _args: argparse.Namespace) -> int:
    import uvicorn

    from glossbox.app import create_app

    if not settings.libraries:
        logging.getLogger("glossbox").warning(
            "GLOSSBOX_LIBRARIES is empty: nothing will be scanned"
        )
    app = create_app(settings)
    # log_config=None: uvicorn uses our logging setup (readable format, log file,
    # no health-check noise) instead of configuring its own.
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        log_config=None,
    )
    return 0


def cmd_scan(settings: Settings, args: argparse.Namespace) -> int:
    from glossbox.scanner import Scanner

    _prepare(settings)
    results = Scanner(settings).scan_all(only_library=args.library)
    if results is None:
        print("A scan is already running.", file=sys.stderr)
        return 1
    if args.library and not results:
        print(f"No library named {args.library!r}.", file=sys.stderr)
        return 1
    for r in results:
        line = (
            f"{r.library}: {r.added} added, {r.updated} updated, {r.removed} removed, "
            f"{r.unchanged} unchanged, {r.errors} errors [{r.status}]"
        )
        print(line + (f" - {r.message}" if r.message else ""))
    return 0 if all(r.status != "failed" for r in results) else 2


def cmd_stats(settings: Settings, _args: argparse.Namespace) -> int:
    _prepare(settings)
    conn = db.connect(settings.db_path)
    try:
        rows = conn.execute(
            """
            SELECT l.name, l.kind, COUNT(i.id) AS items,
                   SUM(CASE WHEN i.error IS NOT NULL THEN 1 ELSE 0 END) AS errors
            FROM libraries l LEFT JOIN items i ON i.library_id = l.id
            GROUP BY l.id ORDER BY l.name
            """
        ).fetchall()
    finally:
        conn.close()
    print(json.dumps([dict(r) for r in rows], indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="glossbox", description="Glossbox library server")
    parser.add_argument("--version", action="version", version=f"glossbox {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the web server (and scheduled scans)")
    scan = sub.add_parser("scan", help="scan libraries once and exit")
    scan.add_argument("--library", help="only scan the library with this name")
    sub.add_parser("stats", help="print item counts per library")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 78  # EX_CONFIG
    log_file = setup_logging(
        settings.log_level,
        settings.log_dir if args.command != "stats" else None,
        settings.log_retention_days,
    )
    logging.getLogger("glossbox").info(
        "Glossbox %s starting (%s)%s",
        __version__,
        args.command,
        f", logging to {log_file}" if log_file else "",
    )

    commands = {"serve": cmd_serve, "scan": cmd_scan, "stats": cmd_stats}
    return commands[args.command](settings, args)


if __name__ == "__main__":
    raise SystemExit(main())
