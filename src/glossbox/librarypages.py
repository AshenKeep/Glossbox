"""Admin → Libraries: choose, per library, the browse views, sort options and
filters readers are offered."""

from __future__ import annotations

from glossbox.browse import (
    FILTER_HELP,
    FILTERS,
    SHELVES,
    SORT_HELP,
    SORT_LABELS,
    VIEWS,
    view_help,
)
from glossbox.layout import e


def _check(name: str, value: str, on: bool, label: str, help_text: str, note: str = "") -> str:
    note_html = f" <span class='badge'>{e(note)}</span>" if note else ""
    return f"""<tr>
  <td><label class=check><input type=checkbox name={name} value='{value}' {"checked" if on else ""}>
    <b>{e(label)}</b></label>{note_html}</td>
  <td class=muted>{e(help_text)}</td>
</tr>"""


def _library_card(lib: dict, config: dict, available: set[str]) -> str:
    lib_id = int(lib["id"])
    view_rows = []
    for key, (label, _desc) in VIEWS.items():
        desc = view_help(key, lib.get("kind"))
        on = key in config["enabled"]
        default = key == config["default"]
        view_rows.append(
            f"""<tr>
  <td><label class=check><input type=checkbox name=enabled value='{key}' {"checked" if on else ""}>
    <b>{e(label)}</b></label></td>
  <td class=muted>{e(desc)}</td>
  <td class=center><input type=radio name=default value='{key}' {"checked" if default else ""}
    aria-label='Open {e(label)} first'></td>
</tr>"""
        )
    sort_rows = "".join(
        _check("sorts", key, key in config["sorts"], label, SORT_HELP[key])
        for key, label in SORT_LABELS.items()
    )
    shelf_rows = "".join(
        _check("shelves", key, key in config.get("shelves", list(SHELVES)), label, help_text)
        for key, (label, help_text) in SHELVES.items()
    )
    filter_rows = "".join(
        _check(
            "filters",
            key,
            key in config["filters"],
            label,
            FILTER_HELP[key],
            ""
            if key in available
            else ("all files read fine" if key == "status" else "no data yet"),
        )
        for key, label in FILTERS.items()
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
    <tbody>{"".join(view_rows)}</tbody>
  </table>
  <details class=settings-more>
    <summary>Home shelves</summary>
    <table class=table>
      <thead><tr><th>Shelf</th><th>What it shows</th></tr></thead>
      <tbody>{shelf_rows}</tbody>
    </table>
    <p class=muted style='padding:0 1.15rem'>Shelves on this library's Home tab, for
    everyone. Each person's reading shelves use their own reading progress; empty
    shelves are left out.</p>
  </details>
  <details class=settings-more>
    <summary>Sort options and filters</summary>
    <div class=settings-cols>
      <table class=table>
        <thead><tr><th>Sort option</th><th>What it does</th></tr></thead>
        <tbody>{sort_rows}</tbody>
      </table>
      <table class=table>
        <thead><tr><th>Filter</th><th>Narrows by</th></tr></thead>
        <tbody>{filter_rows}</tbody>
      </table>
    </div>
    <p class=muted style='padding:0 1.15rem'>A filter only appears for readers when
    the library has values for it. “No data yet” means none have been found so far;
    some, like writers and characters, come from ComicInfo inside comic files.</p>
  </details>
  <div class=card-footer>
    <button class='btn primary' type=submit>Save</button>
    <span class='muted status' role=status></span>
  </div>
</form>"""


def render(
    libraries: list[dict], configs: dict[int, dict], available: dict[int, set[str]] | None = None
) -> str:
    available = available or {}
    cards = "".join(
        _library_card(lib, configs[int(lib["id"])], available.get(int(lib["id"]), set()))
        for lib in libraries
    )
    if not cards:
        cards = "<div class='card empty'>No libraries yet. Add them with GLOSSBOX_LIBRARIES.</div>"
    return f"""
  <div class=page-header>
    <div><div class=pretitle>Admin</div><h1 class=page-title>Libraries</h1></div>
  </div>
  <p class=muted>Choose how each library can be browsed, which sort options are offered
  and which filters readers can use. Readers switch views with the tabs above the
  covers, and Glossbox remembers their choices in their browser. “Opens first” is
  what a reader sees before they have picked a view.</p>
  <div class=stack>{cards}</div>
<script>
document.querySelectorAll('.view-form').forEach(function (form) {{
  form.addEventListener('submit', async function (ev) {{
    ev.preventDefault();
    const status = form.querySelector('.status');
    const pick = name => [...form.querySelectorAll('input[name=' + name + ']:checked')].map(i => i.value);
    const enabled = pick('enabled');
    const chosen = form.querySelector('input[name=default]:checked');
    let def = chosen ? chosen.value : enabled[0];
    if (!enabled.includes(def) && enabled.length) {{ def = enabled[0]; }}
    status.textContent = 'Saving…';
    try {{
      const r = await fetch('/api/v1/libraries/' + form.dataset.library + '/views', {{
        method: 'PUT', headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ enabled: enabled, default: def, sorts: pick('sorts'), filters: pick('filters'), shelves: pick('shelves') }})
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
