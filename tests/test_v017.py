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
            make_pdf(
                mags / "Playboy" / str(year) / f"{month:02d} - Playboy {year}-{month:02d}.pdf", 1
            )
    make_pdf(mags / "Wired" / "2026" / "Summer - Wired 2026-06.pdf", 1)
    (mags / "Playboy" / "folder.jpg").write_bytes(png_bytes("orange"))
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
        assert "Playboy" in root and "Wired" in root
        assert ">1985<" not in root  # year folders are one level down

        title = client.get(f"/library/{mags}", params={"view": "folders", "path": "Playboy"}).text
        assert "1985" in title and "1986" in title
        assert (
            "/folder-art?path=Playboy" not in title
        )  # art is for Playboy itself, shown one level up
        assert "folder-art?path=Playboy" in root

        year = client.get(
            f"/library/{mags}", params={"view": "folders", "path": "Playboy/1985"}
        ).text
        assert "01 - Playboy 1985-01" in year
        assert "02 - Playboy 1985-02" in year
        assert "1986-01" not in year
        assert "view=folders&amp;path=Playboy'" in year  # breadcrumb back to the title

        missing = client.get(f"/library/{mags}", params={"view": "folders", "path": "Nope"})
        assert missing.status_code == 404
        escape = client.get(f"/library/{mags}", params={"view": "folders", "path": "../"})
        assert escape.status_code == 404


def test_titles_view_groups_by_title_then_year(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        grid = client.get(f"/library/{mags}", params={"view": "titles"}).text
        assert "Playboy" in grid and "4 issues" in grid
        years = client.get(f"/library/{mags}/series", params={"name": "Playboy"}).text
        assert "1985" in years and "1986" in years and "2 years" in years
        issues = client.get(
            f"/library/{mags}/series", params={"name": "Playboy", "year": 1986}
        ).text
        assert "January 1986" in issues and "February 1986" in issues
        assert "1985" not in issues.split("page-header", 1)[1].split("crumbs")[0]


def test_series_folders_view_like_komga(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        grid = client.get(f"/library/{mags}", params={"view": "series"}).text
        assert ">1985<" in grid and ">1986<" in grid and ">2026<" in grid
        one = client.get(f"/library/{mags}", params={"view": "series", "path": "Playboy/1986"}).text
        assert "02 - Playboy 1986-02" in one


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
            f"/library/{mags}", params={"view": "folders", "path": "Playboy", "q": "1986"}
        ).text
        assert "2 issues matching" in hit
        assert "Wired" not in hit.split("page-header", 1)[1]


def test_logo_returns_to_last_library_and_view(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    comics = _lib_id(two_libs, "Comics")
    with TestClient(create_app(two_libs)) as client:
        first = client.get("/", follow_redirects=False)
        assert first.headers["location"] == f"/library/{comics}"  # nothing remembered yet
        client.get(f"/library/{mags}", params={"view": "titles"})
        again = client.get("/", follow_redirects=False)
        assert again.headers["location"] == f"/library/{mags}"
        page = client.get(f"/library/{mags}").text  # no view given: the remembered one
        tabs = page.split("<nav class=tabs", 1)[1].split("</nav>", 1)[0]
        assert ">Titles</a>" in tabs.split("class='on'", 1)[1].split("</a>", 1)[0] + "</a>"
        # the item page breadcrumbs follow the remembered view
        item = _item_id(two_libs, "Playboy/1985/01 - Playboy 1985-01.pdf")
        crumbs = client.get(f"/item/{item}").text.split("class=crumbs", 1)[1][:600]
        assert "series?name=Playboy" in crumbs
        client.get(f"/library/{mags}", params={"view": "folders"})
        crumbs = client.get(f"/item/{item}").text.split("class=crumbs", 1)[1][:600]
        assert "path=Playboy%2F1985" in crumbs


def test_admin_view_settings(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        assert client.get("/admin/libraries").status_code == 200
        r = client.put(
            f"/api/v1/libraries/{mags}/views",
            json={"enabled": ["titles", "issues"], "default": "issues"},
        )
        assert r.status_code == 200 and r.json() == {
            "enabled": ["titles", "issues"],
            "default": "issues",
        }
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
        assert listed["Comics"]["default"] == "folders"


def test_folder_art(two_libs: Settings):
    mags = _lib_id(two_libs, "Magazines")
    with TestClient(create_app(two_libs)) as client:
        r = client.get(f"/library/{mags}/folder-art", params={"path": "Playboy"})
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
        assert (
            client.get(f"/library/{mags}/folder-art", params={"path": "Wired"}).status_code == 404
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
    assert config == {"enabled": list(browse.VIEWS), "default": "folders"}
    assert browse.resolve_view(config, "bogus", "titles") == "titles"
    assert browse.resolve_view(config, None, None) == "folders"
    conn.close()
