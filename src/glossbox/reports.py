"""Scan reports: one readable text file per scan that changed something.

Written to <log dir>/scans/<date>_<time>_<library>.log. Scans that found
nothing new (the hourly rescans) only get a single line in the main log, so
the folder does not fill up with empty reports.
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

from glossbox import __version__
from glossbox.explain import WARNING_KINDS, explain, warning_kinds
from glossbox.timefmt import local, parse_utc, stamp

if TYPE_CHECKING:
    from glossbox.config import Settings
    from glossbox.scanner import ScanResult

log = logging.getLogger(__name__)

MAX_LISTED = 2000  # cap per section so one huge change cannot make a giant file


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "library"


def _size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def render_report(result: ScanResult, library_path: Path) -> str:
    from glossbox.scanner import MODE_LABELS, format_duration

    lines = [
        f"Glossbox {__version__} - scan report",
        "=" * 60,
        f"Library   : {result.library}",
        f"Scan type : {MODE_LABELS.get(result.mode, result.mode)}",
        f"Folder    : {library_path}",
        f"Started   : {local(result.started_at, seconds=True)}",
        f"Duration  : {format_duration(result.duration_seconds)}",
        f"Status    : {result.status.upper()}",
    ]
    if result.message:
        lines.append(f"Note      : {result.message}")
    lines += [
        "",
        "Summary",
        "-" * 60,
        f"  Added      {result.added:>10,}",
        f"  Updated    {result.updated:>10,}",
        f"  Moved      {result.moved:>10,}   (same file, new place or name)",
        f"  Removed    {result.removed:>10,}   (from the index only; files are never deleted)",
        f"  Unchanged  {result.unchanged:>10,}",
        f"  Errors     {result.errors:>10,}",
        f"  Warnings   {len(result.warnings):>10,}",
    ]
    totals = result.totals or {}
    if totals:
        unreadable = totals.get("unreadable", [])
        all_warnings = totals.get("warnings", [])
        lines += [
            "",
            "Whole library now (not just the files read in this scan)",
            "-" * 60,
            f"  Items          {totals.get('items', 0):>10,}",
            f"  Unreadable     {len(unreadable):>10,}",
            f"  Worth a look   {len(all_warnings):>10,}",
        ]
        if all_warnings:
            counts = {k: 0 for k in WARNING_KINDS}
            for _rel, warning in all_warnings:
                for kind in warning_kinds(warning):
                    counts[kind] += 1
            lines += [f"      {n:>6,}  {WARNING_KINDS[k]}" for k, n in counts.items() if n]

    if result.warnings:
        counts = {k: 0 for k in WARNING_KINDS}
        for _rel, warning in result.warnings:
            for kind in warning_kinds(warning):
                counts[kind] += 1
        lines += ["", "Warnings by type", "-" * 60]
        lines += [f"  {n:>6,}  {WARNING_KINDS[k]}" for k, n in counts.items() if n]
        lines += [
            "",
            f"Read, but worth a look ({len(result.warnings):,})",
            "-" * 60,
        ]
        for rel, warning in result.warnings[:MAX_LISTED]:
            lines += [f"* {rel}", f"    Note:   {warning}", ""]
        if len(result.warnings) > MAX_LISTED:
            lines.append(f"... and {len(result.warnings) - MAX_LISTED:,} more")

    if result.failures:
        lines += ["", f"Files that could not be read ({len(result.failures):,})", "-" * 60]
        for rel, error, size in result.failures[:MAX_LISTED]:
            lines += [
                f"* {rel}" + (f"  [{_size(size)}]" if size else ""),
                f"    Why:    {explain(error)}",
                f"    Detail: {error}",
                "",
            ]
        if len(result.failures) > MAX_LISTED:
            lines.append(f"... and {len(result.failures) - MAX_LISTED:,} more")

    this_scan = {rel for rel, _e, _s in result.failures}
    earlier = [x for x in (result.totals or {}).get("unreadable", []) if x[0] not in this_scan]
    if earlier:
        lines += [
            "",
            f"Still unreadable from earlier scans ({len(earlier):,})",
            "-" * 60,
            "These were not read again this time (unchanged since they failed).",
            "Replace them, then use Retry failed.",
            "",
        ]
        for rel, error, size in earlier[:MAX_LISTED]:
            lines += [
                f"* {rel}" + (f"  [{_size(size)}]" if size else ""),
                f"    Why:    {explain(error)}",
                "",
            ]
        if len(earlier) > MAX_LISTED:
            lines.append(f"... and {len(earlier) - MAX_LISTED:,} more")

    if result.moved_paths:
        lines += [
            "",
            f"Moved or renamed ({len(result.moved_paths):,})",
            "-" * 60,
            "Same file in a new place: it keeps its entry, cover and online details.",
            "",
        ]
        for old_rel, new_rel in result.moved_paths[:MAX_LISTED]:
            lines += [f"* {old_rel}", f"    now:  {new_rel}"]
        if len(result.moved_paths) > MAX_LISTED:
            lines.append(f"... and {len(result.moved_paths) - MAX_LISTED:,} more")

    if result.added_paths:
        lines += ["", f"Added ({len(result.added_paths):,})", "-" * 60]
        lines += [f"* {rel}" for rel in result.added_paths[:MAX_LISTED]]
        if len(result.added_paths) > MAX_LISTED:
            lines.append(f"... and {len(result.added_paths) - MAX_LISTED:,} more")

    if result.removed_paths:
        lines += ["", f"Removed from the index ({len(result.removed_paths):,})", "-" * 60]
        lines += [f"* {rel}" for rel in result.removed_paths[:MAX_LISTED]]
        if len(result.removed_paths) > MAX_LISTED:
            lines.append(f"... and {len(result.removed_paths) - MAX_LISTED:,} more")

    return "\n".join(lines).rstrip() + "\n"


def write_report(settings: Settings, result: ScanResult, library_path: Path) -> Path | None:
    folder = settings.scan_reports_dir
    started = parse_utc(result.started_at)
    path = folder / f"{stamp(started)}_{_safe(result.library)}.log"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(render_report(result, library_path), encoding="utf-8")
    except OSError as exc:
        log.warning("Could not write scan report %s: %s", path, exc)
        return None
    log.info("Scan report written: scans/%s", path.name)
    return path


def prune_reports(settings: Settings) -> int:
    """Delete scan reports older than the retention period. Returns how many."""
    folder = settings.scan_reports_dir
    if not folder.is_dir():
        return 0
    cutoff = time.time() - settings.log_retention_days * 86400
    removed = 0
    for report in folder.glob("*.log"):
        try:
            if report.stat().st_mtime < cutoff:
                report.unlink()
                removed += 1
        except OSError:
            continue
    return removed
