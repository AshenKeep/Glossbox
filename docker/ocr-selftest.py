"""Run while the image is built (see the Dockerfile): checks that ocrs and its
two model files are in place and actually read text. The build stops if not."""

import subprocess  # noqa: S404 - runs ocrs with fixed arguments
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from glossbox.metadata.covertext import ocr_engine

engine = ocr_engine()
if not engine:
    sys.exit("OCR self-test: ocrs or a model file is missing")
program, detect, recognise = engine

with tempfile.TemporaryDirectory() as tmp:
    picture = Path(tmp) / "test.png"
    image = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(image).text(
        (60, 90), "MAY 2012", fill="black", font=ImageFont.load_default(size=110)
    )
    image.save(picture)
    done = subprocess.run(  # noqa: S603 - fixed program and arguments
        [program, "--detect-model", str(detect), "--rec-model", str(recognise), str(picture)],
        capture_output=True,
        timeout=120,
        check=False,
    )

text = done.stdout.decode("utf-8", "replace")
if done.returncode != 0 or "2012" not in text:
    sys.exit(
        f"OCR self-test failed (exit {done.returncode}): "
        f"{text.strip()!r} {done.stderr.decode('utf-8', 'replace').strip()!r}"
    )
print(f"OCR self-test passed: {text.strip()!r}")
