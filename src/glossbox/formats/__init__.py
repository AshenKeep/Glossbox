"""Format readers. `read_file` picks the right one from the file extension."""

from __future__ import annotations

from pathlib import Path

from glossbox.formats.archive import read_cbz, read_libarchive
from glossbox.formats.base import FormatError, ItemMeta
from glossbox.formats.epub import read_epub
from glossbox.formats.pdf import read_pdf

# extension -> format name stored in the database
SUPPORTED: dict[str, str] = {
    ".pdf": "pdf",
    ".cbz": "cbz",
    ".cbr": "cbr",
    ".cb7": "cb7",
    ".cbt": "cbt",
    ".epub": "epub",
}


def format_for(path: Path) -> str | None:
    return SUPPORTED.get(path.suffix.lower())


def read_file(path: Path, cover_width: int) -> ItemMeta:
    fmt = format_for(path)
    if fmt == "pdf":
        return read_pdf(path, cover_width)
    if fmt == "cbz":
        return read_cbz(path)
    if fmt in {"cbr", "cb7", "cbt"}:
        return read_libarchive(path)
    if fmt == "epub":
        return read_epub(path)
    raise FormatError(f"unsupported file type: {path.suffix}")


__all__ = ["SUPPORTED", "FormatError", "ItemMeta", "format_for", "read_file"]
