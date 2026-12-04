from pathlib import Path

import pytest

from glossbox.formats import FormatError, read_file
from tests.conftest import make_cbt, make_cbz, make_epub, make_pdf


def test_pdf_pages_and_cover(tmp_path: Path):
    meta = read_file(make_pdf(tmp_path / "a.pdf", pages=3, title="Real Title"), 200)
    assert meta.page_count == 3
    assert meta.title == "Real Title"
    assert meta.cover is not None
    # page 1 is red
    r, g, b = meta.cover.getpixel((10, 10))
    assert r > 200 and g < 60 and b < 60


def test_pdf_junk_title_ignored(tmp_path: Path):
    meta = read_file(make_pdf(tmp_path / "a.pdf", title="Microsoft Word - draft.docx"), 200)
    assert meta.title is None


def test_broken_pdf_raises(tmp_path: Path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"%PDF-1.4 garbage")
    with pytest.raises(FormatError):
        read_file(p, 200)


def test_cbz_comicinfo_and_front_cover(tmp_path: Path):
    meta = read_file(make_cbz(tmp_path / "c.cbz"), 200)
    assert meta.series == "Space Rangers"
    assert meta.issue == "7"
    assert meta.year == 2024 and meta.month == 5
    assert meta.release_date == "2024-05"
    assert meta.source == "comicinfo"
    assert meta.page_count == 4  # page1..3 + page10, __MACOSX junk ignored
    # FrontCover is Image="1" -> second image in natural order (page2, blue)
    r, g, b = meta.cover.getpixel((5, 5))
    assert b > 200 and r < 60


def test_cbz_without_comicinfo_uses_first_image_naturally_sorted(tmp_path: Path):
    meta = read_file(make_cbz(tmp_path / "c.cbz", comicinfo=None), 200)
    r, g, b = meta.cover.getpixel((5, 5))
    assert r > 200 and b < 60  # page1 (red), not page10 (green)


def test_cbz_with_no_images_raises(tmp_path: Path):
    import zipfile

    p = tmp_path / "empty.cbz"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("readme.txt", "hi")
    with pytest.raises(FormatError):
        read_file(p, 200)


def test_cbt_via_libarchive(tmp_path: Path):
    meta = read_file(make_cbt(tmp_path / "t.cbt"), 200)
    assert meta.page_count == 2
    r, g, b = meta.cover.getpixel((5, 5))
    assert r > 200 and g > 200 and b < 60  # yellow


def test_epub_opf_and_cover(tmp_path: Path):
    meta = read_file(make_epub(tmp_path / "b.epub"), 200)
    assert meta.title == "A Field Guide"
    assert meta.publisher == "Trail Press"
    assert meta.year == 2023 and meta.month == 9
    assert meta.cover is not None


def test_cbr_that_is_not_a_rar_raises(tmp_path: Path):
    p = tmp_path / "fake.cbr"
    p.write_bytes(b"not a rar at all")
    with pytest.raises(FormatError):
        read_file(p, 200)


def test_hostile_comicinfo_is_ignored_not_fatal(tmp_path: Path):
    bomb = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<ComicInfo><Series>&lol2;</Series></ComicInfo>"""
    meta = read_file(make_cbz(tmp_path / "x.cbz", comicinfo=bomb), 200)
    assert meta.series is None  # entity declarations are refused, file still indexed
    assert meta.cover is not None
