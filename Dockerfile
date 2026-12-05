# Glossbox container image.
#
# Built and published by GitHub Actions (.github/workflows/build.yml) to
# ghcr.io/ashenkeep/glossbox. You normally never build it by hand.
#
# Base image is pinned to an exact Python release. Renovate will propose
# bumps; you can also pin by digest once you have pulled it once:
#   docker pull python:3.14.9-slim-trixie
#   docker inspect --format '{{index .RepoDigests 0}}' python:3.14.9-slim-trixie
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
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('GLOSSBOX_PORT','8080'), timeout=4)" || exit 1

ENTRYPOINT ["glossbox"]
CMD ["serve"]
