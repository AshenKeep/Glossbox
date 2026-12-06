"""v0.2.1: online metadata. The sites can't be reached from tests, so every
request is answered with a sample response shaped like the real API's."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glossbox import db
from glossbox.app import create_app
from glossbox.config import LibrarySpec, Settings
from glossbox.metadata import base, comics, http, magazines, sidecar, store
from glossbox.metadata.base import Candidate, Query
from glossbox.metadata.service import Metadata
from glossbox.scanner import Scanner

from .conftest import make_cbz, make_pdf

SECRET = "s3cret-value-never-shown"

# ---- sample responses -----------------------------------------------------------------

METRON_LIST = {
    "count": 2,
    "next": None,
    "previous": None,
    "results": [
        {
            "id": 101,
            "series": {"name": "Rangers", "volume": 1, "year_began": 2020},
            "number": "1",
            "issue": "Rangers (2020) #1",
            "cover_date": "2020-03-01",
            "store_date": "2020-01-15",
            "image": "https://static.metron.cloud/media/issue/101.jpg",
        },
        {
            "id": 202,
            "series": {"name": "Rangers of the Lost Coast", "volume": 1, "year_began": 1987},
            "number": "1",
            "issue": "Rangers of the Lost Coast (1987) #1",
            "cover_date": "1987-06-01",
            "image": "",
        },
    ],
}
METRON_DETAIL = {
    "id": 101,
    "publisher": {"id": 1, "name": "Example Comics"},
    "imprint": None,
    "series": {
        "id": 55,
        "name": "Rangers",
        "volume": 1,
        "year_began": 2020,
        "series_type": {"id": 1, "name": "Ongoing Series"},
        "genres": [{"id": 3, "name": "Adventure"}],
    },
    "number": "1",
    "title": "",
    "name": ["First Light"],
    "cover_date": "2020-03-01",
    "store_date": "2020-01-15",
    "rating": {"id": 2, "name": "Teen"},
    "page": 32,
    "desc": "<p>The rangers ride out.</p>",
    "image": "https://static.metron.cloud/media/issue/101.jpg",
    "arcs": [{"id": 9, "name": "Dawn"}],
    "credits": [
        {"id": 1, "creator": "Ann Writer", "role": [{"id": 1, "name": "Writer"}]},
        {
            "id": 2,
            "creator": "Ben Artist",
            "role": [{"id": 2, "name": "Penciller"}, {"id": 3, "name": "Cover"}],
        },
        {"id": 3, "creator": "Cy Colours", "role": [{"id": 4, "name": "Colorist"}]},
    ],
    "characters": [{"id": 1, "name": "Ranger Red"}],
    "teams": [{"id": 1, "name": "The Rangers"}],
    "cv_id": 9001,
    "gcd_id": 7001,
}
CV_VOLUMES = {
    "error": "OK",
    "status_code": 1,
    "results": [
        {
            "id": 4444,
            "name": "Rangers",
            "start_year": "2020",
            "publisher": {"name": "Example Comics"},
            "count_of_issues": 12,
            "site_detail_url": "https://comicvine.gamespot.com/rangers/4050-4444/",
        }
    ],
}
CV_ISSUES = {
    "error": "OK",
    "status_code": 1,
    "number_of_total_results": 1,
    "results": [
        {
            "id": 9001,
            "issue_number": "1",
            "name": "First Light",
            "cover_date": "2020-03-01",
            "store_date": "2020-01-15",
            "image": {"medium_url": "https://comicvine.gamespot.com/a/uploads/scale_medium/1.jpg"},
            "volume": {"id": 4444, "name": "Rangers"},
            "site_detail_url": "https://comicvine.gamespot.com/rangers-1/4000-9001/",
        }
    ],
}
CV_DETAIL = {
    "error": "OK",
    "status_code": 1,
    "results": {
        **CV_ISSUES["results"][0],
        "description": "<p>Ride out.</p>",
        "person_credits": [
            {"name": "Ann Writer", "role": "writer"},
            {"name": "Ben Artist", "role": "penciler, cover"},
        ],
        "character_credits": [{"name": "Ranger Red"}],
        "team_credits": [],
        "location_credits": [{"name": "Lost Coast"}],
        "story_arc_credits": [],
    },
}
CV_VOLUME = {"error": "OK", "status_code": 1, "results": {"publisher": {"name": "Example Comics"}}}
GCD_ISSUES = {
    "count": 1,
    "results": [
        {
            "api_url": "https://www.comics.org/api/issue/7001/?format=json",
            "series_name": "Rangers (2020 series)",
            "descriptor": "1",
            "number": "1",
            "publication_date": "March 2020",
            "key_date": "2020-03-00",
            "indicia_publisher": "Example Comics, Inc.",
            "cover": "https://files1.comics.org/img/gcd/covers_by_id/1/w400/7001.jpg",
        }
    ],
}
GCD_DETAIL = {
    **GCD_ISSUES["results"][0],
    "title": "",
    "page_count": "36.000",
    "editing": "Ed Itor (credited)",
    "on_sale_date": "2020-01-15",
    "rating": "",
    "story_set": [
        {"type": "cover", "pencils": "Ben Artist (signed)", "script": ""},
        {
            "type": "comic story",
            "title": "[First Light]",
            "script": "Ann Writer (credited); ?",
            "pencils": "Ben Artist (credited)",
            "inks": "Ben Artist (credited) [as B.A.]",
            "colors": "Cy Colours",
            "letters": "typeset",
            "editing": "",
            "genre": "adventure; western",
            "characters": "Ranger Red; The Rangers [Ranger Red; Ranger Blue]",
            "synopsis": "The rangers ride out.",
        },
    ],
}
WD_SEARCH = {
    "search": [
        {"id": "Q43297", "label": "Time", "description": "American news magazine"},
        {"id": "Q11471", "label": "time", "description": "dimension in which events occur"},
    ]
}


def _claim(value):
    return {"mainsnak": {"datavalue": {"value": value}}}


WD_ENTITIES = {
    "entities": {
        "Q43297": {
            "labels": {"en": {"value": "Time"}},
            "claims": {
                "P236": [_claim("0040-781X")],
                "P123": [_claim({"id": "Q1"})],
                "P495": [_claim({"id": "Q30"})],
                "P407": [_claim({"id": "Q1860"})],
                "P856": [_claim("https://time.com")],
                "P571": [_claim({"time": "+1923-03-03T00:00:00Z"})],
            },
        },
        "Q11471": {"labels": {"en": {"value": "time"}}, "claims": {}},
    }
}
WD_LINKED = {
    "entities": {
        "Q1": {"labels": {"en": {"value": "Time USA, LLC"}}, "claims": {}},
        "Q30": {"labels": {"en": {"value": "United States"}}, "claims": {}},
        "Q1860": {"labels": {"en": {"value": "English"}}, "claims": {"P218": [_claim("en")]}},
    }
}
IA_SEARCH = {
    "response": {
        "docs": [
            {
                "identifier": "time-1965-03-12",
                "title": "Time 1965-03-12",
                "date": "1965-03-12T00:00:00Z",
                "publisher": "Time Inc.",
            }
        ]
    }
}
IA_META = {
    "metadata": {
        "identifier": "time-1965-03-12",
        "title": "Time 1965-03-12",
        "date": "1965-03-12",
        "publisher": "Time Inc.",
        "subject": ["news; politics", "magazine"],
        "language": "eng",
    }
}
GB_SEARCH = {
    "items": [
        {
            "id": "abcDEF12",
            "volumeInfo": {
                "title": "Popular Science",
                "publisher": "Bonnier",
                "publishedDate": "1965-03",
                "imageLinks": {"thumbnail": "http://books.google.com/x.jpg"},
                "infoLink": "https://books.google.com/books?id=abcDEF12",
            },
        }
    ]
}


class FakeWeb:
    """Answers get_json calls from a list of (match, response) rules."""

    def __init__(self, rules):
        self.rules = rules
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url, params=None, **_kw):
        params = params or {}
        self.calls.append((url, params))
        for match, response in self.rules:
            if callable(match):
                if match(url, params):
                    return response
            elif match in url:
                return response
        raise http.SourceError(f"no sample for {url} {params}")


def settings_for(tmp_path: Path, **extra) -> Settings:
    comics_dir = tmp_path / "comics"
    make_cbz(comics_dir / "Rangers" / "Rangers 001 (2020).cbz", comicinfo=None)
    make_cbz(comics_dir / "Rangers" / "Rangers 002 (2020).cbz", comicinfo=None)
    mags = tmp_path / "mags"
    make_pdf(mags / "Time" / "1965" / "Time 1965-03-12.pdf", 2)
    values = {
        "config_dir": tmp_path / "config",
        "libraries": [
            LibrarySpec(name="Comics", path=comics_dir, kind="comic"),
            LibrarySpec(name="Magazines", path=mags, kind="magazine"),
        ],
        "scan_on_start": False,
        "scan_interval_minutes": 0,
        "cover_width": 200,
        "log_dir": tmp_path / "logs",
        "metron_username": "reader",
        "metron_password": SECRET,
        "comicvine_api_key": SECRET,
    }
    values.update(extra)
    s = Settings(**values)
    conn = db.connect(s.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, s.libraries)
    conn.close()
    return s


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb(
        [
            ("metron.cloud/api/issue/101/", METRON_DETAIL),
            ("metron.cloud/api/issue/", METRON_LIST),
            ("comicvine.gamespot.com/api/volumes/", CV_VOLUMES),
            ("comicvine.gamespot.com/api/issues/", CV_ISSUES),
            ("comicvine.gamespot.com/api/issue/4000-9001/", CV_DETAIL),
            ("comicvine.gamespot.com/api/volume/4050-4444/", CV_VOLUME),
            ("comics.org/api/issue/7001/", GCD_DETAIL),
            ("comics.org/api/series/name/", GCD_ISSUES),
            (lambda u, p: "wikidata" in u and p.get("action") == "wbsearchentities", WD_SEARCH),
            (lambda u, p: "wikidata" in u and "Q43297" in p.get("ids", ""), WD_ENTITIES),
            (lambda u, p: "wikidata" in u and "Q1" in p.get("ids", ""), WD_LINKED),
            ("archive.org/advancedsearch.php", IA_SEARCH),
            ("archive.org/metadata/", IA_META),
            ("googleapis.com/books/v1/volumes", GB_SEARCH),
        ]
    )
    for module in (comics, magazines):
        monkeypatch.setattr(module, "get_json", fake)
    # No real waiting between sample requests.
    monkeypatch.setattr(http.Pace, "wait", lambda self: None)
    return fake


@pytest.fixture
def lib(tmp_path: Path) -> Settings:
    s = settings_for(tmp_path)
    Scanner(s).scan_all()
    return s


def _item(s: Settings, name: str) -> dict:
    conn = db.connect(s.db_path)
    try:
        row = conn.execute("SELECT * FROM items WHERE rel_path LIKE ?", (f"%{name}%",)).fetchone()
        return dict(row)
    finally:
        conn.close()


# ---- helpers and scoring -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "want"),
    [("001", "1"), ("1.0", "1"), ("#12", "12"), ("½", "0.5"), ("1AU", "1AU"), ("0", "0"), ("", "")],
)
def test_issue_numbers_compare_the_same_way(raw, want):
    assert base.norm_issue(raw) == want


def test_names_ignore_articles_years_and_punctuation():
    assert base.norm_name("The Amazing Spider-Man (2018)") == "amazing spider man"
    assert base.similarity("Batman & Robin", "batman and robin") == 1.0


def test_only_a_clear_winner_counts_as_certain():
    q = Query(series="Rangers", issue="001", year=2020)
    good = Candidate("metron", "1", "Rangers #1", series="Rangers", issue="1", year=2020)
    other = Candidate(
        "metron",
        "2",
        "Rangers of the Lost Coast #1",
        series="Rangers of the Lost Coast",
        issue="1",
        year=1987,
    )
    ranked = base.rank(q, [other, good])
    assert ranked[0] is good and base.certain(ranked) is good
    # Two near-identical results: not certain.
    twin = Candidate("metron", "3", "Rangers #1", series="Rangers", issue="1", year=2020)
    assert base.certain(base.rank(q, [good, twin])) is None
    # Wrong issue number is never certain.
    wrong = Candidate("metron", "4", "Rangers #2", series="Rangers", issue="2", year=2020)
    assert base.certain(base.rank(q, [wrong])) is None


def test_credit_text_splits_into_names():
    assert base.split_people("Ann (credited); Ben [as B]; ?; None") == ["Ann", "Ben"]


def test_api_keys_never_appear_in_messages():
    assert SECRET not in http._redact(f"https://x.test/api/?api_key={SECRET}&format=json")


def test_settings_keep_secrets_out_of_logs(tmp_path):
    s = settings_for(tmp_path)
    assert SECRET not in repr(s)


def test_plain_http_is_refused():
    with pytest.raises(http.SourceError):
        http.get_json("http://example.test/")


def test_own_limits_stop_requests_before_the_site_does():
    pace = http.Pace(min_interval=0, per_window=((2, 60.0),))
    pace.wait()
    pace.wait()
    with pytest.raises(http.RateLimited):
        pace.wait()


# ---- each source ---------------------------------------------------------------------


def test_metron_search_and_details(tmp_path, web):
    src = comics.Metron(settings_for(tmp_path))
    cands = src.search(Query(series="Rangers", issue="001", year=2020))
    assert cands[0].source_id == "101" and cands[0].year == 2020
    rec = src.fetch("101")
    assert rec.fields["publisher"] == "Example Comics"
    assert rec.fields["title"] == "First Light"
    assert rec.fields["summary"] == "The rangers ride out."
    assert rec.extra["writer"] == ["Ann Writer"]
    assert rec.extra["penciller"] == ["Ben Artist"] and rec.extra["cover_artist"] == ["Ben Artist"]
    assert rec.extra["story_arc"] == ["Dawn"] and rec.extra["team"] == ["The Rangers"]
    assert rec.links == {"comicvine": "9001", "gcd": "7001"}
    url, _ = web.calls[0]
    assert url.startswith("https://metron.cloud/api/issue/")


def test_metron_needs_a_login(tmp_path):
    src = comics.Metron(settings_for(tmp_path, metron_username="", metron_password=""))
    assert src.missing() == ["GLOSSBOX_METRON_USERNAME", "GLOSSBOX_METRON_PASSWORD"]
    with pytest.raises(http.SourceError, match=r"\.env"):
        src.search(Query(series="X"))


def test_comic_vine_search_and_details(tmp_path, web):
    src = comics.ComicVine(settings_for(tmp_path))
    cands = src.search(Query(series="Rangers", issue="1", year=2020))
    assert [c.source_id for c in cands] == ["9001"]
    assert cands[0].publisher == "Example Comics"
    rec = src.fetch("9001")
    assert rec.fields["publisher"] == "Example Comics"
    assert rec.extra["penciller"] == ["Ben Artist"] and rec.extra["cover_artist"] == ["Ben Artist"]
    assert rec.extra["location"] == ["Lost Coast"]
    assert rec.url.endswith("/4000-9001/")


def test_comic_vine_bad_key_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(
        comics, "get_json", lambda *a, **k: {"status_code": 100, "error": "Invalid API Key"}
    )
    monkeypatch.setattr(http.Pace, "wait", lambda self: None)
    with pytest.raises(http.SourceError, match="not valid"):
        comics.ComicVine(settings_for(tmp_path)).search_series("Rangers")


def test_gcd_works_without_a_login(tmp_path, web):
    src = comics.GCD(settings_for(tmp_path))
    assert src.ready
    cands = src.search(Query(series="Rangers", issue="1"))
    assert cands[0].source_id == "7001" and cands[0].year == 2020 and cands[0].month == 3
    rec = src.fetch("7001")
    assert rec.fields["series"] == "Rangers"
    assert rec.fields["title"] == "First Light"
    assert rec.extra["writer"] == ["Ann Writer"]
    assert rec.extra["cover_artist"] == ["Ben Artist"]
    assert "Ranger Red" in rec.extra["character"]
    assert rec.extra["genre"] == ["adventure", "western"]
    assert rec.extra["editor"] == ["Ed Itor"]


def test_wikidata_gives_title_details(tmp_path, web):
    src = magazines.Wikidata(settings_for(tmp_path))
    titles = src.search_series("Time")
    assert [t.source_id for t in titles] == ["Q43297"]  # the dimension isn't a magazine
    assert titles[0].year_began == 1923
    rec = src.series_record("Q43297")
    assert rec.fields == {"publisher": "Time USA, LLC", "language": "en"}
    assert rec.extra == {
        "issn": ["0040-781X"],
        "country": ["United States"],
        "website": ["https://time.com"],
    }


def test_internet_archive_and_google_books(tmp_path, web):
    s = settings_for(tmp_path)
    ia = magazines.InternetArchive(s)
    cand = ia.search(Query(series="Time", year=1965, month=3))[0]
    assert cand.series == "Time" and cand.year == 1965 and cand.month == 3
    rec = ia.fetch("time-1965-03-12")
    assert rec.fields["publisher"] == "Time Inc." and "politics" in rec.extra["tag"]
    assert not magazines.GoogleBooks(s).ready  # needs a key since 0.2.2
    gb = magazines.GoogleBooks(settings_for(tmp_path / "k", google_books_api_key="k"))
    g = gb.search(Query(series="Popular Science"))[0]
    assert g.cover_url.startswith("https://") and g.year == 1965


# ---- saving, rescans and undo ------------------------------------------------------------


def test_applied_details_survive_a_rescan_and_can_be_undone(lib, web):
    md = Metadata(lib, reindex=Scanner(lib).reindex_item)
    item = _item(lib, "Rangers 001")
    pages_before = item["page_count"]
    md.apply(item["id"], "metron", "101")
    after = _item(lib, "Rangers 001")
    assert after["publisher"] == "Example Comics"
    assert after["page_count"] == pages_before  # never taken from a site
    assert "metron" in after["meta_source"]

    # The file changes, so a scan re-reads it: the online details stay.
    path = lib.libraries[0].path / item["rel_path"]
    make_cbz(path, comicinfo=None, pages=4)
    Scanner(lib).scan_all()
    again = _item(lib, "Rangers 001")
    assert again["publisher"] == "Example Comics"
    assert again["page_count"] != 32 and again["page_count"] > pages_before

    conn = db.connect(lib.db_path)
    links = {r["source"]: r["source_id"] for r in store.links(conn, item["id"])}
    conn.close()
    assert links == {"metron": "101", "comicvine": "9001", "gcd": "7001"}

    md.undo(item["id"])
    undone = _item(lib, "Rangers 001")
    assert undone["publisher"] is None and "metron" not in (undone["meta_source"] or "")


def test_title_details_go_on_every_issue(lib, web):
    md = Metadata(lib)
    item = _item(lib, "Time 1965")
    md.apply(item["id"], "wikidata", "Q43297")
    conn = db.connect(lib.db_path)
    try:
        meta = conn.execute(
            "SELECT field, value FROM item_meta WHERE item_id = ? ORDER BY field", (item["id"],)
        ).fetchall()
    finally:
        conn.close()
    assert ("issn", "0040-781X") in [tuple(r) for r in meta]
    assert _item(lib, "Time 1965")["publisher"] == "Time USA, LLC"


def test_secrets_are_not_stored_in_the_database(lib, web):
    md = Metadata(lib)
    md.apply(_item(lib, "Rangers 001")["id"], "comicvine", "9001")
    assert SECRET.encode() not in Path(lib.db_path).read_bytes()


# ---- automatic matching ----------------------------------------------------------------


def test_new_files_are_queued_and_certain_matches_applied(tmp_path, web):
    s = settings_for(tmp_path)
    scanner = Scanner(s)
    md = Metadata(s, reindex=scanner.reindex_item)
    scanner.on_new_items = md.new_items
    # The comics arrive after the libraries were first scanned.
    folder = s.libraries[0].path / "Rangers"
    aside = tmp_path / "aside"
    folder.rename(aside)
    make_cbz(s.libraries[0].path / "Other" / "Other 001.cbz", comicinfo=None)
    scanner.scan_all()
    assert md.counts().get("pending") is None  # a first scan queues nothing
    aside.rename(folder)
    scanner.scan_all()
    assert md.counts().get("pending") == 2

    item = md._next()
    assert md.process(item) == "matched"
    first = _item(s, "Rangers 001")
    assert first["publisher"] == "Example Comics"

    # Issue 2: the samples only have #1, a weak result that isn't worth showing.
    nxt = md._next()
    assert md.process(nxt) == "none"
    assert md.review_list()[0]["status"] == "none"

    # A close but not certain result goes to the review list with its candidates.
    md.enqueue([nxt["item_id"]])
    conn = db.connect(s.db_path)
    conn.execute("UPDATE items SET issue = '1', year = NULL WHERE id = ?", (nxt["item_id"],))
    conn.commit()
    conn.close()
    monkeypatch_twin = METRON_LIST["results"][0] | {"id": 999}
    web.rules.insert(
        0, ("metron.cloud/api/issue/", {"results": [METRON_LIST["results"][0], monkeypatch_twin]})
    )
    assert md.process(md._next()) == "review"
    review = md.review_list()
    assert review[0]["status"] == "review" and len(review[0]["candidates"]) >= 2


def test_series_match_assigns_issues_by_number(lib, web, monkeypatch):
    md = Metadata(lib)
    monkeypatch.setattr(comics.Metron, "series_issues", lambda self, sid: {"1": "101"})
    ids = [_item(lib, "Rangers 001")["id"], _item(lib, "Rangers 002")["id"]]
    md.enqueue(ids, "metron", "55")
    outcomes = [md.process(md._next()), md.process(md._next())]
    assert outcomes == ["matched", "none"]
    assert _item(lib, "Rangers 001")["publisher"] == "Example Comics"


def test_auto_can_be_switched_off_per_library(tmp_path, web):
    s = settings_for(tmp_path)
    conn = db.connect(s.db_path)
    lib_id = conn.execute("SELECT id FROM libraries WHERE name = 'Comics'").fetchone()["id"]
    store.save_library_settings(conn, lib_id, auto=False, sidecar=False)
    conn.close()
    scanner = Scanner(s)
    md = Metadata(s)
    scanner.on_new_items = md.new_items
    scanner.scan_all()
    conn = db.connect(s.db_path)
    queued = conn.execute(
        "SELECT COUNT(*) FROM match_queue q JOIN items i ON i.id = q.item_id "
        "WHERE i.library_id = ?",
        (lib_id,),
    ).fetchone()[0]
    conn.close()
    assert queued == 0


# ---- sidecar .xml ---------------------------------------------------------------------


def test_sidecar_is_written_read_back_and_cleaned_up(lib, web):
    conn = db.connect(lib.db_path)
    lib_id = conn.execute("SELECT id FROM libraries WHERE name = 'Comics'").fetchone()["id"]
    store.save_library_settings(conn, lib_id, auto=True, sidecar=True)
    conn.close()
    scanner = Scanner(lib)
    md = Metadata(lib, reindex=scanner.reindex_item)
    item = _item(lib, "Rangers 001")
    md.apply(item["id"], "metron", "101")
    path = lib.libraries[0].path / item["rel_path"]
    xml = sidecar.sidecar_path(path)
    assert xml.exists()
    text = xml.read_text()
    assert "<Publisher>Example Comics</Publisher>" in text and "<Writer>Ann Writer</Writer>" in text
    assert SECRET not in text

    # Lose the database row's online details: a scan still picks the sidecar up.
    conn = db.connect(lib.db_path)
    conn.execute("DELETE FROM item_external")
    conn.execute("UPDATE items SET publisher = NULL, mtime = 0")
    conn.commit()
    conn.close()
    scanner.scan_all()
    back = _item(lib, "Rangers 001")
    assert back["publisher"] == "Example Comics" and "sidecar" in back["meta_source"]

    # Undo removes a sidecar Glossbox wrote.
    md.apply(item["id"], "metron", "101")
    md.undo(item["id"])
    assert not xml.exists()


def test_a_sidecar_someone_else_wrote_is_left_alone(tmp_path):
    target = tmp_path / "Book 001.cbz"
    target.write_bytes(b"x")
    theirs = tmp_path / "Book 001.xml"
    theirs.write_text("<ComicInfo><Series>Mine</Series></ComicInfo>")
    error = sidecar.write(target, {"series": "Other"}, {}, [])
    assert error and "left it alone" in error
    assert "Mine" in theirs.read_text()


def test_read_only_library_gives_a_clear_message(tmp_path, monkeypatch):
    import os

    target = tmp_path / "Book 001.cbz"
    target.write_bytes(b"x")

    def boom(*_a, **_k):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(os, "replace", boom)
    error = sidecar.write(target, {"series": "X"}, {}, [])
    assert error and "read-only" in error


# ---- pages ---------------------------------------------------------------------------


def test_find_metadata_page_and_apply(lib, web):
    client = TestClient(create_app(lib, start_scheduler=False))
    item = _item(lib, "Rangers 001")
    page = client.get(f"/item/{item['id']}").text
    assert f"/item/{item['id']}/metadata" in page
    # Opening the page doesn't search; pressing Search does.
    calls = len(web.calls)
    first = client.get(f"/item/{item['id']}/metadata")
    assert first.status_code == 200 and len(web.calls) == calls
    found = client.get(f"/item/{item['id']}/metadata", params={"go": 1, "source": "metron"})
    assert "Rangers (2020) #1" in found.text
    r = client.post(
        f"/api/v1/items/{item['id']}/metadata", json={"source": "metron", "source_id": "101"}
    )
    assert r.status_code == 200 and r.json()["applied"] == 1
    page = client.get(f"/item/{item['id']}").text
    assert "Online records" in page and "metron.cloud/issue/101/" in page
    assert "comicvine.gamespot.com/issue/4000-9001/" in page  # credit and link back
    r = client.post(f"/api/v1/items/{item['id']}/metadata/remove", json={})
    assert r.status_code == 200
    assert _item(lib, "Rangers 001")["publisher"] is None


def test_admin_metadata_page_shows_status_but_no_secrets(lib, web):
    client = TestClient(create_app(lib, start_scheduler=False))
    page = client.get("/admin/metadata").text
    for label in (
        "Metron",
        "Comic Vine",
        "Grand Comics Database",
        "Wikidata",
        "Internet Archive",
        "Google Books",
    ):
        assert label in page
    assert SECRET not in page
    assert SECRET not in json.dumps(client.get("/api/v1/metadata").json())
    assert "/admin/metadata" in client.get("/").text or "/admin/metadata" in page


def test_missing_credentials_are_named(tmp_path, web):
    s = settings_for(tmp_path, metron_username="", metron_password="", comicvine_api_key="")
    Scanner(s).scan_all()
    client = TestClient(create_app(s, start_scheduler=False))
    page = client.get("/admin/metadata").text
    assert "GLOSSBOX_METRON_USERNAME" in page and "GLOSSBOX_COMICVINE_API_KEY" in page


def test_series_page_and_title_apply(lib, web):
    client = TestClient(create_app(lib, start_scheduler=False))
    conn = db.connect(lib.db_path)
    mags = conn.execute("SELECT id FROM libraries WHERE name = 'Magazines'").fetchone()["id"]
    conn.close()
    series = _item(lib, "Time 1965")["series"]
    page = client.get(f"/library/{mags}/metadata", params={"series": series})
    assert page.status_code == 200 and "Q43297" in page.text
    r = client.post(
        f"/api/v1/libraries/{mags}/metadata/series",
        json={"series": series, "source": "wikidata", "source_id": "Q43297"},
    )
    assert r.status_code == 200 and r.json()["applied"] >= 1


def test_library_settings_save(lib):
    client = TestClient(create_app(lib, start_scheduler=False))
    r = client.put("/api/v1/libraries/1/metadata/settings", json={"auto": False, "sidecar": True})
    assert r.json() == {"auto": False, "sidecar": True}
    conn = db.connect(lib.db_path)
    assert store.library_settings(conn, 1, True) == {"auto": False, "sidecar": True}
    conn.close()


def test_migration_adds_tables(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"item_links", "item_external", "match_queue"} <= names
    conn.close()
    assert isinstance(conn, sqlite3.Connection)


# ---- issue numbers from file names -------------------------------------------------------


@pytest.mark.parametrize(
    ("rel", "series", "issue", "volume", "year"),
    [
        ("Rangers/Rangers 001 (2020).cbz", "Rangers", "001", None, 2020),
        ("Saga/Saga #12 (of 6) (2019) (Digital).cbz", "Saga", "12", None, 2019),
        ("Batman/Batman v3 015 (2016).cbr", "Batman", "015", "3", 2016),
        ("X-Men 97 001 (2024).cbz", "X-Men 97", "001", None, 2024),
        ("Superman - Man of Steel 019.cbr", "Superman - Man of Steel", "019", None, None),
        ("Hellboy/Hellboy 001.5 (1994).cbz", "Hellboy", "001.5", None, 1994),
    ],
)
def test_comic_file_names_give_issue_numbers(rel, series, issue, volume, year):
    from glossbox.pathhints import hints_from_path

    m = hints_from_path(rel)
    assert (m.series, m.issue, m.volume, m.year) == (series, issue, volume, year)


@pytest.mark.parametrize(
    "rel",
    [
        "Time/1965/Time 1965-03-12.pdf",
        "Wired/2026/03 - Wired 2026-03.pdf",
        "Batman 1989 (1989).cbz",
    ],
)
def test_dates_and_years_are_not_issue_numbers(rel):
    from glossbox.pathhints import hints_from_path

    m = hints_from_path(rel)
    assert m.issue in (None, "03")


def test_existing_items_get_issue_numbers_without_a_reread(tmp_path, monkeypatch):
    s = settings_for(tmp_path)
    Scanner(s).scan_all()
    conn = db.connect(s.db_path)
    conn.execute("UPDATE items SET issue = NULL, meta_version = 2")
    conn.commit()
    conn.close()
    import glossbox.scanner as scanner_mod

    def no_reads(*_a, **_k):
        raise AssertionError("file was read again")

    monkeypatch.setattr(scanner_mod, "read_file", no_reads)
    results = Scanner(s).scan_all()
    assert all(r.unchanged and not r.updated for r in results)
    assert _item(s, "Rangers 002")["issue"] == "002"
