"""Magazine metadata sources: Wikidata, the Internet Archive and Google Books.

There is no open database that lists every issue of current magazines, so:
- Wikidata gives title-level facts (publisher, ISSN, country, language,
  website, first published) that apply to every issue of a magazine.
- The Internet Archive has issue-level records for the magazines it has
  scanned (mostly older issues). No key needed.
- Google Books has a fixed set of older magazines with issue dates and
  covers. Works without a key at a small shared quota; a free key raises it.
"""

from __future__ import annotations

import re
import urllib.parse

from glossbox.metadata.base import (
    Candidate,
    Query,
    Record,
    SeriesCandidate,
    Source,
    month_of,
    strip_html,
    year_of,
)
from glossbox.metadata.http import Pace, SourceError, get_json

# Words in a Wikidata description that mean "this is a periodical".
PERIODICAL_WORDS = (
    "magazine",
    "periodical",
    "journal",
    "newspaper",
    "zine",
    "comic",
    "weekly",
    "monthly",
)


def _first(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v]
    return [str(value)]


def title_part(text: str) -> str:
    """'Time 1965-03-12' / 'Popular Science, Vol. 12 No. 3' -> the magazine name."""
    text = re.split(r"\b(19|20)\d{2}\b|\bvol(ume)?\b\.?|\bno\b\.?|\bissue\b|#", text, flags=re.I)[0]
    return text.strip(" -–,:/.") or text


# =============================================================================
# Wikidata (title level)
# =============================================================================


class Wikidata(Source):
    name = "wikidata"
    label = "Wikidata"
    kinds = ("magazine", "comic")
    home = "https://www.wikidata.org"
    licence = "Public domain (CC0)"
    limits = "No fixed limit; Glossbox sends one request a second"
    issue_level = False
    api = "https://www.wikidata.org/w/api.php"
    pace = Pace(min_interval=1.0, label="Wikidata")

    def _api(self, params: dict):
        return get_json(self.api, {"format": "json", **params}, pace=self.pace, source=self.label)

    def _entities(self, ids: list[str], props: str = "labels|descriptions|claims") -> dict:
        if not ids:
            return {}
        data = self._api(
            {
                "action": "wbgetentities",
                "ids": "|".join(ids[:50]),
                "props": props,
                "languages": "en",
            }
        )
        return data.get("entities", {})

    @staticmethod
    def _claims(entity: dict, prop: str) -> list:
        out = []
        for claim in (entity.get("claims") or {}).get(prop, []):
            value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if value is not None:
                out.append(value)
        return out

    @staticmethod
    def _label(entity: dict) -> str:
        return ((entity.get("labels") or {}).get("en") or {}).get("value", "")

    def search_series(self, name: str, year: int | None = None) -> list[SeriesCandidate]:
        hits = self._api(
            {
                "action": "wbsearchentities",
                "search": name,
                "language": "en",
                "type": "item",
                "limit": 20,
            }
        ).get("search", [])
        entities = self._entities([h["id"] for h in hits if h.get("id")])
        out = []
        for hit in hits:
            entity = entities.get(hit.get("id"), {})
            desc = (hit.get("description") or "").lower()
            has_issn = bool(self._claims(entity, "P236"))
            if not has_issn and not any(w in desc for w in PERIODICAL_WORDS):
                continue
            began = None
            for value in self._claims(entity, "P571"):
                began = year_of(str(value.get("time", "")).lstrip("+"))
                break
            out.append(
                SeriesCandidate(
                    source=self.name,
                    source_id=hit["id"],
                    name=hit.get("label") or "",
                    year_began=began,
                    url=f"{self.home}/wiki/{hit['id']}",
                    note=hit.get("description") or "",
                )
            )
        return out

    def search(self, query: Query) -> list[Candidate]:
        return [
            Candidate(
                source=self.name,
                source_id=s.source_id,
                label=s.name,
                series=s.name,
                year=None,
                url=s.url,
                note=(s.note + " · " if s.note else "") + "applies to every issue of this title",
            )
            for s in self.search_series(query.series or query.title)
        ]

    def logos(self, name: str) -> list[dict]:
        """Logos (Wikidata's "logo image") of things with this name, such as a
        publisher. Pictures live on Wikimedia Commons; ?width= asks Commons for
        a PNG, which also works for SVG logos."""
        hits = self._api(
            {
                "action": "wbsearchentities",
                "search": name,
                "language": "en",
                "type": "item",
                "limit": 10,
            }
        ).get("search", [])
        entities = self._entities([h["id"] for h in hits if h.get("id")], props="claims")
        out = []
        for hit in hits:
            for filename in self._claims(entities.get(hit.get("id"), {}), "P154"):
                file = urllib.parse.quote(str(filename).replace(" ", "_"))
                base = f"https://commons.wikimedia.org/wiki/Special:FilePath/{file}"
                label = " – ".join(x for x in (hit.get("label"), hit.get("description")) if x)
                out.append(
                    {"url": f"{base}?width=800", "thumb": f"{base}?width=240", "label": label}
                )
        return out

    def series_record(self, series_id: str) -> Record:
        if not re.fullmatch(r"Q\d+", series_id):
            raise SourceError("Wikidata IDs look like Q12345")
        entity = self._entities([series_id]).get(series_id)
        if not entity:
            raise SourceError(f"Wikidata has no item {series_id}")

        def ref(prop: str) -> list[str]:
            return [
                v["id"] for v in self._claims(entity, prop) if isinstance(v, dict) and "id" in v
            ]

        publishers, countries, languages = ref("P123"), ref("P495"), ref("P407")
        linked = self._entities(publishers + countries + languages, props="labels|claims")
        extra: dict[str, list[str]] = {}
        issns = [str(v) for v in self._claims(entity, "P236")]
        if issns:
            extra["issn"] = issns
        country_names = [self._label(linked.get(i, {})) for i in countries]
        if any(country_names):
            extra["country"] = [c for c in country_names if c]
        sites = [str(v) for v in self._claims(entity, "P856")]
        if sites:
            extra["website"] = sites[:1]
        language = None
        for lang_id in languages:
            codes = self._claims(linked.get(lang_id, {}), "P218")  # ISO 639-1
            language = str(codes[0]) if codes else self._label(linked.get(lang_id, {})) or None
            if language:
                break
        publisher = next(
            (self._label(linked.get(i, {})) for i in publishers if linked.get(i)), None
        )
        fields = {"publisher": publisher, "language": language}
        return Record(
            source=self.name,
            source_id=series_id,
            url=f"{self.home}/wiki/{series_id}",
            fields={k: v for k, v in fields.items() if v},
            extra=extra,
        )

    def fetch(self, source_id: str) -> Record:
        return self.series_record(source_id)


# =============================================================================
# Internet Archive
# =============================================================================


class InternetArchive(Source):
    name = "internetarchive"
    label = "Internet Archive"
    kinds = ("magazine",)
    home = "https://archive.org"
    licence = "Free to use; each item has its own rights statement"
    limits = "No fixed limit; Glossbox sends one request a second"
    pace = Pace(min_interval=1.0, label="Internet Archive")

    def search(self, query: Query) -> list[Candidate]:
        name = (query.series or query.title).replace('"', " ").strip()
        if not name:
            return []
        q = f'title:("{name}") AND mediatype:(texts)'
        if query.year:
            q += f" AND year:({int(query.year)})"
        data = get_json(
            f"{self.home}/advancedsearch.php",
            {
                "q": q,
                "fl[]": ["identifier", "title", "date", "year", "publisher", "volume", "issue"],
                "rows": 25,
                "output": "json",
            },
            pace=self.pace,
            source=self.label,
        )
        out = []
        for doc in (data.get("response") or {}).get("docs", []):
            ident = doc.get("identifier")
            if not ident:
                continue
            title = str(_first(doc.get("title")) or ident)
            date = str(_first(doc.get("date")) or "")[:10]
            year = year_of(date) or year_of(str(_first(doc.get("year")) or ""))
            out.append(
                Candidate(
                    source=self.name,
                    source_id=ident,
                    label=title,
                    series=title_part(title),
                    issue=str(_first(doc.get("issue")) or ""),
                    year=year,
                    month=month_of(date),
                    date=date,
                    publisher=str(_first(doc.get("publisher")) or ""),
                    cover_url=f"{self.home}/services/img/{ident}",
                    url=f"{self.home}/details/{ident}",
                )
            )
        return out

    def fetch(self, source_id: str) -> Record:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", source_id):
            raise SourceError("not an Internet Archive identifier")
        meta = (
            get_json(f"{self.home}/metadata/{source_id}", pace=self.pace, source=self.label).get(
                "metadata"
            )
            or {}
        )
        if not meta:
            raise SourceError(f"Internet Archive has no item {source_id}")
        date = str(_first(meta.get("date")) or "")[:10]
        title = str(_first(meta.get("title")) or "")
        subjects: list[str] = []
        for value in _as_list(meta.get("subject")):
            subjects.extend(s.strip() for s in re.split(r"[;,]", value) if s.strip())
        fields = {
            "title": title,
            "series": title_part(title) if title else None,
            "issue": _first(meta.get("issue")),
            "volume": _first(meta.get("volume")),
            "year": year_of(date),
            "month": month_of(date),
            "release_date": date or None,
            "publisher": _first(meta.get("publisher")),
            "summary": strip_html(str(_first(meta.get("description")) or "")),
            "language": _first(meta.get("language")),
        }
        extra = {"tag": subjects[:30]} if subjects else {}
        return Record(
            source=self.name,
            source_id=source_id,
            url=f"{self.home}/details/{source_id}",
            fields={k: v for k, v in fields.items() if v not in (None, "")},
            extra=extra,
            cover_url=f"{self.home}/services/img/{source_id}",
        )


# =============================================================================
# Google Books
# =============================================================================


class GoogleBooks(Source):
    name = "googlebooks"
    label = "Google Books"
    kinds = ("magazine", "book")
    env = ("GLOSSBOX_GOOGLE_BOOKS_API_KEY",)
    home = "https://books.google.com"
    licence = "Free API key from the Google Cloud console (Books API)"
    limits = "Daily quota per key"
    base = "https://www.googleapis.com/books/v1"
    pace = Pace(min_interval=1.0, label="Google Books")

    def missing(self) -> list[str]:
        # Without a key Google shares one small quota between everyone, and in
        # practice it refuses almost every request.
        return [] if self.settings.google_books_api_key else list(self.env)

    def _get(self, path: str, params: dict | None = None):
        params = dict(params or {})
        if self.settings.google_books_api_key:
            params["key"] = self.settings.google_books_api_key
        return get_json(f"{self.base}/{path}", params, pace=self.pace, source=self.label)

    @staticmethod
    def _cover(info: dict) -> str:
        links = info.get("imageLinks") or {}
        url = links.get("thumbnail") or links.get("smallThumbnail") or ""
        return url.replace("http://", "https://", 1)

    def search(self, query: Query) -> list[Candidate]:
        name = (query.series or query.title).replace('"', " ").strip()
        if not name:
            return []
        data = self._get(
            "volumes", {"q": f'intitle:"{name}"', "printType": "magazines", "maxResults": 20}
        )
        out = []
        for item in data.get("items", []) or []:
            info = item.get("volumeInfo") or {}
            date = info.get("publishedDate") or ""
            title = info.get("title") or ""
            out.append(
                Candidate(
                    source=self.name,
                    source_id=item.get("id", ""),
                    label=f"{title} – {date}" if date else title,
                    series=title_part(title),
                    year=year_of(date),
                    month=month_of(date),
                    date=date,
                    publisher=info.get("publisher") or "",
                    cover_url=self._cover(info),
                    url=info.get("infoLink") or "",
                )
            )
        return out

    def fetch(self, source_id: str) -> Record:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", source_id):
            raise SourceError("not a Google Books volume id")
        item = self._get(f"volumes/{source_id}")
        info = item.get("volumeInfo") or {}
        date = info.get("publishedDate") or ""
        fields = {
            "title": info.get("title"),
            "series": title_part(info.get("title") or "") or None,
            "year": year_of(date),
            "month": month_of(date),
            "release_date": date or None,
            "publisher": info.get("publisher"),
            "summary": strip_html(info.get("description")),
            "page_count": info.get("pageCount"),
            "language": info.get("language"),
        }
        extra = {"genre": list(info.get("categories") or [])} if info.get("categories") else {}
        return Record(
            source=self.name,
            source_id=source_id,
            url=info.get("infoLink") or f"{self.home}/books?id={source_id}",
            fields={k: v for k, v in fields.items() if v not in (None, "")},
            extra=extra,
            cover_url=self._cover(info),
        )
