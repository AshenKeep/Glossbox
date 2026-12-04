"""Turn technical read errors into plain English for logs and the web pages.

These are likely explanations based on the error text, not certainties: the
technical message is always kept alongside.
"""

from __future__ import annotations

_RULES: list[tuple[tuple[str, ...], str]] = [
    (
        ("most likely an incomplete download",),
        "The file is empty or filled with zero bytes. It is most likely an incomplete "
        "download (torrent clients create the full-size file first and fill it in as "
        "data arrives). Download it again.",
    ),
    (
        (
            "lsar could not list it",
            "unar could not extract",
            "lsar found no files inside",
            "cannot read archive (libarchive",
        ),
        "Neither archive reader (libarchive or The Unarchiver) could open it. It is most "
        "likely damaged or incomplete. Download it again if possible.",
    ),
    (
        ("file is not a zip file", "bad magic number"),
        "Has a zip extension (.cbz/.epub) but is not a valid zip archive. It may be "
        "another archive type (for example RAR) with the wrong extension, or a damaged "
        "or incomplete download.",
    ),
    (
        ("solid archive support unavailable",),
        "Solid RAR archive (an older compression mode) that the built-in readers could not open.",
    ),
    (
        ("header crc error", "prefix found", "failed the read enough data", "crc"),
        "RAR archive looks damaged or truncated: checksum or read errors partway through.",
    ),
    (
        ("archive contains no images",),
        "The archive opened, but no supported image files were found inside. It may use "
        "an image format Glossbox does not read yet, or contain something other than pages.",
    ),
    (
        ("cover image could not be decoded",),
        "The archive opened, but its cover image is damaged or in an unsupported format.",
    ),
    (
        ("cover image is unreasonably large",),
        "The cover image is over the 64 MB safety limit, so it was skipped.",
    ),
    (
        ("pdf has no pages",),
        "The PDF opened but has no pages.",
    ),
    (
        ("cannot open pdf", "pdfium"),
        "The PDF could not be opened: damaged, incomplete, or password-protected.",
    ),
    (
        ("epub is missing", "epub container.xml", "epub metadata is not valid xml"),
        "The EPUB is missing required parts or its metadata is broken.",
    ),
    (
        ("unsupported file type",),
        "This file type is not supported.",
    ),
]


def explain(error: str | None) -> str | None:
    """Plain-English reason for an error message, or None for no error."""
    if not error:
        return None
    lowered = error.lower()
    for needles, text in _RULES:
        if any(n in lowered for n in needles):
            return text
    return "The file could not be read. See the technical detail."


# Warning kinds, in the order they are listed in summaries.
WARNING_KINDS = {
    "renamed": "Wrong file extension (reads fine; only the name is off)",
    "damaged": "Partly damaged (some pages fail their checksum)",
    "cover": "Cover page damaged (another page used as the cover)",
    "other": "Other",
}


def warning_kinds(warning: str | None) -> list[str]:
    """Which kinds a warning text belongs to (one warning can be several)."""
    if not warning:
        return []
    lowered = warning.lower()
    kinds = []
    if "renaming it to" in lowered:
        kinds.append("renamed")
    if "failed their checksum" in lowered:
        kinds.append("damaged")
    if "is used as the cover instead" in lowered:
        kinds.append("cover")
    return kinds or ["other"]
