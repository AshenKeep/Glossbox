"""v0.1.9: more metadata, more sort options, Publishers and Years views,
filters, and per-library sort and filter choices."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from glossbox import browse, db
from glossbox import scanner as scanner_mod
from glossbox.app import create_app
from glossbox.config import LibrarySpec, Settings
from glossbox.scanner import Scanner

from .conftest import make_cbz


def ci(series, number, year, *, publisher="", volume="", pages=0, **lists) -> bytes:
    tags = {
        "Writer": lists.get("writer", ""),
        "Penciller": lists.get("penciller", ""),
        "CoverArtist": lists.get("cover", ""),
        "Genre": lists.get("genre", ""),
        "Tags": lists.get("tags", ""),
        "StoryArc": lists.get("arc", ""),
        "Characters": lists.get("characters", ""),
    }
    body = "".join(f"<{k}>{v}</{k}>" for k, v in tags.items() if v)
    extra = f"<Publisher>{publisher}</Publisher>" if publisher else ""
    extra += f"<Volume>{volume}</Volume>" if volume else ""
    extra += f"<PageCount>{pages}</PageCount>" if pages else ""
    return (
        f"<ComicInfo><Series>{series}</Series><Number>{number}</Number><Year>{year}</Year>"
        f"<Month>1</Month>{extra}{body}<Format>Series</Format><AgeRating>Teen</AgeRating>"
        f"<LanguageISO>en</LanguageISO><Imprint>Max</Imprint></ComicInfo>"
    ).encode()


@pytest.fixture
def libs(tmp_path: Path) -> Settings:
    comics = tmp_path / "comics"
    make_cbz(
        comics / "Thanos" / "Thanos 001.cbz",
        ci(
            "Thanos",
            1,
            2003,
            publisher="Marvel",
            volume="2003",
            pages=30,
            writer="Jim Starlin",
            penciller="Jim Starlin, Al Milgrom",
            genre="Superhero, Cosmic",
            tags="Infinity",
            arc="Epiphany",
            characters="Thanos, Galactus",
        ),
    )
    make_cbz(
        comics / "Thanos" / "Thanos 002.cbz",
        ci(
            "Thanos",
            2,
            2004,
            publisher="Marvel",
            volume="2003",
            pages=22,
            writer="Jim Starlin",
            cover="Al Milgrom",
            genre="Superhero",
            characters="Thanos",
        ),
    )
    make_cbz(
        comics / "Thanos" / "Thanos v2 001.cbz",
        ci(
            "Thanos",
            1,
            2016,
            publisher="Marvel",
            volume="2016",
            pages=40,
            writer="Jeff Lemire",
            genre="Superhero",
        ),
    )
    make_cbz(
        comics / "Saga" / "Saga 001.cbz",
        ci("Saga", 1, 2012, publisher="Image", pages=44, writer="Brian K. Vaughan", genre="Sci-Fi"),
    )
    make_cbz(comics / "Loose" / "Loose 001.cbz", comicinfo=None)

    mags = tmp_path / "mags"
    pdf = mags / "Time" / "2020" / "01 - Time 2020-01.pdf"
    pdf.parent.mkdir(parents=True)
    Image.new("RGB", (600, 800), "red").save(
        pdf, "PDF", title="Time January", author="Time Staff", keywords="news, politics"
    )
    settings = Settings(
        config_dir=tmp_path / "config",
        libraries=[
            LibrarySpec(name="Comics", path=comics, kind="comic"),
            LibrarySpec(name="Magazines", path=mags, kind="magazine"),
        ],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
    )
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, settings.libraries)
    conn.close()
    Scanner(settings).scan_all()
    return settings


def q(settings: Settings, sql: str, *args):
    conn = sqlite3.connect(settings.db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def lib_id(settings: Settings, name: str) -> int:
    return q(settings, "SELECT id FROM libraries WHERE name = ?", name)[0][0]


def item_id(settings: Settings, rel: str) -> int:
    return q(settings, "SELECT id FROM items WHERE rel_path = ?", rel)[0][0]


def grid(html: str) -> str:
    return html.split("<div class=grid>", 1)[1] if "<div class=grid>" in html else ""


# ---- metadata -------------------------------------------------------------------------


def test_comicinfo_lists_and_fields_are_stored(libs: Settings):
    thanos = item_id(libs, "Thanos/Thanos 001.cbz")
    meta = dict(
        q(
            libs,
            "SELECT field, group_concat(value, '|') FROM item_meta WHERE item_id = ? "
            "GROUP BY field",
            thanos,
        )
    )
    assert meta["writer"] == "Jim Starlin"
    assert set(meta["penciller"].split("|")) == {"Jim Starlin", "Al Milgrom"}
    assert set(meta["genre"].split("|")) == {"Superhero", "Cosmic"}
    assert meta["story_arc"] == "Epiphany"
    assert set(meta["character"].split("|")) == {"Thanos", "Galactus"}
    row = q(
        libs,
        "SELECT imprint, age_rating, language, book_format, meta_version FROM items WHERE id = ?",
        thanos,
    )[0]
    assert row == ("Max", "Teen", "en", "Series", scanner_mod.META_VERSION)


def test_pdf_author_and_keywords(libs: Settings):
    pdf = item_id(libs, "Time/2020/01 - Time 2020-01.pdf")
    meta = q(
        libs, "SELECT field, value FROM item_meta WHERE item_id = ? ORDER BY field, value", pdf
    )
    assert ("writer", "Time Staff") in meta
    assert ("tag", "news") in meta and ("tag", "politics") in meta


def test_old_entries_are_re_read_once(libs: Settings):
    thanos = item_id(libs, "Thanos/Thanos 001.cbz")
    conn = sqlite3.connect(libs.db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("UPDATE items SET meta_version = 1")
    conn.execute("DELETE FROM item_meta")
    conn.commit()
    conn.close()
    results = Scanner(libs).scan_all()
    comics = next(r for r in results if r.library == "Comics")
    assert comics.updated == 4  # the four with ComicInfo; "Loose" has none
    assert q(libs, "SELECT COUNT(*) FROM item_meta WHERE item_id = ?", thanos)[0][0] > 0
    again = next(r for r in Scanner(libs).scan_all() if r.library == "Comics")
    assert again.updated == 0 and again.unchanged == 5


def test_panel_shows_metadata_with_filter_links(libs: Settings):
    thanos = item_id(libs, "Thanos/Thanos 001.cbz")
    with TestClient(create_app(libs)) as client:
        panel = client.get(f"/item/{thanos}/panel").text
        for text in ("Jim Starlin", "Al Milgrom", "Epiphany", "Galactus", "Teen", "Max"):
            assert text in panel
        assert "f_writer=Jim+Starlin" in panel
        assert "f_artist=Al+Milgrom" in panel
        assert "f_character=Galactus" in panel
        assert "f_publisher=Marvel" in panel
        assert "f_year=2003" in panel


# ---- filters --------------------------------------------------------------------------


def test_filters_narrow_every_view(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:

        def issues(**params):
            html = client.get(f"/library/{comics}", params={"view": "issues", **params}).text
            return grid(html).count("data-item=")

        assert issues() == 5
        assert issues(f_publisher="Marvel") == 3
        assert issues(f_publisher="marvel") == 3  # case doesn't matter
        assert issues(f_writer="Jim Starlin") == 2
        assert issues(f_artist="Al Milgrom") == 2  # penciller on #1, cover on #2
        assert issues(f_genre="Superhero", f_year="2016") == 1
        assert issues(f_character="Galactus") == 1
        assert issues(f_status="ok") == 5
        assert issues(f_status="unreadable") == 0
        assert issues(f_publisher="-") == 1  # no publisher
        page = client.get(
            f"/library/{comics}", params={"view": "issues", "f_writer": "Jim Starlin"}
        ).text
        assert "class=chip" in page and "Writer: <b>Jim Starlin</b>" in page
        # filters are kept while browsing folders
        root = client.get(
            f"/library/{comics}", params={"view": "folders", "f_genre": "Sci-Fi"}
        ).text
        assert ">Saga<" in grid(root) and ">Thanos<" not in grid(root)
        assert "f_genre=Sci-Fi" in grid(root)


def test_filter_not_offered_is_ignored(libs: Settings):
    mags = lib_id(libs, "Magazines")
    with TestClient(create_app(libs)) as client:
        page = client.get(
            f"/library/{mags}", params={"view": "issues", "f_character": "Nobody"}
        ).text
        assert grid(page).count("data-item=") == 1  # character filter isn't on for magazines
        assert "f_character" not in page.split("<div class=grid>")[0]
        tagged = client.get(f"/library/{mags}", params={"view": "issues", "f_tag": "politics"}).text
        assert grid(tagged).count("data-item=") == 1
        assert "Tag: <b>politics</b>" in tagged


def test_filter_bar_lists_values_with_counts(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:
        page = client.get(f"/library/{comics}", params={"view": "issues"}).text
        assert "name='f_publisher'" in page and "Marvel (3)" in page
        assert "name='f_writer'" in page and "Jim Starlin (2)" in page
        assert "name='f_status'" not in page  # everything reads fine: nothing to pick


# ---- views ----------------------------------------------------------------------------


def test_publishers_view(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:
        top = grid(client.get(f"/library/{comics}", params={"view": "publishers"}).text)
        assert ">Marvel<" in top and ">Image<" in top and ">No publisher<" in top
        marvel = client.get(
            f"/library/{comics}", params={"view": "publishers", "f_publisher": "Marvel"}
        ).text
        assert ">Marvel</h1>" in marvel
        assert ">Thanos<" in grid(marvel) and "Saga" not in grid(marvel)
        assert "f_publisher=Marvel" in grid(marvel)  # the title page stays within Marvel


def test_years_view(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:
        top = client.get(f"/library/{comics}", params={"view": "years"}).text
        assert ">2016<" in grid(top) and ">2003<" in grid(top)
        assert grid(top).index(">2016<") < grid(top).index(">2003<")  # newest first
        y = client.get(f"/library/{comics}", params={"view": "years", "f_year": "2003"}).text
        assert grid(y).count("data-item=") == 1 and ">2003</h1>" in y


# ---- sorts ----------------------------------------------------------------------------


def _order(html: str, *names: str) -> list[int]:
    g = grid(html)
    return [g.index(n) for n in names]


def test_new_sorts(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:

        def page(sort):
            return client.get(
                f"/library/{comics}", params={"view": "folders", "path": "Thanos", "sort": sort}
            ).text

        a, b, c = _order(page("volume"), "Thanos 001", "Thanos 002", "Thanos v2 001")
        assert a < b < c
        a, b, c = _order(page("pages"), "Thanos v2 001", "Thanos 001", "Thanos 002")
        assert a < b < c
        issues = client.get(
            f"/library/{comics}", params={"view": "issues", "sort": "publisher"}
        ).text
        # Image (Saga) comes before Marvel (Thanos); no publisher (Loose) goes last.
        g = grid(issues)
        assert g.index("Saga") < g.index("Thanos") < g.index("Loose")


def test_numbers_repeating_across_volumes_fall_back_to_release(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:
        page = client.get(f"/library/{comics}", params={"view": "folders", "path": "Thanos"}).text
        # Two issue #1s (2003 and 2016 volumes): issue number isn't a clear order.
        assert "selected>Release date, oldest first" in page


# ---- admin choices --------------------------------------------------------------------


def test_admin_picks_sorts_and_filters(libs: Settings):
    comics = lib_id(libs, "Comics")
    with TestClient(create_app(libs)) as client:
        r = client.put(
            f"/api/v1/libraries/{comics}/views",
            json={
                "enabled": ["folders", "issues"],
                "default": "folders",
                "sorts": ["released", "name", "number"],
                "filters": ["publisher"],
            },
        )
        assert r.status_code == 200
        assert r.json()["sorts"] == ["number", "released", "name"]
        assert r.json()["filters"] == ["publisher"]
        page = client.get(f"/library/{comics}", params={"view": "issues"}).text
        assert ">Page count, most first<" not in page and ">Release date, newest first<" in page
        assert "name='f_writer'" not in page and "name='f_publisher'" in page
        ignored = client.get(
            f"/library/{comics}", params={"view": "issues", "f_writer": "Jim Starlin"}
        ).text
        assert grid(ignored).count("data-item=") == 5
        bad = client.put(
            f"/api/v1/libraries/{comics}/views",
            json={
                "enabled": ["folders"],
                "default": "folders",
                "sorts": [],
            },
        )
        assert bad.status_code == 400
        admin = client.get("/admin/libraries").text
        assert "Sort options and filters" in admin and "no data yet" in admin


def test_magazine_libraries_default_to_fewer_filters(libs: Settings):
    assert browse.default_config("magazine")["filters"] == [
        "publisher",
        "year",
        "tag",
        "writer",
        "status",
    ]
    assert browse.default_config("comic")["filters"] == list(browse.FILTERS)
