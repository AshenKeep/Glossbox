import logging
import os
import time
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glossbox import logpages
from glossbox.app import create_app
from glossbox.config import Settings
from glossbox.explain import explain
from glossbox.logsetup import _QuietAccessFilter, setup_logging
from glossbox.reports import prune_reports


@pytest.fixture(autouse=True)
def _restore_logging():
    yield
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


def test_explain_known_errors():
    assert "not a valid zip" in explain("cannot open zip: File is not a zip file")
    assert "Solid RAR" in explain(
        "cannot read rar (libarchive: RAR solid archive support unavailable.; unar: x)"
    )
    assert "damaged or truncated" in explain("cannot read rar (libarchive: Header CRC error)")
    assert "no supported image" in explain("archive contains no images")
    assert "PDF could not be opened" in explain("cannot open PDF: Failed to load document")
    assert explain(None) is None
    assert "could not be read" in explain("something brand new")


def test_scan_writes_readable_report(settings: Settings):
    app = create_app(settings, start_scheduler=False)
    app.state.scanner.scan_all()
    reports = list(settings.scan_reports_dir.glob("*_Main.log"))
    assert len(reports) == 1
    text = reports[0].read_text()
    assert "Library   : Main" in text
    assert "Added" in text and "6" in text
    assert "* broken.pdf" in text
    assert "Why:    The PDF could not be opened" in text
    assert "Detail: cannot open PDF" in text


def test_unchanged_rescan_writes_no_report(settings: Settings):
    app = create_app(settings, start_scheduler=False)
    app.state.scanner.scan_all()
    time.sleep(1.1)  # report names have one-second resolution
    app.state.scanner.scan_all()
    assert len(list(settings.scan_reports_dir.glob("*.log"))) == 1


def test_prune_old_reports(settings: Settings):
    settings.scan_reports_dir.mkdir(parents=True)
    old = settings.scan_reports_dir / "2020-01-01_000000_Main.log"
    new = settings.scan_reports_dir / "2026-12-04_000000_Main.log"
    old.write_text("old")
    new.write_text("new")
    past = time.time() - 30 * 86400
    os.utime(old, (past, past))
    assert prune_reports(settings) == 1
    assert not old.exists() and new.exists()


def test_log_file_is_written_and_noise_filtered(tmp_path: Path):
    log_file = setup_logging("debug", tmp_path / "logs", 14)
    assert log_file == tmp_path / "logs" / "glossbox.log"
    logging.getLogger("glossbox.scanner").info("Comics finished: 1 added")
    logging.getLogger("PIL.TiffImagePlugin").debug("tag: XResolution noise")
    access = logging.getLogger("uvicorn.access")
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/healthz", "1.1", 200)
    access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/api/v1/items/9/cover", "1.1", 200)
    access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/logs", "1.1", 200)
    for h in logging.getLogger().handlers:
        h.flush()
    text = log_file.read_text()
    line = next(ln for ln in text.splitlines() if "Comics finished" in ln)
    assert " SCAN " in line and line.endswith("Comics finished: 1 added")
    assert "XResolution" not in text
    assert "/healthz" not in text and "/cover" not in text
    assert "GET /logs" in text


def test_unwritable_log_dir_falls_back_to_console(tmp_path: Path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    assert setup_logging("info", blocker, 14) is None


def test_quiet_filter_keeps_normal_records():
    rec = logging.LogRecord("glossbox.app", logging.INFO, "", 0, "hello", None, None)
    assert _QuietAccessFilter().filter(rec)


@pytest.mark.parametrize(
    "name",
    ["../config/glossbox.db", "/etc/passwd", "scans/../../x.log", "other.txt", "scans/a b.log", ""],
)
def test_resolve_rejects_unsafe_names(tmp_path: Path, name):
    (tmp_path / "scans").mkdir()
    with pytest.raises(logpages.LogNotFound):
        logpages.resolve(tmp_path, name)


def test_tail_returns_last_lines(tmp_path: Path):
    f = tmp_path / "glossbox.log"
    f.write_text("".join(f"line {i}\n" for i in range(10000)))
    lines, truncated = logpages.tail(f, 500)
    assert len(lines) == 500 and lines[-1] == "line 9999" and lines[0] == "line 9500"
    assert truncated


def test_log_pages_end_to_end(settings: Settings):
    setup_logging("info", settings.log_dir, 14)
    logging.getLogger("glossbox.app").warning("something to look at")
    app = create_app(settings, start_scheduler=False)
    app.state.scanner.scan_all()
    with TestClient(app) as client:
        index = client.get("/logs")
        assert index.status_code == 200
        assert "glossbox.log" in index.text and "Main" in index.text

        view = client.get("/logs/view", params={"file": "glossbox.log"})
        assert view.status_code == 200 and "something to look at" in view.text
        problems = client.get("/logs/view", params={"file": "glossbox.log", "problems": 1})
        assert "something to look at" in problems.text

        report = next(settings.scan_reports_dir.glob("*.log")).name
        r = client.get("/logs/view", params={"file": f"scans/{report}"})
        assert r.status_code == 200 and "broken.pdf" in r.text

        dl = client.get("/logs/download", params={"file": f"scans/{report}"})
        assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"]

        z = client.get("/logs/download-all")
        assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
        names = zipfile.ZipFile(BytesIO(z.content)).namelist()
        assert "glossbox.log" in names and f"scans/{report}" in names

        assert client.get("/logs/view", params={"file": "../config/glossbox.db"}).status_code == 404
        assert client.get("/logs/download", params={"file": "/etc/passwd"}).status_code == 404


def test_logs_page_warns_when_folder_missing(tmp_path: Path, library: Path):
    from glossbox.config import LibrarySpec

    s = Settings(
        config_dir=tmp_path / "cfg",
        libraries=[LibrarySpec("Main", library)],
        log_dir=tmp_path / "does-not-exist",
    )
    with TestClient(create_app(s, start_scheduler=False)) as client:
        assert "Not writing log files" in client.get("/logs").text


def test_warning_summary_by_type():
    from glossbox.explain import warning_kinds

    assert warning_kinds("This is really a zip archive named .cbr; renaming it to .cbz") == [
        "renamed"
    ]
    both = (
        "3 of 37 files inside failed their checksum. "
        "The cover page (a.jpg) is damaged (x); page 2 is used as the cover instead."
    )
    assert warning_kinds(both) == ["damaged", "cover"]
    assert warning_kinds("something new") == ["other"]
    assert warning_kinds(None) == []
