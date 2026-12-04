"""Admin → Libraries: choose how each library can be browsed."""

from __future__ import annotations

from glossbox.browse import VIEWS
from glossbox.layout import e


def _library_card(lib: dict, config: dict) -> str:
    lib_id = int(lib["id"])
    rows = []
    for key, (label, desc) in VIEWS.items():
        on = key in config["enabled"]
        default = key == config["default"]
        rows.append(
            f"""<tr>
  <td><label class=check><input type=checkbox name=enabled value='{key}' {"checked" if on else ""}>
    <b>{e(label)}</b></label></td>
  <td class=muted>{e(desc)}</td>
  <td class=center><input type=radio name=default value='{key}' {"checked" if default else ""}
    aria-label='Open {e(label)} first'></td>
</tr>"""
        )
    return f"""
<form class='card view-form' data-library='{lib_id}'>
  <div class=card-header>
    <div><h2 class=card-title>{e(lib["name"])}</h2>
      <div class=muted>{e(lib["kind"])} · <code>{e(lib["path"])}</code></div></div>
    <span class=grow></span>
    <a class=btn href='/library/{lib_id}'>Open</a>
  </div>
  <table class=table>
    <thead><tr><th>View</th><th>What readers see</th><th class=center>Opens first</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
  <div class=card-footer>
    <button class='btn primary' type=submit>Save</button>
    <span class='muted status' role=status></span>
  </div>
</form>"""


def render(libraries: list[dict], configs: dict[int, dict]) -> str:
    cards = "".join(_library_card(lib, configs[int(lib["id"])]) for lib in libraries)
    if not cards:
        cards = "<div class='card empty'>No libraries yet. Add them with GLOSSBOX_LIBRARIES.</div>"
    return f"""
  <div class=page-header>
    <div><div class=pretitle>Admin</div><h1 class=page-title>Libraries</h1></div>
  </div>
  <p class=muted>Choose how each library can be browsed. Readers switch between the views
  that are on with the tabs above the covers, and Glossbox remembers their choice in their
  browser. “Opens first” is what a reader sees before they have picked one.</p>
  <div class=stack>{cards}</div>
<script>
document.querySelectorAll('.view-form').forEach(function (form) {{
  form.addEventListener('submit', async function (ev) {{
    ev.preventDefault();
    const status = form.querySelector('.status');
    const enabled = [...form.querySelectorAll('input[name=enabled]:checked')].map(i => i.value);
    const pick = form.querySelector('input[name=default]:checked');
    let def = pick ? pick.value : enabled[0];
    if (!enabled.includes(def) && enabled.length) {{ def = enabled[0]; }}
    status.textContent = 'Saving…';
    try {{
      const r = await fetch('/api/v1/libraries/' + form.dataset.library + '/views', {{
        method: 'PUT', headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ enabled: enabled, default: def }})
      }});
      const data = await r.json();
      if (!r.ok) {{ status.textContent = data.detail || 'Could not save.'; return; }}
      form.querySelectorAll('input[name=default]').forEach(i => {{ i.checked = i.value === data.default; }});
      status.textContent = 'Saved.';
    }} catch (e) {{ status.textContent = 'Could not save: ' + e; }}
  }});
}});
</script>
"""
