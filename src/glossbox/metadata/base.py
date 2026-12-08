"""Shared types for online metadata sources, and match scoring."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher

from glossbox.metadata.http import Pace, SourceError

# Single-value fields a source may fill (same names as the items table).
RECORD_FIELDS = (
    "title",
    "series",
    "issue",
    "volume",
    "year",
    "month",
    "release_date",
    "publisher",
    "imprint",
    "summary",
    "page_count",
    "age_rating",
    "language",
    "book_format",
)

# A match is applied without asking only when it is at least this good and
# clearly ahead of the next one.
CERTAIN_SCORE = 90
CERTAIN_LEAD = 15


@dataclass
class Query:
    """What we know about the issue we are looking for."""

    series: str = ""
    issue: str = ""
    year: int | None = None
    month: int | None = None
    title: str = ""
    publisher: str = ""
    kind: str = ""  # "magazine" or "comic": magazines are matched by date, not number


@dataclass
class Candidate:
    """One possible match, as shown in the pick list."""

    source: str
    source_id: str
    label: str
    series: str = ""
    issue: str = ""
    year: int | None = None
    month: int | None = None
    date: str = ""
    publisher: str = ""
    cover_url: str = ""
    url: str = ""
    note: str = ""
    score: int = 0
    cover_bonus: int = 0  # from comparing its cover with the file's first page

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Candidate:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class SeriesCandidate:
    """A series (comics) or title (magazines) on a source."""

    source: str
    source_id: str
    name: str
    year_began: int | None = None
    publisher: str = ""
    issues: int | None = None
    url: str = ""
    note: str = ""
    score: int = 0


@dataclass
class Record:
    """Full details for one issue from a source, ready to apply."""

    source: str
    source_id: str
    url: str = ""
    fields: dict = field(default_factory=dict)
    extra: dict[str, list[str]] = field(default_factory=dict)
    # Other sites' IDs for the same issue, e.g. {"comicvine": "123", "gcd": "456"}.
    links: dict[str, str] = field(default_factory=dict)
    cover_url: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Record:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class Source:
    """Base class. Subclasses set the class attributes and implement search/fetch."""

    name = ""  # id used in the database and settings
    label = ""  # shown to people
    kinds: tuple[str, ...] = ()  # library kinds it helps with: comic, magazine, book
    env: tuple[str, ...] = ()  # .env settings it needs
    home = ""  # link to the site (also used for attribution)
    licence = ""  # data licence / terms in one line
    limits = ""  # rate limits in one line
    issue_level = True  # False for title-only sources such as Wikidata
    pace = Pace()

    def __init__(self, settings):
        self.settings = settings

    def missing(self) -> list[str]:
        """Names of .env settings that are needed but empty."""
        return []

    def paces(self) -> list[Pace]:
        return [self.pace]

    def cooldown(self) -> float:
        """Seconds until this source can be asked again (0 = now)."""
        return max((p.remaining() for p in self.paces()), default=0.0)

    def pace_status(self) -> dict:
        paces = self.paces()
        cooling = [p for p in paces if p.remaining() > 0]
        return {
            "cooling_seconds": round(self.cooldown()),
            "reason": cooling[0].reason if cooling else "",
            "usage": [u | {"what": p.label} for p in paces for u in p.usage()],
        }

    @property
    def ready(self) -> bool:
        return not self.missing()

    def check_ready(self) -> None:
        missing = self.missing()
        if missing:
            raise SourceError(f"{self.label} isn't set up: add {', '.join(missing)} to .env")

    # Issue level ------------------------------------------------------
    def search(self, query: Query) -> list[Candidate]:
        raise NotImplementedError

    def fetch(self, source_id: str) -> Record:
        raise NotImplementedError

    # Series / title level ---------------------------------------------
    def search_series(self, name: str, year: int | None = None) -> list[SeriesCandidate]:
        raise NotImplementedError

    def series_issues(self, series_id: str) -> dict[str, str]:
        """Issue number (normalised) -> source issue id, for a series."""
        raise NotImplementedError

    def series_record(self, series_id: str) -> Record:
        """Title-level details applied to every issue (title-only sources)."""
        raise NotImplementedError


# -- helpers -----------------------------------------------------------------

_ARTICLES = re.compile(r"^(the|a|an)\s+")
_NOISE = re.compile(r"[^a-z0-9 ]+")


def norm_name(value: str | None) -> str:
    """Lower-case, no accents, punctuation or leading article; for comparing names."""
    if not value:
        return ""
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = value.lower().replace("&", " and ")
    value = re.sub(r"\(.*?\)", " ", value)  # "(2016)", "(2000 series)"
    value = _NOISE.sub(" ", value)
    value = " ".join(value.split())
    return _ARTICLES.sub("", value)


def norm_issue(value: str | None) -> str:
    """'001' -> '1', '1.0' -> '1', '#12' -> '12', '½' -> '0.5'. Keeps letters (e.g. '1AU')."""
    if value is None:
        return ""
    text = str(value).strip().lstrip("#").replace("½", ".5").upper()
    if not text:
        return ""
    match = re.fullmatch(r"(-?)0*(\d*)(?:\.(\d+))?([A-Z.]*)", text)
    if not match:
        return text
    sign, whole, frac, suffix = match.groups()
    whole = whole or "0"
    frac = (frac or "").rstrip("0")
    number = f"{sign}{whole}" + (f".{frac}" if frac else "")
    return number + suffix


def year_of(date: str | None) -> int | None:
    if not date:
        return None
    match = re.match(r"(\d{4})", str(date))
    return int(match.group(1)) if match else None


def month_of(date: str | None) -> int | None:
    if not date:
        return None
    match = re.match(r"\d{4}-(\d{2})", str(date))
    if not match:
        return None
    month = int(match.group(1))
    return month if 1 <= month <= 12 else None


def similarity(a: str, b: str) -> float:
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def score(query: Query, cand: Candidate) -> int:
    """0-100: how well a candidate fits what we know about the file."""
    points = 0.0
    # Name: up to 50.
    name = similarity(query.series or query.title, cand.series or cand.label)
    points += 50 * name
    magazine = query.kind == "magazine"
    # Issue number: 30, or a penalty if both are known and differ. Magazine
    # issue numbers are often missing or counted differently, so they weigh less.
    if query.issue and cand.issue:
        same = norm_issue(query.issue) == norm_issue(cand.issue)
        points += (10 if same else -10) if magazine else (30 if same else -30)
    elif not query.issue:
        points += 10
    # Year: 15 exact, 8 one year off, penalty if far off.
    if query.year and cand.year:
        gap = abs(query.year - cand.year)
        points += 15 if gap == 0 else 8 if gap == 1 else -15
    else:
        points += 5
    if magazine and query.month:
        # A magazine is one issue a month (or week): the month decides. A record
        # with only a year ("2012", or "2012-01-01" standing in for it) can't be
        # the certain match for a May issue.
        if cand.month and not year_only(cand):
            points += 20 if query.month == cand.month else -25
        else:
            points -= 15
    elif query.month and cand.month and query.year == cand.year:
        points += 5 if query.month == cand.month else 0
    points += cand.cover_bonus
    return max(0, min(100, round(points)))


def year_only(cand: Candidate) -> bool:
    """True when a candidate's date is really just a year."""
    date = (cand.date or "").strip()
    if not date or re.fullmatch(r"\d{4}", date):
        return True
    return bool(re.fullmatch(r"\d{4}-01-01(?:T00:00:00Z?)?", date))


def rank(query: Query, candidates: list[Candidate]) -> list[Candidate]:
    for cand in candidates:
        cand.score = score(query, cand)
    return sorted(candidates, key=lambda c: c.score, reverse=True)


def certain(candidates: list[Candidate]) -> Candidate | None:
    """The best candidate if it is clearly right, else None. Expects a ranked list."""
    if not candidates:
        return None
    best = candidates[0]
    runner_up = candidates[1].score if len(candidates) > 1 else 0
    if best.score >= CERTAIN_SCORE and best.score - runner_up >= CERTAIN_LEAD:
        return best
    return None


def split_people(value: str | None) -> list[str]:
    """GCD-style credit text -> names. 'A (credited); B [as C]; ?' -> ['A', 'B']."""
    if not value:
        return []
    names: list[str] = []
    for part in re.split(r"[;\n]", value):
        part = re.sub(r"\[.*?\]|\(.*?\)", "", part).strip(" ?.,")
        if part and part.lower() not in ("none", "various", "uncredited") and part not in names:
            names.append(part)
    return names


def strip_html(value: str | None) -> str:
    """Plain text from a source's HTML description (Comic Vine, Metron)."""
    if not value:
        return ""
    text = re.sub(r"<(br|p|/p|li|h\d)[^>]*>", "\n", value, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    import html

    text = html.unescape(text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()
