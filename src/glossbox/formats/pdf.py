"""PDF reader (most magazines). Uses pypdfium2, the PDF engine from Chromium."""

from __future__ import annotations

import threading
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from glossbox.formats.base import FormatError, ItemMeta, clean, split_list

# PDFium is not thread-safe, and the scanner and the web reader can both use
# it at once. Every PDFium call in Glossbox holds this lock.
PDFIUM_LOCK = threading.RLock()

# Titles that PDF tools write by default and that mean nothing.
_JUNK_TITLES = ("untitled", "microsoft word -", "adobe indesign", "pdf")


def read_pdf(path: Path, cover_width: int) -> ItemMeta:
    with PDFIUM_LOCK:
        return _read_pdf(path, cover_width)


def _read_pdf(path: Path, cover_width: int) -> ItemMeta:
    try:
        doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        raise FormatError(f"cannot open PDF: {exc}") from exc
    try:
        page_count = len(doc)
        if page_count == 0:
            raise FormatError("PDF has no pages")
        info = doc.get_metadata_dict(skip_empty=True)
        title = clean(info.get("Title"))
        if title and title.lower().startswith(_JUNK_TITLES):
            title = None

        page = doc[0]
        try:
            width_pt, _ = page.get_size()
            # Render a bit larger than needed so the downscale looks sharp.
            scale = max(0.1, min(4.0, (cover_width * 1.5) / max(width_pt, 1)))
            bitmap = page.render(scale=scale)
            cover = bitmap.to_pil().convert("RGB")
        finally:
            page.close()

        extra: dict[str, list[str]] = {}
        authors = split_list(info.get("Author"), ";")
        if authors:
            extra["writer"] = authors
        keywords = split_list(info.get("Keywords"), ",;")
        if keywords:
            extra["tag"] = keywords
        return ItemMeta(
            title=title,
            summary=clean(info.get("Subject")),
            page_count=page_count,
            extra=extra,
            cover=cover,
            source="pdf-info" if title or extra else None,
        )
    finally:
        doc.close()


def render_pdf_page(path: Path, index: int, width: int) -> Image.Image:
    """Render one page (0-based) about `width` pixels wide, for the web reader."""
    with PDFIUM_LOCK:
        try:
            doc = pdfium.PdfDocument(str(path))
        except pdfium.PdfiumError as exc:
            raise FormatError(f"cannot open PDF: {exc}") from exc
        try:
            if not 0 <= index < len(doc):
                raise FormatError(f"page {index + 1} is out of range")
            page = doc[index]
            try:
                width_pt, _ = page.get_size()
                scale = max(0.2, min(5.0, width / max(width_pt, 1)))
                return page.render(scale=scale).to_pil().convert("RGB")
            finally:
                page.close()
        finally:
            doc.close()
