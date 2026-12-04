"""Admin → Status: libraries, scans with a live progress bar, errors, backups.

Returns the page body; app.py wraps it in the shared layout.
"""

from __future__ import annotations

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
    scan_running: bool,
    scanning_library: str | None,
    libraries: list[dict],
    last_scans: list[dict],
    recent: list[dict],
    errors: list[dict],
    backup_note: str = "",
    progress: dict | None = None,
) -> str:
    scans = {s["library"]: s for s in last_scans}
    lib_rows = []
    for lib in libraries:
        s = scans.get(lib["name"], {})
        status = s.get("status") or "never scanned"
        cls = {"ok": "ok", "warning": "warn", "failed": "bad"}.get(status, "")
        lib_rows.append(
            "<tr>"
            f"<td><a href='/library/{int(lib['id'])}'>{e(lib['name'])}</a></td><td>{e(lib['kind'])}</td>"
            f"<td class=n>{int(lib['items'] or 0):,}</td>"
            f"<td class=n>{int(lib['with_cover'] or 0):,}</td>"
            f"<td class=n>{int(lib['warnings'] or 0):,}</td>"
            f"<td class=n>{int(lib['errors'] or 0):,}</td>"
            f"<td><span class='badge {cls}'>{e(status)}</span></td>"
            f"<td>{e(local(s.get('finished_at') or s.get('started_at')))}</td>"
            f"<td class=n>{e(s.get('added', ''))} / {e(s.get('updated', ''))} / "
            f"{e(s.get('removed', ''))}</td>"
            "</tr>"
        )
    if not lib_rows:
        lib_rows.append(
            "<tr><td colspan=9 class=muted>No libraries configured. Set GLOSSBOX_LIBRARIES.</td></tr>"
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
            f"<a class=tile href='/item/{int(item['id'])}' title='{e(item['rel_path'])}'>"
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

    disabled = "disabled" if scan_running else ""
    if progress and not progress.get("counting"):
        bar_cls, width = "progress", f"{progress['percent']}%"
    else:
        bar_cls, width = "progress indeterminate", "35%"
    progress_card = f"""
  <div class=card id=progress-card style="display:{"block" if scan_running else "none"};margin-bottom:1rem">
    <div class=card-body>
      <div style="display:flex;gap:1rem;align-items:baseline;flex-wrap:wrap;margin-bottom:.5rem">
        <b id=p-title>{e(MODE_TEXT.get((progress or {}).get("mode"), "Scanning"))} {e(scanning_library or "")}</b>
        <span class=muted id=p-count></span><span class=grow></span><span class=muted id=p-eta></span>
      </div>
      <div class="{bar_cls}" id=p-bar><div style="width:{width}"></div></div>
    </div>
  </div>"""

    return f"""
  <div class=page-header>
    <div><div class=pretitle>Admin</div><h1 class=page-title>Status</h1></div>
    <span class=grow></span>
    <div class=actions>
      <button class="btn primary scan" data-mode=normal {disabled}
        title="Read new and changed files">Scan now</button>
      <button class="btn scan" data-mode=retry-failed {disabled}
        title="Re-read only the files that failed last time">Retry failed</button>
      <button class="btn scan" data-mode=full {disabled}
        title="Re-read every file, as if the index were empty">Full rescan</button>
    </div>
  </div>
  {progress_card}
  <div class="alert info">Read-only for now, and there is no login yet, so keep Glossbox on a
  trusted network. Times are shown in {e(zone_name())}. {backup_note}</div>

  <div class=card><div class=table-wrap><table>
    <tr><th>Library</th><th>Kind</th><th class=n>Items</th><th class=n>Covers</th>
      <th class=n>Warnings</th><th class=n>Errors</th><th>Last scan</th><th>Finished</th>
      <th class=n>Added / updated / removed</th></tr>
    {"".join(lib_rows)}
  </table></div></div>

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

<script>
const MODES = {{ 'normal': 'Scanning', 'full': 'Full rescan of', 'retry-failed': 'Retrying failed files in' }};
function fmt(s) {{
  if (s == null) return '';
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = s % 60;
  return h ? h + 'h ' + String(m).padStart(2, '0') + 'm' : m ? m + 'm ' + String(sec).padStart(2, '0') + 's' : sec + 's';
}}
document.querySelectorAll('button.scan').forEach(b => b.addEventListener('click', async () => {{
  const mode = b.dataset.mode;
  if (mode === 'full' && !confirm(
      'Full rescan re-reads every file and rebuilds every cover. With a large ' +
      'library this can take hours. Start it?')) return;
  document.querySelectorAll('button.scan').forEach(x => x.disabled = true);
  await fetch('/api/v1/scan?mode=' + encodeURIComponent(mode), {{ method: 'POST' }});
  poll();
}}));
async function poll() {{
  const s = await (await fetch('/api/v1/stats')).json();
  const card = document.getElementById('progress-card');
  if (!s.scan_running) {{ if (card.style.display !== 'none') location.reload(); return; }}
  card.style.display = 'block';
  const p = s.progress, bar = document.getElementById('p-bar');
  document.getElementById('p-title').textContent =
    (MODES[s.scan_mode] || 'Scanning') + ' ' + (s.scanning_library || '');
  if (p && !p.counting && p.total) {{
    bar.className = 'progress';
    bar.firstElementChild.style.width = p.percent + '%';
    document.getElementById('p-count').textContent =
      p.done.toLocaleString() + ' / ' + p.total.toLocaleString() + ' files (' + p.percent + '%)';
    document.getElementById('p-eta').textContent =
      p.eta_seconds != null ? 'about ' + fmt(p.eta_seconds) + ' left' : 'working out time left…';
  }} else {{
    bar.className = 'progress indeterminate';
    document.getElementById('p-count').textContent = 'Listing files…';
    document.getElementById('p-eta').textContent = '';
  }}
  setTimeout(poll, 2000);
}}
{"poll();" if scan_running else ""}
</script>
"""
