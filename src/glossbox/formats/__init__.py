"""Format readers. `read_file` picks the right one from the file's contents.

The extension decides which files are scanned at all; the first bytes decide
how each one is read. A RAR archive named .cbz is read as RAR (and flagged
with a warning suggesting the right extension).
"""

from __future__ import annotations

from pathlib import Path

from glossbox.formats.archive import read_cbz, read_libarchive
from glossbox.formats.base import FormatError, ItemMeta
from glossbox.formats.epub import read_epub
from glossbox.formats.pdf import read_pdf
from glossbox.formats.sniff import NAMES, describe_start, sniff

# extension -> format name stored in the database
SUPPORTED: dict[str, str] = {
    ".pdf": "pdf",
    ".cbz": "cbz",
    ".cbr": "cbr",
    ".cb7": "cb7",
    ".cbt": "cbt",
    ".epub": "epub",
}

# what the contents say -> format name (epub is a zip, handled below)
_KIND_TO_FORMAT = {"zip": "cbz", "rar": "cbr", "7z": "cb7", "tar": "cbt", "pdf": "pdf"}
_FORMAT_TO_EXT = {"cbz": ".cbz", "cbr": ".cbr", "cb7": ".cb7", "cbt": ".cbt", "pdf": ".pdf"}


def format_for(path: Path) -> str | None:
    """Format implied by the extension (used to decide what to scan)."""
    return SUPPORTED.get(path.suffix.lower())


def detect_format(path: Path) -> str | None:
    """Format implied by the contents, or None if the contents are unrecognised."""
    kind = sniff(path)
    if kind in ("zeros", "empty"):
        return None
    if kind == "zip" and format_for(path) == "epub":
        return "epub"
    return _KIND_TO_FORMAT.get(kind)


def _read_as(fmt: str, path: Path, cover_width: int) -> ItemMeta:
    if fmt == "pdf":
        return read_pdf(path, cover_width)
    if fmt == "cbz":
        return read_cbz(path)
    if fmt in {"cbr", "cb7", "cbt"}:
        return read_libarchive(path)
    if fmt == "epub":
        return read_epub(path)
    raise FormatError(f"unsupported file type: {path.suffix}")


def read_file(path: Path, cover_width: int) -> ItemMeta:
    ext_format = format_for(path)
    if ext_format is None:
        raise FormatError(f"unsupported file type: {path.suffix}")

    kind = sniff(path)
    if kind in ("zeros", "empty"):
        raise FormatError(f"file is {NAMES[kind]}, most likely an incomplete download")

    actual = detect_format(path) or ext_format
    try:
        meta = _read_as(actual, path, cover_width)
    except FormatError as exc:
        raise FormatError(f"{exc} [{describe_start(path)}]") from exc

    meta.format = actual
    if actual != ext_format and not (ext_format == "epub" and actual == "cbz"):
        renamed = (
            f"This is really a {NAMES.get(kind, actual)} named {path.suffix}; "
            f"renaming it to {_FORMAT_TO_EXT.get(actual, '')} would match its contents."
        )
        meta.warning = f"{renamed} {meta.warning}" if meta.warning else renamed
    return meta


__all__ = ["SUPPORTED", "FormatError", "ItemMeta", "detect_format", "format_for", "read_file"]
