import os
import shutil
import time
from pathlib import Path

from glossbox import db
from glossbox.config import LibrarySpec, Settings
from glossbox.scanner import Scanner
from tests.conftest import make_pdf


def _prepare(settings: Settings) -> None:
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()


def _items(settings: Settings) -> dict[str, dict]:
    conn = db.connect(settings.db_path)
    rows = {r["rel_path"]: dict(r) for r in conn.execute("SELECT * FROM items")}
    conn.close()
    return rows


def test_first_scan_indexes_supported_files(settings: Settings):
    _prepare(settings)
    [result] = Scanner(settings).scan_all()
    items = _items(settings)
    assert set(items) == {
        "Wired/2026/03 - Wired 2026-03.pdf",
        "Wired/2026/Summer - Wired 2026-06.pdf",
        "Comics/Space Rangers 007.cbz",
        "Comics/Tarred 01.cbt",
        "Books/guide.epub",
        "broken.pdf",
    }
    assert result.added == 6
    assert result.errors == 1
    assert items["broken.pdf"]["error"]
    wired = items["Wired/2026/03 - Wired 2026-03.pdf"]
    assert wired["series"] == "Wired" and wired["issue"] == "03" and wired["page_count"] == 3
    assert wired["cover_file"] and (settings.covers_dir / wired["cover_file"]).is_file()
    # ComicInfo beats the folder name
    assert items["Comics/Space Rangers 007.cbz"]["series"] == "Space Rangers"


def test_second_scan_skips_unchanged(settings: Settings):
    _prepare(settings)
    Scanner(settings).scan_all()
    [result] = Scanner(settings).scan_all()
    assert result.added == 0 and result.updated == 0
    assert result.unchanged == 6


def test_changed_file_is_rescanned(settings: Settings, library: Path):
    _prepare(settings)
    Scanner(settings).scan_all()
    target = library / "Wired" / "2026" / "03 - Wired 2026-03.pdf"
    make_pdf(target, pages=4)
    later = time.time() + 5
    os.utime(target, (later, later))
    [result] = Scanner(settings).scan_all()
    assert result.updated == 1
    assert _items(settings)["Wired/2026/03 - Wired 2026-03.pdf"]["page_count"] == 4


def test_deleted_file_removed_from_index_and_cover_deleted(settings: Settings, library: Path):
    _prepare(settings)
    Scanner(settings).scan_all()
    rel = "Wired/2026/03 - Wired 2026-03.pdf"
    cover = settings.covers_dir / _items(settings)[rel]["cover_file"]
    (library / rel).unlink()
    [result] = Scanner(settings).scan_all()
    assert result.removed == 1
    assert rel not in _items(settings)
    assert not cover.exists()


def test_empty_share_does_not_wipe_index(settings: Settings, library: Path):
    _prepare(settings)
    Scanner(settings).scan_all()
    shutil.rmtree(library)
    library.mkdir()  # share "mounted" but empty
    [result] = Scanner(settings).scan_all()
    assert result.status == "warning"
    assert result.removed == 0
    assert len(_items(settings)) == 6


def test_missing_folder_fails_without_touching_index(settings: Settings, library: Path):
    _prepare(settings)
    Scanner(settings).scan_all()
    shutil.rmtree(library)
    [result] = Scanner(settings).scan_all()
    assert result.status == "failed"
    assert len(_items(settings)) == 6


def test_scanner_never_modifies_files(settings: Settings, library: Path):
    before = {p: (p.stat().st_size, p.stat().st_mtime) for p in library.rglob("*") if p.is_file()}
    _prepare(settings)
    Scanner(settings).scan_all()
    after = {p: (p.stat().st_size, p.stat().st_mtime) for p in library.rglob("*") if p.is_file()}
    assert before == after


def test_same_library_never_scans_twice_at_once(settings: Settings):
    _prepare(settings)
    scanner = Scanner(settings)
    assert scanner._claim(["Main"], "normal") == ["Main"]
    try:
        assert scanner.scan_all() is None  # the only library is busy
        assert scanner.start() is None
    finally:
        scanner._release("Main")
    assert scanner.pause() is True
    try:
        assert scanner.scan_all() is None  # paused for a restore
    finally:
        scanner.resume()


def test_single_library_filter(tmp_path: Path, library: Path):
    other = tmp_path / "other"
    make_pdf(other / "Mag" / "2020" / "01 - Mag 2020-01.pdf")
    s = Settings(
        config_dir=tmp_path / "cfg",
        libraries=[LibrarySpec("Main", library), LibrarySpec("Other", other, "comic")],
    )
    _prepare(s)
    results = Scanner(s).scan_all(only_library="other")
    assert [r.library for r in results] == ["Other"]
