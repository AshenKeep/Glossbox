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


# Comic-style names: "Saga 001 (2012)", "Saga #12 (of 6) (2019) (Digital)",
# "Batman v3 015 (2016)". The number must be followed by the end, a space or
# "(", so dates such as "Time 1965-03-12" never match.
_COMIC = re.compile(
    r"^(?P<name>.+)"
    r"\s+(?P<hash>#)?(?P<num>-?\d{1,4}(?:\.\d{1,2})?[A-Za-z]{0,2}|½)"
    r"(?=$|\s|\()"
    r"(?:\s*\(of\s*\d+\))?"
    r"(?:.*?\((?P<year>(?:19|20)\d{2})\))?",
    re.IGNORECASE,
)


_MONTH_NAME = re.compile(
    r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?[\s,_-]*((?:19|20)\d{2})\b"
    r"|\b((?:19|20)\d{2})[\s,_-]+(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def month_year(text: str) -> tuple[int, int] | None:
    """(year, month) from "May 2012", "Sept. 1999" or "2012 May"."""
    match = _MONTH_NAME.search(text or "")
    if not match:
        return None
    if match.group(1):
        return int(match.group(2)), _MONTHS[match.group(1).lower()]
    return int(match.group(3)), _MONTHS[match.group(4).lower()]


def _strip_dates(text: str) -> str:
    """What is left of a text once dates are taken out (to spot "only a date")."""
    text = _DATE.sub("", text)
    text = _MONTH_NAME.sub("", text)
    return re.sub(r"[\s\-_.,()]+", "", text)


_SEASONS = {
    "spring",
    "summer",
    "autumn",
    "fall",
    "winter",
    "holiday",
    "christmas",
    "annual",
    "special",
}


def comic_name(stem: str) -> tuple[str, str, str | None, int | None] | None:
    """(series, issue, volume, year) from a comic-style file name, or None."""
    match = _COMIC.match(stem.strip())
    if not match:
        return None
    num = match.group("num")
    if not match.group("hash") and _YEAR.match(num):
        return None  # "Batman 1989" is more likely a year than issue 1989
    name = match.group("name").strip(" -_.")
    volume = None
    vol = re.search(r"\s+v(?:ol(?:ume)?)?\.?\s*(\d{1,4})$", name, re.IGNORECASE)
    if vol:
        volume, name = vol.group(1), name[: vol.start()].strip(" -_.")
    if not name:
        return None
    year = int(match.group("year")) if match.group("year") else None
    return name, num, volume, year


# "01. Batman", "02) Batman Eternal", "[03] Robin", "04 - Nightwing": a number
# at the front that is only there to order folders.
_ORDER_PREFIX = re.compile(r"^\s*(?:\[\d{1,3}\]|\(\d{1,3}\)|\d{1,3}\s*[.)]|\d{1,3}\s+-)\s*")
# Subfolders that hold extras for the series above them. Annuals are their own
# series on the comic sites ("Batman Annual"); the rest belong to the series
# above or are named by the file itself.
_ANNUAL_FOLDERS = {"annual", "annuals"}
_EXTRA_FOLDERS = {
    "special",
    "specials",
    "one-shot",
    "one-shots",
    "one shot",
    "one shots",
    "oneshots",
    "extras",
    "extra",
    "tpb",
    "tpbs",
    "trades",
    "trade paperbacks",
    "collections",
    "hardcover",
    "hardcovers",
    "hc",
    "omnibus",
    "variants",
    "covers",
    "misc",
}


def clean_folder_name(name: str) -> str:
    """Folder name without an ordering number at the front ("01. Batman" -> "Batman")."""
    cleaned = _ORDER_PREFIX.sub("", name).strip()
    return cleaned or name.strip()


def series_from_folders(dirs: list[str]) -> str | None:
    """The series name a file's folders suggest."""
    if not dirs:
        return None
    last = dirs[-1].strip().lower()
    if len(dirs) >= 2 and last in _ANNUAL_FOLDERS:
        return f"{clean_folder_name(dirs[-2])} Annual"
    if len(dirs) >= 2 and last in _EXTRA_FOLDERS:
        return clean_folder_name(dirs[-2])
    return clean_folder_name(dirs[-1])


def is_extras_folder(name: str) -> bool:
    return name.strip().lower() in _EXTRA_FOLDERS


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
            meta.series = series_from_folders(dirs[:year_index])
    elif dirs:
        meta.series = series_from_folders(dirs)

    # "03 - Wired 2026-03" -> issue "03", rest "Wired 2026-03"
    rest = stem
    if " - " in stem:
        prefix, remainder = stem.split(" - ", 1)
        prefix = prefix.strip()
        # Magazine style "03 - Wired 2026-03" / "Summer - Wired 2026-06". Not
        # comic names such as "Superman - Man of Steel 019".
        looks_like_issue = (
            any(ch.isdigit() for ch in prefix)
            or prefix.lower() in _MONTHS
            or prefix.lower() in _SEASONS
            or _DATE.search(remainder) is not None
        )
        # "Esquire - 2012-05" / "Time - May 2012": the title, then only a date.
        # The first part is the magazine, not an issue number.
        only_date = not _strip_dates(remainder) and (
            _DATE.search(remainder) or month_year(remainder)
        )
        if only_date and not any(ch.isdigit() for ch in prefix) and prefix.lower() not in _MONTHS:
            rest = f"{prefix} {remainder.strip()}"
        elif prefix and len(prefix) <= 20 and looks_like_issue:
            meta.issue = prefix
            rest = remainder.strip()

    if not meta.issue and re.fullmatch(r"#?\d{1,4}(?:\.\d{1,2})?", stem.strip()):
        meta.issue = stem.strip().lstrip("#")  # a file named just "01.cbz"
    comic = None if meta.issue else comic_name(stem)
    if comic:
        name, number, volume, comic_year = comic
        meta.issue = number
        meta.volume = volume
        if comic_year and not meta.year:
            meta.year = comic_year
        if meta.series is None or (dirs and is_extras_folder(dirs[-1])):
            meta.series = name

    date = _DATE.search(rest) or _DATE.search(stem)
    if date:
        year, month, day = date.group(1), date.group(2), date.group(3)
        meta.release_date = f"{year}-{month}" + (f"-{day}" if day else "")
        meta.year = meta.year or int(year)
        meta.month = int(month)
    elif (named := month_year(rest) or month_year(stem)) is not None:
        year_n, month_n = named
        meta.release_date = f"{year_n}-{month_n:02d}"
        meta.year = meta.year or year_n
        meta.month = month_n

    if meta.issue and not comic:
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
