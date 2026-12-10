"""Command line: serve, scan, stats, backup, backups, restore."""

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
    from glossbox.resources import log_limits

    log_limits(settings.metadata_ocr)
    if settings.metadata_ocr:
        from glossbox.metadata.covertext import missing_text, ocr_engine

        if ocr_engine() is None:
            logging.getLogger("glossbox").warning(missing_text())
    app = create_app(settings)  # also brings the database up to date
    from glossbox import auth, db

    conn = db.connect(settings.db_path)
    try:
        if not auth.any_users(conn):
            logging.getLogger("glossbox").warning(
                "No accounts yet: open Glossbox in a browser to create the owner account"
            )
    finally:
        conn.close()
    if settings.recovery:
        auth.announce_recovery(settings.db_path)
    # log_config=None: uvicorn uses our logging setup (readable format, log file,
    # no health-check noise) instead of configuring its own.
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        log_config=None,
        # X-Forwarded-For / -Proto are only believed from these addresses, so
        # behind a reverse proxy Glossbox sees the real client and https.
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxies or "127.0.0.1",
    )
    return 0


def cmd_scan(settings: Settings, args: argparse.Namespace) -> int:
    from glossbox.scanner import Scanner

    _prepare(settings)
    mode = "full" if args.full else "retry-failed" if args.retry_failed else "normal"
    results = Scanner(settings).scan_all(only_library=args.library, mode=mode)
    if results is None:
        print("A scan is already running.", file=sys.stderr)
        return 1
    if args.library and not results:
        print(f"No library named {args.library!r}.", file=sys.stderr)
        return 1
    for r in results:
        line = (
            f"{r.library}: {r.added} added, {r.updated} updated, {r.removed} removed, "
            f"{r.unchanged} unchanged, {r.errors} errors, {len(r.warnings)} warnings "
            f"[{r.status}]"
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


def cmd_backup(settings: Settings, _args: argparse.Namespace) -> int:
    from glossbox.backup import BackupError, create_backup

    _prepare(settings)
    try:
        info = create_backup(settings)
    except BackupError as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    print(f"Backup written: {info.path}")
    return 0


def cmd_backups(settings: Settings, _args: argparse.Namespace) -> int:
    from glossbox.backup import list_backups

    backups = list_backups(settings)
    if not backups:
        print(f"No backups in {settings.backup_dir}")
        return 0
    for b in backups:
        print(f"{b.name}  {b.created:%Y-%m-%d %H:%M} UTC  {b.size / 1048576:.1f} MB")
    return 0


def cmd_restore(settings: Settings, args: argparse.Namespace) -> int:
    from glossbox.backup import BackupError, create_backup, restore_backup

    if not args.yes:
        print(
            "Restore replaces the current database with the backup.\n"
            "Stop the running Glossbox container first, then run this again with --yes:\n"
            "  docker compose stop glossbox\n"
            f"  docker compose run --rm glossbox restore {args.file} --yes\n"
            "  docker compose start glossbox",
            file=sys.stderr,
        )
        return 1
    try:
        if settings.db_path.exists():
            safety = create_backup(settings)
            print(f"Safety backup of the current state: {safety.name}")
        kept = restore_backup(settings, args.file)
    except BackupError as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 1
    _prepare(settings)  # bring an older backup's schema up to date
    print(f"Restored {args.file}.")
    if kept != settings.db_path:
        print(f"Previous database kept as {kept}")
    print("Start Glossbox and run a scan so the index catches up with your files.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="glossbox", description="Glossbox library server")
    parser.add_argument("--version", action="version", version=f"glossbox {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the web server (and scheduled scans)")
    scan = sub.add_parser("scan", help="scan libraries once and exit")
    scan.add_argument("--library", help="only scan the library with this name")
    how = scan.add_mutually_exclusive_group()
    how.add_argument(
        "--full", action="store_true", help="re-read every file, as if the index were empty"
    )
    how.add_argument(
        "--retry-failed",
        action="store_true",
        help="re-read only files that failed last time (plus new or changed files)",
    )
    sub.add_parser("stats", help="print item counts per library")
    sub.add_parser("backup", help="make a backup now")
    sub.add_parser("backups", help="list backups")
    restore = sub.add_parser("restore", help="restore a backup (stop the app first)")
    restore.add_argument("file", help="backup file name, as shown by `glossbox backups`")
    restore.add_argument("--yes", action="store_true", help="confirm the restore")
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 78  # EX_CONFIG
    log_file = setup_logging(
        settings.log_level,
        settings.log_dir if args.command not in {"stats", "backups"} else None,
        settings.log_retention_days,
    )
    from glossbox.timefmt import zone_name

    logging.getLogger("glossbox").info(
        "Glossbox %s starting (%s)%s; times shown in %s",
        __version__,
        args.command,
        f", logging to {log_file}" if log_file else "",
        zone_name(),
    )

    commands = {
        "serve": cmd_serve,
        "scan": cmd_scan,
        "stats": cmd_stats,
        "backup": cmd_backup,
        "backups": cmd_backups,
        "restore": cmd_restore,
    }
    return commands[args.command](settings, args)


if __name__ == "__main__":
    raise SystemExit(main())
