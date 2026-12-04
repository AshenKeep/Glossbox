"""Work out what a file really is from its first bytes, not its extension.

Comic files are often renamed carelessly: a RAR archive called .cbz, a zip
called .cbr. Reading by contents means those still open. Files whose start is
nothing but zero bytes are reported as probably incomplete downloads
(torrent clients create the full-size file filled with zeros first).
"""

from __future__ import annotations

from pathlib import Path

HEAD_BYTES = 4096

# kind -> human name, used in messages
NAMES = {
    "zip": "zip archive",
    "rar": "RAR archive",
    "7z": "7-Zip archive",
    "tar": "tar archive",
    "pdf": "PDF",
    "zeros": "empty (all zero bytes)",
    "empty": "empty (0 bytes)",
    "unknown": "unrecognised data",
}


def sniff_bytes(head: bytes) -> str:
    if not head:
        return "empty"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip"
    if head.startswith(b"Rar!\x1a\x07"):
        return "rar"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if b"%PDF-" in head[:1024]:
        return "pdf"
    if len(head) > 262 and head[257:262] == b"ustar":
        return "tar"
    if not head.strip(b"\x00"):
        return "zeros"
    return "unknown"


def sniff(path: Path) -> str:
    """Return zip, rar, 7z, tar, pdf, zeros, empty or unknown."""
    with path.open("rb") as fh:
        return sniff_bytes(fh.read(HEAD_BYTES))


def describe_start(path: Path) -> str:
    """Short description of how a file starts, for error reports."""
    try:
        with path.open("rb") as fh:
            head = fh.read(HEAD_BYTES)
    except OSError as exc:
        return f"could not read the start of the file ({exc})"
    kind = sniff_bytes(head)
    if kind == "unknown":
        return f"file starts with unrecognised data: {head[:8].hex(' ')}"
    return (
        f"file starts like a {NAMES[kind]}"
        if kind not in ("zeros", "empty")
        else (f"file is {NAMES[kind]}")
    )
