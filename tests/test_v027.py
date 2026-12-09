"""v0.2.7: issue tiles (number badge, hover controls), selecting several issues
(edit together, match, download as zip), the chip-style Edit tab with Quick
Match and Re-scan, and "- Trades" / "(Collection)" folder names."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from glossbox import db, selection
from glossbox.app import create_app
from glossbox.browse import item_meta, tile_number
from glossbox.pathhints import folder_info

from .test_v024 import lib, row  # noqa: F401 - fixture


@pytest.mark.parametrize(
    ("issue", "month", "year", "kind", "badge"),
    [
        ("001", None, 2016, "comic", "#1"),
        ("12", None, None, "comic", "#12"),
        ("1.5", None, None, "comic", "#1.5"),
        ("#3", None, None, "comic", "#3"),
        (None, None, 2016, "comic", ""),
        ("Annual", None, None, "comic", "Annual"),
        (None, 5, 2012, "magazine", "May 12"),
        ("03", 3, 2026, "magazine", "Mar 26"),
        ("Summer", None, 2026, "magazine", "Summer"),
        ("07", None, 2026, "magazine", "#7"),
    ],
)
def test_tile_number(issue, month, year, kind, badge):
    assert tile_number({"issue": issue, "month": month, "year": year}, kind) == badge


@pytest.mark.parametrize(
    ("folder", "series"),
    [
        ("The Boys - Trades", "The Boys"),
        ("The Boys (Collection) (2006-2012)", "The Boys"),
        ("Batman - One-Shots", "Batman"),
        ("Batman: The Complete Collection", "Batman: The Complete Collection"),
        ("Trades", "Trades"),
    ],
)
def test_collection_folder_names(folder, series):
    assert folder_info(folder)[0] == series


def test_tiles_have_badge_and_hover_controls(lib):  # noqa: F811
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        page = client.get("/library/1?view=folders&path=DC/Batman/01. Batman").text
    b1 = row(lib, "Batman 001")
    assert f"data-id='{b1['id']}'" in page and "data-format='cbz'" in page
    assert "<span class=t-num>#1</span>" in page
    assert f"data-select='{b1['id']}'" in page and "class=t-edit" in page
    assert f"href='/read/{b1['id']}'" in page and "class=t-more" in page
    # The cover still opens the pop-up; each issue is listed once for ← and →.
    assert page.count(f"data-item='{b1['id']}'") == 1


def test_magazine_tiles_show_the_month(lib):  # noqa: F811
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        page = client.get("/library/2?view=folders&path=Time/2019").text
    assert "<span class=t-num>Jan 19</span>" in page


def test_edit_together_sets_fields_and_adds_names(lib):  # noqa: F811
    ids = [row(lib, "Batman 001")["id"], row(lib, "Batman 002")["id"]]
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        form = client.get("/items/bulk-edit", params={"ids": f"{ids[0]},{ids[1]}"}).text
        assert "Edit 2 issues together" in form and "data-chips" in form
        assert "name='title'" not in form  # differs per issue
        client.post(f"/api/v1/items/{ids[0]}/edit", json={"fields": {}, "lists": {"tag": ["Old"]}})
        r = client.post(
            "/api/v1/items/bulk-edit",
            json={
                "ids": ids,
                "fields": {"publisher": "DC Comics", "series": ""},
                "lists": {"tag": ["Detective", "old"], "genre": []},
            },
        )
        assert r.status_code == 200 and r.json() == {"edited": 2}
    conn = db.connect(lib.db_path)
    try:
        first, second = (item_meta(conn, i) for i in ids)
    finally:
        conn.close()
    assert row(lib, "Batman 001")["publisher"] == "DC Comics"
    assert row(lib, "Batman 002")["publisher"] == "DC Comics"
    assert row(lib, "Batman 001")["series"] == "Batman"  # empty field left alone
    assert first["tag"] == ["Old", "Detective"]  # added; "old" is already there
    assert second["tag"] == ["Detective", "old"]


def test_edit_together_can_replace_names(lib):  # noqa: F811
    ids = [row(lib, "Batman 001")["id"], row(lib, "Batman 002")["id"]]
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        client.post(f"/api/v1/items/{ids[0]}/edit", json={"lists": {"tag": ["Old"]}})
        client.post(
            "/api/v1/items/bulk-edit",
            json={"ids": ids, "lists": {"tag": ["New"]}, "lists_mode": "replace"},
        )
        assert client.post("/api/v1/items/bulk-edit", json={"ids": ids}).status_code == 400
        bad = client.post("/api/v1/items/bulk-edit", json={"ids": ids, "fields": {"year": "x"}})
        assert bad.status_code == 400
    conn = db.connect(lib.db_path)
    try:
        assert item_meta(conn, ids[0])["tag"] == ["New"]
    finally:
        conn.close()


def test_match_selected_and_quick_match_go_first(lib):  # noqa: F811
    from glossbox.metadata.service import Metadata

    a, b, c = (row(lib, n)["id"] for n in ("Batman 001", "Batman 002", "Batman Eternal"))
    Metadata(lib).enqueue([a])  # already waiting in the queue
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        assert client.post("/api/v1/items/match", json={"ids": [b]}).json() == {"queued": 1}
        assert client.post(f"/api/v1/items/{c}/quick-match").json() == {"queued": 1}
    conn = db.connect(lib.db_path)
    try:
        order = [
            r["item_id"]
            for r in conn.execute(
                "SELECT item_id FROM match_queue WHERE status = 'pending' "
                "ORDER BY next_try IS NOT NULL, updated_at, item_id"
            )
        ]
    finally:
        conn.close()
    assert order[-1] == a and set(order[:2]) == {b, c}


def test_rescan_one_issue(lib):  # noqa: F811
    item_id = row(lib, "Batman 001")["id"]
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        assert client.post(f"/api/v1/items/{item_id}/rescan").json() == {"rescanned": 1}
        assert client.post("/api/v1/items/999999/rescan").status_code == 404


def test_download_selected_as_zip(lib):  # noqa: F811
    a, b = row(lib, "Batman 001"), row(lib, "Batman Eternal")
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        r = client.get("/items/download", params={"ids": f"{a['id']},{b['id']},999999"})
        assert r.status_code == 200
        assert 'filename="glossbox-2-files.zip"' in r.headers["content-disposition"]
        assert client.get("/items/download", params={"ids": ""}).status_code == 400
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.testzip() is None
        assert sorted(zf.namelist()) == sorted([a["rel_path"], b["rel_path"]])
        original = (lib.libraries[0].path / a["rel_path"]).read_bytes()
        assert zf.read(a["rel_path"]) == original


def test_selection_ids_are_checked():
    assert selection.parse_ids("3,1,3, x,2") == [3, 1, 2]
    with pytest.raises(ValueError, match="nothing selected"):
        selection.parse_ids("")
    with pytest.raises(ValueError, match="at most"):
        selection.parse_ids(",".join(str(i) for i in range(1, selection.MAX_SELECTED + 2)))


def test_edit_tab_has_chips_and_buttons(lib):  # noqa: F811
    item_id = row(lib, "Batman 001")["id"]
    with TestClient(create_app(lib, start_scheduler=False)) as client:
        panel = client.get(f"/item/{item_id}/panel").text
    assert "name='list:writer'" in panel and "data-chips" in panel
    assert f"/api/v1/items/{item_id}/quick-match" in panel
    assert f"/api/v1/items/{item_id}/rescan" in panel
    assert "Save &amp; Close" in panel
