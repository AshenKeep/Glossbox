"""Cover thumbnails, stored as JPEG files under <config>/covers/."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

# Guard against "decompression bomb" images (tiny files that expand to huge
# pixel counts). 200 megapixels is far beyond any real magazine page.
Image.MAX_IMAGE_PIXELS = 200_000_000


def cover_relpath(item_id: int) -> str:
    # Spread files over 256 sub-folders so no single folder gets huge.
    return f"{item_id % 256:02x}/{item_id}.jpg"


def save_cover(covers_dir: Path, item_id: int, image: Image.Image, width: int) -> str:
    rel = cover_relpath(item_id)
    target = covers_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    img = image
    if img.width > width:
        height = max(1, round(img.height * width / img.width))
        img = img.resize((width, height), Image.Resampling.LANCZOS)
    tmp = target.with_suffix(".tmp")
    img.convert("RGB").save(tmp, "JPEG", quality=85, optimize=True)
    tmp.replace(target)
    return rel


def delete_cover(covers_dir: Path, rel: str | None) -> None:
    if not rel:
        return
    try:
        (covers_dir / rel).unlink()
    except FileNotFoundError:
        pass
