"""Backups pages: list, make, download and restore backups from the browser.

/backups                     list of backups, "Back up now"
/backups/restore?file=NAME   what is in a backup, and a confirm-to-restore form
/backups/download?file=NAME  download one backup
"""

from __future__ import annotations

import json
import zipfile
from html import escape

from glossbox.backup import BackupError, BackupInfo, resolve_backup
from glossbox.config import Settings
from glossbox.statuspage import CSS, nav


def _size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _page(title: str, version: str, body: str, script: str = "") -> str:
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
  {nav("/backups")}
</header>
<main>
{body}
</main>
<script>{script}</script>
</body>
</html>"""


def render_index(
    settings: Settings,
    version: str,
    backups: list[BackupInfo],
    folder_ok: bool,
    running: bool,
    last_error: str | None,
) -> str:
    schedule = (
        f"every {settings.backup_interval_hours} hour(s)"
        if settings.backup_interval_hours > 0
        else "off (manual only)"
    )
    warn = ""
    if not folder_ok:
        warn = (
            "<p><span class='st st-failed'>Backups cannot be written</span> The backup "
            f"folder <code>{escape(str(settings.backup_dir))}</code> is missing or not "
            "writable. Check the backups mount in docker-compose.yml and that the folder "
            "is writable by uid 1000.</p>"
        )
    elif last_error:
        warn = f"<p><span class='st st-failed'>Last backup failed</span> {escape(last_error)}</p>"

    rows = (
        "".join(
            f"<tr><td class=path>{escape(b.name)}</td>"
            f"<td>{b.created.strftime('%Y-%m-%d %H:%M UTC')}</td>"
            f"<td class=n>{_size(b.size)}</td>"
            f"<td><a href='/backups/download?file={escape(b.name, quote=True)}'>Download</a>"
            f" &nbsp; <a href='/backups/restore?file={escape(b.name, quote=True)}'>Restore…</a>"
            "</td></tr>"
            for b in backups
        )
        or "<tr><td colspan=4 class=muted>No backups yet.</td></tr>"
    )

    body = f"""
  {warn}
  <div class=bar>
    <button id=now {"disabled" if running or not folder_ok else ""}>
      {"Backup running…" if running else "Back up now"}</button>
    <span class=muted id=msg></span>
  </div>
  <table>
    <tr><th>Setting</th><th>Value</th></tr>
    <tr><td>Backup folder</td><td><code>{escape(str(settings.backup_dir))}</code></td></tr>
    <tr><td>Schedule</td><td>{schedule}</td></tr>
    <tr><td>Backups kept</td><td>newest {settings.backup_keep}</td></tr>
    <tr><td>Cover thumbnails</td><td>{
        "included" if settings.backup_include_covers else "not included (a rescan rebuilds them)"
    }</td></tr>
  </table>

  <h2>Backups ({len(backups)})</h2>
  <table><tr><th>File</th><th>Made</th><th class=n>Size</th><th></th></tr>
    {rows}
  </table>
"""
    script = """
const b = document.getElementById('now');
b.addEventListener('click', async () => {
  b.disabled = true; b.textContent = 'Backing up…';
  const r = await fetch('/api/v1/backup', { method: 'POST' });
  const d = await r.json().catch(() => ({}));
  document.getElementById('msg').textContent =
    r.ok ? 'Done: ' + d.file : 'Failed: ' + (d.detail || r.status);
  setTimeout(() => location.reload(), r.ok ? 800 : 4000);
});
"""
    return _page("Backups", version, body, script)


def read_manifest(settings: Settings, name: str) -> dict:
    path = resolve_backup(settings, name)
    try:
        with zipfile.ZipFile(path) as zf:
            return json.loads(zf.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise BackupError(f"{name} is not a readable Glossbox backup: {exc}") from exc


def render_restore(settings: Settings, version: str, name: str) -> str:
    manifest = read_manifest(settings, name)
    counts = manifest.get("counts", {})
    body = f"""
  <div class=bar><a class=btn href="/backups">&larr; All backups</a></div>
  <h2>Restore {escape(name)}</h2>
  <table>
    <tr><th>In this backup</th><th></th></tr>
    <tr><td>Made</td><td>{escape(str(manifest.get("created_utc", "?")))} (UTC)</td></tr>
    <tr><td>Made by Glossbox</td><td>{escape(str(manifest.get("glossbox_version", "?")))}</td></tr>
    <tr><td>Libraries / items / users</td><td>{counts.get("libraries", "?")} /
      {counts.get("items", "?"):,} / {counts.get("users", "?")}</td></tr>
    <tr><td>Cover thumbnails</td><td>{
        "included" if manifest.get("includes_covers") else "not included"
    }</td></tr>
  </table>

  <h2>What happens</h2>
  <ol>
    <li>Scans and backups are paused, and a fresh backup of the <b>current</b> state is
      made first, so you can undo this restore.</li>
    <li>The current database is also kept next to it as
      <code>glossbox.db.before-restore-&lt;time&gt;</code> in the config folder.</li>
    <li>The database from this backup replaces it. Your library files are not touched.</li>
    <li>Run a scan afterwards so the index catches up with any files added or removed
      since this backup was made.</li>
  </ol>

  <p>Type <b>RESTORE</b> to confirm:</p>
  <div class=bar>
    <input id=confirm autocomplete=off
      style="font:inherit;padding:.35rem;border-radius:6px;border:1px solid var(--line);
      background:var(--card);color:var(--fg)">
    <button id=go disabled>Restore this backup</button>
    <span class=muted id=msg></span>
  </div>
"""
    script = f"""
const c = document.getElementById('confirm'), g = document.getElementById('go');
c.addEventListener('input', () => {{ g.disabled = c.value !== 'RESTORE'; }});
g.addEventListener('click', async () => {{
  g.disabled = true; g.textContent = 'Restoring…';
  const r = await fetch('/api/v1/backups/restore', {{
    method: 'POST', headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify({{ file: {json.dumps(name)}, confirm: c.value }})
  }});
  const d = await r.json().catch(() => ({{}}));
  document.getElementById('msg').textContent = r.ok
    ? 'Restored. Safety backup: ' + d.safety_backup + '. Run a scan to catch up.'
    : 'Failed: ' + (d.detail || r.status);
  if (r.ok) {{ g.textContent = 'Restored'; c.disabled = true; }}
  else {{ g.disabled = false; g.textContent = 'Restore this backup'; }}
}});
"""
    return _page(f"Restore {name}", version, body, script)
