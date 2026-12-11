"""0.3.4: OCR with RapidOCR, a Month box on the Match forms, double issues
counted as their first month, and covers OCR couldn't read tried again."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from glossbox import db
from glossbox.app import create_app
from glossbox.metadata import covertext, ocrworker
from glossbox.metadata.service import Metadata
from glossbox.metadatapages import month_field
from glossbox.pathhints import month_year
from tests.test_v025 import item, mags, scanned_pdf  # noqa: F401 - mags is a fixture

# ---- double issues ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("JANUARY/FEBRUARY 2013", (2013, 1)),
        ("Holiday Double Issue • JANUARY / FEBRUARY 2013", (2013, 1)),
        ("Jan-Feb 2013", (2013, 1)),
        ("July & August 2012", (2012, 7)),
        ("November-December 2014", (2014, 11)),
        ("May 2012", (2012, 5)),
        ("Sept. 1999", (1999, 9)),
        ("2012 May", (2012, 5)),
    ],
)
def test_a_double_issue_counts_as_its_first_month(text, expected):
    assert month_year(text) == expected


def test_cover_hints_use_the_first_month_of_a_double_issue():
    text = "MAGAZINE\nENTERTAINMENT\nJANUARY/FEBRUARY 2013\nHoliday Double Issue"
    assert covertext.hints(text, 2013) == {"year": 2013, "month": 1}


# ---- the Month box ------------------------------------------------------------------------------


def test_month_box_only_for_magazines_and_shows_the_month():
    html = month_field(5, "magazine")
    assert "name=month" in html and "<option value=5 selected>May</option>" in html
    assert "<option value=''>Any</option>" in html
    assert month_field(None, "magazine").count("selected") == 0
    assert month_field("junk", "magazine").count("selected") == 0
    assert month_field(5, "comic") == ""


def test_match_tab_and_page_show_the_files_month(mags):  # noqa: F811
    esq = item(mags, "Esquire")  # Esquire - 2012-05.pdf
    with TestClient(create_app(mags)) as client:
        tab = client.get(f"/item/{esq['id']}/panel").text
        assert "<option value=5 selected>May</option>" in tab
        page = client.get(f"/item/{esq['id']}/metadata").text
        assert "<option value=5 selected>May</option>" in page
        batman = item(mags, "Batman")
        assert "name=month" not in client.get(f"/item/{batman['id']}/metadata").text


def test_match_search_uses_the_month_picked(mags, monkeypatch):  # noqa: F811
    seen = []

    def fake_search(self, kind, query, sources=None, cover=None):
        seen.append(query.month)
        return [], {}

    monkeypatch.setattr(Metadata, "search", fake_search)
    monkeypatch.setattr(Metadata, "fill_from_cover", lambda self, item, query: None)
    esq = item(mags, "Esquire")
    url = f"/item/{esq['id']}/match-results?series=Esquire&issue=&year=2012"
    with TestClient(create_app(mags)) as client:
        client.get(url + "&month=7")  # picked July
        client.get(url + "&month=")  # picked Any
        client.get(url)  # an old page without the box: the file's own month
        client.get(url + "&month=13")  # nonsense counts as Any
        client.get(f"/item/{esq['id']}/metadata?series=Esquire&year=2012&month=3&go=1")
    assert seen == [7, None, 5, None, 3]


# ---- OCR ----------------------------------------------------------------------------------------


def test_worker_gives_rapidocr_the_bundled_models_only(monkeypatch, tmp_path):
    folder = tmp_path / "models"
    folder.mkdir()
    monkeypatch.setattr(ocrworker, "model_dir", lambda: folder)
    assert ocrworker.models() is None  # no model files yet
    for name in (ocrworker.DETECT_MODEL, ocrworker.RECOGNISE_MODEL, ocrworker.CLASSIFY_MODEL):
        (folder / name).write_bytes(b"model")
    found = ocrworker.models()
    assert found is not None and set(found) == {"Det", "Rec", "Cls"}
    monkeypatch.setattr(ocrworker, "model_dir", lambda: None)
    assert ocrworker.models() is None


def test_worker_reports_errors_on_stderr(capsys):
    assert ocrworker.main([]) == 2
    assert ocrworker.main(["/nowhere/picture.png"]) == 1
    assert capsys.readouterr().err.strip()


@pytest.mark.skipif(not covertext.ocr_engine(), reason="RapidOCR is not installed here")
def test_real_ocr_reads_a_double_issue_date(tmp_path):
    pdf = scanned_pdf(tmp_path / "scan.pdf", "JAN/FEB 2013")  # fits the test page
    method, text = covertext.read(pdf, ocr=True)
    assert method == "ocr"
    assert covertext.hints(text, 2013) == {"year": 2013, "month": 1}


# ---- covers read by the old engine are read again -----------------------------------------------


def test_upgrade_forgets_old_ocr_results_but_keeps_pdf_text(tmp_path):
    path = tmp_path / "g.db"
    conn = db.connect(path)
    for version in range(8):
        conn.executescript(db.MIGRATIONS[version])
    conn.execute("PRAGMA user_version = 8")
    conn.execute("INSERT INTO libraries (id, name, path, kind) VALUES (1, 'M', '/m', 'magazine')")
    for item_id in (1, 2, 3):
        conn.execute(
            "INSERT INTO items (id, library_id, rel_path, format, size, mtime) "
            "VALUES (?, 1, ?, 'pdf', 1, 1)",
            (item_id, f"f{item_id}.pdf"),
        )
    conn.executemany(
        "INSERT INTO item_text (item_id, method, text) VALUES (?, ?, ?)",
        [(1, "ocr", "S\n-\nN"), (2, "none", ""), (3, "pdf", "MAY 2012")],
    )
    conn.commit()
    assert db.migrate(conn) == len(db.MIGRATIONS)
    rows = conn.execute("SELECT item_id, method FROM item_text").fetchall()
    assert [tuple(r) for r in rows] == [(3, "pdf")]
    conn.close()


def test_store_never_keeps_a_skipped_read():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE item_text (item_id INTEGER PRIMARY KEY, method TEXT, text TEXT)")
    try:
        covertext.store(conn, 1, covertext.SKIPPED, "")
        assert conn.execute("SELECT COUNT(*) FROM item_text").fetchone()[0] == 0
    finally:
        conn.close()


@pytest.mark.skipif(not covertext.ocr_engine(), reason="RapidOCR is not installed here")
def test_worker_keeps_onnxruntime_telemetry_off(tmp_path):
    """onnxruntime's telemetry would create a device ID under ~/.cache and say
    so on stderr; the worker switches it off by itself (no env needed)."""
    import os
    import subprocess
    import sys

    pdf = scanned_pdf(tmp_path / "scan.pdf", "MAY 2012")
    from glossbox.formats.pdf import render_pdf_page

    picture = tmp_path / "cover.png"
    render_pdf_page(pdf, 0, 800).save(picture)
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    env["HOME"] = str(home)
    done = subprocess.run(
        [sys.executable, "-m", "glossbox.metadata.ocrworker", str(picture)],
        capture_output=True,
        env=env,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0 and "2012" in done.stdout.decode()
    assert "telemetry" not in done.stderr.decode().lower()
    assert not (home / ".cache" / "Microsoft").exists()


def test_no_telemetry_sets_the_switch(monkeypatch):
    monkeypatch.delenv("ORT_DISABLE_TELEMETRY", raising=False)
    ocrworker.no_telemetry()
    import os

    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
