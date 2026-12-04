"""Log pages: list, read and download log files from the browser.

/logs                     list of log files and scan reports
/logs/view?file=NAME      read one file (last lines first-class, optional filter)
/logs/download?file=NAME  download one file
/logs/download-all        every log file in one zip, for troubleshooting

Only files inside the log folder that look like Glossbox logs can be opened;
anything else (or a path trying to escape the folder) gets a 404.
"""

from __future__ import annotations

import io
import re
import time
import zipfile
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from glossbox.statuspage import CSS, nav

_ALLOWED = re.compile(r"^(glossbox\.log(\.\d{4}-\d{2}-\d{2})?|scans/[A-Za-z0-9._-]+\.log)$")
MAX_REPORTS_LISTED = 300
TAIL_CHOICES = (500, 2000, 10000)


class LogNotFound(Exception):
    pass


def resolve(log_dir: Path, name: str) -> Path:
    """Map a requested name to a real file in the log folder, or raise LogNotFound."""
    if not _ALLOWED.match(name or ""):
        raise LogNotFound(name)
    base = log_dir.resolve()
    path = (log_dir / name).resolve()
    if base not in path.parents or not path.is_file():
        raise LogNotFound(name)
    return path


def list_files(log_dir: Path) -> tuple[list[Path], list[Path]]:
    if not log_dir.is_dir():
        return [], []
    main = sorted(
        (p for p in log_dir.glob("glossbox.log*") if p.is_file()),
        key=lambda p: (p.name != "glossbox.log", p.name),
        reverse=False,
    )
    # newest rotated files first, after today's log
    main = main[:1] + sorted(main[1:], key=lambda p: p.name, reverse=True)
    scans_dir = log_dir / "scans"
    reports = (
        sorted((p for p in scans_dir.glob("*.log") if p.is_file()), reverse=True)
        if scans_dir.is_dir()
        else []
    )
    return main, reports


def tail(path: Path, lines: int) -> tuple[list[str], bool]:
    """Last `lines` lines of a file, read from the end. Returns (lines, truncated)."""
    block = 64 * 1024
    with path.open("rb") as fh:
        fh.seek(0, io.SEEK_END)
        end = fh.tell()
        data = b""
        pos = end
        while pos > 0 and data.count(b"\n") <= lines:
            step = min(block, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
    text = data.decode("utf-8", errors="replace").splitlines()
    truncated = pos > 0 or len(text) > lines
    return text[-lines:], truncated


def _size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _when(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%d %H:%M UTC")


def _page(title: str, version: str, body: str) -> str:
    return f"""<!doctype html>
<html lang=en>
<head>
<meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>{escape(title)} - Glossbox</title>
<style>{CSS}</style>
</head>
<body>
<header>
  <h1>Glossbox<small>v{escape(version)}</small></h1>
  <span class=grow></span>
  {nav("/logs")}
</header>
<main>
{body}
</main>
</body>
</html>"""


def _row(log_dir: Path, path: Path, label: str) -> str:
    name = path.relative_to(log_dir).as_posix()
    q = escape(name, quote=True)
    return (
        f"<tr><td class=path>{escape(label)}</td><td>{_when(path)}</td>"
        f"<td class=n>{_size(path.stat().st_size)}</td>"
        f"<td><a href='/logs/view?file={q}'>View</a> &nbsp; "
        f"<a href='/logs/download?file={q}'>Download</a></td></tr>"
    )


def render_index(log_dir: Path, version: str, file_logging: bool) -> str:
    main, reports = list_files(log_dir)
    warn = (
        ""
        if file_logging
        else (
            "<p><span class='st st-failed'>Not writing log files</span> "
            f"The log folder <code>{escape(str(log_dir))}</code> is missing or not writable. "
            "Check the logs mount in docker-compose.yml and that the folder is writable by "
            "uid 1000.</p>"
        )
    )
    main_rows = "".join(_row(log_dir, p, p.name) for p in main) or (
        "<tr><td colspan=4 class=muted>No log files yet.</td></tr>"
    )
    report_rows = "".join(
        _row(log_dir, p, p.name.removesuffix(".log").replace("_", " ", 2))
        for p in reports[:MAX_REPORTS_LISTED]
    ) or (
        "<tr><td colspan=4 class=muted>No scan reports yet. A report is written whenever a "
        "scan adds, updates or removes files, or hits errors.</td></tr>"
    )
    more = (
        f"<p class=muted>Showing the newest {MAX_REPORTS_LISTED} of {len(reports)} reports. "
        "Download all to get the rest.</p>"
        if len(reports) > MAX_REPORTS_LISTED
        else ""
    )
    body = f"""
  {warn}
  <div class=bar>
    <a class=btn href="/logs/view?file=glossbox.log">Open today's log</a>
    <a class=btn href="/logs/download-all">Download all logs (zip)</a>
    <span class=muted>Folder: <code>{escape(str(log_dir))}</code></span>
  </div>

  <h2>Application log</h2>
  <table><tr><th>File</th><th>Last written</th><th class=n>Size</th><th></th></tr>
    {main_rows}
  </table>

  <h2>Scan reports</h2>
  <p class=muted>One report per scan that changed something or hit errors. Each failed
  file is listed with a plain-English reason and the technical detail.</p>
  <table><tr><th>Scan</th><th>Written</th><th class=n>Size</th><th></th></tr>
    {report_rows}
  </table>
  {more}
"""
    return _page("Logs", version, body)


def _classify(line: str) -> str:
    if "  ERROR  " in line or "  CRITICAL" in line or "Traceback" in line:
        return "e"
    if "  WARNING  " in line or line.startswith("    Why:"):
        return "w"
    return ""


def render_view(log_dir: Path, name: str, version: str, lines: int, problems_only: bool) -> str:
    path = resolve(log_dir, name)
    text, truncated = tail(path, lines)
    if problems_only:
        text = [ln for ln in text if _classify(ln)]
    rendered = "\n".join(
        f"<span class={cls}>{escape(ln)}</span>" if (cls := _classify(ln)) else escape(ln)
        for ln in text
    )
    q = escape(name, quote=True)
    is_report = name.startswith("scans/")
    options = "".join(
        f"<option value={n} {'selected' if n == lines else ''}>last {n:,} lines</option>"
        for n in TAIL_CHOICES
    )
    note = (
        f"<p class=muted>Showing the last {lines:,} lines. Download the file for all of it.</p>"
        if truncated
        else ""
    )
    scroll = (
        ""
        if is_report
        else ("<script>const p=document.getElementById('log');p.scrollTop=p.scrollHeight;</script>")
    )
    body = f"""
  <div class=bar>
    <a class=btn href="/logs">&larr; All logs</a>
    <strong class=path>{escape(name)}</strong>
    <span class=grow></span>
    <form method=get action="/logs/view" class=bar style="margin:0">
      <input type=hidden name=file value="{q}">
      <select name=lines onchange="this.form.submit()">{options}</select>
      <label><input type=checkbox name=problems value=1 {"checked" if problems_only else ""}
        onchange="this.form.submit()"> Warnings and errors only</label>
    </form>
    <a class=btn href="/logs/download?file={q}">Download</a>
  </div>
  {note}
  <pre class=log id=log>{rendered or "<span class=muted>(nothing to show)</span>"}</pre>
  {scroll}
"""
    return _page(name, version, body)


def build_zip(log_dir: Path) -> bytes:
    main, reports = list_files(log_dir)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in [*main, *reports]:
            zf.write(path, path.relative_to(log_dir).as_posix())
    return buf.getvalue()


def zip_name() -> str:
    return time.strftime("glossbox-logs-%Y%m%d-%H%M%S.zip", time.gmtime())
