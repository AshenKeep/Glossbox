"""Words on a magazine's cover, to fill in a missing date or issue number.

1. Text inside the PDF: digital magazines usually have real text on the cover
   and first pages ("MAY 2012", "Issue 145"). Read directly, fast.
2. OCR, only when the file has no text (a scan): the first page is rendered
   and read with ocrs (open source, written in Rust), if it and its two model
   files are installed (the image has them) and GLOSSBOX_METADATA_OCR is on.
   Nothing is downloaded at run time: the models are always given as files.
   Stylised covers don't always read cleanly, so what OCR finds is a hint
   for the search, never saved as the issue's date.

Results are kept in the item_text table, so each file is read once.
"""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
import subprocess  # noqa: S404 - runs the ocrs program with fixed arguments
import tempfile
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium

from glossbox.formats.pdf import PDFIUM_LOCK, render_pdf_page
from glossbox.pathhints import _DATE, month_year

log = logging.getLogger("glossbox.metadata")

PAGES = 2  # cover and the page after it (contents pages often carry the date)
MIN_TEXT = 20  # fewer characters than this: treat the page as having no text
OCR_WIDTH = 1600
OCR_TIMEOUT = 90
# Where the image puts the ocrs models (see the Dockerfile).
MODEL_DIR = Path("/opt/ocrs")
DETECT_MODEL = "text-detection.onnx"
RECOGNISE_MODEL = "text-recognition.onnx"
_ISSUE = re.compile(r"\b(?:issue|no\.?|number|nr\.?|vol\.?\s*\d+\s*no\.?)\s*#?\s*(\d{1,4})\b", re.I)


def ocr_engine(model_dir: Path | None = None) -> tuple[str, Path, Path] | None:
    """(program, detection model, recognition model), or None when OCR can't
    run here: ocrs isn't installed or a model file is missing."""
    program = shutil.which("ocrs")
    folder = model_dir or MODEL_DIR
    detect, recognise = folder / DETECT_MODEL, folder / RECOGNISE_MODEL
    if not program or not detect.is_file() or not recognise.is_file():
        return None
    return program, detect, recognise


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
        f"Reading scanned covers (OCR) is on, but ocrs or its models ({MODEL_DIR}/"
        f"{DETECT_MODEL}, {RECOGNISE_MODEL}) are missing, so OCR is skipped"
    )


def ocr_text(path: Path) -> str:
    global _missing_logged
    engine = ocr_engine()
    if not engine:
        if not _missing_logged:
            log.warning(missing_text())
            _missing_logged = True
        return ""
    program, detect, recognise = engine
    try:
        image = render_pdf_page(path, 0, OCR_WIDTH)
    except Exception:  # noqa: BLE001 - a bad page just means no OCR
        return ""
    with tempfile.TemporaryDirectory(prefix="glossbox-ocr-") as tmp:
        picture = Path(tmp) / "cover.png"
        image.save(picture)
        try:
            done = subprocess.run(  # noqa: S603 - fixed program and arguments
                [
                    program,
                    "--detect-model",
                    str(detect),
                    "--rec-model",
                    str(recognise),
                    str(picture),
                ],
                capture_output=True,
                timeout=OCR_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("OCR of %s failed: %s", path.name, exc)
            return ""
    if done.returncode != 0:
        error = done.stderr.decode("utf-8", "replace").strip().splitlines()
        if done.returncode == -9:  # SIGKILL: usually the container's memory limit
            reason = "ocrs was killed, most likely out of memory (raise GLOSSBOX_MEMORY_LIMIT)"
        else:
            reason = error[-1] if error else f"exit code {done.returncode}"
        log.warning("OCR of %s failed: %s", path.name, reason)
        return ""
    return done.stdout.decode("utf-8", "replace")


def read(path: Path, ocr: bool) -> tuple[str, str]:
    """(method, text): "pdf" text, "ocr" text, or ("none", "")."""
    if path.suffix.lower() != ".pdf":
        return "none", ""
    text = pdf_text(path)
    if len(text.strip()) >= MIN_TEXT:
        return "pdf", text[:20000]
    if ocr:
        text = ocr_text(path)
        if text.strip():
            return "ocr", text[:20000]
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
    conn.execute(
        "INSERT INTO item_text (item_id, method, text) VALUES (?, ?, ?) "
        "ON CONFLICT (item_id) DO UPDATE SET method = excluded.method, text = excluded.text, "
        "read_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')",
        (item_id, method, text),
    )
    conn.commit()
