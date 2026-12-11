"""Run while the image is built (see the Dockerfile): checks that RapidOCR,
onnxruntime and the models are in place and actually read text, the same way
Glossbox runs OCR (a separate worker process), and that onnxruntime's
telemetry stays off. The build stops if not."""

import subprocess  # noqa: S404 - runs Glossbox's OCR worker with fixed arguments
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from glossbox.metadata.covertext import ocr_engine

command = ocr_engine()
if not command:
    sys.exit("OCR self-test: RapidOCR, onnxruntime or a model file is missing")

with tempfile.TemporaryDirectory() as tmp:
    picture = Path(tmp) / "test.png"
    image = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(image).text(
        (60, 90), "MAY 2012", fill="black", font=ImageFont.load_default(size=110)
    )
    image.save(picture)
    done = subprocess.run(  # noqa: S603 - fixed program and arguments
        [*command, str(picture)],
        capture_output=True,
        timeout=300,
        check=False,
    )

text = done.stdout.decode("utf-8", "replace")
errors = done.stderr.decode("utf-8", "replace")
if "telemetry" in errors.lower():
    sys.exit(f"OCR self-test: onnxruntime telemetry is still on: {errors.strip()!r}")
if done.returncode != 0 or "2012" not in text:
    sys.exit(
        f"OCR self-test failed (exit {done.returncode}): "
        f"{text.strip()!r} {done.stderr.decode('utf-8', 'replace').strip()!r}"
    )
print(f"OCR self-test passed: {text.strip()!r}")
