"""Sign-in, first-time setup, owner recovery, the Account page, Admin → Users,
reading progress, and the middleware that checks every request.

What each kind of account may open is decided here, in one place (`_RULES`),
by the request's path and method; which issues and libraries a user sees is
decided by `auth.User` (used by the pages and queries).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qsl, quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from glossbox import auth, db, layout
from glossbox.config import Settings
from glossbox.layout import e

log = logging.getLogger("glossbox")

# ---- who may open what -----------------------------------------------------------------

PUBLIC = re.compile(
    r"^/(static/|healthz$|favicon\.ico$|login$|setup$|setup/restore$|recover/[^/]+$)"
)

# Signed in with HTTP Basic (scripts, and later reading apps), Glossbox is
# read-only: passwords, accounts, backups and every other change can only be
# made on the web pages, signed in in a browser. Saving reading progress is the
# one change allowed, for reading apps; backups can't even be downloaded.
BASIC_MAY_CHANGE = re.compile(r"^/api/v1/(progress/\d+|items/progress)$")
BACKUP_PATHS = re.compile(r"^/(backups|api/v1/backups?)(/|$)")
GUI_ONLY = (
    "Changes can only be made on Glossbox's web pages, signed in in a browser "
    "(scripts and apps signed in with a username and password can only read)"
)

# (methods or None for any, path pattern, need): need is "admin", "edit" or "download".
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_RULES: list[tuple[set[str] | None, re.Pattern[str], str]] = [
    (None, re.compile(p), "admin")
    for p in (
        r"^/admin(/|$)",
        r"^/logs(/|$)",
        r"^/backups(/|$)",
        r"^/(docs|redoc)(/|$)",
        r"^/openapi\.json$",
        r"^/api/v1/(backup|backups|scan|stats|users)(/|$)",
        r"^/api/v1/metadata(/|$)",
        r"^/api/v1/libraries$",
        r"^/api/v1/libraries/\d+/(views|metadata)(/|$)",
        r"^/library/\d+/metadata$",
    )
] + [
    (
        _UNSAFE,
        re.compile(r"^/api/v1/items/\d+/(edit|cover|metadata|quick-match|rescan)(/|$)"),
        "edit",
    ),
    (_UNSAFE, re.compile(r"^/api/v1/items/(bulk-edit|match)$"), "edit"),
    (_UNSAFE, re.compile(r"^/api/v1/libraries/\d+/folder-art(/|$)"), "edit"),
    (None, re.compile(r"^/items/bulk-edit$"), "edit"),
    (None, re.compile(r"^/item/\d+/(metadata|cover-search|match-results)$"), "edit"),
    (None, re.compile(r"^/library/\d+/folder-art/(picker|search)$"), "edit"),
    (None, re.compile(r"^/item/\d+/download$"), "download"),
    (None, re.compile(r"^/items/download$"), "download"),
]


def need_for(method: str, path: str) -> str | None:
    for methods, pattern, need in _RULES:
        if (methods is None or method in methods) and pattern.search(path):
            return need
    return None


def allowed(user: auth.User, need: str | None) -> bool:
    if need == "admin":
        return user.is_admin
    if need == "edit":
        return user.may_edit
    if need == "download":
        return user.may_download
    return True


def _wants_html(request: Request) -> bool:
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


def resolve(request: Request, settings: Settings) -> tuple[auth.User | None, bool]:
    """(the signed-in user or None, whether any account exists yet)."""
    conn = db.connect(settings.db_path)
    try:
        token = request.cookies.get(auth.COOKIE)
        if token:
            user = auth.session_user(conn, token, settings.db_path)
            if user is not None:
                return user, True
        header = request.headers.get("authorization", "")
        if header.lower().startswith("basic "):
            user = _basic_user(conn, request, header, settings)
            if user is not None:
                return user, True
        return None, auth.any_users(conn)
    finally:
        conn.close()


def _basic_user(conn, request: Request, header: str, settings: Settings) -> auth.User | None:
    """HTTP Basic sign-in (reading apps and scripts send the name and
    password with every request). Same slow-down as the sign-in page."""
    import base64

    try:
        name, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except ValueError:
        return None
    address = _client(request)
    if auth.THROTTLE.blocked(address, name):
        return None
    row = auth.check_login(conn, name, password)
    if row is None:
        auth.THROTTLE.failed(address, name)
        log.warning("Failed sign-in (app/API) for %r from %s", name[:64], address)
        return None
    auth.THROTTLE.succeeded(address, name)
    return auth.load_user(conn, int(row["id"]), via="basic", db_path=settings.db_path)


async def _form(request: Request) -> dict[str, str]:
    """A small urlencoded form (sign in, setup, recovery, sign out), read
    without the multipart library. Anything over 16 KB is refused."""
    body = await request.body()
    if len(body) > 16 * 1024:
        raise HTTPException(status_code=413, detail="form too large")
    return dict(parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True))


def _safe_next(target: str | None) -> str:
    if (
        not target
        or not target.startswith("/")
        or target.startswith("//")
        or any(c in target for c in "\\\r\n")
        or target.startswith(("/login", "/logout", "/setup", "/recover"))
    ):
        return "/"
    return target


def install(app: FastAPI, settings: Settings) -> None:
    """Check every request: signed in, allowed, and (for changes made from a
    browser session) carrying the page's anti-forgery token."""

    @app.middleware("http")
    async def require_login(request: Request, call_next: Callable[..., Any]) -> Response:
        path = request.url.path
        if PUBLIC.search(path):
            return await call_next(request)
        user, has_users = await run_in_threadpool(resolve, request, settings)
        if user is None:
            if not has_users:
                if _wants_html(request):
                    return RedirectResponse("/setup", status_code=303)
                return JSONResponse(
                    {"detail": "Glossbox isn't set up yet: open it in a browser"}, status_code=503
                )
            if _wants_html(request):
                here = path + (f"?{request.url.query}" if request.url.query else "")
                return RedirectResponse(f"/login?next={quote(here, safe='')}", status_code=303)
            return JSONResponse({"detail": "sign in first"}, status_code=401)
        if user.via == "basic" and (
            (request.method in _UNSAFE and not BASIC_MAY_CHANGE.search(path))
            or BACKUP_PATHS.search(path)
        ):
            return JSONResponse({"detail": GUI_ONLY}, status_code=403)
        if (
            user.via == "session"
            and request.method in _UNSAFE
            and path != "/logout"
            and request.headers.get(auth.CSRF_HEADER) != user.csrf
        ):
            return JSONResponse(
                {"detail": "the page is out of date: reload it and try again"}, status_code=403
            )
        if not allowed(user, need_for(request.method, path)):
            if _wants_html(request):
                return HTMLResponse(
                    layout.bare(
                        "Not allowed",
                        "<div class=auth-card><h1>Not allowed</h1><p>Your account can't open "
                        "this page.</p><p><a class='btn primary' href='/'>Back to the library"
                        "</a></p></div>",
                    ),
                    status_code=403,
                )
            return JSONResponse({"detail": "your account can't do this"}, status_code=403)
        token = auth.CURRENT.set(user)
        try:
            return await call_next(request)
        finally:
            auth.CURRENT.reset(token)


# ---- pages ------------------------------------------------------------------------------


def _card(title: str, body: str, *, error: str = "", note: str = "") -> str:
    alert = f"<div class='alert bad' role=alert>{e(error)}</div>" if error else ""
    info = f"<div class='alert info'>{e(note)}</div>" if note else ""
    return f"<div class=auth-card><h1>{e(title)}</h1>{alert}{info}{body}</div>"


def _password_fields(confirm: bool = True, label: str = "Password") -> str:
    out = (
        f"<label>{label}<input type=password name=password autocomplete=new-password "
        f"minlength={auth.MIN_PASSWORD} maxlength={auth.MAX_PASSWORD} required></label>"
    )
    if confirm:
        out += (
            "<label>Password again<input type=password name=password2 "
            "autocomplete=new-password required></label>"
        )
    return out + f"<p class='muted small'>At least {auth.MIN_PASSWORD} characters.</p>"


def login_page(next_url: str, error: str = "", note: str = "", username: str = "") -> str:
    body = f"""
<form method=post action='/login' class=auth-form>
  <input type=hidden name=next value='{e(next_url)}'>
  <label>Username<input name=username autocomplete=username value='{e(username)}' required autofocus></label>
  <label>Password<input type=password name=password autocomplete=current-password required></label>
  <button class='btn primary' type=submit>Sign in</button>
</form>"""
    return layout.bare("Sign in", _card("Sign in", body, error=error, note=note))


def setup_page(error: str = "", username: str = "", note: str = "") -> str:
    body = f"""
<p>Welcome. Create the <strong>owner</strong> account: the main admin. Other admins can't
remove it or change its password. You can add more people afterwards under Admin → Users.</p>
<form method=post action='/setup' class=auth-form>
  <label>Username<input name=username autocomplete=username value='{e(username)}' required autofocus></label>
  {_password_fields()}
  <button class='btn primary' type=submit>Create the owner and sign in</button>
</form>
<hr class=auth-sep>
<h2 class=auth-sub>Moving from another Glossbox?</h2>
<p class='muted small'>Restore a backup instead (download it from the old server's Backups
page). Its accounts, settings, matches and reading progress come with it; then sign in
with an account from it. Your library files aren't in a backup: point this server at the
same folders.</p>
<div class=auth-form>
  <input type=file id=backupfile accept=".zip,application/zip">
  <button class=btn type=button id=restorebtn disabled>Restore this backup</button>
  <p class='muted small' id=restoremsg role=status></p>
</div>
<script>
(function () {{
  const f = document.getElementById('backupfile'), b = document.getElementById('restorebtn');
  const m = document.getElementById('restoremsg');
  f.addEventListener('change', function () {{ b.disabled = !f.files.length; }});
  b.addEventListener('click', async function () {{
    if (!f.files.length) return;
    b.disabled = true; m.textContent = 'Uploading and restoring… (a big backup takes a while)';
    const r = await fetch('/setup/restore', {{ method: 'POST', body: f.files[0],
      headers: {{ 'Content-Type': 'application/zip' }} }});
    const d = await r.json().catch(function () {{ return {{}}; }});
    if (r.ok && d.accounts) {{ location.href = '/login?done=restored'; return; }}
    if (r.ok) {{ location.href = '/setup?done=restored'; return; }}
    m.textContent = 'Not restored: ' + (d.detail || r.status);
    b.disabled = false;
  }});
}})();
</script>"""
    return layout.bare("Set up Glossbox", _card("Set up Glossbox", body, error=error, note=note))


def recover_page(token: str, error: str = "") -> str:
    body = f"""
<p>Set a new password for the owner account. This link works once.</p>
<form method=post action='/recover/{e(token)}' class=auth-form>
  {_password_fields(label="New password")}
  <button class='btn primary' type=submit>Set the password</button>
</form>"""
    return layout.bare("Owner recovery", _card("Owner recovery", body, error=error))


def _role_label(row: dict) -> str:
    if row["is_owner"]:
        return "<span class='badge ok'>Owner</span>"
    return (
        "<span class=badge>Admin</span>"
        if row["role"] == "admin"
        else "<span class=badge>User</span>"
    )


def users_page(rows: list[dict], libraries: list[dict], me: auth.User) -> str:
    lib_names = {int(lib["id"]): lib["name"] for lib in libraries}
    trs = []
    for r in rows:
        if r["role"] == "admin":
            libs = "All"
        else:
            libs = (
                ", ".join(e(lib_names.get(i, "?")) for i in r["libs"])
                or "<span class=muted>None</span>"
            )
        limits = []
        if r["role"] != "admin":
            if r["max_age_rating"]:
                limits.append("up to " + dict(auth.AGE_LEVELS).get(r["max_age_rating"], "?"))
            if not r["can_download"]:
                limits.append("no downloads")
            if r["can_edit"]:
                limits.append("can edit")
            if r["hidden"]:
                limits.append(f"{r['hidden']} hidden folder{'s' if r['hidden'] != 1 else ''}")
        status = "<span class='badge bad'>Disabled</span>" if r["disabled"] else ""
        trs.append(
            f"<tr><td><a href='/admin/users/{int(r['id'])}'>{e(r['username'])}</a> {status}</td>"
            f"<td>{_role_label(r)}</td><td>{libs}</td><td>{e(', '.join(limits))}</td>"
            f"<td class=muted>{e(r['last_login_at'] or 'never')}</td></tr>"
        )
    lib_boxes = "".join(
        f"<label class=inline><input type=checkbox name=libraries value='{int(lib['id'])}'> "
        f"{e(lib['name'])}</label>"
        for lib in libraries
    )
    return f"""
<h1>Users</h1>
<p class=muted>Admins see every library and the admin pages. Users only see the libraries
ticked for them, within their limits. Click a name to change its access and limits.</p>
<div class=card><div class=table-wrap><table>
  <thead><tr><th>Name</th><th>Role</th><th>Libraries</th><th>Limits</th><th>Last sign-in (UTC)</th></tr></thead>
  <tbody>{"".join(trs)}</tbody>
</table></div></div>
<h2>Add someone</h2>
<form class='api-form card-form' data-url='/api/v1/users' data-then='reload'>
  <div class=edit-grid>
    <label>Username<input name=username autocomplete=off required></label>
    <label>Password<input type=password name=password autocomplete=new-password
      minlength={auth.MIN_PASSWORD} required></label>
    <label>Role<select name=role><option value=user>User</option><option value=admin>Admin</option></select></label>
  </div>
  <fieldset class=checks><legend>Libraries (for users)</legend>{lib_boxes}</fieldset>
  <div class=actions><button class='btn primary' type=submit>Add</button>
  <span class='muted form-status'></span></div>
</form>"""


def user_edit_page(
    row: dict, libraries: list[dict], folders: dict[int, list[str]], me: auth.User
) -> str:
    uid = int(row["id"])
    protected = bool(row["is_owner"])
    mine = uid == me.id
    can_touch_owner = me.is_owner
    locked = protected and not can_touch_owner
    lib_boxes = "".join(
        f"<label class=inline><input type=checkbox name=libraries value='{int(lib['id'])}'"
        f"{' checked' if int(lib['id']) in row['libs'] else ''}> {e(lib['name'])}</label>"
        for lib in libraries
    )
    hidden_rows = "".join(
        f"<label>{e(lib['name'])}<textarea name='hidden:{int(lib['id'])}' rows=3 "
        f"placeholder='One folder per line, e.g. Marvel/Deadpool' "
        f"list='folders-{int(lib['id'])}'>{e(chr(10).join(row['hidden_map'].get(int(lib['id']), [])))}"
        f"</textarea><span class='muted small'>Top folders: "
        f"{e(', '.join(folders.get(int(lib['id']), [])[:12]) or 'none')}"
        f"{'…' if len(folders.get(int(lib['id']), [])) > 12 else ''}</span></label>"
        for lib in libraries
    )
    ages = "<option value=''>No limit</option>" + "".join(
        f"<option value='{k}'{' selected' if row['max_age_rating'] == k else ''}>{e(label)}</option>"
        for k, label in auth.AGE_LEVELS
    )
    role_select = (
        "<p><strong>Owner</strong> (always an admin).</p>"
        if protected
        else f"<label>Role<select name=role>"
        f"<option value=user{' selected' if row['role'] == 'user' else ''}>User</option>"
        f"<option value=admin{' selected' if row['role'] == 'admin' else ''}>Admin</option>"
        f"</select></label>"
    )
    disabled_box = (
        ""
        if protected or mine
        else f"<label class=inline><input type=checkbox name=disabled"
        f"{' checked' if row['disabled'] else ''}> Disabled (can't sign in)</label>"
    )
    settings_form = f"""
<form class='api-form card-form' data-url='/api/v1/users/{uid}' data-method=PUT data-then='reload'>
  {role_select}
  {disabled_box}
  <h3>Libraries <span class='muted small'>(admins see all)</span></h3>
  <fieldset class=checks>{lib_boxes}</fieldset>
  <h3>Limits <span class='muted small'>(for users; admins have none)</span></h3>
  <div class=edit-grid>
    <label>Age rating up to<select name=max_age_rating>{ages}</select></label>
  </div>
  <label class=inline><input type=checkbox name=show_unrated{" checked" if row["show_unrated"] else ""}>
    With an age limit, still show issues that have no rating</label>
  <label class=inline><input type=checkbox name=can_download{" checked" if row["can_download"] else ""}>
    Can download files</label>
  <label class=inline><input type=checkbox name=can_edit{" checked" if row["can_edit"] else ""}>
    Can edit metadata, covers and matches</label>
  <h3>Hidden folders</h3>
  <p class='muted small'>Folders (and everything in them) this user won't see, one per line,
  as shown in the folder path bar.</p>
  <div class=edit-grid>{hidden_rows}</div>
  <div class=actions><button class='btn primary' type=submit>Save</button>
  <span class='muted form-status'></span></div>
</form>"""
    if locked:
        settings_form = "<p>Only the owner can change the owner account.</p>"
    password_form = (
        ""
        if locked
        else f"""
<h2>New password</h2>
<form class='api-form card-form' data-url='/api/v1/users/{uid}/password' data-then='done'>
  <label>New password<input type=password name=password autocomplete=new-password
    minlength={auth.MIN_PASSWORD} required></label>
  <p class='muted small'>Signs them out everywhere; tell them the new password.</p>
  <div class=actions><button class='btn' type=submit>Set password</button>
  <span class='muted form-status'></span></div>
</form>"""
    )
    danger = ""
    if not locked:
        danger = (
            f"<h2>Sessions</h2><div class=actions>"
            f"<button class=btn data-api='/api/v1/users/{uid}/signout' data-then='done'>"
            f"Sign out everywhere</button><span class='muted form-status'></span></div>"
        )
        if not protected and not mine:
            danger += (
                f"<h2>Delete</h2><div class=actions><button class='btn danger' "
                f"data-api='/api/v1/users/{uid}' data-method=DELETE data-then='/admin/users' "
                f"data-confirm='Delete {e(row['username'])}? Their reading progress goes too.'>"
                f"Delete this account</button><span class='muted form-status'></span></div>"
            )
    return f"""
<p><a class='btn back' href='/admin/users'>&larr; Users</a></p>
<h1>{e(row["username"])} {_role_label(row)}</h1>
<p class=muted>Last sign-in: {e(row["last_login_at"] or "never")} (UTC) ·
{int(row["sessions"])} active session{"s" if row["sessions"] != 1 else ""}</p>
{settings_form}{password_form}{danger}"""


def account_page(me: auth.User, sessions: int) -> str:
    role = "Owner" if me.is_owner else ("Admin" if me.is_admin else "User")
    return f"""
<h1>Account</h1>
<p>{e(me.username)} · {role} · {sessions} active session{"s" if sessions != 1 else ""}</p>
<h2>Change your password</h2>
<form class='api-form card-form' data-url='/api/v1/account/password' data-then='done'>
  <label>Current password<input type=password name=current autocomplete=current-password required></label>
  <label>New password<input type=password name=password autocomplete=new-password
    minlength={auth.MIN_PASSWORD} required></label>
  <p class='muted small'>At least {auth.MIN_PASSWORD} characters. Your other sessions are signed out.</p>
  <div class=actions><button class='btn primary' type=submit>Change password</button>
  <span class='muted form-status'></span></div>
</form>
<h2>Sessions</h2>
<p class='muted small'>Signs you out on every device, including this one.</p>
<div class=actions><button class=btn data-api='/api/v1/account/signout' data-then='/login'>
Sign out everywhere</button><span class='muted form-status'></span></div>"""


# ---- request bodies --------------------------------------------------------------------


class NewUser(BaseModel):
    username: str
    password: str
    role: str = "user"
    libraries: list[int] = []


class UserSettings(BaseModel):
    role: str | None = None
    disabled: bool | None = None
    libraries: list[int] = []
    hidden: dict[str, str] = {}
    max_age_rating: str = ""
    show_unrated: bool = True
    can_download: bool = True
    can_edit: bool = False


class NewPassword(BaseModel):
    password: str


class OwnPassword(BaseModel):
    current: str
    password: str


class Progress(BaseModel):
    page: int
    pages: int


class MarkRead(BaseModel):
    ids: list[int]
    finished: bool


# ---- routes -------------------------------------------------------------------------------


def register(
    app: FastAPI,
    settings: Settings,
    wrap: Callable[..., HTMLResponse],
    get_item: Callable[[int], dict],
) -> None:
    def connect():
        return db.connect(settings.db_path)

    def me() -> auth.User:
        user = auth.current()
        if user is None:
            raise HTTPException(status_code=401, detail="sign in first")
        return user

    def set_cookie(response: Response, request: Request, token: str) -> None:
        response.set_cookie(
            auth.COOKIE,
            token,
            max_age=settings.session_days * 86400,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )

    # -- sign in / out ------------------------------------------------------------------

    @app.get("/login", response_class=HTMLResponse, include_in_schema=False)
    def login_form(next: str = "/", done: str = "") -> Response:  # noqa: A002
        conn = connect()
        try:
            if not auth.any_users(conn):
                return RedirectResponse("/setup", status_code=303)
        finally:
            conn.close()
        note = {
            "out": "Signed out.",
            "password": "Password set. Sign in with it.",
            "restored": "Backup restored. Sign in with an account from it.",
        }.get(done, "")
        return HTMLResponse(login_page(_safe_next(next), note=note))

    @app.post("/login", include_in_schema=False)
    async def login(request: Request) -> Response:
        form = await _form(request)
        username = str(form.get("username", ""))[:64]
        password = str(form.get("password", ""))[: auth.MAX_PASSWORD]
        target = _safe_next(str(form.get("next", "/")))
        address = _client(request)
        if auth.THROTTLE.blocked(address, username):
            log.warning(
                "Sign-in for %r from %s refused: too many wrong passwords", username, address
            )
            return HTMLResponse(
                login_page(
                    target,
                    "Too many wrong passwords. Wait 15 minutes and try again.",
                    username=username,
                ),
                status_code=429,
            )

        def check() -> str | None:
            conn = connect()
            try:
                row = auth.check_login(conn, username, password)
                if row is None:
                    return None
                return auth.create_session(
                    conn,
                    int(row["id"]),
                    settings.session_days,
                    request.headers.get("user-agent", ""),
                )
            finally:
                conn.close()

        token = await run_in_threadpool(check)
        if token is None:
            auth.THROTTLE.failed(address, username)
            log.warning("Failed sign-in for %r from %s", username, address)
            return HTMLResponse(
                login_page(target, "Wrong username or password.", username=username),
                status_code=401,
            )
        auth.THROTTLE.succeeded(address, username)
        log.info("Signed in: %s (from %s)", username, address)
        response = RedirectResponse(target, status_code=303)
        set_cookie(response, request, token)
        return response

    @app.post("/logout", include_in_schema=False)
    async def logout(request: Request) -> Response:
        form = await _form(request)
        user = auth.current()
        token = request.cookies.get(auth.COOKIE)
        if token and user is not None and form.get("csrf") == user.csrf:
            conn = connect()
            try:
                auth.end_session(conn, token)
            finally:
                conn.close()
            log.info("Signed out: %s", user.username)
        response = RedirectResponse("/login?done=out", status_code=303)
        response.delete_cookie(auth.COOKIE, path="/")
        return response

    # -- first-time setup -----------------------------------------------------------------

    @app.get("/setup", response_class=HTMLResponse, include_in_schema=False)
    def setup_form(done: str = "") -> Response:
        conn = connect()
        try:
            if auth.any_users(conn):
                return RedirectResponse("/login", status_code=303)
        finally:
            conn.close()
        note = (
            "The backup was restored, but it has no accounts (it was made before "
            "Glossbox had logins). Create the owner now."
            if done == "restored"
            else ""
        )
        return HTMLResponse(setup_page(note=note))

    @app.post("/setup", include_in_schema=False)
    async def setup(request: Request) -> Response:
        form = await _form(request)
        username = str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        problem = (
            auth.username_problem(username)
            or auth.password_problem(password, username)
            or (None if password == form.get("password2") else "The two passwords differ.")
        )
        if problem:
            return HTMLResponse(setup_page(problem, username), status_code=400)

        def make() -> str | None:
            conn = connect()
            try:
                with conn:
                    if auth.any_users(conn):  # someone else got here first
                        return None
                    user_id = auth.create_user(conn, username, password, "admin", owner=True)
                return auth.create_session(
                    conn, user_id, settings.session_days, request.headers.get("user-agent", "")
                )
            finally:
                conn.close()

        token = await run_in_threadpool(make)
        if token is None:
            return RedirectResponse("/login", status_code=303)
        log.info("Owner account created: %s", username)
        response = RedirectResponse("/", status_code=303)
        set_cookie(response, request, token)
        return response

    # -- owner recovery ---------------------------------------------------------------------

    @app.get("/recover/{token}", response_class=HTMLResponse, include_in_schema=False)
    def recover_form(token: str) -> Response:
        conn = connect()
        try:
            ok = settings.recovery and auth.recovery_valid(conn, token)
        finally:
            conn.close()
        if not ok:
            return HTMLResponse(
                layout.bare(
                    "Owner recovery",
                    _card(
                        "Link not valid",
                        "<p>This recovery link has been used, has run out (after 1 hour) or "
                        "recovery is off. Set <code>GLOSSBOX_RECOVERY=true</code> in .env and "
                        "restart for a new one.</p>",
                    ),
                ),
                status_code=404,
            )
        return HTMLResponse(recover_page(token))

    @app.post("/recover/{token}", include_in_schema=False)
    async def recover(request: Request, token: str) -> Response:
        form = await _form(request)
        password = str(form.get("password", ""))

        def apply() -> str:
            conn = connect()
            try:
                if not settings.recovery or not auth.recovery_valid(conn, token):
                    return "invalid"
                owner = conn.execute("SELECT id, username FROM users WHERE is_owner = 1").fetchone()
                if owner is None:
                    return "invalid"
                problem = auth.password_problem(password, owner["username"])
                if problem is None and password != form.get("password2"):
                    problem = "The two passwords differ."
                if problem:
                    return problem
                if not auth.use_recovery(conn, token):
                    return "invalid"
                auth.set_password(conn, int(owner["id"]), password)
                auth.end_all_sessions(conn, int(owner["id"]))
                with conn:
                    conn.execute("UPDATE users SET disabled = 0 WHERE id = ?", (owner["id"],))
                log.warning("Owner password reset with a recovery link (%s)", owner["username"])
                return ""
            finally:
                conn.close()

        result = await run_in_threadpool(apply)
        if result == "invalid":
            return RedirectResponse(f"/recover/{quote(token)}", status_code=303)
        if result:
            return HTMLResponse(recover_page(token, result), status_code=400)
        return RedirectResponse("/login?done=password", status_code=303)

    # -- account -------------------------------------------------------------------------------

    @app.get("/account", response_class=HTMLResponse, include_in_schema=False)
    def account() -> HTMLResponse:
        user = me()
        conn = connect()
        try:
            n = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id = ?", (user.id,)
            ).fetchone()[0]
        finally:
            conn.close()
        return wrap("Account", account_page(user, int(n)), active="/account")

    @app.post("/api/v1/account/password")
    def change_own_password(body: OwnPassword, request: Request) -> dict:
        user = me()
        conn = connect()
        try:
            if auth.check_login(conn, user.username, body.current) is None:
                raise HTTPException(status_code=400, detail="the current password is wrong")
            problem = auth.password_problem(body.password, user.username)
            if problem:
                raise HTTPException(status_code=400, detail=problem)
            auth.set_password(conn, user.id, body.password)
            # Sign out everywhere else, keep this browser signed in.
            token = request.cookies.get(auth.COOKIE, "")
            with conn:
                conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash <> ?",
                    (user.id, auth._token_hash(token)),
                )
        finally:
            conn.close()
        log.info("Password changed: %s", user.username)
        return {"done": "Password changed."}

    @app.post("/api/v1/account/signout")
    def sign_out_everywhere() -> dict:
        user = me()
        conn = connect()
        try:
            n = auth.end_all_sessions(conn, user.id)
        finally:
            conn.close()
        log.info("Signed out everywhere: %s (%d session(s))", user.username, n)
        return {"done": f"Signed out of {n} session(s)."}

    # -- Admin → Users --------------------------------------------------------------------------

    def user_rows(conn, user_id: int | None = None) -> list[dict]:
        where = " WHERE u.id = ?" if user_id is not None else ""
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT u.*, (SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id) AS sessions, "  # noqa: S608
                "(SELECT COUNT(*) FROM user_hidden_folders h WHERE h.user_id = u.id) AS hidden "
                f"FROM users u{where} ORDER BY u.is_owner DESC, u.role, u.username COLLATE NOCASE",
                (user_id,) if user_id is not None else (),
            )
        ]
        for r in rows:
            r["libs"] = {
                int(x[0])
                for x in conn.execute(
                    "SELECT library_id FROM user_libraries WHERE user_id = ?", (r["id"],)
                )
            }
            r["hidden_map"] = {}
            for x in conn.execute(
                "SELECT library_id, path FROM user_hidden_folders WHERE user_id = ? ORDER BY path",
                (r["id"],),
            ):
                r["hidden_map"].setdefault(int(x[0]), []).append(x[1])
            r.pop("password_hash", None)
        return rows

    def all_libraries(conn) -> list[dict]:
        return [dict(r) for r in conn.execute("SELECT id, name, kind FROM libraries ORDER BY name")]

    def target(conn, user_id: int, *, for_change: bool = True) -> dict:
        rows = user_rows(conn, user_id)
        if not rows:
            raise HTTPException(status_code=404, detail="no such user")
        row = rows[0]
        if for_change and row["is_owner"] and not me().is_owner:
            raise HTTPException(status_code=403, detail="only the owner can change the owner")
        return row

    def set_libraries(conn, user_id: int, library_ids: list[int]) -> None:
        known = {int(lib["id"]) for lib in all_libraries(conn)}
        conn.execute("DELETE FROM user_libraries WHERE user_id = ?", (user_id,))
        conn.executemany(
            "INSERT INTO user_libraries (user_id, library_id) VALUES (?, ?)",
            [(user_id, i) for i in sorted(set(library_ids)) if i in known],
        )

    @app.get("/admin/users", response_class=HTMLResponse, include_in_schema=False)
    def users_list() -> HTMLResponse:
        conn = connect()
        try:
            body = users_page(user_rows(conn), all_libraries(conn), me())
        finally:
            conn.close()
        return wrap("Users", body, active="/admin/users")

    @app.get("/admin/users/{user_id}", response_class=HTMLResponse, include_in_schema=False)
    def user_detail(user_id: int) -> HTMLResponse:
        conn = connect()
        try:
            row = target(conn, user_id, for_change=False)
            libraries = all_libraries(conn)
            folders: dict[int, list[str]] = {}
            for lib in libraries:
                folders[int(lib["id"])] = sorted(
                    {
                        str(r[0]).split("/", 1)[0]
                        for r in conn.execute(
                            "SELECT rel_path FROM items WHERE library_id = ? AND rel_path LIKE '%/%'",
                            (lib["id"],),
                        )
                    },
                    key=str.lower,
                )
            body = user_edit_page(row, libraries, folders, me())
        finally:
            conn.close()
        return wrap(row["username"], body, active="/admin/users")

    @app.post("/api/v1/users")
    def add_user(body: NewUser) -> dict:
        username = body.username.strip()
        problem = auth.username_problem(username) or auth.password_problem(body.password, username)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
        if body.role not in ("admin", "user"):
            raise HTTPException(status_code=400, detail="role must be admin or user")
        conn = connect()
        try:
            if conn.execute(
                "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)
            ).fetchone():
                raise HTTPException(status_code=400, detail="that username is taken")
            user_id = auth.create_user(conn, username, body.password, body.role)
            with conn:
                set_libraries(conn, user_id, body.libraries)
        finally:
            conn.close()
        log.info("User added by %s: %s (%s)", me().username, username, body.role)
        return {"id": user_id, "done": f"Added {username}."}

    @app.put("/api/v1/users/{user_id}")
    def update_user(user_id: int, body: UserSettings) -> dict:
        user = me()
        conn = connect()
        try:
            row = target(conn, user_id)
            role = row["role"]
            if body.role is not None and not row["is_owner"]:
                if body.role not in ("admin", "user"):
                    raise HTTPException(status_code=400, detail="role must be admin or user")
                if user_id == user.id and body.role != "admin":
                    raise HTTPException(
                        status_code=400, detail="you can't remove your own admin role"
                    )
                role = body.role
            disabled = row["disabled"]
            if body.disabled is not None and not row["is_owner"] and user_id != user.id:
                disabled = int(body.disabled)
            if body.max_age_rating and body.max_age_rating not in dict(auth.AGE_LEVELS):
                raise HTTPException(status_code=400, detail="unknown age rating level")
            hidden: list[tuple[int, str]] = []
            for lib_key, text in body.hidden.items():
                if not str(lib_key).isdigit():
                    continue
                for line in str(text).splitlines():
                    path = line.strip().strip("/")
                    if path and ".." not in path.split("/"):
                        hidden.append((int(lib_key), path))
            with conn:
                conn.execute(
                    "UPDATE users SET role = ?, disabled = ?, max_age_rating = ?, show_unrated = ?, "
                    "can_download = ?, can_edit = ? WHERE id = ?",
                    (
                        role,
                        disabled,
                        body.max_age_rating or None,
                        int(body.show_unrated),
                        int(body.can_download),
                        int(body.can_edit),
                        user_id,
                    ),
                )
                set_libraries(conn, user_id, body.libraries)
                conn.execute("DELETE FROM user_hidden_folders WHERE user_id = ?", (user_id,))
                known = {int(lib["id"]) for lib in all_libraries(conn)}
                conn.executemany(
                    "INSERT OR IGNORE INTO user_hidden_folders (user_id, library_id, path) "
                    "VALUES (?, ?, ?)",
                    [(user_id, lib, path) for lib, path in hidden if lib in known],
                )
                if disabled:
                    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        finally:
            conn.close()
        log.info("User settings changed by %s: %s", user.username, row["username"])
        return {"done": "Saved."}

    @app.post("/api/v1/users/{user_id}/password")
    def reset_password(user_id: int, body: NewPassword) -> dict:
        conn = connect()
        try:
            row = target(conn, user_id)
            problem = auth.password_problem(body.password, row["username"])
            if problem:
                raise HTTPException(status_code=400, detail=problem)
            auth.set_password(conn, user_id, body.password)
            auth.end_all_sessions(conn, user_id)
        finally:
            conn.close()
        log.info("Password set by %s for %s", me().username, row["username"])
        return {"done": "Password set; they're signed out everywhere."}

    @app.post("/api/v1/users/{user_id}/signout")
    def sign_user_out(user_id: int) -> dict:
        conn = connect()
        try:
            row = target(conn, user_id)
            n = auth.end_all_sessions(conn, user_id)
        finally:
            conn.close()
        log.info("%s signed %s out everywhere", me().username, row["username"])
        return {"done": f"Signed out of {n} session(s)."}

    @app.delete("/api/v1/users/{user_id}")
    def delete_user(user_id: int) -> dict:
        conn = connect()
        try:
            row = target(conn, user_id)
            if row["is_owner"]:
                raise HTTPException(status_code=400, detail="the owner can't be deleted")
            if user_id == me().id:
                raise HTTPException(status_code=400, detail="you can't delete your own account")
            with conn:
                conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        finally:
            conn.close()
        log.info("User deleted by %s: %s", me().username, row["username"])
        return {"done": "Deleted."}

    # -- reading progress -------------------------------------------------------------------

    @app.post("/api/v1/progress/{item_id}")
    def save_progress(item_id: int, body: Progress) -> dict:
        user = me()
        get_item(item_id)  # 404 unless this user may see it
        pages = max(1, body.pages)
        page = max(1, min(body.page, pages))
        finished = page >= pages
        conn = connect()
        try:
            with conn:
                # Going back to an earlier page doesn't undo "finished".
                conn.execute(
                    "INSERT INTO reading_progress (user_id, item_id, page, pages, finished, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) "
                    "ON CONFLICT (user_id, item_id) DO UPDATE SET page = excluded.page, "
                    "pages = excluded.pages, finished = MAX(finished, excluded.finished), "
                    "updated_at = excluded.updated_at",
                    (user.id, item_id, page, pages, int(finished)),
                )
        finally:
            conn.close()
        return {"page": page, "pages": pages, "finished": finished}

    @app.post("/api/v1/items/progress")
    def mark_read(body: MarkRead) -> dict:
        user = me()
        ids = []
        for item_id in dict.fromkeys(body.ids):
            try:
                item = get_item(int(item_id))
            except HTTPException:
                continue
            ids.append((int(item_id), int(item.get("page_count") or 0)))
        if len(ids) > 500:
            raise HTTPException(status_code=400, detail="at most 500 at a time")
        conn = connect()
        try:
            with conn:
                if body.finished:
                    conn.executemany(
                        "INSERT INTO reading_progress (user_id, item_id, page, pages, finished) "
                        "VALUES (?, ?, ?, ?, 1) ON CONFLICT (user_id, item_id) DO UPDATE SET "
                        "page = excluded.page, pages = excluded.pages, finished = 1, "
                        "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')",
                        [(user.id, i, max(n, 1), max(n, 1)) for i, n in ids],
                    )
                else:
                    conn.executemany(
                        "DELETE FROM reading_progress WHERE user_id = ? AND item_id = ?",
                        [(user.id, i) for i, _n in ids],
                    )
        finally:
            conn.close()
        return {"changed": len(ids)}
