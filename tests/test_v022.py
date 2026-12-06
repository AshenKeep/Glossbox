"""v0.2.2: a site that is refusing requests no longer stalls the matcher,
back-off, and the matcher status (progress, site countdowns, activity)."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from glossbox import db
from glossbox.app import create_app
from glossbox.metadata import comics, http, magazines
from glossbox.metadata.service import Metadata
from glossbox.scanner import Scanner

from .test_v021 import (
    IA_META,
    METRON_DETAIL,
    METRON_LIST,
    SECRET,
    FakeWeb,
    settings_for,
)

# An Internet Archive result that fits the Time issue, but not "certainly".
IA_WEAK = {
    "response": {
        "docs": [
            {"identifier": "time-a", "title": "Time 1965-03-12", "date": "1965-03-12"},
            {"identifier": "time-b", "title": "Time 1965-03-12", "date": "1965-03-12"},
        ]
    }
}


class Web(FakeWeb):
    """FakeWeb that can make a site refuse with HTTP 429, like get_json does."""

    def __init__(self, rules, refuse=()):
        super().__init__(rules)
        self.refuse = set(refuse)

    def __call__(self, url, params=None, **kw):
        for host in self.refuse:
            if host in url:
                self.calls.append((url, params or {}))
                pace = kw.get("pace")
                seconds = pace.limited(None) if pace else 60
                raise http.RateLimited(f"{host} says too many requests (HTTP 429)", seconds)
        return super().__call__(url, params, **kw)


@pytest.fixture
def web(monkeypatch):
    fake = Web(
        [
            ("metron.cloud/api/issue/101/", METRON_DETAIL),
            ("metron.cloud/api/issue/", METRON_LIST),
            ("archive.org/advancedsearch.php", IA_WEAK),
            ("archive.org/metadata/", IA_META),
            ("googleapis.com/books/v1/volumes", {"items": []}),
        ],
        refuse={"googleapis.com"},
    )
    for module in (comics, magazines):
        monkeypatch.setattr(module, "get_json", fake)
    monkeypatch.setattr(http.Pace, "wait", _no_wait)
    return fake


def _no_wait(self):
    """Pace.wait without the sleeping, but still refusing while paused."""
    if self.remaining() > 0:
        raise http.RateLimited(f"{self.label} is paused", self.remaining())


@pytest.fixture
def setup(tmp_path, web):
    s = settings_for(tmp_path, google_books_api_key="test-key")
    Scanner(s).scan_all()
    md = Metadata(s)
    conn = db.connect(s.db_path)
    ids = {
        r["rel_path"].rsplit("/", 1)[-1]: r["id"]
        for r in conn.execute("SELECT id, rel_path FROM items")
    }
    conn.close()
    return s, md, ids


def _queue(s, item_id):
    conn = db.connect(s.db_path)
    try:
        return dict(
            conn.execute("SELECT * FROM match_queue WHERE item_id = ?", (item_id,)).fetchone()
        )
    finally:
        conn.close()


# ---- back-off ----------------------------------------------------------------------------


def test_back_off_doubles_and_resets():
    pace = http.Pace(label="Test")
    assert [pace.limited(None) for _ in range(3)] == [60, 120, 240]
    pace.ok()
    assert pace.limited(None) == 60
    assert pace.limited(15) == 15  # the site's own Retry-After wins
    pace.strikes = 30
    assert pace.limited(None) == http.BACKOFF_MAX


def test_a_pause_is_logged_once(caplog):
    pace = http.Pace(label="Test site")
    with caplog.at_level(logging.INFO, logger="glossbox.metadata"):
        pace.limited(None)
        for _ in range(5):
            with pytest.raises(http.RateLimited):
                pace.wait()
    assert sum("Test site" in r.message for r in caplog.records) == 1


def test_own_limit_pauses_until_the_window_frees_up():
    pace = http.Pace(min_interval=0, per_window=((2, 60.0),), label="Test")
    pace.wait()
    pace.wait()
    with pytest.raises(http.RateLimited):
        pace.wait()
    assert 0 < pace.remaining() <= 61
    assert pace.usage()[0] == {"used": 2, "limit": 2, "window": "minute"}


# ---- Google Books needs a key ----------------------------------------------------------


def test_google_books_needs_a_key(tmp_path):
    s = settings_for(tmp_path)
    gb = magazines.GoogleBooks(s)
    assert not gb.ready and gb.missing() == ["GLOSSBOX_GOOGLE_BOOKS_API_KEY"]
    md = Metadata(s)
    assert "googlebooks" not in [x.name for x in md.for_kind("magazine")]


# ---- the stall from the 0.2.1 logs ----------------------------------------------------------


def test_a_refusing_site_does_not_hold_up_the_queue(setup, web):
    s, md, ids = setup
    mag = ids["Time 1965-03-12.pdf"]
    comic = ids["Rangers 001 (2020).cbz"]
    md.enqueue([mag])

    # The magazine: Internet Archive answers, Google Books refuses.
    assert md.process(md._next()) == "waiting"
    md.enqueue([comic])
    row = _queue(s, mag)
    assert row["status"] == "pending" and row["next_try"]
    assert json.loads(row["tried"]) == ["internetarchive"]
    assert len(json.loads(row["candidates"])) == 2  # kept for later

    # The next file comes up straight away; the parked one doesn't.
    nxt = md._next()
    assert nxt["item_id"] == comic
    assert md.process(nxt) == "matched"
    assert md._next() is None


def test_a_parked_file_resumes_without_asking_again(setup, web):
    s, md, ids = setup
    mag = ids["Time 1965-03-12.pdf"]
    md.enqueue([mag])
    md.process(md._next())
    ia_calls = sum("advancedsearch" in u for u, _ in web.calls)

    # Google Books comes back.
    web.refuse.clear()
    magazines.GoogleBooks.pace.blocked_until = 0
    conn = db.connect(s.db_path)
    conn.execute("UPDATE match_queue SET next_try = '2000-01-01T00:00:00Z'")
    conn.commit()
    conn.close()

    assert md.process(md._next()) == "review"
    assert sum("advancedsearch" in u for u, _ in web.calls) == ia_calls  # not asked twice
    row = _queue(s, mag)
    assert row["status"] == "review" and row["next_try"] is None and row["tried"] is None
    assert len(json.loads(row["candidates"])) == 2


def test_a_cooling_site_is_not_asked_at_all(setup, web):
    s, md, ids = setup
    magazines.GoogleBooks.pace.block_for(3600, "test")
    md.enqueue([ids["Time 1965-03-12.pdf"]])
    before = len(web.calls)
    assert md.process(md._next()) == "waiting"
    assert not any("googleapis" in u for u, _ in web.calls[before:])


def test_series_matches_wait_too(setup, web, monkeypatch):
    s, md, ids = setup
    comics.Metron.pace.block_for(600, "test")
    md.enqueue([ids["Rangers 001 (2020).cbz"]], "metron", "55")
    assert md.process(md._next()) == "waiting"
    assert _queue(s, ids["Rangers 001 (2020).cbz"])["next_try"]


# ---- status --------------------------------------------------------------------------


def test_status_reports_progress_countdowns_and_activity(setup, web):
    s, md, ids = setup
    md.enqueue([ids["Time 1965-03-12.pdf"]])
    md.process(md._next())  # magazine waits for Google Books
    md.enqueue([ids["Rangers 001 (2020).cbz"]])
    md.process(md._next())  # comic matched
    st = md.status()
    assert st["pending"] == 1 and st["deferred"] == 1
    assert st["run"]["matched"] == 1 and st["run"]["done"] == 1
    gb = next(x for x in st["sources"] if x["name"] == "googlebooks")
    assert gb["cooling_seconds"] > 0 and "too many requests" in gb["reason"]
    metron = next(x for x in st["sources"] if x["name"] == "metron")
    assert metron["usage"][0]["limit"] == 18
    outcomes = [a["outcome"] for a in st["activity"]]
    assert outcomes == ["matched", "waiting"]
    assert st["activity"][1]["note"].startswith("back in")
    assert st["up_next"][0]["next_try"]  # the parked magazine, with its time


def test_status_api_and_page(setup, web):
    s, md, ids = setup
    client = TestClient(create_app(s, start_scheduler=False))
    data = client.get("/api/v1/metadata/status").json()
    assert {"matcher", "pending", "run", "sources", "activity", "up_next"} <= set(data)
    assert SECRET not in json.dumps(data) and "test-key" not in json.dumps(data)
    page = client.get("/admin/metadata").text
    assert "id=matcher" in page and "/static/metadata.js" in page
    status = client.get("/admin").text
    assert "id=matcher-mini" in status


def test_migration_adds_retry_columns(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(match_queue)")}
    conn.close()
    assert {"next_try", "tried"} <= cols


# ---- 0.2.3: Metron token ---------------------------------------------------------------


def test_metron_sends_its_token_as_bearer(tmp_path, monkeypatch):
    seen = {}

    def fake(url, params=None, **kw):
        seen.update(kw)
        return METRON_LIST

    monkeypatch.setattr(comics, "get_json", fake)
    monkeypatch.setattr(http.Pace, "wait", _no_wait)
    comics.Metron(settings_for(tmp_path)).search(comics.Query(series="Rangers", issue="1"))
    assert seen["headers"] == {"Authorization": f"Bearer {SECRET}"}
    assert seen.get("basic_auth") is None


def test_old_metron_login_settings_are_flagged(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("GLOSSBOX_METRON_USERNAME", "someone")
    with caplog.at_level(logging.WARNING, logger="glossbox.metadata"):
        Metadata(settings_for(tmp_path))
    assert any("GLOSSBOX_METRON_API_TOKEN" in r.message for r in caplog.records)
