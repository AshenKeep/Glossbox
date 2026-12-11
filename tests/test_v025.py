"""v0.2.5: magazine matching (file names with dates, month scoring, words on
the cover, cover comparison), wide folder pictures, comic view examples."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from glossbox import db
from glossbox.app import create_app
from glossbox.config import LibrarySpec, Settings
from glossbox.metadata import covers, covertext, http, magazines
from glossbox.metadata.base import Candidate, Query, certain, rank
from glossbox.metadata.service import Metadata
from glossbox.pathhints import hints_from_path
from glossbox.scanner import Scanner

from .conftest import make_cbz, make_pdf
from .test_v021 import FakeWeb


def text_pdf(path: Path, lines: list[str]) -> Path:
    """A one-page PDF with real text (like a digital magazine)."""
    stream = "BT /F1 24 Tf 72 700 Td " + " ".join(f"({t}) Tj 0 -30 Td" for t in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)
    return path


def scanned_pdf(path: Path, words: str) -> Path:
    """A PDF that is only a picture of a page (like a scan): no text inside."""
    img = Image.new("RGB", (1200, 1600), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=120)
    except TypeError:  # older Pillow
        font = ImageFont.load_default()
    draw.text((100, 200), words, fill="black", font=font)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PDF")
    return path


@pytest.fixture
def mags(tmp_path: Path) -> Settings:
    root = tmp_path / "mags"
    make_pdf(root / "Esquire" / "2012" / "Esquire - 2012-05.pdf", 2)
    text_pdf(
        root / "Popular Science" / "2011" / "Popular Science.pdf", ["POPULAR SCIENCE", "MAY 2011"]
    )
    s = Settings(
        config_dir=tmp_path / "config",
        libraries=[
            LibrarySpec(name="Magazines", path=root, kind="magazine"),
            LibrarySpec(name="Comics", path=tmp_path / "comics", kind="comic"),
        ],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
    )
    make_cbz(tmp_path / "comics" / "DC" / "Batman 001.cbz", comicinfo=None)
    conn = db.connect(s.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, s.libraries)
    conn.close()
    Scanner(s).scan_all()
    return s


def item(s: Settings, like: str) -> dict:
    conn = db.connect(s.db_path)
    try:
        r = conn.execute(
            "SELECT i.*, l.kind AS lib_kind FROM items i JOIN libraries l ON l.id = i.library_id "
            "WHERE rel_path LIKE ?",
            (f"%{like}%",),
        ).fetchone()
        return dict(r) | {"item_id": r["id"]}
    finally:
        conn.close()


# ---- file names ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rel", "series", "issue", "year", "month"),
    [
        ("Esquire/2012/Esquire - 2012-05.pdf", "Esquire", None, 2012, 5),
        ("Time/Time - May 2012.pdf", "Time", None, 2012, 5),
        ("Time/Time Sept. 1999.pdf", "Time", None, 1999, 9),
        ("Time/1999/Time 1999 December.pdf", "Time", None, 1999, 12),
        ("Wired/2026/03 - Wired 2026-03.pdf", "Wired", "03", 2026, 3),
        ("Superman - Man of Steel 019.cbr", "Superman - Man of Steel", "019", None, None),
    ],
)
def test_title_dash_date_names(rel, series, issue, year, month):
    m = hints_from_path(rel)
    assert (m.series, m.issue, m.year, m.month) == (series, issue, year, month)


def test_existing_entries_lose_the_bogus_issue(mags):
    conn = db.connect(mags.db_path)
    conn.execute(
        "UPDATE items SET issue = 'Esquire', meta_version = 4 WHERE rel_path LIKE '%Esquire%'"
    )
    conn.commit()
    conn.close()
    Scanner(mags).scan_all()
    assert item(mags, "Esquire")["issue"] is None


# ---- month scoring ------------------------------------------------------------------------------


def _cand(date: str, label: str = "Esquire", **kw) -> Candidate:
    year, month = int(date[:4]), (int(date[5:7]) if len(date) >= 7 else None)
    return Candidate(
        "internetarchive", date, label, series=label, year=year, month=month, date=date, **kw
    )


def test_a_year_only_record_is_never_certain_for_a_monthly_issue():
    q = Query(series="Esquire", year=2012, month=5, kind="magazine")
    ranked = rank(q, [_cand("2012-01-01")])
    assert ranked[0].score < 70 and certain(ranked) is None


def test_the_right_month_wins_and_is_certain():
    q = Query(series="Esquire", year=2012, month=5, kind="magazine")
    ranked = rank(q, [_cand("2012-01-01"), _cand("2012-04-01"), _cand("2012-05-01")])
    assert ranked[0].date == "2012-05-01" and certain(ranked) is ranked[0]
    assert next(c for c in ranked if c.date == "2012-04-01").score < 60


def test_comics_keep_their_old_scoring():
    q = Query(series="Batman", issue="1", year=2016, month=6, kind="comic")
    c = Candidate("metron", "1", "Batman #1", series="Batman", issue="1", year=2016, month=7)
    assert rank(q, [c])[0].score == 95


# ---- words on the cover -------------------------------------------------------------------------


def test_text_inside_a_pdf_gives_the_date(mags):
    method, text = covertext.read(
        mags.libraries[0].path / "Popular Science/2011/Popular Science.pdf", ocr=False
    )
    assert method == "pdf" and "MAY 2011" in text
    assert covertext.hints(text, 2011) == {"year": 2011, "month": 5}


def test_hints_ignore_other_years_and_find_issue_numbers():
    text = "Subscribe! Back issues from June 2009. THE MAY 2012 ISSUE. Issue 145"
    assert covertext.hints(text, 2012) == {"year": 2012, "month": 5, "issue": "145"}


@pytest.mark.skipif(not covertext.ocr_engine(), reason="RapidOCR is not installed here")
def test_ocr_reads_a_scanned_cover(tmp_path):
    pdf = scanned_pdf(tmp_path / "scan.pdf", "MAY 2012")
    assert covertext.pdf_text(pdf).strip() == ""
    method, text = covertext.read(pdf, ocr=True)
    assert method == "ocr" and "2012" in text
    assert covertext.read(pdf, ocr=False) == ("none", "")


def fake_ocr(tmp_path: Path, monkeypatch, script: str) -> Path:
    """A stand-in OCR worker (a shell script), so the OCR code runs without
    the real engine. Returns where the script can write what it was given."""
    program = tmp_path / "fake-ocr"
    program.write_text("#!/bin/sh\n" + script)
    program.chmod(0o755)
    monkeypatch.setattr(covertext, "ocr_engine", lambda: [str(program)])
    return tmp_path / "args.txt"


def test_ocr_gives_the_worker_the_rendered_cover_and_reads_its_output(tmp_path, monkeypatch):
    args = fake_ocr(tmp_path, monkeypatch, f'echo "$@" > {tmp_path}/args.txt\necho "MAY 2012"\n')
    pdf = scanned_pdf(tmp_path / "scan.pdf", "MAY 2012")
    method, text = covertext.read(pdf, ocr=True)
    assert method == "ocr" and "MAY 2012" in text
    assert args.read_text().split()[-1].endswith(".png")


def test_ocr_engine_is_the_worker_when_its_models_are_there(monkeypatch, tmp_path):
    from glossbox.metadata import ocrworker

    monkeypatch.setattr(ocrworker, "models", lambda: None)
    assert covertext.ocr_engine() is None
    monkeypatch.setattr(ocrworker, "models", lambda: {"Det": tmp_path})
    command = covertext.ocr_engine()
    assert command[1:] == ["-m", "glossbox.metadata.ocrworker"]


def test_ocr_failure_or_missing_engine_is_skipped_not_kept(tmp_path, monkeypatch, caplog):
    fake_ocr(tmp_path, monkeypatch, "echo broken >&2\nexit 1\n")
    pdf = scanned_pdf(tmp_path / "scan.pdf", "MAY 2012")
    assert covertext.read(pdf, ocr=True) == (covertext.SKIPPED, "")
    assert "OCR of scan.pdf failed: broken" in caplog.text
    monkeypatch.setattr(covertext, "ocr_engine", lambda: None)
    monkeypatch.setattr(covertext, "_missing_logged", False)
    caplog.clear()
    assert covertext.read(pdf, ocr=True) == (covertext.SKIPPED, "")
    covertext.read(pdf, ocr=True)
    assert caplog.text.count("are missing, so OCR is skipped") == 1  # once, not per file


def test_a_cover_ocr_finds_no_words_on_is_kept_as_none(tmp_path, monkeypatch):
    fake_ocr(tmp_path, monkeypatch, "exit 0\n")
    pdf = scanned_pdf(tmp_path / "scan.pdf", "MAY 2012")
    assert covertext.read(pdf, ocr=True) == ("none", "")


def test_ocr_killed_says_out_of_memory(tmp_path, monkeypatch, caplog):
    fake_ocr(tmp_path, monkeypatch, "kill -9 $$\n")
    pdf = scanned_pdf(tmp_path / "scan.pdf", "MAY 2012")
    assert covertext.read(pdf, ocr=True) == (covertext.SKIPPED, "")
    assert "most likely out of memory" in caplog.text


def test_a_skipped_cover_is_read_again_next_time(mags, tmp_path, monkeypatch):
    esq = item(mags, "Esquire")
    monkeypatch.setattr(covertext, "ocr_engine", lambda: None)
    assert Metadata(mags).cover_words(esq)[0] == covertext.SKIPPED
    conn = db.connect(mags.db_path)
    assert covertext.cached(conn, esq["id"]) is None  # nothing kept
    conn.close()
    fake_ocr(tmp_path, monkeypatch, 'echo "THE MAY 2012 ISSUE"\n')
    assert Metadata(mags).cover_words(esq)[0] == "ocr"


def test_ocr_log_says_how_long_and_what_it_found(mags, tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO", logger="glossbox.metadata")
    fake_ocr(tmp_path, monkeypatch, 'echo "THE MAY 2012 ISSUE"\n')
    esq = item(mags, "Esquire")
    assert covertext.pdf_text(mags.libraries[0].path / esq["rel_path"]).strip() == ""
    assert Metadata(mags).cover_words(esq)[0] == "ocr"
    assert "Read the cover of Esquire/2012/Esquire - 2012-05.pdf with OCR in " in caplog.text
    assert "s: found 2012-05" in caplog.text


def test_start_up_warns_when_ocr_is_missing(mags, tmp_path, monkeypatch, caplog):
    from glossbox import cli

    monkeypatch.setattr(covertext, "ocr_engine", lambda: None)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    cli.cmd_serve(mags, None)
    assert "are missing, so OCR is skipped" in caplog.text


def test_matcher_uses_the_cover_words_and_keeps_them(mags, monkeypatch):
    pop = item(mags, "Popular Science")
    assert pop["month"] is None  # the file name has no month
    ia = {
        "response": {
            "docs": [
                {
                    "identifier": "ps-2011-04",
                    "title": "Popular Science 2011-04",
                    "date": "2011-04-01",
                },
                {
                    "identifier": "ps-2011-05",
                    "title": "Popular Science 2011-05",
                    "date": "2011-05-01",
                },
            ]
        }
    }
    meta = {
        "metadata": {
            "title": "Popular Science 2011-05",
            "date": "2011-05-01",
            "publisher": "Bonnier",
        }
    }
    fake = FakeWeb([("archive.org/advancedsearch.php", ia), ("archive.org/metadata/", meta)])
    monkeypatch.setattr(magazines, "get_json", fake)
    monkeypatch.setattr(http.Pace, "wait", lambda self: None)
    md = Metadata(mags)
    assert md.process(pop) == "matched"
    assert item(mags, "Popular Science")["publisher"] == "Bonnier"
    conn = db.connect(mags.db_path)
    assert covertext.cached(conn, pop["id"])[0] == "pdf"
    conn.close()


# ---- cover comparison ---------------------------------------------------------------------------


def test_cover_comparison_moves_scores(mags, monkeypatch):
    pb = item(mags, "Esquire")
    own = covers.file_hash(Metadata(mags).cover_path(pb))
    assert own is not None
    monkeypatch.setattr(
        covers, "remote_hash", lambda url: own if "same" in url else own ^ ((1 << 40) - 1)
    )
    q = Query(series="Esquire", year=2012, month=5, kind="magazine")
    same = _cand("2012-05-01", cover_url="https://x.test/same.jpg")
    other = _cand("2012-05-02", cover_url="https://x.test/other.jpg")
    other.source_id = "other"
    ranked = rank(q, [other, same])
    assert certain(ranked) is None  # two May issues: a tie
    covers.compare(Metadata(mags).cover_path(pb), ranked)
    ranked = rank(q, ranked)
    assert ranked[0] is same and "same cover" in same.note and "different cover" in other.note
    assert certain(ranked) is same


def test_dhash_tells_pictures_apart():
    import random

    def noise(seed):
        rnd = random.Random(seed)
        img = Image.new("L", (30, 45))
        img.putdata([rnd.randrange(256) for _ in range(30 * 45)])
        return img.resize((300, 450), Image.Resampling.NEAREST).convert("RGB")

    a, c = noise(1), noise(2)
    b = a.resize((200, 300))  # the same cover at another size
    assert covers.distance(covers.dhash(a), covers.dhash(b)) <= covers.SAME
    assert covers.distance(covers.dhash(a), covers.dhash(c)) >= covers.DIFFERENT


# ---- folder pictures ----------------------------------------------------------------------------


def test_a_wide_logo_is_shown_whole_on_a_card(mags):
    logo = Image.new("RGB", (1000, 300), (230, 30, 40))
    ImageDraw.Draw(logo).rectangle((150, 90, 850, 210), fill="white")
    buf = io.BytesIO()
    logo.save(buf, "PNG")
    conn = db.connect(mags.db_path)
    lib = conn.execute("SELECT id FROM libraries WHERE name = 'Magazines'").fetchone()["id"]
    conn.close()
    with TestClient(create_app(mags)) as client:
        client.post(
            f"/api/v1/libraries/{lib}/folder-art/upload",
            params={"path": "Esquire"},
            content=buf.getvalue(),
        )
        pic = Image.open(
            io.BytesIO(client.get(f"/library/{lib}/folder-art", params={"path": "Esquire"}).content)
        )
    assert pic.size == (600, 900)
    assert pic.getpixel((10, 10)) == pytest.approx((230, 30, 40), abs=8)  # the logo's own red
    assert pic.getpixel((300, 450))[1] > 200  # the white bar is there, not cropped away


def test_cover_shaped_pictures_are_untouched(tmp_path):
    from glossbox import art

    src = tmp_path / "c.jpg"
    Image.new("RGB", (400, 600), "blue").save(src)
    assert art.portrait_card(src, tmp_path / "cache") == src


# ---- comic examples ------------------------------------------------------------------------


def test_comic_libraries_use_comic_examples(mags):
    with TestClient(create_app(mags)) as client:
        page = client.get("/admin/libraries").text
    assert "DC Comics → Batman → each issue" in page
    assert "Time → 2020 → each issue" in page  # the magazine library keeps Time


def test_migration_v7(tmp_path):
    conn = db.connect(tmp_path / "x.db")
    db.migrate(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'item_text'").fetchone()
    conn.close()
    assert json.dumps({}) == "{}"


# ---- container limits ---------------------------------------------------------------------------


def test_container_limits_from_cgroup_v2(tmp_path):
    from glossbox import resources

    (tmp_path / "memory.max").write_text("1610612736\n")  # 1.5 GB
    (tmp_path / "cpu.max").write_text("200000 100000\n")
    assert resources.memory_limit(tmp_path) == 1610612736
    assert resources.cpu_limit(tmp_path) == 2
    text, warning = resources.summary(ocr=True, root=tmp_path)
    assert text == "memory limit 1.5 GB, CPU limit 2"
    assert "2 GB is recommended" in warning
    assert resources.summary(ocr=False, root=tmp_path)[1] is None
    (tmp_path / "memory.max").write_text("536870912\n")  # 512 MB
    assert "below the 1 GB minimum" in resources.summary(ocr=False, root=tmp_path)[1]


def test_no_container_limits(tmp_path):
    from glossbox import resources

    (tmp_path / "memory.max").write_text("max\n")
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert resources.summary(ocr=True, root=tmp_path) == ("no memory limit, no CPU limit", None)
    v1 = tmp_path / "v1"
    (v1 / "memory").mkdir(parents=True)
    (v1 / "memory" / "memory.limit_in_bytes").write_text("9223372036854771712\n")
    assert resources.memory_limit(v1) is None


# ---- 0.2.6: search names from folders ----------------------------------------------------------


@pytest.mark.parametrize(
    ("folder", "series", "year", "volume"),
    [
        ("01 Smallville - Season 11 01-69 (2012-2013)", "Smallville - Season 11", 2012, None),
        ("(2023-2024) Captain Marvel Vol 11", "Captain Marvel", 2023, "11"),
        ("Lucifer (2000)", "Lucifer", 2000, None),
        ("Superwoman (2016-)", "Superwoman", 2016, None),
        ("Deadpool v1 01-69 (1997-2002)", "Deadpool", 1997, "1"),
        ("Spider-Man 2099 (1992-1996)", "Spider-Man 2099", 1992, None),
        ("100 Bullets", "100 Bullets", None, None),
        ("52", "52", None, None),
        ("2000 AD", "2000 AD", None, None),
        ("01. Batman", "Batman", None, None),
    ],
)
def test_folder_names_give_clean_search_names(folder, series, year, volume):
    from glossbox.pathhints import folder_info

    assert folder_info(folder) == (series, year, volume)


def test_folder_year_and_volume_fill_gaps_only():
    m = hints_from_path("DC Comics/Lucifer/Lucifer (2000)/Lucifer 01.cbz")
    assert (m.series, m.issue, m.year) == ("Lucifer", "01", 2000)
    m = hints_from_path(
        "Marvel/Captain Marvel/(2023-2024) Captain Marvel Vol 11/Captain Marvel 001 (2024).cbz"
    )
    assert (m.series, m.issue, m.volume, m.year) == ("Captain Marvel", "001", "11", 2024)


def test_name_hash_number_dash_subtitle_is_a_comic_issue():
    m = hints_from_path("DC Comics/Watchmen/Before Watchmen/Before Watchmen #1 - Minutemen.cbz")
    assert (m.series, m.issue) == ("Before Watchmen", "1")
    m = hints_from_path("Wired/2026/No. 3 - Wired.pdf")
    assert m.issue == "No. 3"


def test_existing_entries_get_the_clean_folder_name(tmp_path):
    root = tmp_path / "comics"
    make_cbz(root / "DC" / "Lucifer (2000)" / "Lucifer 01.cbz", comicinfo=None)
    s = Settings(
        config_dir=tmp_path / "config",
        libraries=[LibrarySpec(name="Comics", path=root, kind="comic")],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
    )
    conn = db.connect(s.db_path)
    db.migrate(conn)
    db.sync_libraries(conn, s.libraries)
    conn.close()
    Scanner(s).scan_all()
    conn = db.connect(s.db_path)
    conn.execute("UPDATE items SET series = 'Lucifer (2000)', year = NULL, meta_version = 5")
    conn.commit()
    conn.close()
    Scanner(s).scan_all()  # unchanged file: fixed from its name alone
    got = item(s, "Lucifer 01")
    assert (got["series"], got["year"]) == ("Lucifer", 2000)
