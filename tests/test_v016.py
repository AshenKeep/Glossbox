"""v0.1.6: new UI, library pages, web reader page API, local time."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from glossbox import db, layout, pages, timefmt
from glossbox.app import create_app
from glossbox.config import Settings
from glossbox.scanner import Scanner

from .conftest import png_bytes


def _scanned(settings: Settings) -> TestClient:
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()
    Scanner(settings).scan_all()
    return TestClient(create_app(settings))


def _id(settings: Settings, rel: str) -> int:
    conn = sqlite3.connect(settings.db_path)
    (item_id,) = conn.execute("SELECT id FROM items WHERE rel_path = ?", (rel,)).fetchone()
    conn.close()
    return item_id


PDF = "Wired/2026/03 - Wired 2026-03.pdf"
CBZ = "Comics/Space Rangers 007.cbz"
CBT = "Comics/Tarred 01.cbt"


def test_root_redirects_to_first_library(settings: Settings):
    with _scanned(settings) as client:
        r = client.get("/", follow_redirects=False)
        assert r.status_code in (302, 307)
        assert r.headers["location"].startswith("/library/")


def test_library_series_item_pages(settings: Settings):
    with _scanned(settings) as client:
        lib = client.get("/", follow_redirects=True)
        assert lib.status_code == 200
        assert "Comics" in lib.text  # folders view: top-level folders
        assert "Main" in lib.text  # library dropdown
        assert client.get(lib.url.path, params={"q": "space"}).status_code == 200
        assert client.get(lib.url.path, params={"sort": "recent"}).status_code == 200

        item_id = _id(settings, CBZ)
        item = client.get(f"/item/{item_id}")
        assert item.status_code == 200
        assert f"/read/{item_id}" in item.text
        dl = client.get(f"/item/{item_id}/download")
        assert dl.status_code == 200
        assert dl.content[:2] == b"PK"
        assert client.get("/item/999999").status_code == 404


def test_reader_page_renders(settings: Settings):
    with _scanned(settings) as client:
        item_id = _id(settings, CBZ)
        r = client.get(f"/read/{item_id}")
        assert r.status_code == 200
        assert "GLOSSBOX_READER" in r.text
        assert '"pages": 4' in r.text  # page1-3 plus page10
        assert client.get("/static/reader.js").status_code == 200
        assert client.get("/static/app.css").status_code == 200


def test_reader_refuses_unreadable_item(settings: Settings):
    with _scanned(settings) as client:
        assert client.get(f"/read/{_id(settings, 'broken.pdf')}").status_code == 409


@pytest.mark.parametrize("rel,count", [(PDF, 3), (CBZ, 4), (CBT, 2)])
def test_page_api(settings: Settings, rel: str, count: int):
    with _scanned(settings) as client:
        item_id = _id(settings, rel)
        assert client.get(f"/api/v1/items/{item_id}/pages").json()["count"] == count
        r = client.get(f"/api/v1/items/{item_id}/pages/1", params={"w": 300})
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/jpeg"
        img = Image.open(io.BytesIO(r.content))
        assert img.format == "JPEG"
        assert img.width <= 480
        out = client.get(f"/api/v1/items/{item_id}/pages/{count + 1}")
        assert out.status_code == 422


def test_cbz_pages_in_natural_order(settings: Settings):
    with _scanned(settings) as client:
        item_id = _id(settings, CBZ)
        first = Image.open(io.BytesIO(client.get(f"/api/v1/items/{item_id}/pages/1").content))
        last = Image.open(io.BytesIO(client.get(f"/api/v1/items/{item_id}/pages/4").content))
        r, g, b = first.convert("RGB").getpixel((10, 10))
        assert r > 200 and g < 60  # page1 is red
        r, g, b = last.convert("RGB").getpixel((10, 10))
        assert g > 100 and r < 60  # page10 is green and comes last


def test_page_cache_written_and_pruned(settings: Settings):
    with _scanned(settings) as client:
        item_id = _id(settings, PDF)
        client.get(f"/api/v1/items/{item_id}/pages/2", params={"w": 700})
    cached = list(settings.page_cache_dir.rglob("*.jpg"))
    assert cached and cached[0].name == "0002-720.jpg"
    service = pages.PageService(settings.page_cache_dir, 0)
    service.cache_bytes = 1  # pretend the limit is tiny
    assert service.prune() >= 1
    assert not list(settings.page_cache_dir.rglob("*.jpg"))


def test_damaged_page_gives_422(settings: Settings, library: Path):
    path = library / "Comics" / "Half Broken 01.cbz"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("01.png", png_bytes("red"))
        zf.writestr("02.png", b"\x89PNG\r\n\x1a\n not an image")
    with _scanned(settings) as client:
        item_id = _id(settings, "Comics/Half Broken 01.cbz")
        assert client.get(f"/api/v1/items/{item_id}/pages/1").status_code == 200
        bad = client.get(f"/api/v1/items/{item_id}/pages/2")
        assert bad.status_code == 422
        assert "damaged" in bad.json()["detail"]


def test_pick_width():
    assert pages.pick_width(None) == 1600
    assert pages.pick_width(1) == 480
    assert pages.pick_width(1281) == 1600
    assert pages.pick_width(99999) == 4000


def test_small_jpeg_passed_through():
    buf = io.BytesIO()
    Image.new("RGB", (200, 300), "red").save(buf, "JPEG")
    assert pages._fit(buf.getvalue(), 480) == buf.getvalue()


def test_local_time_formatting(monkeypatch):
    monkeypatch.setenv("TZ", "Australia/Perth")
    import time

    time.tzset()
    try:
        assert timefmt.local("2026-12-04T00:00:00+00:00") == "2026-12-04 08:00 AWST"
        assert timefmt.local("2026-12-04 00:00:00", seconds=True) == "2026-12-04 08:00:00 AWST"
        assert timefmt.zone_name() == "AWST (UTC+08:00)"
        assert timefmt.local(None) == ""
        assert timefmt.parse_utc("2026-12-04T00:00:00Z") == datetime(2026, 12, 4, tzinfo=UTC)
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_layout_escapes_titles_and_library_names():
    html = layout.page(
        "<script>x</script>",
        "<p>body</p>",
        libraries=[{"id": 1, "name": "<b>Lib</b>", "kind": "magazines", "count": 1}],
    )
    assert "<script>x</script>" not in html
    assert "&lt;b&gt;Lib&lt;/b&gt;" in html


def test_stats_include_progress(settings: Settings):
    with _scanned(settings) as client:
        data = client.get("/api/v1/stats").json()
        assert "progress" in data
