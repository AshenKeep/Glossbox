"""Shared page layout: top bar with the library switcher, search, the Admin
menu (admins only) and the signed-in user's menu.

The library you are browsing is chosen from a dropdown in
the top bar; everything below it shows that library only. Admin pages (status,
logs, backups, users) sit under the Admin menu.
"""

from __future__ import annotations

from html import escape

from glossbox import __version__, auth

# The Glossbox mark: two page outlines fanned behind a front page whose outline
# is a "G". Inline so its greys and paper colour follow the light/dark theme.
LOGO_MARK = (
    '<svg class=logo viewBox="0 0 64 64" fill="none" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true">'
    '<rect class=lg-b2 x="16" y="10" width="30" height="42" rx="5" transform="rotate(-22 17 53)" stroke-width="3.5"/>'
    '<rect class=lg-b1 x="16" y="10" width="30" height="42" rx="5" transform="rotate(-11 17 53)" stroke-width="3.5"/>'
    '<path class=lg-paper d="M18 15 A5 5 0 0 1 23 10 H41 L48 17 V47 A5 5 0 0 1 43 52 H23 A5 5 0 0 1 18 47 Z"/>'
    '<path class=lg-g d="M48 24 V17 L41 10 H23 A5 5 0 0 0 18 15 V47 A5 5 0 0 0 23 52 H43 A5 5 0 0 0 48 47 V33 H35" stroke-width="5"/>'
    '<path class=lg-g d="M41 10 V17 H48" stroke-width="3"/>'
    "</svg>"
)

# Favicon and home-screen icon links, shared with the reader page.
HEAD_ICONS = (
    '<link rel=icon type="image/svg+xml" href="/static/favicon.svg">'
    '<link rel=icon type="image/png" sizes="32x32" href="/static/favicon-32.png">'
    '<link rel=apple-touch-icon href="/static/apple-touch-icon.png">'
    '<meta name=theme-color content="#c2185b">'
)

ICONS = {
    "user": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg>',
    "search": '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/>'
    '<path d="m20 20-3.5-3.5"/></svg>',
    "chevron": '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round"><path d="m6 9 6 6 6-6"/></svg>',
    "library": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h4v16H4z"/>'
    '<path d="M10 4h4v16h-4z"/><path d="m16.5 4.5 3.8 1-3.6 14.4-3.8-1z"/></svg>',
    "gear": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="3"/>'
    '<path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3'
    'M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/></svg>',
    "theme": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round"><path d="M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z"/></svg>',
    "read": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M2 5h7a3 3 0 0 1 3 3v12a2 2 0 0 0-2-2H2z"/>'
    '<path d="M22 5h-7a3 3 0 0 0-3 3v12a2 2 0 0 1 2-2h8z"/></svg>',
    "download": '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/>'
    '<path d="m7 10 5 5 5-5"/><path d="M5 21h14"/></svg>',
}

# Sets the theme before the page paints, so there is no flash of the wrong one.
_THEME_BOOT = """<script>
(function(){try{var t=localStorage.getItem('glossbox-theme');
if(!t){t=matchMedia('(prefers-color-scheme: light)').matches?'light':'dark';}
document.documentElement.dataset.theme=t;}catch(e){document.documentElement.dataset.theme='dark';}})();
</script>"""

_THEME_TOGGLE = """<script>
document.getElementById('theme').addEventListener('click',function(){
var r=document.documentElement;r.dataset.theme=r.dataset.theme==='light'?'dark':'light';
try{localStorage.setItem('glossbox-theme',r.dataset.theme);}catch(e){}});
document.addEventListener('click',function(e){document.querySelectorAll('details.dropdown[open]')
.forEach(function(d){if(!d.contains(e.target))d.removeAttribute('open');});});
</script>"""


def e(value: object) -> str:
    return escape("" if value is None else str(value), quote=True)


def _library_menu(libraries: list[dict], current: dict | None) -> str:
    if not libraries:
        return ""
    label = e(current["name"]) if current else "Libraries"
    items = "".join(
        f"<a href='/library/{int(lib['id'])}' class='{'on' if current and lib['id'] == current['id'] else ''}'>"
        f"<span>{e(lib['name'])}</span><span class=count>{int(lib.get('items') or 0):,}</span></a>"
        for lib in libraries
    )
    return (
        "<details class=dropdown id=libmenu>"
        f"<summary>{ICONS['library']}<span>{label}</span>{ICONS['chevron']}</summary>"
        f"<div class=menu>{items}</div></details>"
    )


def _user_menu() -> str:
    user = auth.current()
    if user is None or user.via == "test":
        return ""
    role = "Owner" if user.is_owner else ("Admin" if user.is_admin else "User")
    return (
        "<details class='dropdown right' id=usermenu>"
        f"<summary>{ICONS['user']}<span class=hide-sm>{e(user.username)}</span>{ICONS['chevron']}</summary>"
        f"<div class=menu><span class='menu-note muted'>{e(user.username)} · {role}</span>"
        "<a href='/account'>Account</a>"
        "<form method=post action='/logout' class=menu-form>"
        f"<input type=hidden name=csrf value='{e(user.csrf)}'>"
        "<button type=submit>Sign out</button></form></div></details>"
    )


def _caps() -> str:
    """What the signed-in user may do, for app.js (which hides the rest)."""
    user = auth.current()
    if user is None:
        return ""
    return (
        f" data-can-edit='{int(user.may_edit)}' data-can-download='{int(user.may_download)}'"
        f" data-signed-in='{int(user.via != 'test')}'"
    )


def _admin_menu(active: str | None) -> str:
    user = auth.current()
    if user is not None and not user.is_admin:
        return ""
    links = [
        ("/admin", "Status"),
        ("/admin/libraries", "Libraries"),
        ("/admin/metadata", "Metadata"),
        ("/admin/users", "Users"),
        ("/logs", "Logs"),
        ("/backups", "Backups"),
    ]
    items = "".join(
        f"<a href='{href}' class='{'on' if href == active else ''}'>{label}</a>"
        for href, label in links
    )
    return (
        "<details class='dropdown right'>"
        f"<summary>{ICONS['gear']}<span class=hide-sm>Admin</span>{ICONS['chevron']}</summary>"
        f"<div class=menu>{items}<div class=sep></div><a href='/docs'>API docs</a></div></details>"
    )


def page(
    title: str,
    body: str,
    *,
    libraries: list[dict],
    current_library: dict | None = None,
    active: str | None = None,
    search: str | None = None,
) -> str:
    """A full HTML page with the top bar. `body` goes inside <main>."""
    search_box = ""
    if current_library is not None:
        search_box = (
            f"<form class=search method=get action='/library/{int(current_library['id'])}'>"
            f"{ICONS['search']}<input type=search name=q placeholder='Search "
            f"{e(current_library['name'])}…' value='{e(search or '')}' aria-label=Search></form>"
        )
    return f"""<!doctype html>
<html lang=en>
<head>
<meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>{e(title)} · Glossbox</title>
{_THEME_BOOT}
<link rel=stylesheet href="/static/app.css?v={e(__version__)}">
{HEAD_ICONS}
{_csrf_meta()}
</head>
<body{_caps()}>
<header class=topbar>
  <a class=brand href="/" aria-label="Glossbox home">{LOGO_MARK}<span class=wordmark><span>Gloss</span><b>box</b></span><small>v{e(__version__)}</small></a>
  {_library_menu(libraries, current_library)}
  {search_box}
  <span class=grow></span>
  <button class=icon-btn id=theme title="Light / dark theme" aria-label="Toggle theme">{ICONS["theme"]}</button>
  {_admin_menu(active)}
  {_user_menu()}
</header>
<main class=page>
{body}
</main>
{_THEME_TOGGLE}
<script src="/static/app.js?v={e(__version__)}" defer></script>
</body>
</html>"""


def _csrf_meta() -> str:
    user = auth.current()
    if user is None or not user.csrf:
        return ""
    return f"<meta name=csrf-token content='{e(user.csrf)}'>"


def bare(title: str, body: str) -> str:
    """A page without the top bar: sign in, first-time setup, recovery."""
    return f"""<!doctype html>
<html lang=en>
<head>
<meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<meta name=robots content=noindex>
<title>{e(title)} · Glossbox</title>
{_THEME_BOOT}
<link rel=stylesheet href="/static/app.css?v={e(__version__)}">
{HEAD_ICONS}
</head>
<body class=bare>
<main class=auth-page>
  <div class=auth-brand>{LOGO_MARK}<span class=wordmark><span>Gloss</span><b>box</b></span></div>
  {body}
</main>
</body>
</html>"""
