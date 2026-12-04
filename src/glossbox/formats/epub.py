"""EPUB reader. An EPUB is a zip with an OPF file describing the book."""

from __future__ import annotations

import io
import posixpath
import zipfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from PIL import Image

from glossbox.formats.base import (
    MAX_COVER_BYTES,
    FormatError,
    ItemMeta,
    clean,
    is_image_name,
    natural_key,
    to_int,
)

NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def read_epub(path: Path) -> ItemMeta:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise FormatError(f"cannot open epub: {exc}") from exc
    with zf:
        try:
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = container.find(".//c:rootfile", NS)
            if rootfile is None:
                raise FormatError("epub container.xml has no rootfile")
            opf_path = rootfile.get("full-path") or ""
            opf = ET.fromstring(zf.read(opf_path))
        except KeyError as exc:
            raise FormatError(f"epub is missing {exc}") from exc
        except (ParseError, DefusedXmlException) as exc:
            raise FormatError(f"epub metadata is not valid XML: {exc}") from exc

        md = opf.find("opf:metadata", NS)

        def dc(tag: str) -> str | None:
            if md is None:
                return None
            node = md.find(f"dc:{tag}", NS)
            return clean(node.text) if node is not None and node.text else None

        meta = ItemMeta(
            title=dc("title"),
            publisher=dc("publisher"),
            summary=dc("description"),
            source="opf",
        )
        date = dc("date")
        if date:
            meta.release_date = date[:10]
            meta.year = to_int(date[:4], 1000, 9999)
            if len(date) >= 7:
                meta.month = to_int(date[5:7], 1, 12)

        # Find the cover: EPUB3 'cover-image' property, then EPUB2 <meta name="cover">.
        base = posixpath.dirname(opf_path)
        manifest = opf.find("opf:manifest", NS)
        items = manifest.findall("opf:item", NS) if manifest is not None else []
        href = None
        for item in items:
            if "cover-image" in (item.get("properties") or "").split():
                href = item.get("href")
                break
        if href is None and md is not None:
            cover_meta = md.find("opf:meta[@name='cover']", NS)
            cover_id = cover_meta.get("content") if cover_meta is not None else None
            for item in items:
                if cover_id and item.get("id") == cover_id:
                    href = item.get("href")
                    break
        names = [i.filename for i in zf.infolist() if not i.is_dir()]
        cover_name = posixpath.normpath(posixpath.join(base, href)) if href else None
        if cover_name not in names:
            images = sorted((n for n in names if is_image_name(n)), key=natural_key)
            cover_name = images[0] if images else None

        if cover_name:
            info = zf.getinfo(cover_name)
            if info.file_size <= MAX_COVER_BYTES:
                try:
                    img = Image.open(io.BytesIO(zf.read(cover_name)))
                    img.load()
                    meta.cover = img.convert("RGB")
                except Exception:  # noqa: BLE001 - a broken cover is not fatal for a book
                    meta.cover = None
        return meta
