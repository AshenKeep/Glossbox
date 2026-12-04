"""The status page served at "/".

A single self-contained HTML page (no build step, no external files): what is
indexed, the last scan of each library, recent covers and files that failed.
The proper web UI with login arrives in Step 2.
"""

from __future__ import annotations

from html import escape

from glossbox.explain import explain

CSS = """
:root { color-scheme: light dark; --bg:#14151a; --fg:#e9e9ee; --mut:#9a9aa8; --card:#1d1f27;
  --line:#2c2f3a; --acc:#e8b04b; }
@media (prefers-color-scheme: light) { :root { --bg:#f6f5f2; --fg:#1b1b1f; --mut:#666;
  --card:#fff; --line:#e2e0da; --acc:#b07a12; } }
* { box-sizing: border-box; }
body { margin:0; font:15px/1.45 system-ui, sans-serif; background:var(--bg); color:var(--fg); }
header { display:flex; align-items:center; gap:1rem; padding:1rem 1.5rem;
  border-bottom:1px solid var(--line); flex-wrap:wrap; }
h1 { margin:0; font-size:1.3rem; letter-spacing:.02em; }
h1 small { color:var(--mut); font-weight:400; font-size:.8rem; margin-left:.4rem; }
.grow { flex:1; }
.pill { padding:.2rem .6rem; border-radius:99px; background:var(--card);
  border:1px solid var(--line); font-size:.85rem; }
button { font:inherit; padding:.4rem .9rem; border-radius:6px; border:1px solid var(--acc);
  background:var(--acc); color:#111; cursor:pointer; }
button.btn { background:var(--card); color:var(--fg); border-color:var(--line); }
button:disabled { opacity:.5; cursor:default; }
a { color:var(--acc); }
main { padding:1.5rem; max-width:1200px; margin:0 auto; }
h2 { font-size:1rem; margin:2rem 0 .7rem; color:var(--mut); text-transform:uppercase;
  letter-spacing:.06em; }
table { width:100%; border-collapse:collapse; background:var(--card); border-radius:8px;
  overflow:hidden; }
th, td { text-align:left; padding:.5rem .7rem; border-bottom:1px solid var(--line);
  vertical-align:top; }
th { font-size:.8rem; color:var(--mut); font-weight:600; }
td.n, th.n { text-align:right; font-variant-numeric:tabular-nums; }
td.path { word-break:break-all; }
.st { font-size:.8rem; padding:.1rem .5rem; border-radius:4px; background:var(--line); }
.st-ok { background:#1f6f43; color:#fff; }
.st-warning { background:#8a6d12; color:#fff; }
.st-failed { background:#8a2323; color:#fff; }
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(130px, 1fr)); gap:1rem; }
figure { margin:0; background:var(--card); border-radius:8px; overflow:hidden;
  border:1px solid var(--line); }
figure img, .nocover { width:100%; aspect-ratio:3/4; object-fit:cover; display:block; }
.nocover { display:grid; place-items:center; color:var(--mut); font-size:.8rem; }
figcaption { padding:.4rem .5rem; font-size:.8rem; }
figcaption b { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
figcaption span { color:var(--mut); }
.muted { color:var(--mut); }
pre.log { background:var(--card); border:1px solid var(--line); border-radius:8px;
  padding:1rem; overflow:auto; font:13px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
  white-space:pre-wrap; word-break:break-word; max-height:75vh; margin:0; }
pre.log .w { color:#e0b341; }
pre.log .e { color:#ff6b6b; font-weight:600; }
nav a { margin-left:1rem; }
nav a.on { color:var(--fg); text-decoration:none; font-weight:600; }
.btn { display:inline-block; padding:.35rem .8rem; border-radius:6px; border:1px solid var(--line);
  background:var(--card); color:var(--fg); text-decoration:none; font-size:.9rem; }
.bar { display:flex; gap:.6rem; align-items:center; flex-wrap:wrap; margin:0 0 1rem; }
select { font:inherit; padding:.3rem; border-radius:6px; background:var(--card); color:var(--fg);
  border:1px solid var(--line); }
"""


def nav(active: str) -> str:
    links = [("/", "Status"), ("/logs", "Logs"), ("/backups", "Backups"), ("/docs", "API docs")]
    return (
        "<nav>"
        + "".join(
            f"<a href='{href}' class='{'on' if href == active else ''}'>{label}</a>"
            for href, label in links
        )
        + "</nav>"
    )


def _e(value: object) -> str:
    return escape("" if value is None else str(value))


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
) -> str:
    scans = {s["library"]: s for s in last_scans}
    lib_rows = []
    for lib in libraries:
        s = scans.get(lib["name"], {})
        status = s.get("status") or "never scanned"
        lib_rows.append(
            "<tr>"
            f"<td>{_e(lib['name'])}</td><td>{_e(lib['kind'])}</td>"
            f"<td class=n>{_e(lib['items'])}</td><td class=n>{_e(lib['with_cover'] or 0)}</td>"
            f"<td class=n>{_e(lib['errors'] or 0)}</td>"
            f"<td><span class='st st-{_e(status.replace(' ', '-'))}'>{_e(status)}</span></td>"
            f"<td>{_e(s.get('finished_at') or s.get('started_at') or '')}</td>"
            f"<td class=n>{_e(s.get('added', ''))} / {_e(s.get('updated', ''))} / "
            f"{_e(s.get('removed', ''))}</td>"
            "</tr>"
        )
    if not lib_rows:
        lib_rows.append(
            "<tr><td colspan=8>No libraries configured. Set GLOSSBOX_LIBRARIES.</td></tr>"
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
            f"<figure title='{_e(item['rel_path'])}'>{cover}"
            f"<figcaption><b>{_e(item.get('series') or item.get('title'))}</b>"
            f"<span>{_e(when)}</span></figcaption></figure>"
        )

    error_rows = [
        f"<tr><td>{_e(e['library'])}</td><td class=path>{_e(e['rel_path'])}</td>"
        f"<td>{_e(explain(e['error']))}<br><small class=muted>{_e(e['error'])}</small></td>"
        f"<td class=n>{_size(e.get('size'))}</td></tr>"
        for e in errors
    ]

    running = f"Scanning {_e(scanning_library) or '…'}" if scan_running else "Idle"
    return f"""<!doctype html>
<html lang=en>
<head>
<meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>Glossbox</title>
<style>{CSS}</style>
</head>
<body>
<header>
  <h1>Glossbox<small>v{_e(version)}</small></h1>
  <span class=pill id=state>{running}</span>
  <span class=grow></span>
  {nav("/")}
  <button class=scan data-mode=normal {"disabled" if scan_running else ""}
    title="Read new and changed files">Scan now</button>
  <button class="scan btn" data-mode=retry-failed {"disabled" if scan_running else ""}
    title="Re-read only the files that failed last time">Retry failed</button>
  <button class="scan btn" data-mode=full {"disabled" if scan_running else ""}
    title="Re-read every file, as if the index were empty">Full rescan</button>
</header>
<main>
  <p class=muted>Status page for Step 1. Read-only, and there is no login yet, so keep
  this on a trusted network.</p>
  {backup_note}

  <h2>Libraries</h2>
  <table>
    <tr><th>Name</th><th>Kind</th><th class=n>Items</th><th class=n>Covers</th>
      <th class=n>Errors</th><th>Last scan</th><th>Finished (UTC)</th>
      <th class=n>Added / updated / removed</th></tr>
    {"".join(lib_rows)}
  </table>

  <h2>Recently added</h2>
  {
        "<div class=grid>" + "".join(cards) + "</div>"
        if cards
        else "<p class=muted>Nothing indexed yet.</p>"
    }

  <h2>Files with errors ({len(error_rows)})</h2>
  <p class=muted>Full details for each scan are in the <a href="/logs">scan reports</a>.</p>
  {
        "<table><tr><th>Library</th><th>File</th><th>Why</th><th class=n>Size</th></tr>"
        + "".join(error_rows)
        + "</table>"
        if error_rows
        else "<p class=muted>None.</p>"
    }
</main>
<script>
const LABELS = {{
  'normal': 'Scanning', 'full': 'Full rescan of', 'retry-failed': 'Retrying failed files in'
}};
document.querySelectorAll('button.scan').forEach(b => b.addEventListener('click', async () => {{
  const mode = b.dataset.mode;
  if (mode === 'full' && !confirm(
      'Full rescan re-reads every file and rebuilds every cover. With a large ' +
      'library this can take hours. Start it?')) return;
  document.querySelectorAll('button.scan').forEach(x => x.disabled = true);
  const r = await fetch('/api/v1/scan?mode=' + encodeURIComponent(mode), {{ method: 'POST' }});
  document.getElementById('state').textContent =
    r.ok ? 'Starting…' : 'A scan is already running';
  poll();
}}));
async function poll() {{
  const s = await (await fetch('/api/v1/stats')).json();
  if (s.scan_running) {{
    document.getElementById('state').textContent =
      (LABELS[s.scan_mode] || 'Scanning') + ' ' + (s.scanning_library || '…');
    setTimeout(poll, 2000);
  }} else {{
    location.reload();
  }}
}}
{"poll();" if scan_running else ""}
</script>
</body>
</html>"""
