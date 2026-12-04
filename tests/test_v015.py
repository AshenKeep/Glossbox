"""Format detection, the lsar/unar reader, scan modes, and v0.1.5 fixes."""

import logging
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glossbox import db
from glossbox.app import create_app
from glossbox.config import Settings
from glossbox.explain import explain
from glossbox.formats import FormatError, read_file
from glossbox.formats import archive as archive_mod
from glossbox.formats.sniff import describe_start, sniff_bytes
from glossbox.scanner import Scanner
from tests.conftest import make_cbt, make_cbz

needs_unar = pytest.mark.skipif(
    shutil.which("lsar") is None or shutil.which("unar") is None, reason="unar not installed"
)


@pytest.mark.parametrize(
    ("head", "kind"),
    [
        (b"PK\x03\x04rest", "zip"),
        (b"Rar!\x1a\x07\x00\xcf", "rar"),
        (b"Rar!\x1a\x07\x01\x00", "rar"),
        (b"7z\xbc\xaf\x27\x1cxx", "7z"),
        (b"%PDF-1.7\n", "pdf"),
        (b"\x00" * 4096, "zeros"),
        (b"", "empty"),
        (b"hello world", "unknown"),
        (b"\x00" * 257 + b"ustar\x00" + b"\x00" * 300, "tar"),
    ],
)
def test_sniff_bytes(head, kind):
    assert sniff_bytes(head) == kind


def test_zero_filled_file_reported_as_incomplete_download(tmp_path: Path):
    p = tmp_path / "Immortal Hulk 025.cbr"
    p.write_bytes(b"\x00" * 100_000)
    with pytest.raises(FormatError, match="incomplete download") as exc:
        read_file(p, 200)
    assert "Download it again" in explain(str(exc.value))


def test_zip_named_cbr_is_read_as_zip_with_warning(tmp_path: Path):
    p = make_cbz(tmp_path / "x.cbz")
    renamed = p.rename(tmp_path / "Misnamed 001.cbr")
    meta = read_file(renamed, 200)
    assert meta.format == "cbz"
    assert meta.cover is not None and meta.series == "Space Rangers"
    assert "really a zip archive named .cbr" in meta.warning
    assert "renaming it to .cbz" in meta.warning


def test_tar_named_cbz_is_read_with_warning(tmp_path: Path):
    p = make_cbt(tmp_path / "t.cbt").rename(tmp_path / "t.cbz")
    meta = read_file(p, 200)
    assert meta.format == "cbt" and meta.page_count == 2
    assert ".cbt" in meta.warning


def test_unknown_contents_error_says_how_file_starts(tmp_path: Path):
    p = tmp_path / "junk.cbz"
    p.write_bytes(b"this is not an archive at all")
    with pytest.raises(FormatError) as exc:
        read_file(p, 200)
    assert "unrecognised data" in str(exc.value)
    assert describe_start(p).startswith("file starts with unrecognised data")


@needs_unar
def test_read_with_unar_on_a_real_archive(tmp_path: Path):
    meta = archive_mod.read_with_unar(make_cbz(tmp_path / "c.cbz"))
    assert meta.series == "Space Rangers"  # ComicInfo pulled out via unar
    assert meta.page_count == 4
    r, g, b = meta.cover.getpixel((5, 5))
    assert b > 200 and r < 60  # FrontCover = page2 (blue)


@needs_unar
def test_libarchive_failure_falls_back_to_unar(tmp_path: Path, monkeypatch):
    def broken(_path):
        raise OSError("pretend libarchive cannot read this")

    monkeypatch.setattr(archive_mod, "_read_with_libarchive", broken)
    meta = archive_mod.read_libarchive(make_cbt(tmp_path / "t.cbt"))
    assert meta.page_count == 2 and meta.cover is not None
    assert meta.warning is None  # lsar -t passed every file


@needs_unar
def test_both_readers_failing_gives_clear_error(tmp_path: Path):
    p = tmp_path / "bad.cbr"
    p.write_bytes(b"Rar!\x1a\x07\x00" + b"garbage" * 50)
    with pytest.raises(FormatError) as exc:
        read_file(p, 200)
    assert "libarchive" in str(exc.value) and "unar" in str(exc.value)
    assert "Neither archive reader" in explain(str(exc.value))


def test_integrity_warning_parses_lsar_summary(monkeypatch, tmp_path: Path):
    fake = subprocess.CompletedProcess([], 1, stdout=b"a.jpg... OK.\n33 passed, 5 failed.\n")
    monkeypatch.setattr(archive_mod, "_run", lambda args, timeout: fake)
    w = archive_mod.integrity_warning(tmp_path / "x.cbr")
    assert "5 of 38 files inside failed their checksum" in w
    ok = subprocess.CompletedProcess([], 0, stdout=b"28 passed, 0 failed.\n")
    monkeypatch.setattr(archive_mod, "_run", lambda args, timeout: ok)
    assert archive_mod.integrity_warning(tmp_path / "x.cbr") is None


def _prepare(settings: Settings) -> None:
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()


def _row(settings: Settings, rel: str) -> dict:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    row = dict(conn.execute("SELECT * FROM items WHERE rel_path = ?", (rel,)).fetchone())
    conn.close()
    return row


def test_scan_modes(settings: Settings):
    _prepare(settings)
    scanner = Scanner(settings)
    scanner.scan_all()
    [normal] = scanner.scan_all()
    assert normal.unchanged == 6 and normal.updated == 0

    [retry] = scanner.scan_all(mode="retry-failed")
    assert retry.updated == 1 and retry.unchanged == 5  # only broken.pdf re-read
    assert retry.mode == "retry-failed"

    [full] = scanner.scan_all(mode="full")
    assert full.updated == 6 and full.unchanged == 0

    with pytest.raises(ValueError):
        scanner.scan_all(mode="sideways")


def test_warning_stored_and_reported(settings: Settings, library: Path):
    make_cbz(library / "Odd" / "Misnamed 002.cbr")  # a zip with a .cbr name
    _prepare(settings)
    Scanner(settings).scan_all()
    row = _row(settings, "Odd/Misnamed 002.cbr")
    assert row["error"] is None and row["format"] == "cbz"
    assert "really a zip archive" in row["warning"]
    report = next(settings.scan_reports_dir.glob("*.log")).read_text()
    assert "Read, but worth a look (1)" in report and "Misnamed 002.cbr" in report
    assert "Warnings by type" in report and "1  Wrong file extension" in report
    assert "Scan type : Scan" in report


def test_migration_from_v1_adds_warning_column(tmp_path: Path):
    conn = db.connect(tmp_path / "old.db")
    with conn:
        conn.executescript(db.MIGRATIONS[0])
        conn.execute("PRAGMA user_version = 1")
    assert db.migrate(conn) == len(db.MIGRATIONS)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
    runs = {r[1] for r in conn.execute("PRAGMA table_info(scan_runs)")}
    conn.close()
    assert "warning" in cols and "mode" in runs


def test_api_scan_modes(settings: Settings):
    app = create_app(settings, start_scheduler=False)
    with TestClient(app) as client:
        assert client.post("/api/v1/scan", params={"mode": "bogus"}).status_code == 400
        r = client.post("/api/v1/scan", params={"mode": "full"})
        assert r.status_code == 202 and r.json()["mode"] == "full"
        for _ in range(200):
            if not app.state.scanner.running:
                break
            time.sleep(0.05)
        page = client.get("/admin").text
        assert "Retry failed" in page and "Full rescan" in page


def test_log_download_is_a_snapshot_of_a_growing_file(settings: Settings):
    settings.log_dir.mkdir(parents=True)
    log_file = settings.log_dir / "glossbox.log"
    log_file.write_text("line\n" * 1000)
    app = create_app(settings, start_scheduler=False)
    with TestClient(app) as client:
        r = client.get("/logs/download", params={"file": "glossbox.log"})
        assert r.status_code == 200
        assert r.content == b"line\n" * 1000
        assert int(r.headers["content-length"]) == len(r.content)
        assert "attachment" in r.headers["content-disposition"]


def test_stats_polling_not_logged(tmp_path: Path):
    from glossbox.logsetup import setup_logging

    log_file = setup_logging("info", tmp_path / "logs", 14)
    access = logging.getLogger("uvicorn.access")
    access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/api/v1/stats", "1.1", 200)
    access.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/backups", "1.1", 200)
    for h in logging.getLogger().handlers:
        h.flush()
    text = log_file.read_text()
    assert "/api/v1/stats" not in text and "GET /backups" in text
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()


def test_cli_scan_flags(settings: Settings, monkeypatch, capsys):
    from glossbox.cli import main

    monkeypatch.setenv("GLOSSBOX_CONFIG_DIR", str(settings.config_dir))
    monkeypatch.setenv("GLOSSBOX_LOG_DIR", str(settings.log_dir))
    monkeypatch.setenv("GLOSSBOX_LIBRARIES", f"Main={settings.libraries[0].path}")
    assert main(["scan"]) == 0
    assert main(["scan", "--retry-failed"]) == 0
    assert "1 updated" in capsys.readouterr().out
    assert main(["scan", "--full"]) == 0
    assert "6 updated" in capsys.readouterr().out


@needs_unar
def test_archive_without_images_read_by_unar_says_no_images(tmp_path: Path, monkeypatch):
    import tarfile
    from io import BytesIO

    p = tmp_path / "notes.cbt"
    with tarfile.open(p, "w") as tf:
        data = b"just text"
        info = tarfile.TarInfo("readme.txt")
        info.size = len(data)
        tf.addfile(info, BytesIO(data))

    def broken(_path):
        raise OSError("pretend libarchive cannot read this")

    monkeypatch.setattr(archive_mod, "_read_with_libarchive", broken)
    with pytest.raises(FormatError) as exc:
        archive_mod.read_libarchive(p)
    assert str(exc.value) == "archive contains no images"
    assert "no supported image files" in explain(str(exc.value))


def test_damaged_cover_falls_back_to_next_page(tmp_path: Path):
    import zipfile

    from tests.conftest import png_bytes

    p = tmp_path / "damaged-cover.cbz"
    good = png_bytes("green")
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("01.png", good[: len(good) // 3])  # truncated image
        zf.writestr("02.jpg", b"")  # empty page
        zf.writestr("03.png", good)
        zf.writestr("04.png", png_bytes("blue"))
    meta = read_file(p, 200)
    assert meta.page_count == 4
    r, g, b = meta.cover.getpixel((5, 5))
    assert g > 100 and r < 60 and b < 60  # page 3, green
    assert "cover page (01.png) is damaged" in meta.warning
    assert "page 3 is used as the cover" in meta.warning


def test_every_candidate_damaged_is_an_error(tmp_path: Path):
    import zipfile

    p = tmp_path / "all-bad.cbz"
    with zipfile.ZipFile(p, "w") as zf:
        for i in range(3):
            zf.writestr(f"{i:02d}.jpg", b"not an image")
    with pytest.raises(FormatError, match="cover image could not be decoded"):
        read_file(p, 200)
