"""v0.3.3: scripts and apps signed in with HTTP Basic can only read (passwords,
accounts, backups and every other change need the web pages), and backups can
be uploaded: on the Backups page, and on a new instance's setup page."""

from __future__ import annotations

import base64
import io
import zipfile
from dataclasses import replace

import pytest

from glossbox import auth, backup, db

from .test_v024 import lib, row  # noqa: F401 - fixture
from .test_v030 import PW, add_user, client_for, sign_in

pytestmark = pytest.mark.real_auth


@pytest.fixture(autouse=True)
def _fresh_throttle(monkeypatch):
    monkeypatch.setattr(auth, "THROTTLE", auth.Throttle())


def basic(name: str = "boss") -> dict:
    return {"authorization": "Basic " + base64.b64encode(f"{name}:{PW}".encode()).decode()}


# ---- HTTP Basic is read-only ------------------------------------------------------------


def test_scripts_can_read_but_not_change(lib):  # noqa: F811
    lib.backup_dir.mkdir(exist_ok=True)
    owner = add_user(lib, "boss", "admin", owner=True)
    item = row(lib, "Batman 001")["id"]
    h = basic()
    with client_for(lib) as c:
        assert c.get("/api/v1/items", headers=h).status_code == 200
        assert c.get("/api/v1/stats", headers=h).status_code == 200
        refused = [
            c.post(f"/api/v1/items/{item}/edit", json={"fields": {}}, headers=h),
            c.post("/api/v1/users", json={"username": "x", "password": PW}, headers=h),
            c.put(f"/api/v1/users/{owner}", json={}, headers=h),
            c.post(f"/api/v1/users/{owner}/password", json={"password": "x" * 12}, headers=h),
            c.post(
                "/api/v1/account/password", json={"current": PW, "password": "x" * 12}, headers=h
            ),
            c.post("/api/v1/account/signout", headers=h),
            c.post("/api/v1/scan", headers=h),
            c.post("/api/v1/backup", headers=h),
            c.get("/api/v1/backups", headers=h),
            c.get("/backups", headers=h),
            c.post("/api/v1/backups/restore", json={"file": "x", "confirm": "RESTORE"}, headers=h),
            c.post("/api/v1/backups/upload", content=b"zip", headers=h),
        ]
        for r in refused:
            assert r.status_code == 403 and "web pages" in r.json()["detail"], r.request.url
        # Reading progress is the one change apps may make.
        ok = c.post(f"/api/v1/progress/{item}", json={"page": 1, "pages": 2}, headers=h)
        assert ok.status_code == 200
        # The password really is unchanged.
        sign_in(c, "boss")


def test_the_web_pages_can_still_change_things(lib):  # noqa: F811
    lib.backup_dir.mkdir(exist_ok=True)
    add_user(lib, "boss", "admin", owner=True)
    with client_for(lib) as c:
        h = {"x-csrf-token": sign_in(c, "boss")}
        assert (
            c.post("/api/v1/users", json={"username": "kid", "password": PW}, headers=h).status_code
            == 200
        )
        assert c.post("/api/v1/backup", headers=h).status_code == 200
        assert c.get("/api/v1/backups", headers=h).status_code == 200


# ---- uploading backups --------------------------------------------------------------------


def make_backup(settings) -> bytes:
    settings.backup_dir.mkdir(exist_ok=True)
    info = backup.create_backup(settings)
    return info.path.read_bytes()


def test_upload_on_the_backups_page(lib):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    data = make_backup(lib)
    with client_for(lib) as c:
        h = {"x-csrf-token": sign_in(c, "boss")}
        assert "Upload a backup" in c.get("/backups").text
        r = c.post("/api/v1/backups/upload", content=data, headers=h)
        assert r.status_code == 200
        name = r.json()["file"]
        assert name.startswith("glossbox-backup-") and name.endswith("-uploaded.zip")
        assert (lib.backup_dir / name).read_bytes() == data
        assert c.get("/backups/restore", params={"file": name}).status_code == 200
        before = set(lib.backup_dir.iterdir())
        bad = c.post("/api/v1/backups/upload", content=b"not a zip", headers=h)
        assert bad.status_code == 400 and "not a valid zip" in bad.json()["detail"]
        assert set(lib.backup_dir.iterdir()) == before  # nothing left behind


def test_uploaded_backup_must_look_like_one():
    def zipped(files: dict[str, bytes]) -> io.BytesIO:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, content in files.items():
                zf.writestr(name, content)
        buf.seek(0)
        return buf

    good_db = b"SQLite format 3\x00" + b"\x00" * 100
    cases = {
        "missing glossbox.db": zipped({"manifest.json": b"{}"}),
        "has files": zipped({"glossbox.db": good_db, "manifest.json": b"{}", "../evil": b"x"}),
        "newer Glossbox": zipped(
            {"glossbox.db": good_db, "manifest.json": b'{"schema_version": 999}'}
        ),
        "doesn't hold a database": zipped({"glossbox.db": b"hello", "manifest.json": b"{}"}),
    }
    for reason, buf in cases.items():
        with pytest.raises(backup.BackupError, match=reason):
            backup.check_backup(buf, "it")  # type: ignore[arg-type]


def test_new_instance_restores_a_backup_from_the_setup_page(lib, tmp_path):  # noqa: F811
    add_user(lib, "boss", "admin", owner=True)
    item = row(lib, "Batman 001")["id"]
    conn = db.connect(lib.db_path)
    with conn:
        conn.execute(
            "INSERT INTO reading_progress (user_id, item_id, page, pages) "
            "SELECT id, ?, 2, 4 FROM users",
            (item,),
        )
    conn.close()
    data = make_backup(lib)

    # A brand-new instance: empty config, same library folders.
    fresh = replace(
        lib,
        config_dir=tmp_path / "new-config",
        backup_dir=tmp_path / "new-backups",
        log_dir=tmp_path / "new-logs",
    )
    fresh.backup_dir.mkdir()
    conn = db.connect(fresh.db_path)
    db.migrate(conn)
    conn.close()
    with client_for(fresh) as c:
        page = c.get("/setup").text
        assert "Moving from another Glossbox?" in page
        r = c.post("/setup/restore", content=data)
        assert r.status_code == 200 and r.json()["accounts"] is True
        assert "Backup restored" in c.get("/login", params={"done": "restored"}).text
        sign_in(c, "boss")  # the old server's account
        assert "Read to page 2 of 4" in c.get(f"/item/{item}/panel").text
        # Only once: now there are accounts.
        assert c.post("/setup/restore", content=data).status_code == 403


def test_setup_restore_of_a_backup_without_accounts(lib, tmp_path):  # noqa: F811
    data = make_backup(lib)  # made before anyone set up logins
    fresh = replace(lib, config_dir=tmp_path / "new-config", backup_dir=tmp_path / "new-backups")
    fresh.backup_dir.mkdir()
    with client_for(fresh) as c:
        r = c.post("/setup/restore", content=data)
        assert r.status_code == 200 and r.json()["accounts"] is False
        assert "it has no accounts" in c.get("/setup", params={"done": "restored"}).text
        bad = c.post("/setup/restore", content=b"PK nonsense")
        assert bad.status_code == 400
