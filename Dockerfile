# Glossbox container image.
#
# Built and published by GitHub Actions (.github/workflows/build.yml) to
# ghcr.io/ashenkeep/glossbox. You normally never build it by hand.
#
# Base image is pinned to an exact Python release. Renovate will propose
# bumps; you can also pin by digest once you have pulled it once:
#   docker pull python:3.14.9-slim-trixie
#   docker inspect --format '{{index .RepoDigests 0}}' python:3.14.9-slim-trixie

# ---- ocrs: the OCR engine, built from source -------------------------------
# ocrs (MIT/Apache 2.0, https://github.com/robertknight/ocrs) reads the date
# off scanned magazine covers. It is written in Rust, so it is compiled here
# and only the finished program is copied into the image below. Versions are
# pinned; --locked builds with the exact dependency versions ocrs-cli shipped.
FROM rust:1.97.1-slim-trixie AS ocrs
ARG OCRS_VERSION=0.14.0
RUN cargo install ocrs-cli --version "${OCRS_VERSION}" --locked --root /opt/ocrs

# ---- Glossbox ----------------------------------------------------------------
FROM python:3.14.9-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GLOSSBOX_CONFIG_DIR=/config \
    GLOSSBOX_LOG_DIR=/logs \
    GLOSSBOX_BACKUP_DIR=/backups \
    GLOSSBOX_PORT=8080

# tzdata:          time zone data, so TZ (e.g. Europe/London) shows local times
# libarchive13t64: reads CBR / CB7 / CBT archives
# unar:            lsar/unar (The Unarchiver, LGPL): fallback reader for archives
#                  libarchive cannot open, e.g. older solid RAR files
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       ca-certificates tzdata libarchive13t64 unar \
    && rm -rf /var/lib/apt/lists/*

# OCR: the ocrs program from the build stage above, plus its two models
# (text detection and text recognition, CC BY-SA 4.0, see
# third_party/ocrs-models.txt). The models are downloaded once, here, from a
# fixed commit of https://huggingface.co/robertknight/ocrs and checked against
# their SHA-256; the build stops if either differs. Nothing is downloaded when
# Glossbox runs. GLOSSBOX_METADATA_OCR=false turns OCR off.
COPY --from=ocrs /opt/ocrs/bin/ocrs /usr/local/bin/ocrs
ADD --chmod=644 \
    --checksum=sha256:c15df092060abe9417929b04eaf552b98946e15144036b3c83b09a3bf4d5d5a7 \
    https://huggingface.co/robertknight/ocrs/resolve/0ab539ff43cc2e95f017103649bca7be14710dcf/text-detection-ssfbcj81.onnx \
    /opt/ocrs/text-detection.onnx
ADD --chmod=644 \
    --checksum=sha256:3774cdfe8ba082a17c181d5ab0698f3ff2fd0def07cd2b9134faec9b1a191919 \
    https://huggingface.co/robertknight/ocrs/resolve/0ab539ff43cc2e95f017103649bca7be14710dcf/text-rec-checkpoint-s52qdbqt.onnx \
    /opt/ocrs/text-recognition.onnx
COPY third_party/ocrs-models.txt /opt/ocrs/NOTICE.txt
# ADD --chmod also sets the folder it creates, which would leave /opt/ocrs
# without the "x" bit the app user needs to open it, so set it here.
RUN chmod 755 /opt/ocrs && chmod 644 /opt/ocrs/*

# Run as an unprivileged user, uid/gid 1000. docker-compose.yml mounts the
# CIFS shares with uid=1000,gid=1000 to match.
ARG APP_UID=1000
ARG APP_GID=1000
RUN groupadd --gid "${APP_GID}" glossbox \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --no-create-home --shell /usr/sbin/nologin glossbox \
    && mkdir -p /config /logs /backups \
    && chown glossbox:glossbox /config /logs /backups

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps .

USER glossbox

# Check OCR works before the image is published: draw "MAY 2012" and read it.
# Runs as the app user, so files it can't read fail the build too.
RUN --mount=type=bind,source=docker/ocr-selftest.py,target=/tmp/ocr-selftest.py \
    python /tmp/ocr-selftest.py

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('GLOSSBOX_PORT','8080'), timeout=4)" || exit 1

ENTRYPOINT ["glossbox"]
CMD ["serve"]
