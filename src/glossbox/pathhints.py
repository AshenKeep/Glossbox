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


_MONTH_WORDS = "|".join(sorted(_MONTHS, key=len, reverse=True))
# "May 2012", "Sept. 1999", "2012 May". A double issue ("January/February 2013",
# "Jan-Feb 2013", "July & August 2012") counts as its first month, the way
# catalogues list it.
_MONTH_NAME = re.compile(
    rf"\b(?P<m1>{_MONTH_WORDS})\.?(?:\s*[/&+-]\s*(?:{_MONTH_WORDS})\.?)?[\s,_-]*(?P<y1>(?:19|20)\d{{2}})\b"
    rf"|\b(?P<y2>(?:19|20)\d{{2}})[\s,_-]+(?P<m2>{_MONTH_WORDS})\b",
    re.IGNORECASE,
)


def month_year(text: str) -> tuple[int, int] | None:
    """(year, month) from "May 2012", "Sept. 1999", "2012 May", or the first
    month of a double issue ("January/February 2013")."""
    match = _MONTH_NAME.search(text or "")
    if not match:
        return None
    if match.group("m1"):
        return int(match.group("y1")), _MONTHS[match.group("m1").lower()]
    return int(match.group("y2")), _MONTHS[match.group("m2").lower()]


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


# "01 Smallville": a zero-padded number in front is for ordering too. Without
# the zero it stays, so "100 Bullets", "52" and "2000 AD" keep their names.
_ZERO_PREFIX = re.compile(r"^\s*0\d{1,2}\s+(?=\D)")
# "(2016)", "(2012-2013)", "(2016-)", "(1997 - present)": the years a series ran.
_FOLDER_YEARS = re.compile(
    r"\(\s*((?:19|20)\d{2})\s*(?:-\s*(?:(?:19|20)\d{2}|present|now|ongoing)?\s*)?\)",
    re.IGNORECASE,
)
# "Vol 11", "Vol. 2", "Volume 3", "v1"
_FOLDER_VOLUME = re.compile(r"\b(?:v(\d{1,3})|vol(?:ume)?\.?\s*(\d{1,3}))\b", re.IGNORECASE)
# "The Boys - Trades", "The Boys (Collection)": what kind of files a folder
# holds, not part of the series name.
_COLLECTION_SUFFIX = re.compile(
    r"\s*(?:-\s+(?:trades?|tpbs?|collections?|omnibus(?:es)?|one[- ]shots?|specials?)"
    r"|\((?:collection|complete|trades?|tpbs?|omnibus)\))\s*$",
    re.IGNORECASE,
)
# "01-69": the range of issues a folder holds
_ISSUE_RANGE = re.compile(r"(?<![\w-])#?\d{1,4}\s*-\s*#?\d{1,4}(?![\w-])")


def folder_info(name: str) -> tuple[str, int | None, str | None]:
    """(series name, start year, volume) from a folder name, for searching:
    "(2023-2024) Captain Marvel Vol 11" -> ("Captain Marvel", 2023, "11"),
    "01 Smallville - Season 11 01-69 (2012-2013)" -> ("Smallville - Season 11", 2012, None)."""
    text = _ORDER_PREFIX.sub("", name)
    text = _ZERO_PREFIX.sub("", text)
    years = _FOLDER_YEARS.search(text)
    year = int(years.group(1)) if years else None
    text = _FOLDER_YEARS.sub(" ", text)
    volume = None
    vol = _FOLDER_VOLUME.search(text)
    if vol:
        volume = vol.group(1) or vol.group(2)
        text = text[: vol.start()] + " " + text[vol.end() :]
    text = _ISSUE_RANGE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" -_.,")
    for _ in range(2):  # "The Boys (Collection) - Trades"
        text = _COLLECTION_SUFFIX.sub("", text).strip(" -_.,")
    if not text:
        return name.strip(), None, None
    return text, year, volume


def clean_folder_name(name: str) -> str:
    """Folder name as a series name to search for: no ordering number, years,
    volume or issue range ("01. Batman" -> "Batman", "Lucifer (2000)" -> "Lucifer")."""
    return folder_info(name)[0]


def _series_folder(dirs: list[str]) -> tuple[str, str] | None:
    """(folder that names the series, suffix to add)."""
    if not dirs:
        return None
    last = dirs[-1].strip().lower()
    if len(dirs) >= 2 and last in _ANNUAL_FOLDERS:
        return dirs[-2], " Annual"
    if len(dirs) >= 2 and last in _EXTRA_FOLDERS:
        return dirs[-2], ""
    return dirs[-1], ""


def series_from_folders(dirs: list[str]) -> str | None:
    """The series name a file's folders suggest."""
    found = _series_folder(dirs)
    if found is None:
        return None
    folder, suffix = found
    return clean_folder_name(folder) + suffix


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
    series_dirs: list[str] = []
    if year_index is not None:
        meta.year = int(dirs[year_index])
        series_dirs = dirs[:year_index]
    elif dirs:
        series_dirs = dirs
    folder_year, folder_volume = None, None
    if series_dirs:
        meta.series = series_from_folders(series_dirs)
        found = _series_folder(series_dirs)
        if found:
            _name, folder_year, folder_volume = folder_info(found[0])

    # "03 - Wired 2026-03" -> issue "03", rest "Wired 2026-03"
    rest = stem
    if " - " in stem:
        prefix, remainder = stem.split(" - ", 1)
        prefix = prefix.strip()
        # Magazine style "03 - Wired 2026-03" / "Summer - Wired 2026-06". Not
        # comic names such as "Superman - Man of Steel 019".
        # The prefix must look like an issue itself ("03", "#3", "No. 3",
        # "May", "Summer"), or be short with a date after it. "Before
        # Watchmen #1 - Minutemen" is a comic name, not issue "Before Watchmen #1".
        issue_like = (
            re.fullmatch(r"(?:#|no\.?\s*|issue\s*)?\d{1,4}[a-z]?", prefix, re.IGNORECASE)
            is not None
        )
        looks_like_issue = (
            issue_like
            or prefix.lower() in _MONTHS
            or prefix.lower() in _SEASONS
            or (_DATE.search(remainder) is not None and len(prefix.split()) <= 2)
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

    # The folder's years and volume, when the file name gave none:
    # "Lucifer (2000)/Lucifer 01.cbz" -> year 2000.
    if meta.volume is None and folder_volume:
        meta.volume = folder_volume
    if meta.year is None and folder_year:
        meta.year = folder_year

    meta.title = rest or stem
    if meta.series is None:
        # Single file at the library root: title without the date part.
        meta.series = _DATE.sub("", rest).strip(" -_.") or None
    return meta
