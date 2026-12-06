"""Admin → Status: libraries, scans with a live progress bar, errors, backups.

Returns the page body; app.py wraps it in the shared layout.
"""

from __future__ import annotations

import json

from glossbox.explain import explain
from glossbox.layout import e
from glossbox.timefmt import local, zone_name

MODE_TEXT = {
    "normal": "Scanning",
    "full": "Full rescan of",
    "retry-failed": "Retrying failed files in",
}


def _size(n: int | None) -> str:
    if not n:
        return ""
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def render(
    version: str,
    scans: list[dict],
    libraries: list[dict],
    last_scans: list[dict],
    recent: list[dict],
    errors: list[dict],
    backup_note: str = "",
) -> str:
    version = e(version)
    runs = {s["library"]: s for s in last_scans}
    active = {p["library"]: p for p in scans}
    lib_rows = []
    for lib in libraries:
        s = runs.get(lib["name"], {})
        status = s.get("status") or "never scanned"
        cls = {"ok": "ok", "warning": "warn", "failed": "bad"}.get(status, "")
        busy = lib["name"] in active
        if busy:
            status, cls = "scanning", "info"
        dis = "disabled" if busy else ""
        name = e(lib["name"])
        buttons = (
            f"<div class=row-actions data-library='{name}'>"
            f"<button class='btn sm scan' data-mode=normal {dis} title='Read new and changed files in {name}'>Scan</button>"
            f"<button class='btn sm scan' data-mode=retry-failed {dis} title='Re-read the files in {name} that failed last time'>Retry failed</button>"
            f"<button class='btn sm scan' data-mode=full {dis} title='Re-read every file in {name}'>Full</button>"
            "</div>"
        )
        lib_rows.append(
            "<tr>"
            f"<td><a href='/library/{int(lib['id'])}'>{name}</a></td><td>{e(lib['kind'])}</td>"
            f"<td class=n>{int(lib['items'] or 0):,}</td>"
            f"<td class=n>{int(lib['with_cover'] or 0):,}</td>"
            f"<td class=n>{int(lib['warnings'] or 0):,}</td>"
            f"<td class=n>{int(lib['errors'] or 0):,}</td>"
            f"<td><span class='badge {cls}'>{e(status)}</span></td>"
            f"<td>{e(local(s.get('finished_at') or s.get('started_at')))}</td>"
            f"<td class=n>{e(s.get('added', ''))} / {e(s.get('updated', ''))} / "
            f"{e(s.get('removed', ''))}</td>"
            f"<td>{buttons}</td>"
            "</tr>"
        )
    if not lib_rows:
        lib_rows.append(
            "<tr><td colspan=10 class=muted>No libraries configured. Set GLOSSBOX_LIBRARIES.</td></tr>"
        )

    cards = []
    for item in recent:
        cover = (
            f"<img loading=lazy src='/api/v1/items/{int(item['id'])}/cover' alt=''>"
            if item["has_cover"]
            else "<div class=nocover>no cover</div>"
        )
        when = " ".join(
            str(x) for x in (item.get("issue"), item.get("release_date") or item.get("year")) if x
        )
        cards.append(
            f"<a class=tile href='/item/{int(item['id'])}' data-item='{int(item['id'])}' title='{e(item['rel_path'])}'>"
            f"<div class=cover>{cover}</div>"
            f"<div class=name>{e(item.get('series') or item.get('title'))}</div>"
            f"<div class=sub>{e(when)}</div></a>"
        )

    error_rows = [
        f"<tr><td>{e(x['library'])}</td><td class=path><a href='/item/{int(x['id'])}'>"
        f"{e(x['rel_path'])}</a></td>"
        f"<td>{e(explain(x['error']))}<br><small>{e(x['error'])}</small></td>"
        f"<td class=n>{_size(x.get('size'))}</td></tr>"
        for x in errors
    ]
    all_busy = bool(libraries) and all(lib["name"] in active for lib in libraries)
    dis_all = "disabled" if all_busy else ""

    return f"""
  <div class=page-header>
    <div><div class=pretitle>Admin</div><h1 class=page-title>Status</h1></div>
    <span class=grow></span>
    <div class=actions data-library=''>
      <button class="btn primary scan" data-mode=normal {dis_all}
        title="Read new and changed files in every library, all at once">Scan all</button>
      <button class="btn scan" data-mode=retry-failed {dis_all}
        title="Re-read the files that failed last time, in every library">Retry failed</button>
      <button class="btn scan" data-mode=full {dis_all}
        title="Re-read every file in every library">Full rescan</button>
    </div>
  </div>
  <div id=scans class=stack style="margin-bottom:1rem"></div>
  <section id=matcher-mini class=card style="margin-bottom:1rem" hidden></section>
  <div class="alert info">Read-only for now, and there is no login yet, so keep Glossbox on a
  trusted network. Times are shown in {e(zone_name())}. {backup_note}</div>

  <div class=card><div class=table-wrap><table>
    <tr><th>Library</th><th>Kind</th><th class=n>Items</th><th class=n>Covers</th>
      <th class=n>Warnings</th><th class=n>Errors</th><th>Last scan</th><th>Finished</th>
      <th class=n>Added / updated / removed</th><th>Scan this library</th></tr>
    {"".join(lib_rows)}
  </table></div></div>
  <p class=muted>Libraries scan at the same time, each on its own. Starting a scan for a
  library that is already scanning does nothing.</p>

  <div class=section-title>Recently added</div>
  {
        "<div class=grid>" + "".join(cards) + "</div>"
        if cards
        else "<p class=muted>Nothing indexed yet.</p>"
    }

  <div class=section-title>Files with errors ({len(error_rows)})</div>
  <p class=muted>Full details for each scan are in the <a href="/logs">scan reports</a>.</p>
  {
        "<div class=card><div class=table-wrap><table><tr><th>Library</th><th>File</th><th>Why</th><th class=n>Size</th></tr>"
        + "".join(error_rows)
        + "</table></div></div>"
        if error_rows
        else "<p class=muted>None.</p>"
    }

<script src="/static/metadata.js?v={version}" defer></script>
<script>
const MODES = {{ 'normal': 'Scanning', 'full': 'Full rescan of', 'retry-failed': 'Retrying failed files in' }};
const START = {json.dumps(scans)};
function fmt(s) {{
  if (s == null) return '';
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = s % 60;
  return h ? h + 'h ' + String(m).padStart(2, '0') + 'm' : m ? m + 'm ' + String(sec).padStart(2, '0') + 's' : sec + 's';
}}
function esc(t) {{ const d = document.createElement('div'); d.textContent = t; return d.innerHTML; }}
function draw(list) {{
  const box = document.getElementById('scans');
  box.innerHTML = list.map(p => {{
    const known = !p.counting && p.total;
    const count = known
      ? p.done.toLocaleString() + ' / ' + p.total.toLocaleString() + ' files (' + p.percent + '%) · ' +
        p.read.toLocaleString() + ' read'
      : 'Listing files…';
    const eta = known ? (p.eta_seconds != null ? 'about ' + fmt(p.eta_seconds) + ' left' : 'working out time left…') : '';
    return '<div class=card><div class=card-body>' +
      '<div style="display:flex;gap:1rem;align-items:baseline;flex-wrap:wrap;margin-bottom:.5rem">' +
      '<b>' + esc((MODES[p.mode] || 'Scanning') + ' ' + p.library) + '</b>' +
      '<span class=muted>' + count + '</span><span class=grow></span><span class=muted>' + eta + '</span></div>' +
      '<div class="progress' + (known ? '' : ' indeterminate') + '"><div style="width:' + (known ? p.percent : 35) + '%"></div></div>' +
      '</div></div>';
  }}).join('');
}}
document.querySelectorAll('button.scan').forEach(b => b.addEventListener('click', async () => {{
  const mode = b.dataset.mode;
  const lib = b.closest('[data-library]').dataset.library;
  const what = lib ? lib : 'every library';
  if (mode === 'full' && !confirm(
      'Full rescan re-reads every file in ' + what + ' and rebuilds every cover. With a large ' +
      'library this can take hours. Start it?')) return;
  b.disabled = true;
  const q = new URLSearchParams({{ mode: mode }});
  if (lib) q.set('library', lib);
  const r = await fetch('/api/v1/scan?' + q.toString(), {{ method: 'POST' }});
  if (!r.ok) {{ const d = await r.json().catch(() => ({{}})); alert(d.detail || 'Could not start the scan.'); }}
  setTimeout(poll, 400);
}}));
let wasRunning = START.length > 0;
async function poll() {{
  const s = await (await fetch('/api/v1/stats')).json();
  draw(s.progress || []);
  if (!s.scan_running) {{ if (wasRunning) location.reload(); return; }}
  wasRunning = true;
  setTimeout(poll, 2000);
}}
draw(START);
if (START.length) poll();
</script>
"""
