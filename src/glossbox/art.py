"""Chosen pictures: a replacement cover for an issue, and the preview of a folder.

Everything is stored in Glossbox's own config folder (config/art), never in
the library, so libraries can stay read-only. config/art is included in
backups. Collages are built on demand and cached in config/cache/folder-art.

Folder preview choices (settings key "folderart.<library id>.<hash of path>"):
    auto     folder.jpg (or similar) in the folder, else a cover from inside
    first    the first issue's cover          latest   the newest issue's cover
    collage  four newest covers in a 2x2 grid  issue    one chosen issue's cover
    image    an uploaded or downloaded picture (config/art/folders/...)
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import logging
import socket
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

from glossbox import __version__

log = logging.getLogger("glossbox.art")

MAX_BYTES = 20 * 1024 * 1024
MAX_SIDE = 1600
FOLDER_MODES = ("auto", "first", "latest", "collage", "issue", "image")
COLLAGE_TILE = (300, 450)


class ArtError(Exception):
    """A picture could not be used (not an image, too big, unreachable...)."""


# -- storing pictures -------------------------------------------------------------


def save_image(data: bytes, target: Path, max_side: int = MAX_SIDE) -> Path:
    """Check that `data` is a picture, then store it as a JPEG at `target`."""
    if not data:
        raise ArtError("the file is empty")
    if len(data) > MAX_BYTES:
        raise ArtError("the picture is larger than 20 MB")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                background = Image.new("RGB", img.size, (255, 255, 255))
                background.paste(img, mask=img.split()[-1])
                img = background
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            img.convert("RGB").save(tmp, "JPEG", quality=88, optimize=True)
            tmp.replace(target)
    except ArtError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ArtError("that isn't a picture Glossbox can read (JPEG, PNG, WebP, GIF...)") from exc
    return target


def _check_host(url: str) -> None:
    """Only download from the public internet: never from this server or the
    local network (a pasted link must not reach the NAS or router)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ArtError("the link must start with http:// or https://")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise ArtError(f"can't find {parts.hostname}") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ArtError("links to this server or the local network aren't allowed")


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: PLR0913
        _check_host(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_image(url: str) -> bytes:
    """Download a picture from a link (up to 20 MB)."""
    url = url.strip()
    _check_host(url)
    opener = urllib.request.build_opener(_CheckedRedirects)
    request = urllib.request.Request(  # noqa: S310 - http(s) only, checked above
        url,
        headers={"User-Agent": f"Glossbox/{__version__}", "Accept": "image/*"},
    )
    try:
        with opener.open(request, timeout=30) as response:
            kind = response.headers.get("Content-Type", "")
            if kind and not kind.startswith("image/"):
                raise ArtError(f"that link is a web page ({kind.split(';')[0]}), not a picture")
            data = response.read(MAX_BYTES + 1)
    except ArtError:
        raise
    except urllib.error.HTTPError as exc:
        raise ArtError(f"the site answered HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ArtError(f"couldn't download it: {getattr(exc, 'reason', exc)}") from exc
    if len(data) > MAX_BYTES:
        raise ArtError("the picture is larger than 20 MB")
    return data


# -- issue covers ---------------------------------------------------------------------


def item_override(art_dir: Path, item_id: int) -> Path:
    return art_dir / "items" / f"{int(item_id)}.jpg"


# -- folder previews ------------------------------------------------------------------


def path_key(rel_dir: str) -> str:
    return hashlib.sha1(rel_dir.strip("/").encode(), usedforsecurity=False).hexdigest()[:16]


def folder_setting_key(library_id: int, rel_dir: str) -> str:
    return f"folderart.{int(library_id)}.{path_key(rel_dir)}"


def folder_image(art_dir: Path, library_id: int, rel_dir: str) -> Path:
    return art_dir / "folders" / str(int(library_id)) / f"{path_key(rel_dir)}.jpg"


def get_folder_choice(conn: sqlite3.Connection, library_id: int, rel_dir: str) -> dict:
    row = conn.execute(
        "SELECT value FROM settings WHERE key = ?", (folder_setting_key(library_id, rel_dir),)
    ).fetchone()
    if row:
        try:
            choice = json.loads(row["value"])
            if choice.get("mode") in FOLDER_MODES:
                return choice
        except (TypeError, ValueError):
            pass
    return {"mode": "auto"}


def all_folder_choices(conn: sqlite3.Connection, library_id: int) -> dict[str, dict]:
    """path key -> choice, for one library (one query per page)."""
    prefix = f"folderart.{int(library_id)}."
    out = {}
    for row in conn.execute("SELECT key, value FROM settings WHERE key LIKE ?", (prefix + "%",)):
        try:
            out[row["key"][len(prefix) :]] = json.loads(row["value"])
        except (TypeError, ValueError):
            continue
    return out


def set_folder_choice(
    conn: sqlite3.Connection, library_id: int, rel_dir: str, choice: dict
) -> None:
    key = folder_setting_key(library_id, rel_dir)
    if choice.get("mode", "auto") == "auto":
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        choice = dict(choice, path=rel_dir.strip("/"))
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(choice)),
        )
    conn.commit()


def folder_items(conn: sqlite3.Connection, library_id: int, rel_dir: str) -> list[sqlite3.Row]:
    """Items anywhere under a folder that have a cover, newest first."""
    prefix = rel_dir.strip("/")
    like = (
        (prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%")
        if prefix
        else "%"
    )
    from glossbox.auth import access_sql

    # Only issues the signed-in user may see (a different user can get a
    # different collage; the cache is keyed by the covers in it).
    allowed, params = access_sql()
    return conn.execute(
        "SELECT id, rel_path, cover_file, year, month, release_date FROM items "  # noqa: S608
        "WHERE library_id = ? AND rel_path LIKE ? ESCAPE '\\' AND cover_file IS NOT NULL"
        f"{allowed} "
        "ORDER BY COALESCE(year, 0) DESC, COALESCE(month, 0) DESC, "
        "COALESCE(release_date, '') DESC, rel_path DESC",
        (library_id, like, *params),
    ).fetchall()


def collage(covers: list[Path], target: Path) -> Path:
    """Up to four covers in a 2x2 grid (a single cover fills the frame)."""
    w, h = COLLAGE_TILE
    canvas = Image.new("RGB", (w * 2, h * 2), (24, 24, 28))
    covers = covers[:4]
    if len(covers) == 1:
        with Image.open(covers[0]) as img:
            canvas.paste(ImageOps.fit(img.convert("RGB"), (w * 2, h * 2)), (0, 0))
    else:
        for i, path in enumerate(covers):
            try:
                with Image.open(path) as img:
                    tile = ImageOps.fit(img.convert("RGB"), (w, h))
            except OSError:
                continue
            canvas.paste(tile, ((i % 2) * w, (i // 2) * h))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    canvas.save(tmp, "JPEG", quality=85, optimize=True)
    tmp.replace(target)
    return target


PORTRAIT = 2 / 3  # width / height of a cover
PORTRAIT_SLACK = 0.12  # pictures this close to a cover's shape are used as they are


def edge_colour(img: Image.Image) -> tuple[int, int, int]:
    """The most common colour around a picture's edge (its "background")."""
    small = img.convert("RGB").resize((64, 64))
    w, h = small.size
    pixels = [small.getpixel((x, 0)) for x in range(w)] + [
        small.getpixel((x, h - 1)) for x in range(w)
    ]
    pixels += [small.getpixel((0, y)) for y in range(h)] + [
        small.getpixel((w - 1, y)) for y in range(h)
    ]
    # Group near-identical colours so anti-aliasing doesn't split the vote.
    buckets: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for p in pixels:
        buckets.setdefault((p[0] // 24, p[1] // 24, p[2] // 24), []).append(p)
    best = max(buckets.values(), key=len)
    return tuple(sum(c[i] for c in best) // len(best) for i in range(3))  # type: ignore[return-value]


def portrait_card(source: Path, cache_dir: Path) -> Path:
    """A wide or square picture (a logo) placed whole on a cover-shaped card of
    its own edge colour, instead of being cropped by the folder tile. Pictures
    that are already about cover-shaped come back unchanged."""
    try:
        with Image.open(source) as img:
            ratio = img.width / img.height
            if abs(ratio - PORTRAIT) <= PORTRAIT_SLACK:
                return source
            stamp = hashlib.sha1(
                f"{source}:{source.stat().st_mtime}:{source.stat().st_size}".encode(),
                usedforsecurity=False,
            ).hexdigest()[:16]
            target = cache_dir / f"card-{stamp}.jpg"
            if target.is_file():
                return target
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.split()[-1])
                img = flat
            else:
                img = img.convert("RGB")
            card_w, card_h = 600, 900
            margin = 0.1
            scale = min(
                card_w * (1 - 2 * margin) / img.width, card_h * (1 - 2 * margin) / img.height
            )
            fitted = img.resize(
                (max(1, round(img.width * scale)), max(1, round(img.height * scale))),
                Image.Resampling.LANCZOS,
            )
            card = Image.new("RGB", (card_w, card_h), edge_colour(img))
            card.paste(fitted, ((card_w - fitted.width) // 2, (card_h - fitted.height) // 2))
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            card.save(tmp, "JPEG", quality=88, optimize=True)
            tmp.replace(target)
            return target
    except OSError:
        return source


def choice_version(choice: dict) -> str:
    """Changes whenever the choice changes, so browsers fetch the new picture."""
    return hashlib.sha1(
        json.dumps(choice, sort_keys=True).encode(), usedforsecurity=False
    ).hexdigest()[:8]
