"""Tabs inside the issue pop-up (Details, Edit, Cover, Match) and the folder
preview picker opened from a folder tile's ⋮ button.

Buttons use the shared data-post handler in app.js. data-then="panel:<tab>"
reloads the issue pop-up on that tab (or the whole page outside a pop-up).
"""

from __future__ import annotations

import json
from urllib.parse import urlencode

from glossbox import auth
from glossbox.layout import e
from glossbox.metadata.base import Candidate, Source
from glossbox.metadatapages import (
    _candidate_row,
    _links_card,
    _post_button,
    _source_note,
    month_field,
)

EDIT_FIELDS = (
    ("title", "Title", "wide"),
    ("series", "Series", "wide"),
    ("issue", "Issue", ""),
    ("volume", "Volume", ""),
    ("year", "Year", ""),
    ("month", "Month", ""),
    ("release_date", "Release date", ""),
    ("publisher", "Publisher", ""),
    ("imprint", "Imprint", ""),
    ("book_format", "Format", ""),
    ("age_rating", "Age rating", ""),
    ("language", "Language", ""),
)
EDIT_LISTS = (
    ("writer", "Writers"),
    ("penciller", "Pencillers"),
    ("inker", "Inkers"),
    ("colorist", "Colourists"),
    ("letterer", "Letterers"),
    ("cover_artist", "Cover artists"),
    ("editor", "Editors"),
    ("genre", "Genres"),
    ("tag", "Tags"),
    ("story_arc", "Story arcs"),
    ("character", "Characters"),
    ("team", "Teams"),
    ("location", "Locations"),
)
TABS = (("details", "Details"), ("edit", "Edit"), ("cover", "Cover"), ("match", "Match"))


def _google(q: str) -> str:
    return "https://www.google.com/search?" + urlencode({"tbm": "isch", "q": q})


def tabs(item: dict, details_html: str, edit_html: str, cover_html: str, match_html: str) -> str:
    item_id = int(item["id"])
    user = auth.current()
    # Only people who may edit get the Edit, Cover and Match tabs.
    shown = TABS if user is None or user.may_edit else TABS[:1]
    buttons = "".join(
        f"<button type=button role=tab data-tab='{key}' class='{'on' if key == 'details' else ''}' "
        f"aria-selected={'true' if key == 'details' else 'false'}>{label}</button>"
        for key, label in shown
    )
    panels = {"details": details_html, "edit": edit_html, "cover": cover_html, "match": match_html}
    body = "".join(
        f"<section class=tab-panel data-panel='{key}' role=tabpanel"
        f"{'' if key == 'details' else ' hidden'}>{panels[key]}</section>"
        for key, _label in shown
    )
    return f"<div class=tabs-box data-item-id='{item_id}'><div class=tabbar role=tablist>{buttons}</div>{body}</div>"


# -- Edit -------------------------------------------------------------------------------


def edit_tab(item: dict, meta: dict[str, list[str]], edited: set[str]) -> str:
    item_id = int(item["id"])

    def mark(name: str) -> str:
        return (
            " <span class='badge' title='Typed in by hand'>edited</span>" if name in edited else ""
        )

    fields = "".join(
        f"<label class='{cls}'>{label}{mark(name)}<input name='{name}' "
        f"value='{e('' if item.get(name) is None else item.get(name))}'"
        f"{' inputmode=numeric' if name in ('year', 'month') else ''}></label>"
        for name, label, cls in EDIT_FIELDS
    )
    lists = "".join(
        f"<label>{label}{mark(name)}<input name='list:{name}' value='{e(', '.join(meta.get(name, [])))}'"
        f" data-chips placeholder='Type a name and press Enter'></label>"
        for name, label in EDIT_LISTS
    )
    summary = item.get("summary") or ""
    return f"""
<form class=edit-form data-item='{item_id}'>
  <p class=muted>Change anything and press Save. What you type here wins over the file and over
  online matches, and stays after rescans. Empty a field to go back to what the file or match says.</p>
  <div class=edit-grid>{fields}</div>
  <label class=wide>Summary{mark("summary")}<textarea name=summary rows=5>{e(summary)}</textarea></label>
  <div class=edit-grid>{lists}</div>
  <div class='actions edit-actions'>
    {_post_button(f"/api/v1/items/{item_id}/quick-match", {}, "Quick Match", then="panel:match", title="Put this issue at the front of the matcher queue; the result shows on the Match tab")}
    {_post_button(f"/api/v1/items/{item_id}/rescan", {}, "Re-scan", then="panel:edit", title="Read the file again now")}
    {_post_button(f"/api/v1/items/{item_id}/metadata/remove", {"source": "manual"}, "Undo all my edits", then="panel:edit", confirm="Remove everything you typed in for this issue?") if edited else ""}
    <span class=grow></span>
    <span class='muted edit-status'></span>
    <button class='btn' type=submit>Save</button>
    <button class='btn primary' type=submit name=close value=1>Save &amp; Close</button>
  </div>
</form>"""


# -- Cover (issue) ----------------------------------------------------------------------------


def _picker_inputs(upload_url: str, url_post: str, then: str, extra: dict | None = None) -> str:
    body = json.dumps(extra or {})
    return f"""
<div class=pic-actions>
  <label class='btn'>Upload a picture<input type=file accept='image/*' hidden
     data-upload='{e(upload_url)}' data-then='{e(then)}'></label>
  <form class=url-form data-post-url='{e(url_post)}' data-extra='{e(body)}' data-then='{e(then)}'>
    <input name=url type=url placeholder='Picture link from the web (https://…)' required>
    <button class=btn type=submit>Use link</button>
  </form>
</div>"""


def cover_tab(item: dict, has_override: bool, sources: list[Source], query: str) -> str:
    item_id = int(item["id"])
    cover = (
        f"<img class=cover-now src='/api/v1/items/{item_id}/cover?t={e(item.get('scanned_at') or '')}' alt=''>"
        if item.get("cover_file") or has_override
        else "<div class='cover-now nocover'>No cover</div>"
    )
    reset = (
        _post_button(
            f"/api/v1/items/{item_id}/cover/reset",
            {},
            "Use the file's own cover",
            then="panel:cover",
        )
        if has_override
        else ""
    )
    options = "<option value=''>All sites</option>" + "".join(
        f"<option value='{s.name}'>{e(s.label)}</option>"
        for s in sources
        if s.ready and s.issue_level
    )
    return f"""
<div class=cover-tab>
  <div>{cover}<div class=muted style='margin-top:.4rem'>{"Chosen picture" if has_override else "From the file"}</div>{reset}</div>
  <div class=stack>
    {_picker_inputs(f"/api/v1/items/{item_id}/cover/upload", f"/api/v1/items/{item_id}/cover", "panel:cover")}
    <form class=pic-search data-search-url='/item/{item_id}/cover-search'>
      <select name=source aria-label=Site>{options}</select>
      <input name=q value='{e(query)}' aria-label='Search for'>
      <button class=btn type=submit>Search</button>
      <a class=btn target=_blank rel='noopener noreferrer' data-google href='{e(_google(query))}'>Google Images ↗</a>
    </form>
    <div class=pic-results></div>
  </div>
</div>"""


def picture_grid(pictures: list[dict], post_url: str, then: str, extra: dict | None = None) -> str:
    """Clickable pictures; each sends {"url": ...} (plus extra) to post_url."""
    if not pictures:
        return "<p class=muted>No pictures found. Try other words, or Google Images.</p>"
    tiles = []
    for pic in pictures[:48]:
        body = {"url": pic["url"], **(extra or {})}
        tiles.append(
            f"<button type=button class=pic data-post='{e(post_url)}' data-body='{e(json.dumps(body))}' "
            f"data-then='{e(then)}' title='{e(pic.get('label', ''))}'>"
            f"<img src='{e(pic.get('thumb') or pic['url'])}' alt='' loading=lazy referrerpolicy=no-referrer "
            f"onerror=\"this.closest('.pic').remove()\"><span>{e(pic.get('label', ''))}</span></button>"
        )
    return f"<div class=pic-grid>{''.join(tiles)}</div>"


# -- Match -------------------------------------------------------------------------------


def match_tab(
    item: dict, lib: dict, sources: list[Source], links: list[dict], labels: dict[str, str]
) -> str:
    item_id = int(item["id"])
    checks = (
        "".join(
            f"<label class=check><input type=checkbox name=source value='{s.name}' "
            f"{'checked' if s.ready and s.issue_level else ''} {'disabled' if not s.ready else ''}> "
            f"{e(s.label)}{'' if s.issue_level else ' <span class=muted>(whole title)</span>'}</label> "
            f"{_source_note(s)}"
            for s in sources
        )
        or "<span class=muted>No site helps with this kind of library.</span>"
    )
    series_link = ""
    if item.get("series"):
        series_link = (
            f"<a class=btn href='/library/{int(lib['id'])}/metadata?"
            f"{e(urlencode({'series': item['series'], 'year': item.get('year') or ''}))}'>"
            f"Match the whole series</a>"
        )
    return f"""
<form class=match-form data-results-url='/item/{item_id}/match-results'>
  <div class=meta-search>
    <label>Series or title<input name=series value='{e(item.get("series") or item.get("title") or "")}'></label>
    <label>Issue<input name=issue value='{e(item.get("issue") or "")}' size=6></label>
    <label>Year<input name=year value='{e(item.get("year") or "")}' size=6 inputmode=numeric></label>
    {month_field(item.get("month"), lib["kind"])}
    <button class='btn primary' type=submit>Search</button>
  </div>
  <div class=meta-sources-inline>{checks}</div>
</form>
<div class=match-results></div>
<div class=match-now><div class=section-label>Matched to</div>
  {_links_card(links, f"/api/v1/items/{item_id}/metadata/remove", labels, then="panel:match")}
  <div class=actions style='margin-top:.6rem'>{series_link}</div></div>"""


def match_results(
    item_id: int,
    sources: list[Source],
    results: dict[str, list[Candidate]],
    errors: dict[str, str],
) -> str:
    blocks = []
    for source in sources:
        if source.name not in results and source.name not in errors:
            continue
        if source.name in errors:
            body = f"<div class='alert bad'>{e(errors[source.name])}</div>"
        elif not results[source.name]:
            body = "<p class=muted>Nothing found. Try another name, or leave the issue empty.</p>"
        else:
            body = "".join(
                _candidate_row(c, f"/api/v1/items/{item_id}/metadata", "panel:details")
                for c in results[source.name]
            )
        blocks.append(f"<div class=section-label>{e(source.label)}</div>{body}")
    return "".join(blocks) or "<p class=muted>Pick at least one site.</p>"


# -- Folder preview picker ---------------------------------------------------------------------


def folder_picker(
    lib: dict, rel_dir: str, choice: dict, issues: list[dict], query: str, has_folder_file: bool
) -> str:
    lib_id = int(lib["id"])
    name = rel_dir.rsplit("/", 1)[-1] or lib["name"]
    post = f"/api/v1/libraries/{lib_id}/folder-art"
    base = f"/library/{lib_id}/folder-art?" + urlencode({"path": rel_dir})
    mode = choice.get("mode", "auto")
    presets = [
        (
            "auto",
            "Automatic",
            "folder.jpg in the folder" if has_folder_file else "the newest cover",
        ),
        ("latest", "Latest cover", "the newest issue"),
        ("first", "First cover", "the oldest issue"),
        ("collage", "Collage", "four newest covers"),
    ]
    preset_html = "".join(
        f"<button type=button class='preset{' on' if mode == key else ''}' data-post='{e(post)}' "
        f"data-body='{e(json.dumps({'path': rel_dir, 'mode': key}))}' data-then='art'>"
        f"<img src='{e(base + '&preview=' + key)}' alt='' loading=lazy onerror=\"this.style.visibility='hidden'\">"
        f"<b>{label}</b><span class=muted>{note}</span></button>"
        for key, label, note in presets
    )
    if mode in ("image", "issue"):
        current = "a picture you chose" if mode == "image" else "one issue's cover"
        preset_html = (
            f"<div class='preset on'><img src='{e(base + '&preview=' + mode)}' alt=''>"
            f"<b>Now</b><span class=muted>{current}</span></div>" + preset_html
        )
    issue_tiles = "".join(
        f"<button type=button class=pic data-post='{e(post)}' "
        f"data-body='{e(json.dumps({'path': rel_dir, 'mode': 'issue', 'item_id': r['id']}))}' "
        f"data-then='art' title='{e(r['rel_path'])}'><img src='/api/v1/items/{int(r['id'])}/cover' "
        f"alt='' loading=lazy><span>{e(r['rel_path'].rsplit('/', 1)[-1])}</span></button>"
        for r in issues[:60]
    )
    return f"""
<div class=art-picker data-path='{e(rel_dir)}'>
  <h2 class=card-title>Preview for “{e(name)}”</h2>
  <div class=tabbar role=tablist>
    <button type=button data-tab=choose class=on>Choose</button>
    <button type=button data-tab=search>Search</button>
    <button type=button data-tab=own>Link or upload</button>
  </div>
  <section class=tab-panel data-panel=choose>
    <div class=presets>{preset_html}</div>
    <div class=section-label style='margin-top:1rem'>Or one issue's cover</div>
    <div class=pic-grid>{issue_tiles or "<p class=muted>No covers in this folder yet.</p>"}</div>
  </section>
  <section class=tab-panel data-panel=search hidden>
    <form class=pic-search data-search-url='/library/{lib_id}/folder-art/search' data-path='{e(rel_dir)}'>
      <select name=type aria-label='What to look for'>
        <option value=covers>Covers</option><option value=logos>Publisher logos</option>
      </select>
      <input name=q value='{e(query)}' aria-label='Search for'>
      <button class=btn type=submit>Search</button>
      <a class=btn target=_blank rel='noopener noreferrer' data-google href='{e(_google(query))}'>Google Images ↗</a>
    </form>
    <p class=muted>Found something on Google Images? Copy the picture's address and paste it under
    “Link or upload”.</p>
    <div class=pic-results></div>
  </section>
  <section class=tab-panel data-panel=own hidden>
    {_picker_inputs(f"/api/v1/libraries/{lib_id}/folder-art/upload?" + urlencode({"path": rel_dir}), post, "art", {"path": rel_dir, "mode": "image"})}
  </section>
</div>"""
