import time

import pytest
from fastapi.testclient import TestClient

from glossbox import db
from glossbox.app import create_app
from glossbox.config import ConfigError, Settings, parse_libraries


def test_parse_libraries():
    specs = parse_libraries("Magazines=/library/magazines; Comics=/library/comics=comic;")
    assert [(s.name, str(s.path), s.kind) for s in specs] == [
        ("Magazines", "/library/magazines", "magazine"),
        ("Comics", "/library/comics", "comic"),
    ]


@pytest.mark.parametrize(
    "raw",
    ["NoPath", "A=relative/path", "A=/x=badkind", "A=/x;a=/y"],
)
def test_parse_libraries_rejects_bad_input(raw):
    with pytest.raises(ConfigError):
        parse_libraries(raw)


def test_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("GLOSSBOX_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("GLOSSBOX_LIBRARIES", "Mags=/m")
    monkeypatch.setenv("GLOSSBOX_SCAN_ON_START", "false")
    monkeypatch.setenv("GLOSSBOX_SCAN_INTERVAL_MINUTES", "0")
    s = Settings.from_env()
    assert s.scan_on_start is False and s.scan_interval_minutes == 0
    assert s.db_path == tmp_path / "glossbox.db"
    monkeypatch.setenv("GLOSSBOX_PORT", "abc")
    with pytest.raises(ConfigError):
        Settings.from_env()


def test_migrate_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    assert db.migrate(conn) == len(db.MIGRATIONS)
    assert db.migrate(conn) == len(db.MIGRATIONS)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert {"libraries", "items", "users", "user_libraries", "scan_runs", "settings"} <= tables


def test_api_end_to_end(settings: Settings):
    app = create_app(settings, start_scheduler=False)
    with TestClient(app) as client:
        assert client.get("/healthz").json()["status"] == "ok"
        assert client.post("/api/v1/scan").status_code == 202
        for _ in range(100):
            if not app.state.scanner.running:
                break
            time.sleep(0.05)
        stats = client.get("/api/v1/stats").json()
        assert stats["libraries"][0]["items"] == 6
        assert stats["last_scans"][0]["status"] == "ok"

        items = client.get("/api/v1/items", params={"library": "main"}).json()["items"]
        assert len(items) == 6
        with_cover = next(i for i in items if i["has_cover"])
        r = client.get(f"/api/v1/items/{with_cover['id']}/cover")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"

        errors = client.get("/api/v1/items", params={"errors_only": True}).json()["items"]
        assert [e["rel_path"] for e in errors] == ["broken.pdf"]
        assert client.get("/api/v1/items/999999/cover").status_code == 404


def test_status_page(settings: Settings):
    app = create_app(settings, start_scheduler=False)
    with TestClient(app) as client:
        # Before any scan: page still renders
        r = client.get("/admin")
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert "Glossbox" in r.text and "Nothing indexed yet" in r.text

        app.state.scanner.scan_all()
        r = client.get("/admin")
        assert r.status_code == 200
        assert "Main" in r.text
        assert "/api/v1/items/" in r.text  # cover thumbnails
        assert "broken.pdf" in r.text  # error list
        icon = client.get("/favicon.ico")
        assert icon.status_code == 200 and icon.content[:4] == b"\x89PNG"


def test_status_page_escapes_file_names(tmp_path):
    from glossbox import statuspage

    html = statuspage.render(
        version="x",
        scans=[],
        libraries=[],
        last_scans=[],
        recent=[],
        errors=[
            {"id": 1, "library": "L", "rel_path": "<script>x</script>.pdf", "error": "e", "size": 1}
        ],
    )
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html
