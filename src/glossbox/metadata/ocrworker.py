"""Read the words in one picture with RapidOCR and print them, one line each.

Run as its own short-lived process (python -m glossbox.metadata.ocrworker
picture.png) so the OCR models, about 600 MB in memory while they work, are
freed as soon as a cover is read, and an out-of-memory kill only ends this
process, never Glossbox itself.

RapidOCR (Apache 2.0, https://github.com/RapidAI/RapidOCR) runs PaddleOCR's
PP-OCR models with onnxruntime. Its package ships the models; every model is
given here by its file path, so nothing is ever downloaded.

Microsoft's onnxruntime builds include usage telemetry, on Linux too: without
the switch below it sets up a device ID and an event store in the home folder.
ORT_DISABLE_TELEMETRY=1 is set before onnxruntime is loaded, and the telemetry
events are switched off again once it is, so nothing is collected or sent.
"""

from __future__ import annotations

import os
import sys
from importlib.util import find_spec
from pathlib import Path

# The models that come inside the rapidocr package (PP-OCRv6 small detection
# and recognition, PP-OCR mobile text-direction classifier).
DETECT_MODEL = "PP-OCRv6_det_small.onnx"
RECOGNISE_MODEL = "PP-OCRv6_rec_small.onnx"
CLASSIFY_MODEL = "ch_ppocr_mobile_v2.0_cls_mobile.onnx"


def model_dir() -> Path | None:
    """The rapidocr package's models folder, or None when it isn't installed."""
    try:
        spec = find_spec("rapidocr")
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.submodule_search_locations:
        return None
    return Path(next(iter(spec.submodule_search_locations))) / "models"


def models() -> dict[str, Path] | None:
    """The three model files, or None when any is missing (or onnxruntime is)."""
    folder = model_dir()
    if folder is None or find_spec("onnxruntime") is None:
        return None
    found = {
        "Det": folder / DETECT_MODEL,
        "Rec": folder / RECOGNISE_MODEL,
        "Cls": folder / CLASSIFY_MODEL,
    }
    return found if all(p.is_file() for p in found.values()) else None


def no_telemetry() -> None:
    """Switch off onnxruntime's telemetry. Call before onnxruntime is imported."""
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"


def read(picture: Path) -> list[str]:
    no_telemetry()
    import onnxruntime
    from rapidocr import RapidOCR

    onnxruntime.disable_telemetry_events()

    files = models()
    if files is None:
        raise RuntimeError("rapidocr, onnxruntime or a model file is missing")
    params: dict = {"Global.log_level": "error"}
    for part, path in files.items():
        params[f"{part}.model_path"] = str(path)
    result = RapidOCR(params=params)(str(picture))
    return [str(t) for t in (result.txts or ())]


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m glossbox.metadata.ocrworker PICTURE", file=sys.stderr)
        return 2
    try:
        lines = read(Path(argv[0]))
    except Exception as exc:  # noqa: BLE001 - reported to the parent on stderr
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write("\n".join(lines) + ("\n" if lines else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
