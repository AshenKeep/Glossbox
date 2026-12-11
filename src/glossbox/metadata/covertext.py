"""Words on a magazine's cover, to fill in a missing date or issue number.

1. Text inside the PDF: digital magazines usually have real text on the cover
   and first pages ("MAY 2012", "Issue 145"). Read directly, fast.
2. OCR, only when the file has no text (a scan): the first page is rendered
   and read with RapidOCR (PaddleOCR's PP-OCR models on onnxruntime, see
   ocrworker.py), in a separate short-lived process, when it is installed (the
   image has it) and GLOSSBOX_METADATA_OCR is on. Nothing is downloaded at run
   time: the models come inside the package. Stylised covers don't always read
   cleanly, so what OCR finds is a hint for the search, never saved as the
   issue's date.

Results are kept in the item_text table, so each file is read once. When OCR
was wanted but couldn't run (not installed, failed, killed), nothing is kept,
so the file is read again next time instead of being stuck as "no text".
"""

from __future__ import annotations

import logging
import re
import sqlite3
import subprocess  # noqa: S404 - runs Python's own OCR worker with fixed arguments
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium

from glossbox.formats.pdf import PDFIUM_LOCK, render_pdf_page
from glossbox.metadata import ocrworker
from glossbox.pathhints import _DATE, month_year

log = logging.getLogger("glossbox.metadata")

PAGES = 2  # cover and the page after it (contents pages often carry the date)
MIN_TEXT = 20  # fewer characters than this: treat the page as having no text
OCR_WIDTH = 1600
OCR_TIMEOUT = 120
# How a file was read; "skip" means OCR was wanted but couldn't run.
SKIPPED = "skip"
_ISSUE = re.compile(r"\b(?:issue|no\.?|number|nr\.?|vol\.?\s*\d+\s*no\.?)\s*#?\s*(\d{1,4})\b", re.I)


def ocr_engine() -> list[str] | None:
    """The command that reads one picture (the picture's path goes last), or
    None when OCR can't run here: RapidOCR, onnxruntime or a model is missing."""
    if ocrworker.models() is None:
        return None
    return [sys.executable, "-m", "glossbox.metadata.ocrworker"]


def pdf_text(path: Path, pages: int = PAGES) -> str:
    with PDFIUM_LOCK:
        try:
            doc = pdfium.PdfDocument(str(path))
        except pdfium.PdfiumError:
            return ""
        try:
            parts = []
            for index in range(min(pages, len(doc))):
                page = doc[index]
                try:
                    textpage = page.get_textpage()
                    try:
                        parts.append(textpage.get_text_range())
                    finally:
                        textpage.close()
                finally:
                    page.close()
            return "\n".join(parts)
        finally:
            doc.close()


_missing_logged = False


def missing_text() -> str:
    return (
        "Reading scanned covers (OCR) is on, but RapidOCR, onnxruntime or their "
        "models are missing, so OCR is skipped"
    )


def ocr_text(path: Path) -> str | None:
    """The words OCR read ("" when it read none), or None when it couldn't run."""
    global _missing_logged
    command = ocr_engine()
    if not command:
        if not _missing_logged:
            log.warning(missing_text())
            _missing_logged = True
        return None
    try:
        image = render_pdf_page(path, 0, OCR_WIDTH)
    except Exception:  # noqa: BLE001 - a page that won't render has no words to read
        return ""
    with tempfile.TemporaryDirectory(prefix="glossbox-ocr-") as tmp:
        picture = Path(tmp) / "cover.png"
        image.save(picture)
        try:
            done = subprocess.run(  # noqa: S603 - fixed program and arguments
                [*command, str(picture)],
                capture_output=True,
                timeout=OCR_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("OCR of %s failed: %s", path.name, exc)
            return None
    if done.returncode != 0:
        error = done.stderr.decode("utf-8", "replace").strip().splitlines()
        if done.returncode == -9:  # SIGKILL: usually the container's memory limit
            reason = "OCR was killed, most likely out of memory (raise GLOSSBOX_MEMORY_LIMIT)"
        else:
            reason = error[-1] if error else f"exit code {done.returncode}"
        log.warning("OCR of %s failed: %s", path.name, reason)
        return None
    return done.stdout.decode("utf-8", "replace")


def read(path: Path, ocr: bool) -> tuple[str, str]:
    """(method, text): "pdf" text, "ocr" text, ("none", "") when there are no
    words, or ("skip", "") when OCR was wanted but couldn't run."""
    if path.suffix.lower() != ".pdf":
        return "none", ""
    text = pdf_text(path)
    if len(text.strip()) >= MIN_TEXT:
        return "pdf", text[:20000]
    if ocr:
        found = ocr_text(path)
        if found is None:
            return SKIPPED, ""
        if found.strip():
            return "ocr", found[:20000]
    return "none", ""


def hints(text: str, year: int | None = None) -> dict:
    """Year, month and issue number the words suggest. When the year is known
    (from the folder), dates in other years are ignored (adverts, back issues)."""
    found: Counter = Counter()
    flat = " ".join(text.split())
    for chunk in re.split(r"(?<=[.!?\n])\s+|\s{2,}", flat) or [flat]:
        named = month_year(chunk)
        if named:
            found[named] += 1
    for match in _DATE.finditer(flat):
        found[(int(match.group(1)), int(match.group(2)))] += 1
    if year:
        found = Counter({k: v for k, v in found.items() if k[0] == year})
    out: dict = {}
    if found:
        (y, m), _count = found.most_common(1)[0]
        out = {"year": y, "month": m}
    issue = _ISSUE.search(flat)
    if issue:
        out["issue"] = issue.group(1)
    return out


def cached(conn: sqlite3.Connection, item_id: int) -> tuple[str, str] | None:
    row = conn.execute(
        "SELECT method, text FROM item_text WHERE item_id = ?", (item_id,)
    ).fetchone()
    return (row["method"], row["text"]) if row else None


def store(conn: sqlite3.Connection, item_id: int, method: str, text: str) -> None:
    if method == SKIPPED:  # OCR couldn't run: read the file again next time
        return
    conn.execute(
        "INSERT INTO item_text (item_id, method, text) VALUES (?, ?, ?) "
        "ON CONFLICT (item_id) DO UPDATE SET method = excluded.method, text = excluded.text, "
        "read_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')",
        (item_id, method, text),
    )
    conn.commit()
