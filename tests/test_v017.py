"""v0.1.7: browse views (folders, titles, series folders, all issues), remembered
library and view, admin view settings, folder art."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glossbox import browse, db
from glossbox.app import create_app
from glossbox.config import LibrarySpec, Settings
from glossbox.scanner import Scanner

from .conftest import make_cbz, make_pdf, png_bytes


@pytest.fixture
def two_libs(tmp_path: Path) -> Settings:
    mags = tmp_path / "mags"
    for year in (1985, 1986):
        for month in (1, 2):
            make_pdf(mags / "Time" / str(year) / f"{month:02d} - Time {year}-{month:02d}.pdf", 1)
    make_pdf(mags / "Wired" / "2026" / "Summer - Wired 2026-06.pdf", 1)
    (mags / "Time" / "folder.jpg").write_bytes(png_bytes("orange"))
    comics = tmp_path / "comics"
    make_cbz(comics / "Space Rangers" / "Space Rangers 007.cbz")
    settings = Settings(
        config_dir=tmp_path / "config",
        libraries=[
            LibrarySpec(name="Comics", path=comics, kind="comic"),
            LibrarySpec(name="Magazines", path=mags, kind="magazine"),
        ],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
    )
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()
    Scanner(settings).scan_all()
    return settings


def _lib_id(settings: Settings, name: str) -> int:
    conn = sqlite3.connect(settings.db_path)
    (lib_id,) = conn.execute("SELECT id FROM libraries WHERE name = ?", (name,)).fetchone()
    conn.close()
    return lib_id


def _item_id(settings: Settings, rel: str) -> int:
    conn = sqlite3.connect(settings.db_path)
    (item_id,) = conn.execute("SELECT id FROM items WHERE rel_path = ?", (rel,)).fetchone()
    conn.close()
    return item_id


def test_folders_drill_down_title_year_issue(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        root = client.get(f"/library/{mags}", params={"view": "folders"}).text
        assert "Time" in root and "Wired" in root
        assert ">1985<" not in root  # year folders are one level down

        title = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time"}).text
        assert "1985" in title and "1986" in title
        assert "/folder-art?path=Time" not in title  # art is for Time itself, shown one level up
        assert "folder-art?path=Time" in root

        year = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time/1985"}).text
        assert "01 - Time 1985-01" in year
        assert "02 - Time 1985-02" in year
        assert "1986-01" not in year
        assert "view=folders&amp;path=Time'" in year  # breadcrumb back to the title

        missing = client.get(f"/library/{mags}", params={"view": "folders", "path": "Nope"})
        assert missing.status_code == 404
        escape = client.get(f"/library/{mags}", params={"view": "folders", "path": "../"})
        assert escape.status_code == 404


def test_titles_view_groups_by_title_then_year(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        grid = client.get(f"/library/{mags}", params={"view": "titles"}).text
        assert "Time" in grid and "4 issues" in grid
        years = client.get(f"/library/{mags}/series", params={"name": "Time"}).text
        assert "1985" in years and "1986" in years and "2 years" in years
        issues = client.get(f"/library/{mags}/series", params={"name": "Time", "year": 1986}).text
        assert "January 1986" in issues and "February 1986" in issues
        grid = issues.split("<div class=grid>", 1)[1]
        assert "1985" not in grid


def test_series_folders_view(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        grid = client.get(f"/library/{mags}", params={"view": "series"}).text
        assert ">1985<" in grid and ">1986<" in grid and ">2026<" in grid
        one = client.get(f"/library/{mags}", params={"view": "series", "path": "Time/1986"}).text
        assert "02 - Time 1986-02" in one


def test_all_issues_view(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        page = client.get(f"/library/{mags}", params={"view": "issues", "sort": "released"}).text
        assert "5 issues" in page
        assert page.index("Summer 2026") < page.index("February 1986")


def test_search_within_folder(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        hit = client.get(
            f"/library/{mags}", params={"view": "folders", "path": "Time", "q": "1986"}
        ).text
        assert "2 issues matching" in hit
        assert "Wired" not in hit.split("page-header", 1)[1]


def test_logo_returns_to_last_library_and_view(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    comics = _lib_id(two_libs, "Comics")
    with TestClient(create_app(two_libs)) as client:
        first = client.get("/", follow_redirects=False)
        # Since 0.3.1 the logo opens the library's Home tab.
        assert first.headers["location"] == f"/library/{comics}?view=home"  # nothing remembered yet
        client.get(f"/library/{mags}", params={"view": "titles"})
        again = client.get("/", follow_redirects=False)
        assert again.headers["location"] == f"/library/{mags}?view=home"
        page = client.get(f"/library/{mags}").text  # no view given: the remembered one
        tabs = page.split("<nav class=tabs", 1)[1].split("</nav>", 1)[0]
        assert ">Titles</a>" in tabs.split("class='on'", 1)[1].split("</a>", 1)[0] + "</a>"
        # the item page breadcrumbs follow the remembered view
        item = _item_id(two_libs, "Time/1985/01 - Time 1985-01.pdf")
        crumbs = client.get(f"/item/{item}").text.split("class=crumbs", 1)[1][:600]
        assert "series?name=Time" in crumbs
        client.get(f"/library/{mags}", params={"view": "folders"})
        crumbs = client.get(f"/item/{item}").text.split("class=crumbs", 1)[1][:600]
        assert "path=Time%2F1985" in crumbs


def test_admin_view_settings(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        assert client.get("/admin/libraries").status_code == 200
        r = client.put(
            f"/api/v1/libraries/{mags}/views",
            json={"enabled": ["titles", "issues"], "default": "issues"},
        )
        assert r.status_code == 200
        assert r.json()["enabled"] == ["titles", "issues"] and r.json()["default"] == "issues"
        page = client.get(f"/library/{mags}", params={"view": "folders"}).text  # turned off
        assert "5 issues" in page  # falls back to the default (All issues)
        assert ">Folders<" not in page
        bad = client.put(
            f"/api/v1/libraries/{mags}/views", json={"enabled": [], "default": "titles"}
        )
        assert bad.status_code == 400
        bad = client.put(
            f"/api/v1/libraries/{mags}/views", json={"enabled": ["titles"], "default": "issues"}
        )
        assert bad.status_code == 400
        listed = {lib["name"]: lib["views"] for lib in client.get("/api/v1/libraries").json()}
        assert listed["Magazines"]["default"] == "issues"
        assert listed["Comics"]["default"] == "home"  # Home opens first since 0.3.1


def test_folder_art(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        r = client.get(f"/library/{mags}/folder-art", params={"path": "Time"})
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
        assert (
            # no folder.jpg: the newest cover in the folder (since 0.2.4)
            client.get(f"/library/{mags}/folder-art", params={"path": "Wired"}).status_code == 200
        )
        assert (
            client.get(f"/library/{mags}/folder-art", params={"path": "../.."}).status_code == 404
        )


def test_issue_labels():
    assert (
        browse.issue_label({"issue": "03", "month": 3, "year": 2026, "rel_path": "x"}, "magazine")
        == "March 2026"
    )
    assert (
        browse.issue_label({"issue": "Summer", "year": 2026, "rel_path": "x"}, "magazine")
        == "Summer 2026"
    )
    assert browse.issue_label({"issue": "7", "year": 2024, "rel_path": "x"}, "comic") == "#7"
    assert browse.issue_label({"rel_path": "a/b/Odd One.pdf"}, "magazine") == "Odd One"


def test_view_config_defaults_and_resolve(tmp_path: Path):
    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    config = browse.view_config(conn, 1)
    assert config["enabled"] == list(browse.VIEWS) and config["default"] == "home"
    assert config["sorts"] == list(browse.ALL_SORTS)
    assert config["filters"] == list(browse.FILTERS)  # comic library default
    assert browse.resolve_view(config, "bogus", "titles") == "titles"
    assert browse.resolve_view(config, None, None) == "home"
    conn.close()


# ---- v0.1.8: sorting, pop-up, reader way back ---------------------------------------


def _order(html: str, *labels: str) -> list[int]:
    return [html.index(label) for label in labels]


def test_issue_lists_default_to_release_date_when_numbers_repeat(two_libs: Settings):
    # Magazines list their issues newest first (since 0.2.4).
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        page = client.get(f"/library/{mags}", params={"view": "issues"}).text
        assert "selected>Release date, newest first" in page
        a, b, c = _order(page, "January 1985", "February 1985", "January 1986")
        assert a > b > c


def test_issue_lists_default_to_issue_number(tmp_path: Path):
    root = tmp_path / "comics"
    for n in (10, 2, 1):  # numbers out of name order, years reversed
        make_cbz(
            root / "Rangers" / f"Rangers {n:03d}.cbz",
            comicinfo=(
                f"<ComicInfo><Series>Rangers</Series><Number>{n}</Number><Year>{2030 - n}</Year>"
                "</ComicInfo>"
            ).encode(),
        )
    settings = Settings(
        config_dir=tmp_path / "config",
        libraries=[LibrarySpec(name="Comics", path=root, kind="comic")],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
    )
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()
    Scanner(settings).scan_all()
    lib = _lib_id(settings, "Comics")
    with TestClient(create_app(settings)) as client:
        page = client.get(f"/library/{lib}", params={"view": "folders", "path": "Rangers"}).text
        assert "selected>Issue number" in page
        a, b, c = _order(page, "Rangers 001", "Rangers 002", "Rangers 010")
        assert a < b < c


def test_group_grids_default_to_newest_release(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        page = client.get(f"/library/{mags}", params={"view": "folders"}).text
        assert "selected>Release date, newest first" in page
        assert page.index(">Wired<") < page.index(">Time<")  # Wired 2026 is newer


def test_sort_choice_is_remembered_per_view_and_kind_of_page(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        client.get(f"/library/{mags}", params={"view": "folders", "sort": "name"})
        again = client.get(f"/library/{mags}", params={"view": "folders"}).text
        assert "selected>Name A–Z" in again
        assert again.index(">Time<") < again.index(">Wired<")
        # an issue list in the same view keeps its own default: magazines
        # list issues newest first
        year = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time/1985"}).text
        assert "selected>Release date, newest first" in year
        # another view is not affected
        titles = client.get(f"/library/{mags}", params={"view": "titles"}).text
        assert "selected>Release date, newest first" in titles
        # a sort that doesn't fit the page falls back to the default
        odd = client.get(f"/library/{mags}", params={"view": "folders", "sort": "number"}).text
        assert "selected>Name A–Z" in odd  # the remembered choice, not "number"


def test_issue_tiles_open_the_pop_up(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    item = _item_id(two_libs, "Time/1985/01 - Time 1985-01.pdf")
    with TestClient(create_app(two_libs)) as client:
        year = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time/1985"}).text
        assert f"data-item='{item}'" in year
        assert "/static/app.js" in year
        panel = client.get(f"/item/{item}/panel")
        assert panel.status_code == 200
        assert "<html" not in panel.text  # a fragment, not a page
        assert "read-btn" in panel.text and "Download" in panel.text
        assert client.get("/item/999999/panel").status_code == 404
        page = client.get(f"/item/{item}").text
        assert "Back to 1985" in page


def test_reader_back_link_only_accepts_local_paths(two_libs: Settings):
    item = _item_id(two_libs, "Time/1985/01 - Time 1985-01.pdf")
    with TestClient(create_app(two_libs)) as client:
        ok = client.get(f"/read/{item}", params={"back": "/library/2?view=folders&item=5"}).text
        assert '"back": "/library/2?view=folders&item=5"' in ok
        for bad in ("https://evil.example/", "//evil.example/", "/\\evil", "javascript:alert(1)"):
            page = client.get(f"/read/{item}", params={"back": bad}).text
            assert f'"back": "/item/{item}"' in page, bad
