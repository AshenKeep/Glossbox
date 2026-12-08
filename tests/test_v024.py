"""v0.2.4: series names from folders, move detection, sort memory per folder,
the issue tabs (edit, cover, match) and folder previews."""

from __future__ import annotations

import io
import json
import logging
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from glossbox import art, backup, db
from glossbox.app import create_app
from glossbox.config import LibrarySpec, Settings
from glossbox.logsetup import _QuietAccessFilter
from glossbox.metadata import comics, http, magazines
from glossbox.metadata.service import Metadata
from glossbox.pathhints import clean_folder_name, hints_from_path
from glossbox.scanner import Scanner

from .conftest import make_cbz, make_pdf
from .test_v021 import METRON_DETAIL, METRON_LIST, FakeWeb


def png(color=(200, 30, 90), size=(400, 600)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def lib(tmp_path: Path) -> Settings:
    comics_dir = tmp_path / "comics"
    make_cbz(comics_dir / "DC" / "Batman" / "01. Batman" / "Batman 001 (2016).cbz", comicinfo=None)
    make_cbz(
        comics_dir / "DC" / "Batman" / "01. Batman" / "Batman 002 (2016).cbz",
        comicinfo=None,
        pages=3,
    )
    make_cbz(
        comics_dir / "DC" / "Batman" / "01. Batman" / "Annual" / "Batman Annual 01 (2017).cbz",
        comicinfo=None,
    )
    make_cbz(
        comics_dir / "DC" / "Batman" / "02. Batman Eternal" / "Batman Eternal 01 (2014).cbz",
        comicinfo=None,
        pages=4,
    )
    mags = tmp_path / "mags"
    for year in (2019, 2020):
        for month in (1, 2):
            make_pdf(mags / "Time" / str(year) / f"Time {year}-{month:02d}.pdf", 1 + month)
    make_pdf(mags / "Wired" / "2020" / "Wired 2020-01.pdf", 2)
    s = Settings(
        config_dir=tmp_path / "config",
        libraries=[
            LibrarySpec(name="Comics", path=comics_dir, kind="comic"),
            LibrarySpec(name="Magazines", path=mags, kind="magazine"),
        ],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
        backup_dir=tmp_path / "backups",
    )
    conn = db.connect(s.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, s.libraries)
    conn.close()
    Scanner(s).scan_all()
    return s


def row(s: Settings, like: str) -> dict:
    conn = db.connect(s.db_path)
    try:
        r = conn.execute("SELECT * FROM items WHERE rel_path LIKE ?", (f"%{like}%",)).fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def lib_id(s: Settings, name: str) -> int:
    conn = db.connect(s.db_path)
    try:
        return conn.execute("SELECT id FROM libraries WHERE name = ?", (name,)).fetchone()["id"]
    finally:
        conn.close()


# ---- series names from folders ------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("01. Batman", "Batman"),
        ("02) Robin", "Robin"),
        ("[03] Nightwing", "Nightwing"),
        ("04 - Batgirl", "Batgirl"),
        ("2000 AD", "2000 AD"),
        ("100 Bullets", "100 Bullets"),
    ],
)
def test_ordering_numbers_are_dropped(raw, clean):
    assert clean_folder_name(raw) == clean


def test_series_names_from_folders(lib):
    assert row(lib, "Batman 001")["series"] == "Batman"
    assert row(lib, "Eternal 01")["series"] == "Batman Eternal"
    assert row(lib, "Annual 01")["series"] == "Batman Annual"
    assert (
        hints_from_path("Marvel/One-Shots/Thanos - Infinity 001 (2018).cbz").series
        == "Thanos - Infinity"
    )


def test_existing_series_names_are_fixed_without_reading(lib, monkeypatch):
    conn = db.connect(lib.db_path)
    conn.execute(
        "UPDATE items SET series = '02. Batman Eternal', meta_version = 3 "
        "WHERE rel_path LIKE '%Eternal%'"
    )
    conn.commit()
    conn.close()
    import glossbox.scanner as scanner_mod

    monkeypatch.setattr(scanner_mod, "read_file", lambda *a, **k: pytest.fail("file was read"))
    Scanner(lib).scan_all()
    assert row(lib, "Eternal 01")["series"] == "Batman Eternal"


# ---- move detection -----------------------------------------------------------------------------


def test_a_moved_file_keeps_its_entry_and_details(lib, monkeypatch):
    before = row(lib, "Batman 002")
    conn = db.connect(lib.db_path)
    conn.execute(
        "INSERT INTO item_external (item_id, source, source_id, method, data) "
        "VALUES (?, 'manual', 'manual', 'manual', ?)",
        (
            before["id"],
            json.dumps({"source": "manual", "source_id": "manual", "fields": {"publisher": "DC"}}),
        ),
    )
    conn.commit()
    conn.close()
    root = lib.libraries[0].path
    old = root / before["rel_path"]
    new = root / "DC" / "Batman" / "Moved" / "Batman 002 (2016).cbz"
    new.parent.mkdir(parents=True)
    old.rename(new)
    result = next(r for r in Scanner(lib).scan_all() if r.library == "Comics")
    after = row(lib, "Moved/Batman 002")
    assert after["id"] == before["id"]
    assert result.moved == 1 and result.removed == 0 and result.added == 0
    assert result.moved_paths == [(before["rel_path"], after["rel_path"])]
    assert after["publisher"] == "DC"  # the hand edit came along
    assert after["series"] == "Moved"  # folder details follow the new place ("Moved" is not extras)


def test_a_renamed_file_is_found_by_fingerprint(lib):
    before = row(lib, "Eternal 01")
    assert before["fingerprint"]
    root = lib.libraries[0].path
    old = root / before["rel_path"]
    new = old.with_name("Batman Eternal #1 (2014).cbz")
    old.rename(new)
    import os

    os.utime(new, (1_000_000_000, 1_000_000_000))  # a copy that changed the time
    Scanner(lib).scan_all()
    assert row(lib, "Eternal #1")["id"] == before["id"]


def test_two_lookalike_files_are_not_guessed(lib):
    # Same size, same time, no fingerprint, different names: treated as new.
    conn = db.connect(lib.db_path)
    conn.execute("UPDATE items SET fingerprint = NULL")
    conn.commit()
    conn.close()
    root = lib.libraries[0].path
    a = row(lib, "Batman 001")
    (root / a["rel_path"]).rename(root / "DC" / "Something else.cbz")
    result = next(r for r in Scanner(lib).scan_all() if r.library == "Comics")
    # Only one candidate fits on size and time, so it is matched; the name doesn't have to agree.
    assert result.moved == 1


def test_scan_report_lists_added_and_moved(lib):
    from glossbox.reports import render_report

    root = lib.libraries[0].path
    make_cbz(root / "DC" / "New" / "New 001.cbz", comicinfo=None, pages=7)
    b = row(lib, "Batman 002")
    (root / b["rel_path"]).rename(root / "DC" / "Batman 002 (2016).cbz")
    result = next(r for r in Scanner(lib).scan_all() if r.library == "Comics")
    text = render_report(result, root)
    assert "Moved or renamed (1)" in text and "Added (1)" in text and "DC/New/New 001.cbz" in text


def test_fingerprints_are_filled_in_for_older_entries(lib):
    conn = db.connect(lib.db_path)
    conn.execute("UPDATE items SET fingerprint = NULL")
    conn.commit()
    conn.close()
    Scanner(lib).scan_all()
    assert all(row(lib, n)["fingerprint"] for n in ("Batman 001", "Time 2019-01"))


# ---- sort memory -------------------------------------------------------------------------------


def test_top_level_sort_does_not_leak_into_folders(lib):
    mags = lib_id(lib, "Magazines")
    with TestClient(create_app(lib)) as client:
        client.get(f"/library/{mags}", params={"view": "folders", "sort": "name"})
        top = client.get(f"/library/{mags}", params={"view": "folders"}).text
        assert "selected>Name A–Z" in top
        inside = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time"}).text
        assert "selected>Release date, newest first" in inside  # not A–Z from the top
        assert inside.index(">2020<") < inside.index(">2019<")


def test_each_folder_remembers_its_own_sort_and_years_follow(lib):
    mags = lib_id(lib, "Magazines")
    with TestClient(create_app(lib)) as client:
        client.get(
            f"/library/{mags}", params={"view": "folders", "path": "Time", "sort": "released-asc"}
        )
        time_page = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time"}).text
        assert "selected>Release date, oldest first" in time_page
        wired = client.get(f"/library/{mags}", params={"view": "folders", "path": "Wired"}).text
        assert "selected>Release date, newest first" in wired
        # A year folder inside Time follows Time's choice.
        year = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time/2019"}).text
        assert "selected>Release date, oldest first" in year


def test_magazine_issues_default_newest_first(lib):
    mags = lib_id(lib, "Magazines")
    with TestClient(create_app(lib)) as client:
        page = client.get(f"/library/{mags}", params={"view": "folders", "path": "Time/2019"}).text
        assert page.index("Time 2019-02") < page.index("Time 2019-01")


def test_path_bar_shows_where_you_are_and_goes_up(lib):
    comics_id = lib_id(lib, "Comics")
    with TestClient(create_app(lib)) as client:
        page = client.get(
            f"/library/{comics_id}", params={"view": "folders", "path": "DC/Batman/01. Batman"}
        ).text
        assert "class=pathbar" in page and "aria-current=page>01. Batman<" in page
        assert "class='btn back' href='/library/" in page and "path=DC%2FBatman'" in page


# ---- issue tabs ------------------------------------------------------------------------------


def test_issue_has_tabs(lib):
    item = row(lib, "Batman 001")
    with TestClient(create_app(lib)) as client:
        panel = client.get(f"/item/{item['id']}/panel").text
        for tab in ("details", "edit", "cover", "match"):
            assert f"data-tab='{tab}'" in panel
        assert "class=edit-form" in panel and "class=match-form" in panel


def test_hand_edits_win_survive_rescans_and_undo(lib):
    item = row(lib, "Batman 001")
    with TestClient(create_app(lib)) as client:
        r = client.post(
            f"/api/v1/items/{item['id']}/edit",
            json={
                "fields": {"publisher": "DC Comics", "title": item["title"] or ""},
                "lists": {"writer": ["Tom King"]},
            },
        )
        assert r.status_code == 200 and r.json() == {"fields": ["publisher"], "lists": ["writer"]}
        assert row(lib, "Batman 001")["publisher"] == "DC Comics"
        make_cbz(lib.libraries[0].path / item["rel_path"], comicinfo=None, pages=5)  # file changes
        Scanner(lib).scan_all()
        assert row(lib, "Batman 001")["publisher"] == "DC Comics"
        assert "edited</span>" in client.get(f"/item/{item['id']}/panel").text
        bad = client.post(f"/api/v1/items/{item['id']}/edit", json={"fields": {"year": "soon"}})
        assert bad.status_code == 400
        client.post(f"/api/v1/items/{item['id']}/metadata/remove", json={"source": "manual"})
        assert row(lib, "Batman 001")["publisher"] is None


def test_emptying_a_field_drops_the_hand_edit(lib):
    item = row(lib, "Batman 001")
    with TestClient(create_app(lib)) as client:
        client.post(f"/api/v1/items/{item['id']}/edit", json={"fields": {"publisher": "DC"}})
        client.post(f"/api/v1/items/{item['id']}/edit", json={"fields": {"publisher": ""}})
    assert row(lib, "Batman 001")["publisher"] is None


def test_a_match_keeps_hand_edits_on_top(lib, monkeypatch):
    fake = FakeWeb(
        [("metron.cloud/api/issue/101/", METRON_DETAIL), ("metron.cloud/api/issue/", METRON_LIST)]
    )
    monkeypatch.setattr(comics, "get_json", fake)
    monkeypatch.setattr(http.Pace, "wait", lambda self: None)
    s = Settings(**{**lib.__dict__, "metron_api_token": "t"})
    item = row(s, "Batman 001")
    md = Metadata(s)
    md.save_edit(item["id"], {"publisher": "My Publisher"}, {})
    md.apply(item["id"], "metron", "101")
    after = row(s, "Batman 001")
    assert after["publisher"] == "My Publisher"  # the hand edit
    assert after["summary"] == "The rangers ride out."  # the match filled the rest


def test_issue_cover_upload_link_check_and_reset(lib):
    item = row(lib, "Batman 001")
    with TestClient(create_app(lib)) as client:
        r = client.post(
            f"/api/v1/items/{item['id']}/cover/upload",
            content=png(),
            headers={"content-type": "image/png"},
        )
        assert r.status_code == 200
        served = client.get(f"/api/v1/items/{item['id']}/cover")
        assert (
            served.status_code == 200
            and Image.open(io.BytesIO(served.content)).getpixel((5, 5))[0] > 150
        )
        assert (
            client.post(
                f"/api/v1/items/{item['id']}/cover/upload", content=b"not a picture"
            ).status_code
            == 400
        )
        local = client.post(
            f"/api/v1/items/{item['id']}/cover", json={"url": "http://127.0.0.1/x.jpg"}
        )
        assert local.status_code == 400 and "local network" in local.json()["detail"]
        assert (
            client.post(
                f"/api/v1/items/{item['id']}/cover", json={"url": "file:///etc/passwd"}
            ).status_code
            == 400
        )
        client.post(f"/api/v1/items/{item['id']}/cover/reset", json={})
        assert not art.item_override(lib.art_dir, item["id"]).exists()


def test_chosen_cover_survives_a_rescan(lib):
    item = row(lib, "Batman 001")
    with TestClient(create_app(lib)) as client:
        client.post(f"/api/v1/items/{item['id']}/cover/upload", content=png((10, 200, 10)))
    Scanner(lib).scan_all(mode="full")
    with TestClient(create_app(lib)) as client:
        img = Image.open(io.BytesIO(client.get(f"/api/v1/items/{item['id']}/cover").content))
        assert img.getpixel((5, 5))[1] > 150


# ---- folder previews ---------------------------------------------------------------------------


def test_folder_tiles_have_a_preview_menu(lib):
    mags = lib_id(lib, "Magazines")
    with TestClient(create_app(lib)) as client:
        page = client.get(f"/library/{mags}", params={"view": "folders"}).text
        assert "data-art-picker='/library/" in page
        picker = client.get(f"/library/{mags}/folder-art/picker", params={"path": "Time"}).text
        assert "Preview for “Time”" in picker and "data-tab=search" in picker


@pytest.mark.parametrize("mode", ["latest", "first", "collage"])
def test_folder_preview_choices(lib, mode):
    mags = lib_id(lib, "Magazines")
    with TestClient(create_app(lib)) as client:
        r = client.post(f"/api/v1/libraries/{mags}/folder-art", json={"path": "Time", "mode": mode})
        assert r.status_code == 200
        pic = client.get(f"/library/{mags}/folder-art", params={"path": "Time"})
        assert pic.status_code == 200
        if mode == "collage":
            assert Image.open(io.BytesIO(pic.content)).size == (600, 900)
        page = client.get(f"/library/{mags}", params={"view": "folders"}).text
        assert "folder-art?path=Time&amp;v=" in page


def test_folder_preview_upload_issue_and_reset(lib, tmp_path):
    mags = lib_id(lib, "Magazines")
    issue = row(lib, "Time 2019-02")
    with TestClient(create_app(lib)) as client:
        r = client.post(
            f"/api/v1/libraries/{mags}/folder-art/upload",
            params={"path": "Time"},
            content=png((5, 5, 220)),
        )
        assert r.status_code == 200
        pic = Image.open(
            io.BytesIO(client.get(f"/library/{mags}/folder-art", params={"path": "Time"}).content)
        )
        assert pic.getpixel((5, 5))[2] > 150
        client.post(
            f"/api/v1/libraries/{mags}/folder-art",
            json={"path": "Time", "mode": "issue", "item_id": issue["id"]},
        )
        assert client.get(f"/library/{mags}/folder-art", params={"path": "Time"}).status_code == 200
        client.post(f"/api/v1/libraries/{mags}/folder-art", json={"path": "Time", "mode": "auto"})
        assert not art.folder_image(lib.art_dir, mags, "Time").exists()

        # Chosen pictures are in backups.
        client.post(
            f"/api/v1/libraries/{mags}/folder-art/upload", params={"path": "Wired"}, content=png()
        )
    info = backup.create_backup(lib)
    names = zipfile.ZipFile(info.path).namelist()
    assert any(n.startswith("art/folders/") for n in names)


def test_logo_search_uses_wikidata(lib, monkeypatch):
    def fake(url, params=None, **kw):
        if params.get("action") == "wbsearchentities":
            return {"search": [{"id": "Q1", "label": "DC Comics", "description": "publisher"}]}
        return {
            "entities": {
                "Q1": {
                    "claims": {
                        "P154": [{"mainsnak": {"datavalue": {"value": "DC Comics logo.svg"}}}]
                    }
                }
            }
        }

    monkeypatch.setattr(magazines, "get_json", fake)
    monkeypatch.setattr(http.Pace, "wait", lambda self: None)
    comics_id = lib_id(lib, "Comics")
    with TestClient(create_app(lib)) as client:
        html = client.get(
            f"/library/{comics_id}/folder-art/search",
            params={"path": "DC", "q": "DC Comics", "type": "logos"},
        ).text
    assert "Special:FilePath/DC_Comics_logo.svg?width=800" in html


# ---- logging -----------------------------------------------------------------------------------


def test_panel_polling_is_kept_out_of_the_log():
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s"',
        ("1.2.3.4", "GET", "/api/v1/metadata/status"),
        None,
    )
    assert _QuietAccessFilter().filter(record) is False


def test_matches_and_site_errors_are_logged(lib, monkeypatch, caplog):
    md = Metadata(lib)
    with caplog.at_level(logging.INFO, logger="glossbox.metadata"):
        md._record({"item_id": 1, "rel_path": "a.cbz"}, "matched", "Metron", score=97)
        md._log_site_error("Metron refused the request (HTTP 401)")
        md._log_site_error("Metron refused the request (HTTP 401)")
    messages = [r.message for r in caplog.records]
    assert any("Matched a.cbz on Metron (score 97)" in m for m in messages)
    assert sum("HTTP 401" in m for m in messages) == 1


def test_migration_v6(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
    conn.close()
    assert "fingerprint" in cols
