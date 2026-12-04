# Changelog

All notable changes to Glossbox are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## [0.1.5] - 2026-12-04

### Added
- **Retry failed** and **Full rescan**, alongside **Scan now**, on the
  status page; on the API as `POST /api/v1/scan?mode=retry-failed|full`; and
  on the CLI as `glossbox scan --retry-failed` / `--full`. The scan type is
  shown in the scan report and stored with each scan.
- **Files are identified by their contents, not their extension.** A RAR
  archive named `.cbz` (or a zip named `.cbr`) is now read, with a warning
  suggesting the right extension.
- **Incomplete downloads detected:** files that are empty or all zero bytes
  are reported as "most likely an incomplete download" instead of "no images".
- **Open-source fallback reader for RAR and other archives:** when libarchive
  can't open an archive (for example older solid RAR files), Glossbox calls
  The Unarchiver's `lsar` and `unar` directly (LGPL, already in the image).
- **Partly damaged archives** read by the fallback are checked with
  `lsar -t`. They are indexed, but flagged with how many files inside failed
  their checksum.
- **Warnings:** a new `warning` field on items (database schema v2, migrated
  automatically). Scan reports have a "Read, but worth a look" section.
- Error details now include how the file starts (RAR, zip, zeros, or the
  first bytes in hex), so odd files need no manual checking.

### Fixed
- Downloading today's `glossbox.log` from the Logs page failed with
  "Too much data for declared Content-Length", because the file grew during the
  download (the download itself logs a line). Downloads now send a snapshot.
- The status page's progress check every 2 seconds during a scan filled the
  log (`GET /api/v1/stats`). Those requests are no longer logged.
- When both archive readers failed, the explanation could wrongly say "the
  archive opened". It now says neither reader could open it.

### Removed
- The `rarfile` Python package. The Unarchiver's tools are called directly
  instead; the Python wrapper was cutting reads short on some RAR files.

## [0.1.4] - 2026-12-04

### Changed
- **The config folder is now a plain mounted folder**, `./config:/config`, like
  `./logs`, instead of a hidden named Docker volume. It holds the database
  and cover thumbnails. See the upgrade note below to keep your existing
  index.
- The image no longer declares `VOLUME /config`, so Docker can never create a
  hidden anonymous volume for it.

### Added
- **Scheduled backups** to a mountable `/backups` folder
  (`GLOSSBOX_BACKUP_DIR`), every `GLOSSBOX_BACKUP_INTERVAL_HOURS` (default 24),
  keeping the newest `GLOSSBOX_BACKUP_KEEP` (default 7). Each backup is a zip
  with a consistent SQLite snapshot and a manifest. Cover thumbnails are
  included only with `GLOSSBOX_BACKUP_INCLUDE_COVERS=true`. Backups are
  written under a temporary name and renamed when complete.
- **Restore** from the new Backups page (type `RESTORE` to confirm). It makes
  a safety backup of the current state first, keeps the previous database as
  `glossbox.db.before-restore-<time>`, upgrades an older backup's schema, and
  is refused while a scan runs or for backups from a newer Glossbox.
- **Backups page** (`/backups`): schedule, list, Back up now, download,
  restore.
- CLI: `glossbox backup`, `glossbox backups`, `glossbox restore <file> --yes`.
- The status page shows the age of the last backup, and warns when backups
  fail, are overdue, or the folder is not writable.
- `docker-compose.yml` has a commented-out CIFS volume for keeping backups on
  the NAS.

### Upgrade from 0.1.3
The old named volume still holds your existing index. Either copy it into
`./config` (the steps are in the release instructions), or start with an
empty `./config` and let the first scan rebuild the index.

## [0.1.3] - 2026-12-04

### Changed
- **Releases are automatic.** Pushing to `main` with a new version number in
  `pyproject.toml` now publishes `ghcr.io/ashenkeep/glossbox:<version>`,
  creates the `v<version>` git tag, and creates a GitHub Release with this
  CHANGELOG section as its notes. No manual tagging is needed.
- Version images are never overwritten. Later pushes with the same version
  only publish `sha-` tags.
- Builds no longer trigger on pushed tags; the version in `pyproject.toml` is
  the only release trigger.

### Added
- Tests that fail the build if the version in `pyproject.toml`, the package,
  `CHANGELOG.md` and `docker-compose.yml` disagree.

### Notes
- 0.1.2 was never published as a version image because its tag was never
  pushed. Its changes (log files, scan reports, Logs page) are in 0.1.3.

## [0.1.2] - 2026-12-04

### Added
- Log files in a mountable `/logs` folder (`GLOSSBOX_LOG_DIR`):
  - `glossbox.log` uses readable, aligned lines with a component label
    (APP, SCAN, WEB). It rotates daily at midnight UTC.
  - Scan reports in `scans/`, one per scan that changed something or hit
    errors, listing every failed file with a plain-English reason, the
    technical detail and the file size.
  - Old files are removed after `GLOSSBOX_LOG_RETENTION_DAYS` (default 14).
- **Logs** page (`/logs`): read any log or report in the browser, filter to
  warnings and errors, download one file, or download everything as a zip.
- Plain-English explanations of read errors, shown in the logs, the scan
  reports and the status page's error table.
- The scan summary line now includes the duration, for example
  `Comics finished: 15,657 added, ... 16 errors (3m 20s)`.
- Navigation bar (Status, Logs, API docs) on the web pages.

### Changed
- Docker health checks and cover-image requests are no longer written to the
  log.
- Debug chatter from the image and archive libraries (Pillow, pypdfium2,
  libarchive) is filtered out, even with `GLOSSBOX_LOG_LEVEL=debug`.
- `docker-compose.yml` mounts `./logs` to `/logs`. Create the folder before
  the first start (`mkdir logs`) so the app (uid 1000) can write to it.

## [0.1.1] - 2026-12-04

### Added
- Status page at `/`: libraries with item, cover and error counts, the last
  scan of each library, recently added covers, files that failed to read, and
  a **Scan now** button. It is a single self-contained HTML page with no build
  step, and it follows the browser's light or dark mode.

### Fixed
- Opening `http://<host>:8080/` returned `{"detail":"Not Found"}` because
  there was no page at `/`. It now shows the status page.
- `.env.example` held real network details. It now holds placeholders only
  (`0.0.0.0`, `change-me`). Real values belong only in your local `.env`,
  which git ignores.

### Notes
- Glossbox serves plain **HTTP** only. Opening it with `https://` fails with
  `SSL_ERROR_RX_RECORD_TOO_LONG`. HTTPS comes from a reverse proxy in front of
  it (for example Pangolin) when it is exposed.

## [0.1.0] - 2026-12-03

First release: repo skeleton and read-only scanner (roadmap Step 1).

### Added
- Library scanner for PDF, CBZ, CBR, CB7, CBT and EPUB. It is strictly
  read-only and never modifies library files.
- Metadata from ComicInfo.xml (comics), OPF (EPUB), the PDF info dictionary,
  and the folder layout `{Title}/{Year}/{Issue} - {Title} {Release Date}`.
- Cover thumbnails (JPEG) stored under `/config/covers`.
- Incremental rescans: files with unchanged size and modified time are skipped.
- Safety guards: a missing library folder fails the scan without touching the
  index; an empty folder never wipes the index; NAS system folders
  (`@eaDir`, `#recycle`) and hidden folders are skipped; damaged files are
  recorded with their error.
- XML from files is parsed with defusedxml, so hostile ComicInfo or OPF files
  (for example entity "billion laughs" attacks) are refused.
- SQLite database with schema migrations. Tables for users, roles and
  per-user library access are created ready for Step 2.
- Read-only JSON API: `/healthz`, `/api/v1/stats`, `/api/v1/items`,
  `/api/v1/items/{id}/cover`, `POST /api/v1/scan`.
- CLI: `glossbox serve`, `glossbox scan`, `glossbox stats`.
- Scheduled scans (`GLOSSBOX_SCAN_INTERVAL_MINUTES`) and scan on start.
- Dockerfile (Python 3.14.9 slim, non-root user, health check).
- GitHub Actions workflow (`.github/workflows/build.yml`): lint and tests on
  every push and pull request. Each push publishes
  `ghcr.io/ashenkeep/glossbox:sha-<commit>`, and `v*` tags also publish
  `ghcr.io/ashenkeep/glossbox:<version>`. No floating tags are published.
- `docker-compose.yml` that pulls the pinned image from GHCR and mounts the
  NAS shares read-only through Docker-native CIFS volumes.

### Known limitations
- No login yet: run only on a trusted network.
- No OPDS feed or web UI yet (Steps 2 and 3).
- Libraries are configured through an environment variable until the admin
  page exists.
