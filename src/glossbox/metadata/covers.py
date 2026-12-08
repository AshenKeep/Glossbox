"""Comparing a file's own cover with a search result's cover picture.

Uses a "difference hash": the picture shrunk to 9x8 grey pixels, one bit per
pair of neighbours (is the left one brighter?). Near-identical pictures, even
at different sizes or with light cropping and colour changes, differ in only
a few of the 64 bits; different covers differ in about half.
"""

from __future__ import annotations

import io
import logging
import threading
from collections import OrderedDict
from pathlib import Path

from PIL import Image

from glossbox import art

log = logging.getLogger("glossbox.metadata")

SAME = 12  # at most this many bits apart: the same cover
DIFFERENT = 26  # at least this many: a different cover
BONUS_SAME = 25
PENALTY_DIFFERENT = -20

_cache: OrderedDict[str, int | None] = OrderedDict()
_lock = threading.Lock()


def dhash(img: Image.Image) -> int:
    small = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (small.getpixel((x, y)) > small.getpixel((x + 1, y)))
    return value


def distance(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def file_hash(path: Path | None) -> int | None:
    if path is None:
        return None
    try:
        with Image.open(path) as img:
            return dhash(img)
    except OSError:
        return None


def remote_hash(url: str) -> int | None:
    """Hash of a picture on the web (cached; None if it can't be fetched)."""
    with _lock:
        if url in _cache:
            _cache.move_to_end(url)
            return _cache[url]
    try:
        with Image.open(io.BytesIO(art.fetch_image(url))) as img:
            value: int | None = dhash(img)
    except (art.ArtError, OSError, ValueError):
        value = None
    with _lock:
        _cache[url] = value
        while len(_cache) > 1000:
            _cache.popitem(last=False)
    return value


def compare(own: Path | None, candidates: list, limit: int = 3) -> bool:
    """Set cover_bonus on up to `limit` candidates that have a cover picture.
    Returns True if any was compared (scores need re-ranking)."""
    mine = file_hash(own)
    if mine is None:
        return False
    compared = False
    for cand in [c for c in candidates if c.cover_url][:limit]:
        theirs = remote_hash(cand.cover_url)
        if theirs is None:
            continue
        compared = True
        gap = distance(mine, theirs)
        if gap <= SAME:
            cand.cover_bonus = BONUS_SAME
            cand.note = _add(cand.note, "same cover as your file")
        elif gap >= DIFFERENT:
            cand.cover_bonus = PENALTY_DIFFERENT
            cand.note = _add(cand.note, "different cover")
    return compared


def _add(note: str, extra: str) -> str:
    return f"{note} · {extra}" if note else extra
