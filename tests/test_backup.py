import json
import os
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glossbox import backup, db
from glossbox.app import create_app
from glossbox.cli import main
from glossbox.config import Settings
from glossbox.scanner import Scanner


def _prepared(settings: Settings) -> Settings:
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()
    Scanner(settings).scan_all()
    return settings


def _items(settings: Settings) -> int:
    conn = sqlite3.connect(settings.db_path)
    n = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    conn.close()
    return n


@pytest.fixture
def bsettings(tmp_path: Path, settings: Settings) -> Settings:
    from dataclasses import replace

    return _prepared(replace(settings, backup_dir=tmp_path / "backups", backup_keep=3))


def test_backup_contains_consistent_db_and_manifest(bsettings: Settings):
    info = backup.create_backup(bsettings)
    assert info.path.name.startswith("glossbox-backup-") and info.path.suffix == ".zip"
    with zipfile.ZipFile(info.path) as zf:
        assert set(zf.namelist()) == {"manifest.json", "glossbox.db"}
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["counts"]["items"] == 6
        assert manifest["schema_version"] == len(db.MIGRATIONS)
        assert manifest["includes_covers"] is False
    assert not list(bsettings.backup_dir.glob(".*partial"))


def test_backup_with_covers(bsettings: Settings):
    from dataclasses import replace

    s = replace(bsettings, backup_include_covers=True)
    info = backup.create_backup(s)
    with zipfile.ZipFile(info.path) as zf:
        assert any(n.startswith("covers/") and n.endswith(".jpg") for n in zf.namelist())


def test_old_backups_pruned(bsettings: Settings):
    for _ in range(5):
        backup.create_backup(bsettings)
        time.sleep(1.05)  # names have one-second resolution
    names = [b.name for b in backup.list_backups(bsettings)]
    assert len(names) == 3
    assert names == sorted(names, reverse=True)


def test_due_logic(bsettings: Settings):
    runner = backup.BackupRunner(bsettings)
    assert runner.due()  # no backups yet
    runner.run()
    assert not runner.due()
    newest = backup.latest_backup(bsettings).path
    old = time.time() - 25 * 3600
    os.utime(newest, (old, old))
    assert runner.due()


def test_unwritable_backup_dir_reports_error(tmp_path: Path, bsettings: Settings):
    from dataclasses import replace

    blocker = tmp_path / "file-not-dir"
    blocker.write_text("x")
    runner = backup.BackupRunner(replace(bsettings, backup_dir=blocker))
    assert runner.run() is None
    assert "cannot create backup folder" in runner.last_error


@pytest.mark.parametrize("name", ["../config/glossbox.db", "x.zip", "glossbox-backup-../x.zip", ""])
def test_resolve_rejects_bad_names(bsettings: Settings, name):
    bsettings.backup_dir.mkdir(exist_ok=True)
    with pytest.raises(backup.BackupError):
        backup.resolve_backup(bsettings, name)


def test_restore_replaces_db_and_keeps_previous(bsettings: Settings):
    info = backup.create_backup(bsettings)
    conn = sqlite3.connect(bsettings.db_path)
    conn.execute("DELETE FROM items")
    conn.commit()
    conn.close()
    assert _items(bsettings) == 0
    kept = backup.restore_backup(bsettings, info.name)
    assert _items(bsettings) == 6
    assert kept.name.startswith("glossbox.db.before-restore-") and kept.exists()


def test_restore_refuses_non_backup_zip(bsettings: Settings):
    bsettings.backup_dir.mkdir(exist_ok=True)
    fake = bsettings.backup_dir / "glossbox-backup-20200101-000000.zip"
    with zipfile.ZipFile(fake, "w") as zf:
        zf.writestr("hello.txt", "hi")
    with pytest.raises(backup.BackupError, match="not a Glossbox backup"):
        backup.restore_backup(bsettings, fake.name)
    assert _items(bsettings) == 6  # untouched


def test_restore_refuses_newer_schema(bsettings: Settings):
    info = backup.create_backup(bsettings)
    newer = bsettings.backup_dir / "glossbox-backup-29990101-000000.zip"
    with zipfile.ZipFile(info.path) as src, zipfile.ZipFile(newer, "w") as dst:
        m = json.loads(src.read("manifest.json"))
        m["schema_version"] = 999
        dst.writestr("manifest.json", json.dumps(m))
        dst.writestr("glossbox.db", src.read("glossbox.db"))
    with pytest.raises(backup.BackupError, match="newer Glossbox"):
        backup.restore_backup(bsettings, newer.name)


def test_web_backup_and_restore(bsettings: Settings):
    app = create_app(bsettings, start_scheduler=False)
    with TestClient(app) as client:
        page = client.get("/backups")
        assert page.status_code == 200 and "No backups yet" in page.text

        r = client.post("/api/v1/backup")
        assert r.status_code == 200
        name = r.json()["file"]
        assert name in client.get("/backups").text

        restore_page = client.get("/backups/restore", params={"file": name})
        assert restore_page.status_code == 200 and "Type <b>RESTORE</b>" in restore_page.text

        dl = client.get("/backups/download", params={"file": name})
        assert dl.status_code == 200 and dl.headers["content-type"] == "application/zip"

        conn = sqlite3.connect(bsettings.db_path)
        conn.execute("DELETE FROM items")
        conn.commit()
        conn.close()

        bad = client.post("/api/v1/backups/restore", json={"file": name, "confirm": "yes"})
        assert bad.status_code == 400

        time.sleep(1.05)  # safety backup needs a different name
        ok = client.post("/api/v1/backups/restore", json={"file": name, "confirm": "RESTORE"})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["safety_backup"] != name
        assert _items(bsettings) == 6
        # the safety backup holds the pre-restore (emptied) state
        with zipfile.ZipFile(bsettings.backup_dir / body["safety_backup"]) as zf:
            assert json.loads(zf.read("manifest.json"))["counts"]["items"] == 0

        assert client.get("/backups/download", params={"file": "../x"}).status_code == 404
        missing = {"file": "glossbox-backup-20000101-000000.zip", "confirm": "RESTORE"}
        assert client.post("/api/v1/backups/restore", json=missing).status_code == 404


def test_web_restore_refused_while_scanning(bsettings: Settings):
    app = create_app(bsettings, start_scheduler=False)
    info = backup.create_backup(bsettings)
    with TestClient(app) as client:
        app.state.scanner._claim(["Main"], "normal")  # pretend Main is scanning
        try:
            r = client.post(
                "/api/v1/backups/restore", json={"file": info.name, "confirm": "RESTORE"}
            )
            assert r.status_code == 409
        finally:
            app.state.scanner._release("Main")


def test_cli_backup_list_restore(bsettings: Settings, monkeypatch, capsys):
    monkeypatch.setenv("GLOSSBOX_CONFIG_DIR", str(bsettings.config_dir))
    monkeypatch.setenv("GLOSSBOX_BACKUP_DIR", str(bsettings.backup_dir))
    monkeypatch.setenv("GLOSSBOX_LOG_DIR", str(bsettings.log_dir))
    assert main(["backup"]) == 0
    name = backup.latest_backup(bsettings).name
    assert main(["backups"]) == 0
    assert name in capsys.readouterr().out
    assert main(["restore", name]) == 1  # refuses without --yes
    time.sleep(1.05)
    assert main(["restore", name, "--yes"]) == 0
    out = capsys.readouterr().out
    assert "Safety backup" in out and "Restored" in out
