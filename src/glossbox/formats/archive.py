"""Comic archive readers: zip (CBZ), RAR (CBR), 7z (CB7) and tar (CBT).

- zip: Python's built-in zipfile.
- RAR, 7z, tar: libarchive (the library behind bsdtar) first.
- Anything libarchive cannot open (for example older "solid" RAR files) falls
  back to The Unarchiver's command-line tools, called directly: `lsar` to list
  the contents and `unar` to stream single files out. Both are LGPL.

When the fallback was needed, `lsar -t` checks every file in the archive, so
partly damaged archives are still indexed but flagged with a warning.

Nothing is extracted to disk: only the cover image and ComicInfo.xml are read
into memory.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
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


LSAR_TIMEOUT = 120  # seconds to list an archive
UNAR_TIMEOUT = 120  # seconds to pull one file out
TEST_TIMEOUT = 600  # seconds to integrity-check a whole archive


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(  # noqa: S603 - fixed tool names, path passed as one argument
            args, capture_output=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise FormatError(f"{args[0]} is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise FormatError(f"{args[0]} took longer than {timeout}s") from exc


def _unar_list(path: Path) -> list[dict]:
    proc = _run(["lsar", "-j", "--", str(path)], LSAR_TIMEOUT)
    try:
        data = json.loads(proc.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise FormatError(f"lsar output was not readable: {exc}") from exc
    entries = data.get("lsarContents")
    if proc.returncode != 0 or entries is None:
        msg = proc.stderr.decode("utf-8", "replace").strip() or "archive format not recognised"
        raise FormatError(f"lsar could not list it: {msg}")
    return [
        e for e in entries if not e.get("XADIsDirectory") and "XADIndex" in e and "XADFileName" in e
    ]


def _unar_extract(path: Path, index: int, limit: int) -> bytes:
    proc = _run(["unar", "-q", "-o", "-", "-i", "--", str(path), str(index)], UNAR_TIMEOUT)
    if proc.returncode != 0 or not proc.stdout:
        msg = proc.stderr.decode("utf-8", "replace").strip() or f"exit code {proc.returncode}"
        raise FormatError(f"unar could not extract entry {index}: {msg}")
    if len(proc.stdout) > limit:
        raise FormatError("cover image is unreasonably large")
    return proc.stdout


_TEST_SUMMARY = re.compile(rb"(\d+) passed, (\d+) failed")


def integrity_warning(path: Path) -> str | None:
    """Run `lsar -t`. Returns a warning if any files inside fail their checksum."""
    try:
        proc = _run(["lsar", "-t", "--", str(path)], TEST_TIMEOUT)
    except FormatError as exc:
        return f"could not run the integrity check: {exc}"
    match = _TEST_SUMMARY.search(proc.stdout)
    if not match:
        return None
    passed, failed = int(match.group(1)), int(match.group(2))
    if failed:
        return (
            f"{failed} of {passed + failed} files inside failed their checksum "
            "(partly damaged); some pages may not display. Re-download if possible."
        )
    return None


def read_with_unar(path: Path) -> ItemMeta:
    """Read any archive The Unarchiver understands, using lsar + unar."""
    entries = _unar_list(path)
    if not entries:
        raise FormatError("lsar found no files inside")
    by_name = {e["XADFileName"]: e for e in entries}
    names = list(by_name)
    meta, cover_index = ItemMeta(), None
    ci = _comicinfo_name(names)
    if ci and int(by_name[ci].get("XADFileSize", 0) or 0) < 1024 * 1024:
        try:
            meta, cover_index = parse_comicinfo(
                _unar_extract(path, by_name[ci]["XADIndex"], 1024 * 1024)
            )
        except FormatError:
            meta, cover_index = ItemMeta(), None
    cover_name = _pick_cover(names, cover_index)
    cover_bytes = None
    if cover_name:
        entry = by_name[cover_name]
        if int(entry.get("XADFileSize", 0) or 0) > MAX_COVER_BYTES:
            raise FormatError("cover image is unreasonably large")
        cover_bytes = _unar_extract(path, entry["XADIndex"], MAX_COVER_BYTES)
    image_count = sum(1 for n in names if is_image_name(n))
    return _finish(meta, image_count, cover_bytes)


def read_libarchive(path: Path) -> ItemMeta:
    """RAR, 7z and tar: libarchive first, then lsar/unar if libarchive fails."""
    try:
        return _read_with_libarchive(path)
    except FormatError as first_error:
        # libarchive opened it but found a problem we can't get past by retrying
        # (no images, oversized cover). Try unar only if libarchive saw nothing.
        if "no images" not in str(first_error):
            raise
        libarchive_problem: Exception = first_error
    except Exception as exc:  # noqa: BLE001 - libarchive raises its own types
        libarchive_problem = exc
    try:
        meta = read_with_unar(path)
    except FormatError as second_error:
        if "archive contains no images" in str(second_error):
            # unar read the archive fine; there simply are no pages in it.
            raise
        raise FormatError(
            f"cannot read archive (libarchive: {libarchive_problem}; unar: {second_error})"
        ) from second_error
    meta.warning = integrity_warning(path)
    return meta
