"""Guess metadata from where a file sits in the folder structure.

Magazines rarely carry useful metadata inside the PDF, but a tidy folder
layout says a lot. The default layout this understands is:

    {Title}/{Year}/{Issue} - {Title} {Release Date}.pdf
    e.g. Wired/2026/03 - Wired 2026-03.pdf
         Wired/2026/Summer - Wired 2026-06.pdf

It copes with looser layouts too: anything it cannot work out is left empty.
The admin page will make the naming format configurable in a later step.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from glossbox.formats.base import ItemMeta

_YEAR = re.compile(r"^(19|20)\d{2}$")
_DATE = re.compile(
    r"(?<!\d)((?:19|20)\d{2})[-_. ](0[1-9]|1[0-2])"  # year, month
    r"(?:[-_. ](0[1-9]|[12]\d|3[01]))?(?!\d)"  # optional day
)
_MONTHS = {
    name: i
    for i, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ],
        start=1,
    )
    for name in names
}


def hints_from_path(rel_path: str) -> ItemMeta:
    path = PurePosixPath(rel_path)
    dirs = list(path.parent.parts) if str(path.parent) != "." else []
    stem = path.stem
    meta = ItemMeta(source="path")

    # Year folder, and the title folder just above it.
    year_index = None
    for i in range(len(dirs) - 1, -1, -1):
        if _YEAR.match(dirs[i]):
            year_index = i
            break
    if year_index is not None:
        meta.year = int(dirs[year_index])
        if year_index > 0:
            meta.series = dirs[year_index - 1]
    elif dirs:
        meta.series = dirs[-1]

    # "03 - Wired 2026-03" -> issue "03", rest "Wired 2026-03"
    rest = stem
    if " - " in stem:
        prefix, remainder = stem.split(" - ", 1)
        prefix = prefix.strip()
        if prefix and len(prefix) <= 20:
            meta.issue = prefix
            rest = remainder.strip()

    date = _DATE.search(rest) or _DATE.search(stem)
    if date:
        year, month, day = date.group(1), date.group(2), date.group(3)
        meta.release_date = f"{year}-{month}" + (f"-{day}" if day else "")
        meta.year = meta.year or int(year)
        meta.month = int(month)

    if meta.issue:
        lowered = meta.issue.lower()
        if meta.issue.isdigit() and 1 <= int(meta.issue) <= 12 and meta.month is None:
            meta.month = int(meta.issue)
        elif lowered in _MONTHS and meta.month is None:
            meta.month = _MONTHS[lowered]

    meta.title = rest or stem
    if meta.series is None:
        # Single file at the library root: title without the date part.
        meta.series = _DATE.sub("", rest).strip(" -_.") or None
    return meta
