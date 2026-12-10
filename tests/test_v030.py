"""v0.3.0: logins. First-time setup, signing in and out, the anti-forgery
token, HTTP Basic, roles and per-user library access and limits, the owner's
protection, owner recovery, reading progress, and the Filters fixes."""

from __future__ import annotations

import base64
import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from glossbox import auth, db
from glossbox.app import create_app

from .test_v024 import lib, lib_id, row  # noqa: F401 - fixture

pytestmark = pytest.mark.real_auth

PW = "correct horse battery"


@pytest.fixture(autouse=True)
def _fresh_throttle(monkeypatch):
    monkeypatch.setattr(auth, "THROTTLE", auth.Throttle())


def client_for(settings) -> TestClient:
    return TestClient(create_app(settings, start_scheduler=False), follow_redirects=False)


def add_user(settings, name: str, role: str = "user", owner: bool = False, **limits) -> int:
    conn = db.connect(settings.db_path)
    try:
        uid = auth.create_user(conn, name, PW, role, owner=owner)
        libs = limits.pop("libraries", None)
        hidden = limits.pop("hidden", {})
        with conn:
            for key, value in limits.items():
                conn.execute(f"UPDATE users SET {key} = ? WHERE id = ?", (value, uid))  # noqa: S608
            for lid in libs or []:
                conn.execute("INSERT INTO user_libraries VALUES (?, ?)", (uid, lid))
            for lid, paths in hidden.items():
                for path in paths:
                    conn.execute(
                        "INSERT INTO user_hidden_folders VALUES (?, ?, ?)", (uid, lid, path)
                    )
    finally:
        conn.close()
    return uid


def sign_in(client: TestClient, name: str, password: str = PW) -> str:
    """Sign in and return the page's anti-forgery token."""
    r = client.post("/login", data={"username": name, "password": password, "next": "/account"})
    assert r.status_code == 303, r.text
    page = client.get("/account").text
    return re.search(r"name=csrf-token content='([^']+)'", page).group(1)


# ---- passwords --------------------------------------------------------------------------


def test_password_hashing():
    stored = auth.hash_password("hunter2hunter2")
    assert stored.startswith("scrypt$") and "hunter2" not in stored
    assert auth.verify_password("hunter2hunter2", stored)
    assert not auth.verify_password("hunter2hunter3", stored)
    assert not auth.verify_password("x", "nonsense")
    assert auth.password_problem("short") and auth.password_problem("alicealice", "alicealice")
    assert auth.password_problem("a fine long one") is None
    assert auth.username_problem("bad name") and auth.username_problem("alice.b") is None


# ---- setup, sign in, sign out ---------------------------------------------------------------


def test_first_visit_goes_to_setup_and_makes_the_owner(lib):  # noqa: F811
    with client_for(lib) as c:
        r = c.get("/", headers={"accept": "text/html"})
        assert r.status_code == 303 and r.headers["location"] == "/setup"
        assert c.get("/api/v1/items").status_code == 503
        assert c.get("/healthz").status_code == 200
        bad = c.post("/setup", data={"username": "boss", "password": PW, "password2": "nope"})
        assert bad.status_code == 400 and "differ" in bad.text
        r = c.post("/setup", data={"username": "boss", "password": PW, "password2": PW})
        assert r.status_code == 303 and auth.COOKIE in r.cookies
        assert "boss" in c.get("/account").text
        # Only once.
        assert c.get("/setup").status_code == 303
    conn = db.connect(lib.db_path)
    try:
        owner = conn.execute("SELECT * FROM users").fetchone()
        assert (owner["username"], owner["role"], owner["is_owner"]) == ("boss", "admin", 1)
        assert owner["password_hash"].startswith("scrypt$")
        # Only a hash of the session token is stored.
        assert (
            conn.execute("SELECT token_hash FROM sessions").fetchone()[0] != r.cookies[auth.COOKIE]
        )
    finally:
        conn.close()


def test_sign_in_wrong_password_and_slow_down(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    with client_for(lib) as c:
        r = c.get("/library/1", headers={"accept": "text/html"})
        assert r.status_code == 303 and r.headers["location"].startswith("/login?next=")
        assert c.get("/api/v1/items").status_code == 401
        for _ in range(5):
            assert (
                c.post("/login", data={"username": "boss", "password": "wrong"}).status_code == 401
            )
        # Even the right password waits now.
        assert c.post("/login", data={"username": "boss", "password": PW}).status_code == 429


def test_sign_in_keeps_the_page_and_sign_out(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    with client_for(lib) as c:
        r = c.post("/login", data={"username": "BOSS", "password": PW, "next": "/admin"})
        assert r.status_code == 303 and r.headers["location"] == "/admin"
        assert c.get("/admin").status_code == 200
        # Never sent somewhere else.
        r = c.post("/login", data={"username": "boss", "password": PW, "next": "//evil.example"})
        assert r.headers["location"] == "/"
        token = re.search(r"name=csrf value='([^']+)'", c.get("/account").text).group(1)
        assert c.post("/logout", data={"csrf": token}).status_code == 303
        assert c.get("/api/v1/items").status_code == 401


def test_changes_need_the_pages_token(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    item = row(lib, "Batman 001")["id"]
    with client_for(lib) as c:
        csrf = sign_in(c, "boss")
        body = {"fields": {"publisher": "DC"}, "lists": {}}
        assert c.post(f"/api/v1/items/{item}/edit", json=body).status_code == 403
        ok = c.post(f"/api/v1/items/{item}/edit", json=body, headers={"x-csrf-token": csrf})
        assert ok.status_code == 200


def test_http_basic_for_apps_and_scripts(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    good = "Basic " + base64.b64encode(f"boss:{PW}".encode()).decode()
    bad = "Basic " + base64.b64encode(b"boss:nope").decode()
    with client_for(lib) as c:
        assert c.get("/api/v1/items", headers={"authorization": good}).status_code == 200
        assert c.get("/api/v1/items", headers={"authorization": bad}).status_code == 401
        # No anti-forgery token needed: nothing is sent automatically by a browser.
        r = c.post(
            "/api/v1/items/progress",
            json={"ids": [], "finished": True},
            headers={"authorization": good},
        )
        assert r.status_code == 200


# ---- roles, libraries and limits ----------------------------------------------------------


def test_user_sees_only_their_libraries(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    add_user(lib, "kid", libraries=[lib_id(lib, "Magazines")])
    comic = row(lib, "Batman 001")["id"]
    mag = row(lib, "Time 2019-01")["id"]
    with client_for(lib) as c:
        sign_in(c, "kid")
        page = c.get(f"/library/{lib_id(lib, 'Magazines')}").text
        assert "Comics" not in page.split("</header>")[0]  # not in the library menu
        assert c.get(f"/library/{lib_id(lib, 'Comics')}").status_code == 404
        assert c.get(f"/item/{comic}/panel").status_code == 404
        assert c.get(f"/api/v1/items/{comic}/cover").status_code == 404
        assert c.get(f"/item/{mag}/panel").status_code == 200
        listed = {i["id"] for i in c.get("/api/v1/items").json()["items"]}
        assert mag in listed and comic not in listed
        # A hidden issue can't be slipped into a selection either.
        r = c.get("/items/download", params={"ids": f"{comic}"})
        assert r.status_code == 404
        r = c.get("/items/download", params={"ids": f"{comic},{mag}"})
        assert 'filename="glossbox-1-files.zip"' in r.headers["content-disposition"]
        # No admin pages, no Edit tab.
        assert c.get("/admin").status_code == 403
        assert c.get("/admin/users").status_code == 403
        assert "data-tab='edit'" not in c.get(f"/item/{mag}/panel").text
        assert "Admin</span>" not in page


def test_hidden_folders_and_age_cap(lib):  # noqa: F811
    comics = lib_id(lib, "Comics")
    conn = db.connect(lib.db_path)
    with conn:
        conn.execute(
            "UPDATE items SET age_rating = 'Mature 17+' WHERE rel_path LIKE '%Batman 002%'"
        )
        conn.execute("UPDATE items SET age_rating = 'Teen' WHERE rel_path LIKE '%Batman 001%'")
    conn.close()
    add_user(lib, "boss", "admin", owner=True)
    add_user(
        lib,
        "kid",
        libraries=[comics],
        hidden={comics: ["DC/Batman/02. Batman Eternal"]},
        max_age_rating="teen",
        show_unrated=0,
    )
    b1, b2 = row(lib, "Batman 001")["id"], row(lib, "Batman 002")["id"]
    eternal, annual = row(lib, "Batman Eternal")["id"], row(lib, "Batman Annual")["id"]
    with client_for(lib) as c:
        sign_in(c, "kid")
        listed = {i["id"] for i in c.get("/api/v1/items").json()["items"]}
        assert listed == {b1}  # 002 too old a rating, Eternal hidden, Annual unrated
        for hidden in (b2, eternal, annual):
            assert c.get(f"/item/{hidden}/panel").status_code == 404
        page = c.get(f"/library/{comics}?view=folders&path=DC/Batman").text
        assert "Batman Eternal" not in page
        page = c.get(f"/library/{comics}?view=issues").text
        assert f"data-id='{b1}'" in page and f"data-id='{b2}'" not in page
    conn = db.connect(lib.db_path)
    with conn:
        conn.execute("UPDATE users SET show_unrated = 1 WHERE username = 'kid'")
    conn.close()
    with client_for(lib) as c:
        sign_in(c, "kid")
        assert c.get(f"/item/{annual}/panel").status_code == 200


def test_download_and_edit_limits(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    mags = lib_id(lib, "Magazines")
    add_user(lib, "reader", libraries=[mags], can_download=0)
    add_user(lib, "editor", libraries=[mags], can_edit=1)
    mag = row(lib, "Time 2019-01")["id"]
    with client_for(lib) as c:
        csrf = sign_in(c, "reader")
        assert c.get(f"/item/{mag}/download").status_code == 403
        assert c.get("/items/download", params={"ids": str(mag)}).status_code == 403
        assert "/download'" not in c.get(f"/item/{mag}/panel").text
        r = c.post(f"/api/v1/items/{mag}/edit", json={"fields": {}}, headers={"x-csrf-token": csrf})
        assert r.status_code == 403
    with client_for(lib) as c:
        csrf = sign_in(c, "editor")
        r = c.post(
            f"/api/v1/items/{mag}/edit",
            json={"fields": {"publisher": "Time Inc"}},
            headers={"x-csrf-token": csrf},
        )
        assert r.status_code == 200
        assert "data-tab='edit'" in c.get(f"/item/{mag}/panel").text
        assert c.get("/admin/metadata").status_code == 403  # still not an admin


# ---- Admin → Users and the owner ---------------------------------------------------------


def test_admin_manages_users_but_not_the_owner(lib):  # noqa: F811
    owner = add_user(lib, "boss", "admin", owner=True)
    add_user(lib, "helper", "admin")
    mags = lib_id(lib, "Magazines")
    with client_for(lib) as c:
        csrf = sign_in(c, "helper")
        h = {"x-csrf-token": csrf}
        r = c.post(
            "/api/v1/users",
            json={"username": "kid", "password": PW, "libraries": [mags]},
            headers=h,
        )
        assert r.status_code == 200
        kid = r.json()["id"]
        assert (
            c.post("/api/v1/users", json={"username": "KID", "password": PW}, headers=h).status_code
            == 400
        )
        assert "kid" in c.get("/admin/users").text
        r = c.put(
            f"/api/v1/users/{kid}",
            headers=h,
            json={
                "libraries": [mags],
                "hidden": {str(mags): "Time/2019\n../x"},
                "max_age_rating": "teen",
                "show_unrated": False,
                "can_download": False,
            },
        )
        assert r.status_code == 200
        page = c.get(f"/admin/users/{kid}").text
        assert "Time/2019" in page and "../x" not in page
        # The owner is off limits to other admins.
        assert (
            c.post(
                f"/api/v1/users/{owner}/password", json={"password": "x" * 12}, headers=h
            ).status_code
            == 403
        )
        assert c.delete(f"/api/v1/users/{owner}", headers=h).status_code == 403
        assert c.put(f"/api/v1/users/{owner}", json={"role": "user"}, headers=h).status_code == 403
        assert "Only the owner can change the owner" in c.get(f"/admin/users/{owner}").text
        assert c.delete(f"/api/v1/users/{kid}", headers=h).status_code == 200
    with client_for(lib) as c:
        csrf = sign_in(c, "boss")
        r = c.put(
            f"/api/v1/users/{owner}",
            json={"role": "user", "disabled": True},
            headers={"x-csrf-token": csrf},
        )
        assert r.status_code == 200
    conn = db.connect(lib.db_path)
    try:
        boss = conn.execute("SELECT role, disabled FROM users WHERE id = ?", (owner,)).fetchone()
        assert tuple(boss) == ("admin", 0)  # the owner stays an enabled admin
    finally:
        conn.close()


def test_disabled_user_and_password_reset_sign_out(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    kid = add_user(lib, "kid")
    with client_for(lib) as kc, client_for(lib) as bc:
        sign_in(kc, "kid")
        csrf = sign_in(bc, "boss")
        r = bc.post(
            f"/api/v1/users/{kid}/password",
            json={"password": "a new one please"},
            headers={"x-csrf-token": csrf},
        )
        assert r.status_code == 200
        assert kc.get("/api/v1/items").status_code == 401  # signed out
        assert kc.post("/login", data={"username": "kid", "password": PW}).status_code == 401
        sign_in(kc, "kid", "a new one please")
        bc.put(f"/api/v1/users/{kid}", json={"disabled": True}, headers={"x-csrf-token": csrf})
        assert kc.get("/api/v1/items").status_code == 401
        assert (
            kc.post("/login", data={"username": "kid", "password": "a new one please"}).status_code
            == 401
        )


def test_own_password_change(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    with client_for(lib) as c:
        csrf = sign_in(c, "boss")
        h = {"x-csrf-token": csrf}
        wrong = c.post(
            "/api/v1/account/password", json={"current": "no", "password": "x" * 10}, headers=h
        )
        assert wrong.status_code == 400
        ok = c.post(
            "/api/v1/account/password",
            json={"current": PW, "password": "brand new pass"},
            headers=h,
        )
        assert ok.status_code == 200
        assert c.get("/account").status_code == 200  # this browser stays signed in
        assert c.post("/api/v1/account/signout", headers=h).status_code == 200
        assert c.get("/api/v1/items").status_code == 401


# ---- owner recovery ------------------------------------------------------------------------


def test_owner_recovery_link(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    printed: list[str] = []
    auth.announce_recovery(lib.db_path, printed.append)
    token = re.search(r"/recover/(\S+)", printed[0]).group(1)
    with client_for(lib) as c:
        assert c.get(f"/recover/{token}").status_code == 404  # recovery is off
    on = replace(lib, recovery=True)
    with client_for(on) as c:
        assert c.get(f"/recover/{token}").status_code == 200
        r = c.post(
            f"/recover/{token}", data={"password": "back in again", "password2": "back in again"}
        )
        assert r.status_code == 303 and r.headers["location"] == "/login?done=password"
        assert c.get(f"/recover/{token}").status_code == 404  # used
        sign_in(c, "boss", "back in again")


def test_recovery_link_goes_to_the_console_not_the_log_files(lib, capsys):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    auth.announce_recovery(lib.db_path)
    err = capsys.readouterr().err
    assert "/recover/" in err
    for path in lib.log_dir.glob("*.log*"):
        assert "/recover/" not in path.read_text()


# ---- reading progress -------------------------------------------------------------------------


def test_reading_progress_and_mark_read(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    add_user(lib, "kid", libraries=[lib_id(lib, "Comics")])
    b1, b2 = row(lib, "Batman 001")["id"], row(lib, "Batman 002")["id"]
    comics = lib_id(lib, "Comics")
    with client_for(lib) as c:
        csrf = sign_in(c, "kid")
        h = {"x-csrf-token": csrf}
        assert c.post(f"/api/v1/progress/{b1}", json={"page": 2, "pages": 4}, headers=h).json() == {
            "page": 2,
            "pages": 4,
            "finished": False,
        }
        assert '"start": 2' in c.get(f"/read/{b1}").text  # opens where they stopped
        page = c.get(f"/library/{comics}?view=issues").text
        assert "class=t-progress style='width:50%'" in page and "data-read='reading'" in page
        assert "Read to page 2 of 4" in c.get(f"/item/{b1}/panel").text
        c.post("/api/v1/items/progress", json={"ids": [b1, b2], "finished": True}, headers=h)
        page = c.get(f"/library/{comics}?view=issues").text
        assert page.count("t-progress done") == 2
        assert '"start": 1' in c.get(f"/read/{b1}").text  # a finished issue starts over
        c.post("/api/v1/items/progress", json={"ids": [b2], "finished": False}, headers=h)
        assert "Not started" in c.get(f"/item/{b2}/panel").text
    with client_for(lib) as c:
        sign_in(c, "boss")
        # Progress is per user.
        assert "Not started" in c.get(f"/item/{b1}/panel").text


# ---- 0.2.8 fixes ------------------------------------------------------------------------------


def test_filter_bar_has_no_empty_box_and_text_inputs(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    with client_for(lib) as c:
        sign_in(c, "boss")
        comics = lib_id(lib, "Comics")
        conn = db.connect(lib.db_path)
        with conn:
            # Over 40 names: a text box with suggestions instead of a list.
            conn.executemany(
                "INSERT INTO item_meta (item_id, field, value) VALUES (?, 'writer', ?)",
                [(row(lib, "Batman 001")["id"], f"Writer {i}") for i in range(45)],
            )
        conn.close()
        page = c.get(f"/library/{comics}?view=issues").text
        assert "<div class=chips></div>" not in page
        assert "<input type=text name='f_writer'" in page
