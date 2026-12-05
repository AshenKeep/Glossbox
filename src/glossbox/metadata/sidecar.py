"""Optional ComicInfo-style .xml file next to each comic or magazine.

For a file "Saga 001.cbz" the sidecar is "Saga 001.xml" in the same folder.
It uses the ComicInfo layout (the format most comic apps read), so the
details survive a lost database and other tools can pick them up. Glossbox
also reads these files when it scans. Nothing inside the comic itself is
changed.
"""

from __future__ import annotations

import logging
import os
import tempfile
import xml.etree.ElementTree as ET  # noqa: S405 - only used to WRITE xml we build
from pathlib import Path

log = logging.getLogger("glossbox.metadata")

MARK = "Written by Glossbox"

# Glossbox list fields -> ComicInfo elements.
LIST_ELEMENTS = (
    ("writer", "Writer"),
    ("penciller", "Penciller"),
    ("inker", "Inker"),
    ("colorist", "Colorist"),
    ("letterer", "Letterer"),
    ("cover_artist", "CoverArtist"),
    ("editor", "Editor"),
    ("genre", "Genre"),
    ("tag", "Tags"),
    ("character", "Characters"),
    ("team", "Teams"),
    ("location", "Locations"),
    ("story_arc", "StoryArc"),
)


def sidecar_path(file_path: Path) -> Path:
    return file_path.with_suffix(".xml")


def build(item: dict, meta: dict[str, list[str]], links: list[dict]) -> bytes:
    root = ET.Element("ComicInfo")
    root.set("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance")
    root.set("xmlns:xsd", "http://www.w3.org/2001/XMLSchema")

    def add(tag: str, value) -> None:
        if value not in (None, ""):
            ET.SubElement(root, tag).text = str(value)

    add("Title", item.get("title"))
    add("Series", item.get("series"))
    add("Number", item.get("issue"))
    add("Volume", item.get("volume"))
    add("Summary", item.get("summary"))
    release = str(item.get("release_date") or "")
    add("Year", item.get("year"))
    add("Month", item.get("month"))
    if len(release) >= 10 and release[8:10].isdigit():
        add("Day", int(release[8:10]))
    for field, tag in LIST_ELEMENTS:
        values = meta.get(field) or []
        if values:
            add(tag, ", ".join(values))
    add("Publisher", item.get("publisher"))
    add("Imprint", item.get("imprint"))
    add("Format", item.get("book_format"))
    add("PageCount", item.get("page_count"))
    add("LanguageISO", item.get("language"))
    add("AgeRating", item.get("age_rating"))
    urls = [link["url"] for link in links if link.get("url")]
    if urls:
        add("Web", " ".join(urls))
    ids = ", ".join(f"{link['source']}:{link['source_id']}" for link in links)
    add("Notes", f"{MARK}. Sources: {ids}" if ids else MARK)
    ET.indent(root)
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="utf-8")


def write(file_path: Path, item: dict, meta: dict[str, list[str]], links: list[dict]) -> str | None:
    """Write the sidecar atomically. Returns an error message, or None if it worked."""
    target = sidecar_path(file_path)
    if target.exists() and not is_ours(target):
        return f"{target.name} already exists and wasn't written by Glossbox; left it alone"
    data = build(item, meta, links)
    try:
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".glossbox-", suffix=".xml")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, target)
    except OSError as exc:
        try:
            os.unlink(tmp)  # type: ignore[possibly-undefined]
        except (OSError, NameError):
            pass
        reason = "the library folder is mounted read-only" if exc.errno == 30 else exc.strerror
        log.warning("Could not write %s: %s", target, reason)
        return f"could not write {target.name}: {reason}"
    return None


def is_ours(path: Path) -> bool:
    try:
        return MARK.encode() in path.read_bytes()[:20000]
    except OSError:
        return False


def remove(file_path: Path) -> None:
    """Delete a sidecar, but only one Glossbox wrote."""
    target = sidecar_path(file_path)
    if target.exists() and is_ours(target):
        try:
            target.unlink()
        except OSError as exc:
            log.warning("Could not remove %s: %s", target, exc.strerror)
