"""The web reader page. All behaviour lives in static/reader.js."""

from __future__ import annotations

import json

from glossbox import __version__
from glossbox.layout import HEAD_ICONS, e


def render(item: dict, page_count: int, back_url: str, *, start: int = 1, csrf: str = "") -> str:
    """start: the page to open at (where the user stopped). csrf: the
    session's token, sent with progress updates."""
    title = item.get("title") or item["rel_path"].rsplit("/", 1)[-1]
    config = {
        "id": int(item["id"]),
        "title": title,
        "pages": page_count,
        "back": back_url,
        "kind": item.get("format"),
        "start": max(1, min(int(start), page_count)),
        "csrf": csrf,
    }
    return f"""<!doctype html>
<html lang=en data-theme=dark>
<head>
<meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{e(title)} · Glossbox</title>
<link rel=stylesheet href="/static/reader.css?v={e(__version__)}">
{HEAD_ICONS}
</head>
<body>
<div id=reader>
  <header id=bar>
    <a id=back class=rbtn href="{e(back_url)}" title="Back (Esc)">&larr;</a>
    <div id=title>{e(title)}</div>
    <div id=counter>1 / {page_count}</div>
    <span class=fill></span>
    <div class=group role=group aria-label="Reading mode">
      <button class=rbtn data-mode=single title="Single page (1)">Single</button>
      <button class=rbtn data-mode=spread title="Two-page spread (2)">Spread</button>
      <button class=rbtn data-mode=scroll title="Vertical scroll (3)">Scroll</button>
    </div>
    <div class=group role=group aria-label=Zoom>
      <button class=rbtn id=zoomOut title="Zoom out (-)" aria-label="Zoom out">&minus;</button>
      <button class=rbtn id=zoomLabel title="Reset zoom (0)">100%</button>
      <button class=rbtn id=zoomIn title="Zoom in (+)" aria-label="Zoom in">+</button>
    </div>
    <select id=fit title="Fit (F)">
      <option value=contain>Fit screen</option>
      <option value=width>Fit width</option>
      <option value=height>Fit height</option>
    </select>
    <details class=rmenu id=rotate>
      <summary class=rbtn title="Rotate (T)">&#x27F3;</summary>
      <div class=rmenu-list>
        <button data-rot=page>Rotate this page</button>
        <button data-rot=all>Rotate all pages</button>
        <button data-rot=reset>Reset rotation</button>
      </div>
    </details>
    <button class=rbtn id=dir title="Reading direction (R)">LTR</button>
    <button class=rbtn id=full title="Full screen (Enter)">&#x26F6;</button>
  </header>
  <div id=stage tabindex=0></div>
  <footer id=foot>
    <input id=slider type=range min=1 max="{page_count}" value=1 aria-label="Go to page">
  </footer>
</div>
<script>window.GLOSSBOX_READER = {json.dumps(config)};</script>
<script src="/static/reader.js?v={e(__version__)}"></script>
</body>
</html>"""
