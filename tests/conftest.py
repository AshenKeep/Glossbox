"""Test fixtures: build small sample files of each format on the fly."""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from glossbox.config import LibrarySpec, Settings


def png_bytes(color: str, size=(300, 400)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def make_pdf(path: Path, pages: int = 3, title: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    imgs = [Image.new("RGB", (600, 800), c) for c in ["red", "green", "blue", "white"][:pages]]
    kwargs = {"title": title} if title else {}
    imgs[0].save(path, "PDF", save_all=True, append_images=imgs[1:], **kwargs)
    return path


COMICINFO = b"""<?xml version="1.0"?>
<ComicInfo>
  <Title>The Big One</Title>
  <Series>Space Rangers</Series>
  <Number>7</Number>
  <Year>2024</Year>
  <Month>5</Month>
  <Publisher>Acme</Publisher>
  <Pages><Page Image="1" Type="FrontCover"/></Pages>
</ComicInfo>"""


def make_cbz(path: Path, comicinfo: bytes | None = COMICINFO, pages: int = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for i in range(1, pages + 1):
            zf.writestr(f"page{i}.png", png_bytes("red" if i == 1 else "blue"))
        zf.writestr("page10.png", png_bytes("green"))
        zf.writestr("__MACOSX/._page1.png", b"junk")
        if comicinfo:
            zf.writestr("ComicInfo.xml", comicinfo)
    return path


def make_cbt(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w") as tf:
        for i, color in enumerate(["yellow", "blue"], start=1):
            data = png_bytes(color)
            info = tarfile.TarInfo(f"p{i:02d}.png")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def make_epub(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    container = b"""<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""
    opf = b"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>A Field Guide</dc:title>
    <dc:publisher>Trail Press</dc:publisher>
    <dc:date>2023-09-14</dc:date>
  </metadata>
  <manifest>
    <item id="c" href="images/cover.png" media-type="image/png" properties="cover-image"/>
  </manifest>
</package>"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/images/cover.png", png_bytes("purple"))
    return path


@pytest.fixture
def library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    make_pdf(root / "Wired" / "2026" / "03 - Wired 2026-03.pdf")
    make_pdf(root / "Wired" / "2026" / "Summer - Wired 2026-06.pdf", title="Microsoft Word - x")
    make_cbz(root / "Comics" / "Space Rangers 007.cbz")
    make_cbt(root / "Comics" / "Tarred 01.cbt")
    make_epub(root / "Books" / "guide.epub")
    (root / "@eaDir").mkdir()
    make_pdf(root / "@eaDir" / "thumb.pdf")
    make_pdf(root / ".hidden" / "secret.pdf")
    (root / "notes.txt").write_text("not a magazine")
    (root / "broken.pdf").write_bytes(b"%PDF-1.4 this is not really a pdf")
    return root


@pytest.fixture
def settings(tmp_path: Path, library: Path) -> Settings:
    return Settings(
        config_dir=tmp_path / "config",
        libraries=[LibrarySpec(name="Main", path=library)],
        scan_on_start=False,
        scan_interval_minutes=0,
        cover_width=200,
        log_dir=tmp_path / "logs",
    )


@pytest.fixture(autouse=True)
def _fresh_metadata_pacing():
    """Each metadata source keeps its request pacing on the class; start every
    test with no pauses or history left over from another test."""
    from glossbox.metadata.service import SOURCE_CLASSES

    def reset():
        for cls in SOURCE_CLASSES:
            for pace in [cls.pace, *getattr(cls, "resource_paces", {}).values()]:
                pace.blocked_until = 0.0
                pace.strikes = 0
                pace._history.clear()
            if hasattr(cls, "resource_paces"):
                cls.resource_paces.clear()

    reset()
    yield
    reset()


@pytest.fixture(autouse=True)
def _no_cover_downloads(monkeypatch):
    """Cover comparison downloads search results' covers; tests never go online.
    Tests that need it set covers.remote_hash themselves."""
    from glossbox.metadata import covers

    monkeypatch.setattr(covers, "remote_hash", lambda url: None)


@pytest.fixture(autouse=True)
def _signed_in_as_owner(request, monkeypatch):
    """Most tests are about something other than logins: they run as if the
    owner were signed in (no cookie, no anti-forgery token needed). Tests
    marked `real_auth` go through the real sign-in instead."""
    if request.node.get_closest_marker("real_auth"):
        return
    from glossbox import auth, userpages

    owner = auth.User(id=0, username="owner", role="admin", is_owner=True, via="test")
    monkeypatch.setattr(userpages, "resolve", lambda req, settings: (owner, True))
