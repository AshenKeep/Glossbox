"""Metadata screens: Find metadata (one issue), Match a series or title, and
Admin → Metadata (sources, library settings, review list)."""

from __future__ import annotations

import calendar
import json
from urllib.parse import urlencode

from glossbox.layout import e
from glossbox.metadata.base import Candidate, SeriesCandidate, Source
from glossbox.timefmt import local


def _post_button(
    url: str,
    body: dict,
    label: str,
    *,
    cls: str = "btn",
    then: str = "reload",
    confirm: str = "",
    title: str = "",
) -> str:
    attrs = f" data-confirm='{e(confirm)}'" if confirm else ""
    attrs += f" title='{e(title)}'" if title else ""
    return (
        f"<button class='{cls}' type=button data-post='{e(url)}' "
        f"data-body='{e(json.dumps(body))}' data-then='{e(then)}'{attrs}>{e(label)}</button>"
    )


def _score_badge(score: int) -> str:
    cls = "ok" if score >= 90 else "warn" if score >= 60 else "bad"
    return (
        f"<span class='badge {cls}' title='How well it fits the file (out of 100)'>{score}</span>"
    )


def _cover(url: str) -> str:
    if not url:
        return "<div class=cand-cover></div>"
    return (
        f"<img class=cand-cover src='{e(url)}' alt='' loading=lazy referrerpolicy=no-referrer "
        "onerror=\"this.removeAttribute('src')\">"
    )


def _candidate_row(
    cand: Candidate, apply_url: str, then: str, extra_body: dict | None = None
) -> str:
    body = {
        "source": cand.source,
        "source_id": cand.source_id,
        "score": cand.score,
        **(extra_body or {}),
    }
    bits = [b for b in (cand.date, cand.publisher, cand.note) if b]
    link = (
        f"<a href='{e(cand.url)}' target=_blank rel='noopener noreferrer'>View on site ↗</a>"
        if cand.url
        else ""
    )
    return f"""<div class=cand>
  {_cover(cand.cover_url)}
  <div class=cand-body>
    <div><b>{e(cand.label)}</b> {_score_badge(cand.score)}</div>
    <div class=muted>{e(" · ".join(bits))}</div>
    <div class=muted>{link}</div>
  </div>
  <div>{_post_button(apply_url, body, "Use this", cls="btn primary", then=then)}</div>
</div>"""


def _source_note(source: Source) -> str:
    if source.ready:
        return ""
    return f"<span class='badge warn'>needs {e(', '.join(source.missing()))} in .env</span>"


def _links_card(
    links: list[dict], undo_url: str, labels: dict[str, str], then: str = "reload"
) -> str:
    if not links:
        return "<p class=muted>Not matched to any online record yet.</p>"
    rows = []
    for link in links:
        label = labels.get(link["source"], link["source"])
        how = {
            "manual": "picked by hand",
            "auto": "matched automatically",
            "series": "from a series match",
        }.get(link.get("method") or "", "linked by another source")
        when = local(link["applied_at"]) if link.get("applied_at") else ""
        site = (
            f"<a href='{e(link['url'])}' target=_blank rel='noopener noreferrer'>{e(link['source_id'])} ↗</a>"
            if link.get("url")
            else e(link["source_id"])
        )
        remove = (
            _post_button(
                undo_url,
                {"source": link["source"]},
                "Remove",
                cls="btn danger",
                then=then,
                confirm=f"Remove the {label} details from this issue?",
            )
            if link.get("applied_at")
            else ""
        )
        rows.append(
            f"<tr><td><b>{e(label)}</b></td><td>{site}</td><td class=muted>{e(how)} {e(when)}</td><td>{remove}</td></tr>"
        )
    return f"<div class=table-wrap><table class='table meta-links'><tbody>{''.join(rows)}</tbody></table></div>"


# -- Find metadata (one issue) -------------------------------------------------


def month_field(value: object, kind: str) -> str:
    """The Month box on a Match form, for magazines (their issues go by month;
    a file named "Title - 2013-05" fills it in). Empty for other libraries."""
    if kind != "magazine":
        return ""
    try:
        current = int(str(value)) if value not in (None, "") else 0
    except ValueError:
        current = 0
    options = "<option value=''>Any</option>" + "".join(
        f"<option value={m}{' selected' if m == current else ''}>{calendar.month_name[m]}</option>"
        for m in range(1, 13)
    )
    return f"<label>Month<select name=month>{options}</select></label>"


def item_page(
    item: dict,
    lib: dict,
    sources: list[Source],
    picked: list[str],
    form: dict,
    results: dict[str, list[Candidate]] | None,
    errors: dict[str, str],
    links: list[dict],
    labels: dict[str, str],
) -> str:
    item_id = int(item["id"])
    name = item.get("title") or item["rel_path"].rsplit("/", 1)[-1]
    checks = "".join(
        f"<div><label class=check><input type=checkbox name=source value='{s.name}' "
        f"{'checked' if s.name in picked and s.ready else ''} {'disabled' if not s.ready else ''}> "
        f"{e(s.label)}{'' if s.issue_level else ' <span class=muted>(whole title)</span>'}</label> "
        f"{_source_note(s)}</div>"
        for s in sources
    )
    if not sources:
        checks = (
            "<p class=muted>No source helps with this kind of library. "
            "Check GLOSSBOX_METADATA_SOURCES in .env.</p>"
        )
    result_html = ""
    if results is not None:
        blocks = []
        for source in sources:
            if source.name not in results and source.name not in errors:
                continue
            cands = results.get(source.name, [])
            if source.name in errors:
                body = f"<div class='alert bad'>{e(errors[source.name])}</div>"
            elif not cands:
                body = "<p class=muted>Nothing found. Try a different name, or leave the issue number empty.</p>"
            else:
                body = "".join(
                    _candidate_row(c, f"/api/v1/items/{item_id}/metadata", f"/item/{item_id}")
                    for c in cands
                )
            blocks.append(
                f"<section class=card><div class=card-header><h2 class=card-title>{e(source.label)}</h2>"
                f"<span class=grow></span><a class=muted href='{e(source.home)}' target=_blank "
                f"rel='noopener noreferrer'>{e(source.home.split('//')[-1])}</a></div>"
                f"<div class=card-body>{body}</div></section>"
            )
        result_html = "".join(blocks) or "<p class=muted>Pick at least one source.</p>"
    series_link = ""
    if item.get("series"):
        series_link = (
            f"<a class=btn href='/library/{int(lib['id'])}/metadata?"
            f"{e(urlencode({'series': item['series'], 'year': item.get('year') or ''}))}'>"
            f"Match the whole series “{e(item['series'])}”</a>"
        )
    return f"""
<div class=toolbar><a class=btn href='/item/{item_id}'>&larr; Back to the issue</a>{series_link}</div>
<div class=page-header><div><div class=pretitle>Find metadata</div>
  <h1 class=page-title>{e(name)}</h1>
  <div class=muted><code>{e(item["rel_path"])}</code></div></div></div>
<section class=card><div class=card-header><h2 class=card-title>Matched to</h2></div>
  <div class=card-body>{_links_card(links, f"/api/v1/items/{item_id}/metadata/remove", labels)}</div></section>
<form class='card meta-form' method=get action='/item/{item_id}/metadata'>
  <div class='card-body stack'>
    <div class=meta-search>
      <label>Series or title<input name=series value='{e(form.get("series", ""))}'></label>
      <label>Issue<input name=issue value='{e(form.get("issue", ""))}' size=6></label>
      <label>Year<input name=year value='{e(form.get("year", ""))}' size=6 inputmode=numeric></label>
      {month_field(form.get("month"), lib["kind"])}
    </div>
    <div class=meta-sources>{checks}</div>
    <div><button class='btn primary' type=submit name=go value=1>Search</button>
      <span class=muted>Searching uses each site's request allowance, so Glossbox only
      searches when you press this.</span></div>
  </div>
</form>
{result_html}
"""


# -- Match a series / title ---------------------------------------------------


def series_page(
    lib: dict,
    series: str,
    year: str,
    count: int,
    matched: int,
    sources: list[Source],
    picked: list[str],
    results: dict[str, list[SeriesCandidate]] | None,
    errors: dict[str, str],
) -> str:
    lib_id = int(lib["id"])
    checks = (
        "".join(
            f"<label class=check><input type=checkbox name=source value='{s.name}' "
            f"{'checked' if s.name in picked else ''}> {e(s.label)}</label> "
            for s in sources
        )
        or "<p class=muted>No source can look up a whole series for this kind of library.</p>"
    )
    blocks = []
    for source in sources:
        if results is None or (source.name not in results and source.name not in errors):
            continue
        if source.name in errors:
            body = f"<div class='alert bad'>{e(errors[source.name])}</div>"
        elif not results.get(source.name):
            body = "<p class=muted>Nothing found.</p>"
        else:
            rows = []
            for s in results[source.name]:
                bits = [
                    f"began {s.year_began}" if s.year_began else "",
                    s.publisher,
                    f"{s.issues} issues" if s.issues else "",
                    s.note,
                ]
                what = (
                    "Apply to every issue" if not source.issue_level else "Match issues by number"
                )
                link = (
                    f"<a href='{e(s.url)}' target=_blank rel='noopener noreferrer'>View on site ↗</a>"
                    if s.url
                    else ""
                )
                pick = _post_button(
                    f"/api/v1/libraries/{lib_id}/metadata/series",
                    {"series": series, "source": source.name, "source_id": s.source_id},
                    what,
                    cls="btn primary",
                    then="/admin/metadata",
                )
                rows.append(
                    f"<div class=cand><div class=cand-body><div><b>{e(s.name)}</b> {_score_badge(max(0, s.score))}</div>"
                    f"<div class=muted>{e(' · '.join(b for b in bits if b))}</div><div class=muted>{link}</div></div>"
                    f"<div>{pick}</div></div>"
                )
            body = "".join(rows)
        blocks.append(
            f"<section class=card><div class=card-header><h2 class=card-title>{e(source.label)}</h2></div>"
            f"<div class=card-body>{body}</div></section>"
        )
    return f"""
<div class=toolbar><a class=btn href='/library/{lib_id}'>&larr; Back to {e(lib["name"])}</a></div>
<div class=page-header><div><div class=pretitle>Match a whole series</div>
  <h1 class=page-title>{e(series)}</h1>
  <div class=muted>{count} issue(s) in {e(lib["name"])} · {matched} already matched</div></div></div>
<div class='alert info'>Pick the series on a site. For comics, Glossbox then matches each of
your issues by its number in the background (watch Admin → Metadata). For a magazine title
on Wikidata, the publisher, ISSN, country and language go on every issue straight away.</div>
<form class='card meta-form' method=get action='/library/{lib_id}/metadata'>
  <div class='card-body stack'>
    <div class=meta-search>
      <label>Series or title<input name=series value='{e(series)}'></label>
      <label>Year it began<input name=year value='{e(year)}' size=6 inputmode=numeric></label>
    </div>
    <div class=meta-sources>{checks}</div>
    <div><button class='btn primary' type=submit name=go value=1>Search</button></div>
  </div>
</form>
{"".join(blocks)}
"""


# -- Admin → Metadata -----------------------------------------------------------


def _pager(total: int, page: int, per_page: int) -> str:
    pages = max(1, -(-total // per_page))
    if pages <= 1:
        return ""
    prev = (
        f"<a class=btn href='/admin/metadata?page={page - 1}'>&larr; Newer</a>" if page > 1 else ""
    )
    nxt = (
        f"<a class=btn href='/admin/metadata?page={page + 1}'>Older &rarr;</a>"
        if page < pages
        else ""
    )
    return f"<nav class=pager>{prev}<span class=muted>Page {page} of {pages}</span>{nxt}</nav>"


def admin_page(
    all_sources: list[Source],
    enabled: set[str],
    libraries: list[dict],
    lib_settings: dict[int, dict],
    counts: dict[str, int],
    state: dict,
    review: list[dict],
    recent: list[dict],
    labels: dict[str, str],
    auto_default: bool,
    review_total: int = 0,
    review_page: int = 1,
    per_page: int = 50,
    version: str = "",
    ocr_note: str = "",
) -> str:
    source_rows = []
    for s in all_sources:
        if s.name not in enabled:
            status = "<span class=badge>switched off</span>"
        elif s.ready:
            status = "<span class='badge ok'>ready</span>"
        else:
            status = f"<span class='badge warn'>add {e(', '.join(s.missing()))} to .env</span>"
        optional = ""
        if s.ready and s.env and s.name in ("gcd", "googlebooks"):
            has = all(
                bool(getattr(s.settings, n.removeprefix("GLOSSBOX_").lower(), "")) for n in s.env
            )
            optional = (
                ""
                if has
                else " <span class=muted>(works without a login; one raises the limit)</span>"
            )
        kinds = ", ".join(k + "s" for k in s.kinds)
        level = "issues" if s.issue_level else "whole titles"
        source_rows.append(
            f"<tr><td><a href='{e(s.home)}' target=_blank rel='noopener noreferrer'><b>{e(s.label)}</b></a></td>"
            f"<td>{status}{optional}</td><td class=muted>{e(kinds)} ({level})</td>"
            f"<td class=muted>{e(s.limits)}</td><td class=muted>{e(s.licence)}</td></tr>"
        )
    lib_rows = []
    for lib in libraries:
        cfg = lib_settings[int(lib["id"])]
        lib_id = int(lib["id"])
        queue_btn = _post_button(
            f"/api/v1/libraries/{lib_id}/metadata/queue",
            {},
            "Match unmatched now",
            confirm=f"Queue every unmatched file in {lib['name']}? A large library takes a "
            "long time, because each site limits how many requests Glossbox may send.",
        )
        lib_rows.append(
            f"""<tr data-library='{lib_id}'>
  <td><b>{e(lib["name"])}</b><div class=muted>{e(lib["kind"])}</div></td>
  <td><label class=check><input type=checkbox class=meta-auto {"checked" if cfg["auto"] else ""}
    {"" if auto_default else "disabled"}> Match new files automatically</label></td>
  <td><label class=check><input type=checkbox class=meta-sidecar {"checked" if cfg["sidecar"] else ""}>
    Write a .xml file next to each matched file</label></td>
  <td class=nowrap>{queue_btn}</td>
</tr>"""
        )
    review_rows = []
    for row in review:
        cands = "".join(
            _candidate_row(c, f"/api/v1/items/{int(row['item_id'])}/metadata", "reload")
            for c in row["candidates"][:3]
        )
        skip = _post_button(f"/api/v1/items/{int(row['item_id'])}/metadata/skip", {}, "Skip")
        status = {"review": "Needs a look", "none": "No match found", "error": "Couldn't search"}[
            row["status"]
        ]
        review_rows.append(
            f"""<div class='card review'>
  <div class=card-header><div><b>{e(row["rel_path"])}</b>
    <div class=muted>{e(row["library"])} · {e(status)}{(" · " + e(row["note"])) if row.get("note") else ""}</div></div>
    <span class=grow></span>
    <a class=btn href='/item/{int(row["item_id"])}/metadata'>Search…</a>
    {skip}
  </div>
  {f"<div class=card-body>{cands}</div>" if cands else ""}
</div>"""
        )
    methods = {"auto": "automatic", "manual": "by hand", "series": "series"}
    recent_parts = []
    for r in recent:
        item_id = int(r["item_id"])
        undo = _post_button(
            f"/api/v1/items/{item_id}/metadata/remove",
            {"source": r["source"]},
            "Undo",
            cls="btn danger",
            confirm="Remove these details and re-read the file?",
        )
        recent_parts.append(
            f"<tr><td><a href='/item/{item_id}'>{e(r['rel_path'])}</a></td>"
            f"<td>{e(labels.get(r['source'], r['source']))}</td>"
            f"<td class=muted>{e(methods.get(r['method'], r['method']))}</td>"
            f"<td class=muted>{e(local(r['applied_at']))}</td><td>{undo}</td></tr>"
        )
    recent_rows = "".join(recent_parts)
    pending = counts.get("pending", 0)
    clear_none = (
        _post_button("/api/v1/metadata/queue/clear", {"status": "none"}, "Clear “no match” entries")
        if counts.get("none")
        else ""
    )
    return f"""
<div class=page-header><div><div class=pretitle>Admin</div><h1 class=page-title>Metadata</h1></div></div>
<section class=card><div class=card-header><h2 class=card-title>Sources</h2></div>
  <div class=table-wrap><table class=table>
  <thead><tr><th>Site</th><th>Status</th><th>Helps with</th><th>Limits</th><th>Terms</th></tr></thead>
  <tbody>{"".join(source_rows)}</tbody></table></div>
  <div class='card-footer muted'><div>Logins and keys are read from <code>.env</code> only. They are never
  shown here and never put in backups.<br>{ocr_note}</div></div></section>
<section class=card><div class=card-header><h2 class=card-title>Libraries</h2></div>
  <div class=table-wrap><table class='table meta-libs'><tbody>{"".join(lib_rows)}</tbody></table></div>
  <div class='card-footer muted'><div>Automatic matching only applies a match when it is certain (the name, issue
  number and year all fit and no other result comes close). Everything else is listed below for you to pick.
  The .xml file uses the ComicInfo layout and is named after the file (<code>Saga 001.cbz</code> →
  <code>Saga 001.xml</code>); the library folder must be mounted read-write for it.
  New files are matched; a library's very first scan isn't (use “Match unmatched now”).
  {"" if auto_default else "<br><b>GLOSSBOX_METADATA_AUTO is off</b>, so nothing is matched automatically."}</div></div></section>
<section class=card id=matcher><div class='card-body muted'>Loading the matcher's status…</div></section>
<p class=muted style="margin-top:-.4rem">Waiting: <b>{pending:,}</b> · Matched issues: <b>{counts.get("matched", 0):,}</b>
  · To review: <b>{counts.get("review", 0):,}</b> · No match: <b>{counts.get("none", 0):,}</b>
  · Errors: <b>{counts.get("error", 0):,}</b> · Skipped: <b>{counts.get("skipped", 0):,}</b> {clear_none}</p>
<h2 class=section-title>Review list{f" ({review_total:,})" if review_total else ""}</h2>
{"".join(review_rows) or "<p class=muted>Nothing to review.</p>"}
{_pager(review_total, review_page, per_page)}
<h2 class=section-title>Recently matched</h2>
<section class=card><div class=table-wrap><table class=table><tbody>
{recent_rows or "<tr><td class=muted>Nothing yet.</td></tr>"}</tbody></table></div></section>
<script src="/static/metadata.js?v={e(version)}" defer></script>
<script>
document.querySelectorAll('.meta-libs tr[data-library]').forEach(row => {{
  row.querySelectorAll('input[type=checkbox]').forEach(box => box.addEventListener('change', async () => {{
    const body = {{auto: row.querySelector('.meta-auto').checked, sidecar: row.querySelector('.meta-sidecar').checked}};
    const r = await fetch('/api/v1/libraries/' + row.dataset.library + '/metadata/settings',
      {{method: 'PUT', headers: {{'Content-Type': 'application/json'}}, body: JSON.stringify(body)}});
    if (!r.ok) alert('Could not save: ' + (await r.text()));
  }}));
}});
</script>
"""
