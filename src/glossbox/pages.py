"""Serve pages to the web reader as images.

Every format is served the same way: the browser asks for page N at a width,
the server returns a JPEG (or the original image when it is already small
enough and a JPEG). That keeps the reader simple and works on any device.

- PDF pages are rendered with PDFium at the requested width.
- Archive pages are read from the archive (zip directly; RAR/7z/tar through
  libarchive, falling back to lsar/unar) and scaled down if needed.

Rendered pages are cached on disk under <config>/cache/pages, limited to
GLOSSBOX_PAGE_CACHE_MB; the oldest files are removed when it is full. The cache
is only a speed-up: deleting it is always safe.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image

from glossbox.formats.archive import ArchiveSource, LibarchiveSource, open_source, page_names
from glossbox.formats.base import FormatError
from glossbox.formats.pdf import render_pdf_page

log = logging.getLogger(__name__)

# Widths the reader may ask for. Requests are rounded up to one of these so
# the cache gets hits instead of one file per exact window size. The larger
# ones are for zooming in; reader.js uses the same list.
WIDTHS = (480, 720, 960, 1280, 1600, 2000, 2560, 3200, 4000)
MAX_PAGE_BYTES = 128 * 1024 * 1024
PREFETCH = 4  # libarchive reads sequentially, so fetch a few pages per pass
JPEG_QUALITY = 85


class PageError(Exception):
    """A page could not be produced (damaged, out of range...)."""


def pick_width(requested: int | None) -> int:
    if not requested or requested <= 0:
        return 1600
    for w in WIDTHS:
        if w >= requested:
            return w
    return WIDTHS[-1]


@lru_cache(maxsize=64)
def _source(path: str, fmt: str, mtime: float) -> ArchiveSource:
    # mtime is part of the key so a changed file is re-listed.
    return open_source(Path(path), fmt)


def _archive_pages(path: Path, fmt: str) -> tuple[ArchiveSource, list[str]]:
    source = _source(str(path), fmt, path.stat().st_mtime)
    return source, page_names(source.names())


def _encode(image: Image.Image) -> bytes:
    if image.mode not in ("RGB", "L"):
        background = Image.new("RGB", image.size, "white")
        if "A" in image.getbands():
            background.paste(image, mask=image.getchannel("A"))
        else:
            background.paste(image.convert("RGB"))
        image = background
    out = io.BytesIO()
    image.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    return out.getvalue()


ROTATIONS = (0, 90, 180, 270)


def _rotate(image: Image.Image, rotation: int) -> Image.Image:
    """Turn clockwise by 90, 180 or 270 degrees."""
    if rotation == 90:
        return image.transpose(Image.Transpose.ROTATE_270)
    if rotation == 180:
        return image.transpose(Image.Transpose.ROTATE_180)
    if rotation == 270:
        return image.transpose(Image.Transpose.ROTATE_90)
    return image


def _fit(data: bytes, width: int, rotation: int = 0) -> bytes:
    """Turn if asked, then scale down to `width` if wider; pass small JPEGs through."""
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001 - any decode problem means a damaged page
        raise PageError(f"page image is damaged: {exc}") from exc
    if rotation:
        image = _rotate(image, rotation)
    elif image.width <= width and image.format == "JPEG":
        return data
    if image.width > width:
        height = max(1, round(image.height * width / image.width))
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    return _encode(image)


class PageService:
    def __init__(self, cache_dir: Path, cache_mb: int):
        self.cache_dir = cache_dir
        self.cache_bytes = max(0, cache_mb) * 1024 * 1024
        self._locks: dict[int, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._writes = 0

    # -- cache ------------------------------------------------------------

    def _cache_path(self, item: dict, index: int, width: int, rotation: int = 0) -> Path:
        version = f"{item['id']}-{int(item['mtime'])}-{item['size']}"
        turn = f"-r{rotation}" if rotation else ""
        return self.cache_dir / version / f"{index + 1:04d}-{width}{turn}.jpg"

    def _store(self, path: Path, data: bytes) -> None:
        if not self.cache_bytes:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError as exc:
            log.warning("Could not write page cache %s: %s", path, exc)
            return
        self._writes += 1
        if self._writes % 50 == 0:
            self.prune()

    def prune(self) -> int:
        """Delete the oldest cached pages until the cache fits its size limit."""
        if not self.cache_dir.is_dir():
            return 0
        files = []
        total = 0
        for f in self.cache_dir.rglob("*.jpg"):
            try:
                st = f.stat()
            except OSError:
                continue
            files.append((st.st_mtime, st.st_size, f))
            total += st.st_size
        removed = 0
        for _mtime, size, f in sorted(files):
            if total <= self.cache_bytes:
                break
            try:
                f.unlink()
                total -= size
                removed += 1
            except OSError:
                pass
        for d in self.cache_dir.iterdir():
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        return removed

    def _lock(self, item_id: int) -> threading.Lock:
        with self._locks_guard:
            if len(self._locks) > 256:
                self._locks = {k: v for k, v in self._locks.items() if v.locked()}
            return self._locks.setdefault(item_id, threading.Lock())

    # -- pages ------------------------------------------------------------

    def page_count(self, item: dict, path: Path) -> int:
        if item["format"] == "pdf":
            return int(item.get("page_count") or 0)
        try:
            _source_, pages = _archive_pages(path, item["format"])
        except Exception as exc:  # noqa: BLE001
            raise PageError(f"cannot open the archive: {exc}") from exc
        return len(pages)

    def get(
        self, item: dict, path: Path, index: int, requested_width: int | None, rotation: int = 0
    ) -> bytes:
        """JPEG (or original JPEG) bytes for page `index` (0-based), turned
        clockwise by `rotation` degrees (0, 90, 180 or 270)."""
        if rotation not in ROTATIONS:
            raise PageError("rotation must be 0, 90, 180 or 270")
        width = pick_width(requested_width)
        cached = self._cache_path(item, index, width, rotation)
        if cached.is_file():
            try:
                os.utime(cached)  # mark as recently used
                return cached.read_bytes()
            except OSError:
                pass

        with self._lock(int(item["id"])):
            if cached.is_file():  # another request made it while we waited
                return cached.read_bytes()
            if item["format"] == "pdf":
                data = self._pdf_page(path, index, width, rotation)
                self._store(cached, data)
                return data
            return self._archive_page(item, path, index, width, rotation)

    def _pdf_page(self, path: Path, index: int, width: int, rotation: int = 0) -> bytes:
        try:
            if rotation in (90, 270):
                # Render so the page's height becomes the requested width.
                image = render_pdf_page(path, index, width * 2)
                image = _rotate(image, rotation)
                if image.width > width:
                    height = max(1, round(image.height * width / image.width))
                    image = image.resize((width, height), Image.Resampling.LANCZOS)
                return _encode(image)
            return _encode(_rotate(render_pdf_page(path, index, width), rotation))
        except FormatError as exc:
            raise PageError(str(exc)) from exc

    def _archive_page(
        self, item: dict, path: Path, index: int, width: int, rotation: int = 0
    ) -> bytes:
        try:
            source, pages = _archive_pages(path, item["format"])
        except Exception as exc:  # noqa: BLE001
            raise PageError(f"cannot open the archive: {exc}") from exc
        if not 0 <= index < len(pages):
            raise PageError(f"page {index + 1} is out of range (1-{len(pages)})")

        # libarchive streams the whole archive to reach a page, so read the next
        # few pages in the same pass and cache them for the reader.
        span = PREFETCH if isinstance(source, LibarchiveSource) else 1
        wanted = pages[index : index + span]
        started = time.monotonic()
        fetched = source.read_many(wanted, MAX_PAGE_BYTES)
        result: bytes | None = None
        problem: str | None = None
        for offset, name in enumerate(wanted):
            data = fetched.get(name)
            if isinstance(data, Exception) or not data:
                if offset == 0:
                    problem = str(data) if isinstance(data, Exception) else "page is empty"
                continue
            try:
                out = _fit(data, width)
                if offset == 0 and rotation:
                    turned = _fit(data, width, rotation)
            except PageError as exc:
                if offset == 0:
                    problem = str(exc)
                continue
            self._store(self._cache_path(item, index + offset, width), out)
            if offset == 0:
                result = out
                if rotation:
                    self._store(self._cache_path(item, index, width, rotation), turned)
                    result = turned
        if result is None:
            raise PageError(problem or "page could not be read")
        log.debug(
            "Served page %d of item %s (%d pages read in %.2fs)",
            index + 1,
            item["id"],
            len(wanted),
            time.monotonic() - started,
        )
        return result
