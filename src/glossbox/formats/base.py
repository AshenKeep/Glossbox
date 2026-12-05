"""Shared types for format readers.

Every reader is read-only in this version: it opens a file, pulls out
metadata and a cover image, and never writes anything back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from PIL import Image

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"}

# Never pull more than this into memory for a single cover image.
MAX_COVER_BYTES = 64 * 1024 * 1024


class FormatError(Exception):
    """The file could not be read (damaged, encrypted, unsupported...)."""


@dataclass
class ItemMeta:
    title: str | None = None
    series: str | None = None
    issue: str | None = None
    volume: str | None = None
    year: int | None = None
    month: int | None = None
    release_date: str | None = None
    publisher: str | None = None
    summary: str | None = None
    page_count: int | None = None
    imprint: str | None = None
    age_rating: str | None = None
    language: str | None = None
    book_format: str | None = None  # ComicInfo <Format>: TPB, One-Shot, Annual...
    # Fields that can hold several values: writer, penciller, genre, tag,
    # story_arc, character... (see MULTI_FIELDS).
    extra: dict[str, list[str]] = field(default_factory=dict)
    cover: Image.Image | None = field(default=None, repr=False)
    source: str | None = None  # where the metadata came from, e.g. "comicinfo"
    warning: str | None = None  # read OK, but something is worth knowing (e.g. partly damaged)
    format: str | None = None  # format detected from the contents (cbz, cbr, pdf...)


def natural_key(name: str) -> list[object]:
    """Sort key so 'page2' comes before 'page10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def is_image_name(name: str) -> bool:
    lowered = name.lower()
    base = lowered.rsplit("/", 1)[-1]
    if base.startswith(".") or "__macosx/" in lowered:
        return False
    return any(lowered.endswith(ext) for ext in IMAGE_EXTENSIONS)


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


def to_int(value: str | None, lo: int | None = None, hi: int | None = None) -> int | None:
    if value is None:
        return None
    try:
        number = int(str(value).strip())
    except ValueError:
        return None
    if lo is not None and number < lo:
        return None
    if hi is not None and number > hi:
        return None
    return number


# ComicInfo tags that hold comma-separated lists, and where they are stored.
COMICINFO_LISTS = {
    "Writer": "writer",
    "Penciller": "penciller",
    "Inker": "inker",
    "Colorist": "colorist",
    "Letterer": "letterer",
    "CoverArtist": "cover_artist",
    "Editor": "editor",
    "Genre": "genre",
    "Tags": "tag",
    "StoryArc": "story_arc",
    "Characters": "character",
    "Teams": "team",
    "Locations": "location",
}
MULTI_FIELDS = tuple(COMICINFO_LISTS.values())


def split_list(value: str | None, separators: str = ",") -> list[str]:
    """'Stan Lee, Jack Kirby' -> ['Stan Lee', 'Jack Kirby'], without duplicates."""
    if not value:
        return []
    out: list[str] = []
    for part in re.split("[" + re.escape(separators) + "]", value):
        part = clean(part)
        if part and part.lower() not in (p.lower() for p in out):
            out.append(part[:200])
    return out[:200]


def parse_comicinfo(data: bytes) -> tuple[ItemMeta, int | None]:
    """Parse a ComicInfo.xml. Returns metadata and the front-cover page index."""
    try:
        root = ET.fromstring(data)
    except (ParseError, DefusedXmlException):
        return ItemMeta(), None

    def text(tag: str) -> str | None:
        node = root.find(tag)
        return clean(node.text) if node is not None and node.text else None

    meta = ItemMeta(
        title=text("Title"),
        series=text("Series"),
        issue=text("Number"),
        volume=text("Volume"),
        year=to_int(text("Year"), 1000, 9999),
        month=to_int(text("Month"), 1, 12),
        publisher=text("Publisher"),
        summary=text("Summary"),
        page_count=to_int(text("PageCount"), 1),
        imprint=text("Imprint"),
        age_rating=text("AgeRating") if text("AgeRating") not in ("Unknown",) else None,
        language=text("LanguageISO"),
        book_format=text("Format"),
        source="comicinfo",
    )
    for tag, name in COMICINFO_LISTS.items():
        values = split_list(text(tag))
        if values:
            meta.extra[name] = values
    day = to_int(text("Day"), 1, 31)
    if meta.year and meta.month:
        meta.release_date = f"{meta.year:04d}-{meta.month:02d}" + (f"-{day:02d}" if day else "")

    cover_index = None
    pages = root.find("Pages")
    if pages is not None:
        for page in pages.findall("Page"):
            if (page.get("Type") or "").lower() == "frontcover":
                cover_index = to_int(page.get("Image"), 0)
                break
    return meta, cover_index
