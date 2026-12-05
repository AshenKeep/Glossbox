"""v0.2.0: parallel per-library scans, library-wide totals in reports, recent-speed
time left, page rotation, logo and icons."""

from __future__ import annotations

import io
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from glossbox import db, reports
from glossbox.app import create_app
from glossbox.config import LibrarySpec, Settings
from glossbox.scanner import Scanner, iter_library_files

from .conftest import make_cbz, make_pdf


@pytest.fixture
def two(tmp_path: Path) -> Settings:
    comics = tmp_path / "comics"
    for n in range(1, 4):
        make_cbz(comics / "Rangers" / f"Rangers {n:03d}.cbz", comicinfo=None)
    (comics / "Broken 001.cbz").write_bytes(b"\0" * 2048)  # zero-filled download
    mags = tmp_path / "mags"
    make_pdf(mags / "Time" / "2020" / "01 - Time 2020-01.pdf", 2)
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
    return settings


# ---- listing ----------------------------------------------------------------------------


def test_listing_checks_each_file_as_it_goes(two: Settings):
    files = list(iter_library_files(two.libraries[0].path))
    assert len(files) == 4
    for _full, _rel, info in files:
        assert not isinstance(info, OSError) and info.st_size > 0


# ---- parallel scans ---------------------------------------------------------------------


def test_libraries_scan_at_the_same_time(two: Settings, monkeypatch):
    """While one library is busy reading, the other runs too."""
    import glossbox.scanner as scanner_mod

    seen_together = threading.Event()
    real = scanner_mod.read_file
    scanner = Scanner(two)

    def slow_read(path, width):
        if len(scanner.running_libraries()) == 2:
            seen_together.set()
        time.sleep(0.05)
        return real(path, width)

    monkeypatch.setattr(scanner_mod, "read_file", slow_read)
    results = scanner.scan_all()
    assert {r.library for r in results} == {"Comics", "Magazines"}
    assert seen_together.is_set()
    assert not scanner.running


def test_scan_one_library_by_name_through_the_api(two: Settings):
    app = create_app(two, start_scheduler=False)
    with TestClient(app) as client:
        r = client.post("/api/v1/scan", params={"library": "Magazines"})
        assert r.status_code == 202 and r.json()["libraries"] == ["Magazines"]
        for _ in range(200):
            if not app.state.scanner.running:
                break
            time.sleep(0.02)
        counts = {
            lib["name"]: lib["items"] for lib in client.get("/api/v1/stats").json()["libraries"]
        }
        assert counts["Magazines"] == 1 and counts["Comics"] == 0
        assert client.post("/api/v1/scan", params={"library": "Nope"}).status_code == 404


def test_busy_library_is_refused_but_others_start(two: Settings):
    app = create_app(two, start_scheduler=False)
    scanner = app.state.scanner
    with TestClient(app) as client:
        scanner._claim(["Comics"], "normal")
        try:
            busy = client.post("/api/v1/scan", params={"library": "Comics"})
            assert busy.status_code == 409
            other = client.post("/api/v1/scan")  # all: Comics is skipped, Magazines starts
            assert other.status_code == 202 and other.json()["libraries"] == ["Magazines"]
        finally:
            for _ in range(200):
                if scanner.running_libraries() == ["Comics"]:
                    break
                time.sleep(0.02)
            scanner._release("Comics")


def test_status_page_has_per_library_buttons(two: Settings):
    app = create_app(two, start_scheduler=False)
    with TestClient(app) as client:
        page = client.get("/admin").text
        assert page.count("class=row-actions") == 2
        assert "data-library='Comics'" in page and "data-library='Magazines'" in page
        assert "Scan all" in page


# ---- time left --------------------------------------------------------------------------


def test_time_left_uses_recent_speed():
    now = time.monotonic()
    p = {
        "done": 1000,
        "total": 2000,
        "started": now - 600,
        "counting": False,
        # The first 900 files were skipped in seconds; the last 100 took 100 s.
        "samples": __import__("collections").deque([(now - 100, 900), (now, 1000)]),
    }
    eta = Scanner._estimate(p)
    assert eta == pytest.approx(1000, rel=0.01)  # 1 file/s for 1,000 more files
    p["samples"] = __import__("collections").deque([(now - 5, 995), (now, 1000)])
    assert Scanner._estimate(p) == pytest.approx(
        600 / 1000 * 1000, rel=0.01
    )  # too little recent data


# ---- reports ----------------------------------------------------------------------------


def test_report_lists_files_still_unreadable_from_earlier_scans(two: Settings):
    Scanner(two).scan_all()
    # Second scan: something new, the broken file is unchanged and not re-read.
    make_cbz(two.libraries[0].path / "Rangers" / "Rangers 004.cbz", comicinfo=None)
    results = Scanner(two).scan_all()
    comics = next(r for r in results if r.library == "Comics")
    assert comics.added == 1 and comics.errors == 0
    assert [rel for rel, _e, _s in comics.totals["unreadable"]] == ["Broken 001.cbz"]
    text = reports.render_report(comics, two.libraries[0].path)
    assert "Whole library now" in text
    assert "Unreadable              1" in text
    assert "Still unreadable from earlier scans (1)" in text
    assert "Broken 001.cbz" in text


# ---- rotation ---------------------------------------------------------------------------


def _ids(settings: Settings) -> dict[str, int]:
    conn = sqlite3.connect(settings.db_path)
    try:
        return dict(conn.execute("SELECT rel_path, id FROM items"))
    finally:
        conn.close()


@pytest.mark.parametrize("rel", ["Rangers/Rangers 001.cbz", "Time/2020/01 - Time 2020-01.pdf"])
def test_pages_can_be_rotated(two: Settings, rel: str):
    Scanner(two).scan_all()
    item = _ids(two)[rel]
    with TestClient(create_app(two, start_scheduler=False)) as client:

        def size(**params):
            r = client.get(f"/api/v1/items/{item}/pages/1", params={"w": 480, **params})
            assert r.status_code == 200, r.text
            return Image.open(io.BytesIO(r.content)).size

        w, h = size()
        assert h > w  # portrait
        w90, h90 = size(rot=90)
        assert w90 > h90  # now landscape
        w180, h180 = size(rot=180)
        assert h180 > w180
        assert client.get(f"/api/v1/items/{item}/pages/1", params={"rot": 45}).status_code == 422
    cached = {p.name for p in two.page_cache_dir.rglob("*.jpg")}
    assert any(n.endswith("-r90.jpg") for n in cached)


def test_rotation_turns_clockwise(two: Settings):
    from glossbox import pages

    img = Image.new("RGB", (20, 40), "white")
    img.putpixel((0, 0), (255, 0, 0))  # red in the top-left corner
    turned = pages._rotate(img, 90)
    assert turned.size == (40, 20)
    assert turned.getpixel((39, 0)) == (255, 0, 0)  # clockwise: top-left goes to top-right


def test_reader_has_rotate_menu(two: Settings):
    Scanner(two).scan_all()
    item = _ids(two)["Rangers/Rangers 001.cbz"]
    with TestClient(create_app(two, start_scheduler=False)) as client:
        page = client.get(f"/read/{item}").text
        assert "data-rot=page" in page and "data-rot=all" in page and "data-rot=reset" in page


# ---- logo and icons ---------------------------------------------------------------------


def test_logo_and_icons(two: Settings):
    with TestClient(create_app(two, start_scheduler=False)) as client:
        page = client.get("/admin").text
        assert "class=logo" in page and "class=wordmark" in page
        assert 'href="/static/favicon.svg"' in page and "apple-touch-icon" in page
        for name in (
            "favicon.svg",
            "favicon-32.png",
            "apple-touch-icon.png",
            "logo.svg",
            "logo-mark.svg",
        ):
            assert client.get(f"/static/{name}").status_code == 200, name
