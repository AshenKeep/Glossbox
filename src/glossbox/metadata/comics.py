"""Comic metadata sources: Metron, Comic Vine and the Grand Comics Database.

Field names follow each site's published API (checked December 2026):
- Metron: https://metron.cloud/api/ (API token sent as Bearer; 20 requests a minute and
  5,000 a day, reported in X-RateLimit headers).
- Comic Vine: https://comicvine.gamespot.com/api/ (free API key; 200 requests
  per resource per hour; non-commercial use; credit and link back required).
- GCD: https://www.comics.org/api/ (reading works without a login, with a lower
  hourly limit; data is CC BY-SA 4.0; field names are not frozen yet).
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
    norm_issue,
    split_people,
    strip_html,
    year_of,
)
from glossbox.metadata.http import Pace, RateLimited, SourceError, get_json

MAX_PAGES = 10  # never walk more than this many result pages


def _names(items) -> list[str]:
    out: list[str] = []
    for item in items or []:
        name = item.get("name") if isinstance(item, dict) else item
        if name and name not in out:
            out.append(str(name))
    return out


def _add(extra: dict[str, list[str]], key: str, values) -> None:
    for value in values:
        value = str(value).strip()
        if value and value not in extra.setdefault(key, []):
            extra[key].append(value)


def _clean(fields: dict) -> dict:
    return {k: v for k, v in fields.items() if v not in (None, "", [])}


# Role names (lower-case) -> Glossbox list fields.
ROLE_MAP = {
    "writer": "writer",
    "script": "writer",
    "story": "writer",
    "plot": "writer",
    "penciller": "penciller",
    "penciler": "penciller",
    "pencils": "penciller",
    "artist": "penciller",
    "breakdowns": "penciller",
    "inker": "inker",
    "inks": "inker",
    "finishes": "inker",
    "colorist": "colorist",
    "colourist": "colorist",
    "colors": "colorist",
    "colours": "colorist",
    "letterer": "letterer",
    "letters": "letterer",
    "cover": "cover_artist",
    "cover artist": "cover_artist",
    "editor": "editor",
    "editor in chief": "editor",
    "assistant editor": "editor",
    "associate editor": "editor",
    "group editor": "editor",
}


def role_field(role: str) -> str | None:
    role = role.strip().lower()
    if role in ROLE_MAP:
        return ROLE_MAP[role]
    for key, value in ROLE_MAP.items():
        if role.startswith(key):
            return value
    return None


# =============================================================================
# Metron
# =============================================================================


class Metron(Source):
    name = "metron"
    label = "Metron"
    kinds = ("comic",)
    env = ("GLOSSBOX_METRON_API_TOKEN",)
    home = "https://metron.cloud"
    licence = "Free account and API token (Profile → API Tokens on metron.cloud)"
    limits = "20 requests a minute, 5,000 a day"
    base = "https://metron.cloud/api"
    # A little under the published limits, so other apps on the same account fit.
    pace = Pace(min_interval=3.1, per_window=((18, 60.0), (4500, 86400.0)), label="Metron")

    def missing(self) -> list[str]:
        return [] if self.settings.metron_api_token else list(self.env)

    def _get(self, path: str, params: dict | None = None):
        self.check_ready()
        url = path if path.startswith("http") else f"{self.base}/{path.lstrip('/')}"
        return get_json(
            url,
            params,
            pace=self.pace,
            # Metron's token login. Username/password (Basic) is being retired.
            headers={"Authorization": f"Bearer {self.settings.metron_api_token}"},
            source=self.label,
        )

    def _pages(self, path: str, params: dict) -> list[dict]:
        data = self._get(path, params)
        results = list(data.get("results", []))
        pages = 1
        while data.get("next") and pages < MAX_PAGES:
            data = self._get(data["next"])
            results.extend(data.get("results", []))
            pages += 1
        return results

    def _candidate(self, row: dict) -> Candidate:
        series = row.get("series") or {}
        cover_date = row.get("cover_date") or ""
        name = series.get("name") or ""
        began = series.get("year_began")
        label = row.get("issue") or f"{name} #{row.get('number', '')}"
        return Candidate(
            source=self.name,
            source_id=str(row["id"]),
            label=label,
            series=name,
            issue=str(row.get("number") or ""),
            year=year_of(cover_date),
            month=month_of(cover_date),
            date=cover_date,
            cover_url=row.get("image") or "",
            url=f"{self.home}/issue/{row['id']}/",
            note=f"series began {began}" if began else "",
        )

    def search(self, query: Query) -> list[Candidate]:
        params: dict = {"series_name": query.series or query.title}
        if query.issue:
            params["number"] = query.issue
        rows = self._get("issue/", params).get("results", [])
        if not rows and query.issue and norm_issue(query.issue) != query.issue:
            params["number"] = norm_issue(query.issue)
            rows = self._get("issue/", params).get("results", [])
        return [self._candidate(r) for r in rows[:25]]

    def fetch(self, source_id: str) -> Record:
        d = self._get(f"issue/{int(source_id)}/")
        series = d.get("series") or {}
        cover_date = d.get("cover_date") or ""
        extra: dict[str, list[str]] = {}
        for credit in d.get("credits") or []:
            person = credit.get("creator")
            for role in credit.get("role") or []:
                field = role_field(role.get("name", "") if isinstance(role, dict) else str(role))
                if field and person:
                    _add(extra, field, [person])
        _add(extra, "character", _names(d.get("characters")))
        _add(extra, "team", _names(d.get("teams")))
        _add(extra, "story_arc", _names(d.get("arcs")))
        _add(extra, "genre", _names(series.get("genres")))
        stories = d.get("name") or []
        title = d.get("title") or (stories[0] if isinstance(stories, list) and stories else "")
        rating = d.get("rating")
        series_type = series.get("series_type")
        fields = {
            "title": title,
            "series": series.get("name"),
            "issue": d.get("number"),
            "volume": str(series["volume"]) if series.get("volume") else None,
            "year": year_of(cover_date),
            "month": month_of(cover_date),
            "release_date": d.get("store_date") or cover_date or None,
            "publisher": (d.get("publisher") or {}).get("name"),
            "imprint": (d.get("imprint") or {}).get("name") if d.get("imprint") else None,
            "summary": strip_html(d.get("desc")),
            "page_count": d.get("page") or d.get("page_count"),
            "age_rating": rating.get("name") if isinstance(rating, dict) else rating,
            "book_format": series_type.get("name") if isinstance(series_type, dict) else None,
        }
        links = {}
        if d.get("cv_id"):
            links["comicvine"] = str(d["cv_id"])
        if d.get("gcd_id"):
            links["gcd"] = str(d["gcd_id"])
        return Record(
            source=self.name,
            source_id=str(d.get("id", source_id)),
            url=f"{self.home}/issue/{d.get('id', source_id)}/",
            fields=_clean(fields),
            extra=extra,
            links=links,
            cover_url=d.get("image") or "",
        )

    def search_series(self, name: str, year: int | None = None) -> list[SeriesCandidate]:
        params: dict = {"name": name}
        if year:
            params["year_began"] = year
        rows = self._get("series/", params).get("results", [])
        if not rows and year:
            rows = self._get("series/", {"name": name}).get("results", [])
        return [
            SeriesCandidate(
                source=self.name,
                source_id=str(r["id"]),
                name=r.get("series") or r.get("name") or "",
                year_began=r.get("year_began"),
                issues=r.get("issue_count"),
                url=f"{self.home}/series/{r['id']}/",
            )
            for r in rows[:25]
        ]

    def series_issues(self, series_id: str) -> dict[str, str]:
        rows = self._pages("issue/", {"series_id": int(series_id)})
        return {norm_issue(str(r.get("number"))): str(r["id"]) for r in rows if r.get("id")}


# =============================================================================
# Comic Vine
# =============================================================================


class ComicVine(Source):
    name = "comicvine"
    label = "Comic Vine"
    kinds = ("comic",)
    env = ("GLOSSBOX_COMICVINE_API_KEY",)
    home = "https://comicvine.gamespot.com"
    licence = "Free API key; non-commercial use; credit Comic Vine with a link back"
    limits = "200 requests per kind of lookup per hour"
    base = "https://comicvine.gamespot.com/api"
    pace = Pace(min_interval=1.5, label="Comic Vine")
    # Comic Vine counts each resource (issues, volumes...) separately.
    resource_paces: dict[str, Pace] = {}
    ISSUE_FIELDS = "id,issue_number,name,cover_date,store_date,image,volume,site_detail_url"
    DETAIL_FIELDS = (
        "id,issue_number,name,cover_date,store_date,image,volume,site_detail_url,description,"
        "person_credits,character_credits,team_credits,location_credits,story_arc_credits"
    )

    def missing(self) -> list[str]:
        return [] if self.settings.comicvine_api_key else list(self.env)

    def paces(self) -> list[Pace]:
        return [self._pace_for(r) for r in ("volumes", "issues", "issue", "volume")]

    def _pace_for(self, resource: str) -> Pace:
        if resource not in self.resource_paces:
            self.resource_paces[resource] = Pace(
                min_interval=1.5, per_window=((190, 3600.0),), label=f"Comic Vine ({resource})"
            )
        return self.resource_paces[resource]

    def _get(self, resource: str, path: str, params: dict | None = None):
        self.check_ready()
        query = {"api_key": self.settings.comicvine_api_key, "format": "json", **(params or {})}
        data = get_json(
            f"{self.base}/{path.lstrip('/')}",
            query,
            pace=self._pace_for(resource),
            source=self.label,
        )
        code = data.get("status_code") if isinstance(data, dict) else None
        if code == 100:
            raise SourceError("Comic Vine says the API key is not valid; check .env")
        if code == 107:
            seconds = self._pace_for(resource).limited(None)
            raise RateLimited("Comic Vine says too many requests", seconds)
        if code not in (1, None):
            raise SourceError(f"Comic Vine error: {data.get('error', code)}")
        return data

    @staticmethod
    def _cover(image: dict | None) -> str:
        image = image or {}
        return image.get("medium_url") or image.get("small_url") or image.get("original_url") or ""

    def _candidate(self, row: dict, volume: SeriesCandidate | None = None) -> Candidate:
        vol = row.get("volume") or {}
        cover_date = row.get("cover_date") or ""
        series = vol.get("name") or (volume.name if volume else "")
        number = str(row.get("issue_number") or "")
        label = f"{series} #{number}" + (f" – {row['name']}" if row.get("name") else "")
        note = ""
        if volume and volume.year_began:
            note = f"series began {volume.year_began}"
        return Candidate(
            source=self.name,
            source_id=str(row["id"]),
            label=label,
            series=series,
            issue=number,
            year=year_of(cover_date),
            month=month_of(cover_date),
            date=cover_date,
            publisher=volume.publisher if volume else "",
            cover_url=self._cover(row.get("image")),
            url=row.get("site_detail_url") or "",
            note=note,
        )

    def search(self, query: Query) -> list[Candidate]:
        volumes = self.search_series(query.series or query.title, query.year)
        if query.year:
            # A series can't start after the issue came out.
            volumes = [v for v in volumes if not v.year_began or v.year_began <= query.year + 1]
        out: list[Candidate] = []
        for vol in volumes[:3]:
            filters = f"volume:{vol.source_id}"
            if query.issue:
                filters += f",issue_number:{norm_issue(query.issue)}"
            rows = self._get(
                "issues",
                "issues/",
                {"filter": filters, "field_list": self.ISSUE_FIELDS, "limit": 25},
            ).get("results", [])
            out.extend(self._candidate(r, vol) for r in rows)
        return out

    def fetch(self, source_id: str) -> Record:
        d = self._get(
            "issue", f"issue/4000-{int(source_id)}/", {"field_list": self.DETAIL_FIELDS}
        ).get("results", {})
        vol = d.get("volume") or {}
        cover_date = d.get("cover_date") or ""
        extra: dict[str, list[str]] = {}
        for person in d.get("person_credits") or []:
            for role in str(person.get("role", "")).split(","):
                field = role_field(role)
                if field:
                    _add(extra, field, [person.get("name", "")])
        _add(extra, "character", _names(d.get("character_credits")))
        _add(extra, "team", _names(d.get("team_credits")))
        _add(extra, "location", _names(d.get("location_credits")))
        _add(extra, "story_arc", _names(d.get("story_arc_credits")))
        publisher = None
        if vol.get("id"):
            try:
                v = self._get(
                    "volume",
                    f"volume/4050-{int(vol['id'])}/",
                    {"field_list": "publisher,start_year"},
                ).get("results", {})
                publisher = (v.get("publisher") or {}).get("name")
            except SourceError:
                publisher = None
        fields = {
            "title": d.get("name"),
            "series": vol.get("name"),
            "issue": d.get("issue_number"),
            "year": year_of(cover_date),
            "month": month_of(cover_date),
            "release_date": d.get("store_date") or cover_date or None,
            "publisher": publisher,
            "summary": strip_html(d.get("description")),
        }
        return Record(
            source=self.name,
            source_id=str(d.get("id", source_id)),
            url=d.get("site_detail_url") or "",
            fields=_clean(fields),
            extra=extra,
            cover_url=self._cover(d.get("image")),
        )

    def logos(self, name: str) -> list[dict]:
        """Publisher logos from Comic Vine."""
        rows = self._get(
            "publishers",
            "publishers/",
            {"filter": f"name:{name}", "field_list": "id,name,image", "limit": 10},
        ).get("results", [])
        out = []
        for r in rows:
            image = r.get("image") or {}
            url = image.get("original_url") or image.get("medium_url")
            if url:
                out.append(
                    {"url": url, "thumb": image.get("small_url") or url, "label": r.get("name", "")}
                )
        return out

    def search_series(self, name: str, year: int | None = None) -> list[SeriesCandidate]:
        rows = self._get(
            "volumes",
            "volumes/",
            {
                "filter": f"name:{name}",
                "field_list": "id,name,start_year,publisher,count_of_issues,site_detail_url",
                "limit": 50,
            },
        ).get("results", [])
        out = []
        for r in rows:
            try:
                began = int(r.get("start_year")) if r.get("start_year") else None
            except (TypeError, ValueError):
                began = None
            out.append(
                SeriesCandidate(
                    source=self.name,
                    source_id=str(r["id"]),
                    name=r.get("name") or "",
                    year_began=began,
                    publisher=(r.get("publisher") or {}).get("name") or "",
                    issues=r.get("count_of_issues"),
                    url=r.get("site_detail_url") or "",
                )
            )
        # Exact names first, then the series that started nearest the year.
        from glossbox.metadata.base import norm_name

        target = norm_name(name)
        out.sort(
            key=lambda s: (
                norm_name(s.name) != target,
                abs((s.year_began or 0) - year) if year and s.year_began else 999,
                -(s.issues or 0),
            )
        )
        return out[:25]

    def series_issues(self, series_id: str) -> dict[str, str]:
        out: dict[str, str] = {}
        offset = 0
        for _ in range(MAX_PAGES):
            data = self._get(
                "issues",
                "issues/",
                {
                    "filter": f"volume:{int(series_id)}",
                    "field_list": "id,issue_number",
                    "limit": 100,
                    "offset": offset,
                },
            )
            rows = data.get("results", [])
            for r in rows:
                out[norm_issue(str(r.get("issue_number")))] = str(r["id"])
            offset += len(rows)
            if not rows or offset >= int(data.get("number_of_total_results") or 0):
                break
        return out


# =============================================================================
# Grand Comics Database
# =============================================================================

_GCD_ID = re.compile(r"/(issue|series)/(\d+)")


def _gcd_id(url: str | None) -> str:
    match = _GCD_ID.search(url or "")
    return match.group(2) if match else ""


class GCD(Source):
    name = "gcd"
    label = "Grand Comics Database"
    kinds = ("comic",)
    env = ("GLOSSBOX_GCD_USERNAME", "GLOSSBOX_GCD_PASSWORD")
    home = "https://www.comics.org"
    licence = "Data under CC BY-SA 4.0; credit the Grand Comics Database"
    limits = "Hourly limit (lower without a login)"
    base = "https://www.comics.org/api"
    pace = Pace(min_interval=2.0, per_window=((100, 3600.0),), label="Grand Comics Database")

    def missing(self) -> list[str]:
        return []  # a login is optional; it only raises the hourly limit

    def _get(self, path: str, params: dict | None = None):
        s = self.settings
        auth = (s.gcd_username, s.gcd_password) if s.gcd_username and s.gcd_password else None
        url = path if path.startswith("http") else f"{self.base}/{path.lstrip('/')}"
        return get_json(
            url,
            {"format": "json", **(params or {})},
            pace=self.pace,
            basic_auth=auth,
            source=self.label,
        )

    @staticmethod
    def _q(value: str) -> str:
        return urllib.parse.quote(value.strip(), safe="")

    @staticmethod
    def _results(data) -> list[dict]:
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return list(data.get("results", [data] if data.get("api_url") else []))
        return []

    def _candidate(self, row: dict) -> Candidate:
        source_id = _gcd_id(row.get("api_url"))
        key_date = (row.get("key_date") or "").replace("-00", "")
        series = row.get("series_name") or ""
        number = str(row.get("number") or row.get("descriptor") or "")
        return Candidate(
            source=self.name,
            source_id=source_id,
            label=f"{series} #{row.get('descriptor') or number}",
            series=series,
            issue=number,
            year=year_of(key_date),
            month=month_of(key_date),
            date=row.get("publication_date") or key_date,
            publisher=row.get("indicia_publisher") or "",
            cover_url=row.get("cover") or "",
            url=f"{self.home}/issue/{source_id}/" if source_id else "",
        )

    def search(self, query: Query) -> list[Candidate]:
        name = self._q(query.series or query.title)
        if not name:
            return []
        if not query.issue:
            return []  # GCD looks issues up by series name and number
        path = f"series/name/{name}/issue/{self._q(norm_issue(query.issue))}/"
        try:
            rows = self._results(self._get(path))
        except SourceError as exc:
            if "404" in str(exc):
                return []
            raise
        return [self._candidate(r) for r in rows[:25] if r.get("api_url")]

    def fetch(self, source_id: str) -> Record:
        d = self._get(f"issue/{int(source_id)}/")
        extra: dict[str, list[str]] = {}
        stories = d.get("story_set") or []
        summary_parts: list[str] = []
        title = d.get("title") or ""
        for story in stories:
            kind = str(story.get("type") or "").lower()
            if "cover" in kind:
                _add(extra, "cover_artist", split_people(story.get("pencils")))
                continue
            _add(extra, "writer", split_people(story.get("script")))
            _add(extra, "penciller", split_people(story.get("pencils")))
            _add(extra, "inker", split_people(story.get("inks")))
            _add(extra, "colorist", split_people(story.get("colors")))
            _add(extra, "letterer", split_people(story.get("letters")))
            _add(extra, "editor", split_people(story.get("editing")))
            _add(extra, "character", split_people(story.get("characters")))
            for genre in re.split(r"[;,]", story.get("genre") or ""):
                _add(extra, "genre", [genre.strip()] if genre.strip() else [])
            if story.get("synopsis") and "story" in kind:
                summary_parts.append(story["synopsis"].strip())
            if not title and story.get("title") and "story" in kind:
                title = story["title"].strip("[] ")
        _add(extra, "editor", split_people(d.get("editing")))
        key_date = (d.get("key_date") or "").replace("-00", "")
        series_name = re.sub(r"\s*\(\d{4} series\)$", "", d.get("series_name") or "")
        fields = {
            "title": title,
            "series": series_name,
            "issue": d.get("number") or d.get("descriptor"),
            "volume": d.get("volume") or None,
            "year": year_of(key_date),
            "month": month_of(key_date),
            "release_date": d.get("on_sale_date") or key_date or None,
            "publisher": d.get("indicia_publisher") or None,
            "summary": "\n\n".join(summary_parts[:3]),
            "page_count": _int(d.get("page_count")),
            "age_rating": d.get("rating") or None,
        }
        return Record(
            source=self.name,
            source_id=str(source_id),
            url=f"{self.home}/issue/{int(source_id)}/",
            fields=_clean(fields),
            extra=extra,
            cover_url=d.get("cover") or "",
        )

    def search_series(self, name: str, year: int | None = None) -> list[SeriesCandidate]:
        path = f"series/name/{self._q(name)}/" + (f"year/{int(year)}/" if year else "")
        try:
            rows = self._results(self._get(path))
            if not rows and year:
                rows = self._results(self._get(f"series/name/{self._q(name)}/"))
        except SourceError as exc:
            if "404" in str(exc):
                return []
            raise
        out = []
        for r in rows[:25]:
            sid = _gcd_id(r.get("api_url"))
            if not sid:
                continue
            out.append(
                SeriesCandidate(
                    source=self.name,
                    source_id=sid,
                    name=r.get("name") or "",
                    year_began=_int(r.get("year_began")),
                    issues=len(r.get("active_issues") or []) or None,
                    url=f"{self.home}/series/{sid}/",
                    note=", ".join(x for x in (r.get("country"), r.get("language")) if x),
                )
            )
        return out

    def series_issues(self, series_id: str) -> dict[str, str]:
        d = self._get(f"series/{int(series_id)}/")
        issues = d.get("active_issues") or []
        descriptors = d.get("issue_descriptors") or []
        out: dict[str, str] = {}
        for url, desc in zip(issues, descriptors, strict=False):
            number = str(desc).split()[0].lstrip("#") if desc else ""
            if number and _gcd_id(url):
                out.setdefault(norm_issue(number), _gcd_id(url))
        return out


def _int(value) -> int | None:
    try:
        return int(float(str(value))) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
