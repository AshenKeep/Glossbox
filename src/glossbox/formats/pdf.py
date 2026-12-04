"""PDF reader (most magazines). Uses pypdfium2, the PDF engine from Chromium."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium

from glossbox.formats.base import FormatError, ItemMeta, clean

# Titles that PDF tools write by default and that mean nothing.
_JUNK_TITLES = ("untitled", "microsoft word -", "adobe indesign", "pdf")


def read_pdf(path: Path, cover_width: int) -> ItemMeta:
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

        return ItemMeta(
            title=title,
            summary=clean(info.get("Subject")),
            page_count=page_count,
            cover=cover,
            source="pdf-info" if title else None,
        )
    finally:
        doc.close()
