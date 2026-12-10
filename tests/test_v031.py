"""v0.3.1: a Home tab per library with shelves (continue reading, continue
series, recently added, recent series, discover, read again), chosen per
library by admins."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from glossbox import browse, db
from glossbox.app import create_app

from .test_v024 import lib, lib_id, row  # noqa: F401 - fixture
from .test_v030 import add_user, client_for, sign_in


def shelf(page: str, title: str) -> str:
    """The HTML of one shelf on a Home page ('' if it isn't there)."""
    marker = f"aria-label='{title}'"
    if marker not in page:
        return ""
    return page.split(marker, 1)[1].split("</section>", 1)[0]


def test_home_is_the_first_view_and_old_settings_get_it(lib):  # noqa: F811
    comics = lib_id(lib, "Comics")
    conn = db.connect(lib.db_path)
    with conn:  # saved by 0.3.0: no Home yet
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)",
            (
                f"library.{comics}.views",
                json.dumps({"enabled": ["folders", "titles"], "default": "folders"}),
            ),
        )
    try:
        config = browse.view_config(conn, comics)
    finally:
        conn.close()
    assert config["enabled"] == ["home", "folders", "titles"] and config["default"] == "home"
    assert config["shelves"] == list(browse.SHELVES)
    with TestClient(create_app(lib, start_scheduler=False), follow_redirects=False) as c:
        assert c.get("/").headers["location"].endswith("?view=home")
        page = c.get(f"/library/{comics}").text
        assert ">Home</a>" in page and "class=shelves" in page


def test_recent_shelves_and_whole_list(lib):  # noqa: F811
    comics = lib_id(lib, "Comics")
    with TestClient(create_app(lib, start_scheduler=False)) as c:
        page = c.get(f"/library/{comics}", params={"view": "home"}).text
        recent = shelf(page, "Recently added")
        assert recent.count("class=tile ") == 4
        series = shelf(page, "Recent series")
        assert "tile group wide" in series and "Batman Eternal" in series
        # Discover: nothing opened yet, so everything can come up.
        assert shelf(page, "Discover").count("class=tile ") == 4
        # No reading yet: those shelves are left out.
        assert not shelf(page, "Continue reading") and not shelf(page, "Read again")
        whole = c.get(f"/library/{comics}", params={"view": "home", "shelf": "recent"}).text
        assert "4 issues" in whole and "Recently added" in whole
        missing = c.get(f"/library/{comics}", params={"view": "home", "shelf": "nope"})
        assert missing.status_code == 404
        # A search typed on Home searches every issue.
        found = c.get(f"/library/{comics}", params={"view": "home", "q": "Eternal"}).text
        assert "Batman Eternal" in found and "class=shelves" not in found


def test_admin_chooses_the_shelves(lib):  # noqa: F811
    comics = lib_id(lib, "Comics")
    with TestClient(create_app(lib, start_scheduler=False)) as c:
        assert "Home shelves" in c.get("/admin/libraries").text
        r = c.put(
            f"/api/v1/libraries/{comics}/views",
            json={"enabled": ["home", "folders"], "default": "home", "shelves": ["recent"]},
        )
        assert r.status_code == 200 and r.json()["shelves"] == ["recent"]
        page = c.get(f"/library/{comics}", params={"view": "home"}).text
        assert shelf(page, "Recently added") and not shelf(page, "Discover")
        assert (
            c.get(f"/library/{comics}", params={"view": "home", "shelf": "discover"}).status_code
            == 404
        )


@pytest.mark.real_auth
def test_reading_shelves_follow_each_persons_progress(lib):  # noqa: F811
    comics = lib_id(lib, "Comics")
    add_user(lib, "boss", "admin", owner=True)
    add_user(lib, "kid", libraries=[comics])
    b1, b2 = row(lib, "Batman 001")["id"], row(lib, "Batman 002")["id"]
    eternal = row(lib, "Batman Eternal")["id"]
    with client_for(lib) as c:
        h = {"x-csrf-token": sign_in(c, "kid")}
        c.post("/api/v1/items/progress", json={"ids": [b1], "finished": True}, headers=h)
        c.post(f"/api/v1/progress/{eternal}", json={"page": 2, "pages": 4}, headers=h)
        page = c.get(f"/library/{comics}", params={"view": "home"}).text
        assert f"data-id='{eternal}'" in shelf(page, "Continue reading")
        # Finished #1, so #2 is next in the series.
        nxt = shelf(page, "Continue series")
        assert f"data-id='{b2}'" in nxt and f"data-id='{b1}'" not in nxt
        assert f"data-id='{b1}'" in shelf(page, "Read again")
        disc = shelf(page, "Discover")
        assert f"data-id='{b1}'" not in disc and f"data-id='{eternal}'" not in disc
    with client_for(lib) as c:
        sign_in(c, "boss")
        page = c.get(f"/library/{comics}", params={"view": "home"}).text
        assert not shelf(page, "Continue reading")  # someone else's reading


@pytest.mark.real_auth
def test_home_hides_what_the_user_may_not_see(lib):  # noqa: F811
    comics = lib_id(lib, "Comics")
    add_user(lib, "boss", "admin", owner=True)
    add_user(lib, "kid", libraries=[comics], hidden={comics: ["DC/Batman/02. Batman Eternal"]})
    eternal = row(lib, "Batman Eternal")["id"]
    with client_for(lib) as c:
        sign_in(c, "kid")
        page = c.get(f"/library/{comics}", params={"view": "home"}).text
        assert f"data-id='{eternal}'" not in page
        assert "Batman Eternal" not in shelf(page, "Recent series")
