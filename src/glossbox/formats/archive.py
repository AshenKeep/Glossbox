"""Comic archive readers: CBZ (zip), CBR (rar), CB7 (7z), CBT (tar).

CBZ uses Python's built-in zipfile. The others use libarchive (the library
behind bsdtar). Some RAR archives that libarchive cannot read (for example
older solid RAR3 files) fall back to the `unar` tool via the rarfile package.

Nothing is extracted to disk: only the cover image and ComicInfo.xml are read
into memory.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from PIL import Image

from glossbox.formats.base import (
    MAX_COVER_BYTES,
    FormatError,
    ItemMeta,
    is_image_name,
    natural_key,
    parse_comicinfo,
)


def _pick_cover(names: list[str], cover_index: int | None) -> str | None:
    images = sorted((n for n in names if is_image_name(n)), key=natural_key)
    if not images:
        return None
    if cover_index is not None and 0 <= cover_index < len(images):
        return images[cover_index]
    return images[0]


def _finish(meta: ItemMeta, image_count: int, cover_bytes: bytes | None) -> ItemMeta:
    if image_count == 0:
        raise FormatError("archive contains no images")
    if not meta.page_count:
        meta.page_count = image_count
    if cover_bytes:
        try:
            img = Image.open(io.BytesIO(cover_bytes))
            img.load()
            meta.cover = img.convert("RGB")
        except Exception as exc:  # noqa: BLE001 - any decode failure just means no cover
            raise FormatError(f"cover image could not be decoded: {exc}") from exc
    return meta


def _comicinfo_name(names: list[str]) -> str | None:
    for name in names:
        if name.rsplit("/", 1)[-1].lower() == "comicinfo.xml":
            return name
    return None


def read_cbz(path: Path) -> ItemMeta:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise FormatError(f"cannot open zip: {exc}") from exc
    with zf:
        infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}
        names = list(infos)
        meta, cover_index = ItemMeta(), None
        ci = _comicinfo_name(names)
        if ci and infos[ci].file_size < 1024 * 1024:
            meta, cover_index = parse_comicinfo(zf.read(ci))
        cover_name = _pick_cover(names, cover_index)
        cover_bytes = None
        if cover_name:
            if infos[cover_name].file_size > MAX_COVER_BYTES:
                raise FormatError("cover image is unreasonably large")
            try:
                cover_bytes = zf.read(cover_name)
            except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
                raise FormatError(f"cannot read cover: {exc}") from exc
        image_count = sum(1 for n in names if is_image_name(n))
        return _finish(meta, image_count, cover_bytes)


def _read_with_libarchive(path: Path) -> ItemMeta:
    import libarchive  # imported here so the app starts even if libarchive is missing

    # Pass 1: list names. Archives are read as a stream, so we need the full
    # list before we know which image sorts first.
    with libarchive.file_reader(str(path)) as archive:
        names = [e.pathname for e in archive if e.isfile]

    ci = _comicinfo_name(names)
    meta, cover_index = ItemMeta(), None

    comicinfo_bytes = None
    if ci:
        with libarchive.file_reader(str(path)) as archive:
            for entry in archive:
                if entry.pathname == ci:
                    comicinfo_bytes = b"".join(entry.get_blocks())
                    break
    if comicinfo_bytes:
        meta, cover_index = parse_comicinfo(comicinfo_bytes)

    cover_name = _pick_cover(names, cover_index)
    cover_bytes = None
    if cover_name:
        with libarchive.file_reader(str(path)) as archive:
            for entry in archive:
                if entry.pathname == cover_name:
                    if entry.size and entry.size > MAX_COVER_BYTES:
                        raise FormatError("cover image is unreasonably large")
                    cover_bytes = b"".join(entry.get_blocks())
                    break
    image_count = sum(1 for n in names if is_image_name(n))
    return _finish(meta, image_count, cover_bytes)


def _read_rar_with_unar(path: Path) -> ItemMeta:
    import rarfile

    rarfile.tool_setup(
        unrar=False, unar=True, bsdtar=False, sevenzip=False, sevenzip2=False, force=True
    )
    try:
        rf = rarfile.RarFile(str(path))
    except (rarfile.Error, OSError) as exc:
        raise FormatError(f"cannot open rar: {exc}") from exc
    with rf:
        infos = {i.filename: i for i in rf.infolist() if not i.is_dir()}
        names = list(infos)
        meta, cover_index = ItemMeta(), None
        ci = _comicinfo_name(names)
        if ci:
            meta, cover_index = parse_comicinfo(rf.read(ci))
        cover_name = _pick_cover(names, cover_index)
        cover_bytes = None
        if cover_name:
            if infos[cover_name].file_size > MAX_COVER_BYTES:
                raise FormatError("cover image is unreasonably large")
            cover_bytes = rf.read(cover_name)
        image_count = sum(1 for n in names if is_image_name(n))
        return _finish(meta, image_count, cover_bytes)


def read_libarchive(path: Path) -> ItemMeta:
    """CBR, CB7 and CBT."""
    try:
        return _read_with_libarchive(path)
    except FormatError:
        raise
    except Exception as first_error:  # noqa: BLE001 - libarchive raises its own types
        if path.suffix.lower() != ".cbr":
            raise FormatError(f"cannot read archive: {first_error}") from first_error
        try:
            return _read_rar_with_unar(path)
        except FormatError as second_error:
            raise FormatError(
                f"cannot read rar (libarchive: {first_error}; unar: {second_error})"
            ) from second_error
        except Exception as second_error:  # noqa: BLE001
            raise FormatError(
                f"cannot read rar (libarchive: {first_error}; unar: {second_error})"
            ) from second_error
