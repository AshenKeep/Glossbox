# Glossbox

A self-hosted, magazine-first library server. Comics and books are supported
too. Glossbox serves your collection over **OPDS** (the catalogue format reader
apps like Panels use), and keeps your files in a normal, browsable folder
structure, so they stay usable even if Glossbox is gone.

Where Glossbox differs from most comic and magazine servers: it will **manage**
the files, not just read them. That means writing metadata into the files
themselves and organising them into a folder layout you choose. Eventually it
will also handle downloads, to replace Pressarr.

> **Status: early.** Glossbox scans your libraries **read-only**, lets you
> browse and read them in the browser, and has an Admin area for scans, logs
> and backups. There is **no login yet**, so run it only on a trusted test
> network. Login and OPDS come next.

## What works now

- Scans one or more libraries (folders) and indexes every supported file:

  | Format | Metadata read from | Cover |
  |---|---|---|
  | PDF | folder layout, PDF info | page 1 rendered |
  | CBZ | `ComicInfo.xml`, folder layout | FrontCover page, or first image |
  | CBR | `ComicInfo.xml`, folder layout | FrontCover page, or first image |
  | CB7, CBT | `ComicInfo.xml`, folder layout | FrontCover page, or first image |
  | EPUB | OPF metadata, folder layout | declared cover image |

- Understands the folder layout `{Title}/{Year}/{Issue} - {Title} {Release Date}`,
  for example `Wired/2026/03 - Wired 2026-03.pdf` or
  `Wired/2026/Summer - Wired 2026-06.pdf`. The naming format will be
  configurable from the admin page later.
- Rescans are quick: unchanged files (same size and modified time) are skipped.
- Three kinds of scan, from the buttons on Admin → Status, the API or the CLI:

  | Scan | What it reads |
  |---|---|
  | **Scan now** | New and changed files (also runs on start-up and on the schedule) |
  | **Retry failed** | Files that failed last time, plus new and changed files. Use it after replacing bad files |
  | **Full rescan** | Every file, as if the index were empty. Slow on a large library |

- Files are identified by their contents, not their extension. A RAR archive
  named `.cbz` still opens, with a warning suggesting the right extension.
  Files that are empty or all zero bytes are reported as probably incomplete
  downloads.
- RAR archives that libarchive can't open (for example older solid RAR files)
  are read with The Unarchiver's open-source `lsar`/`unar` tools. Partly
  damaged archives are still indexed, flagged with how many files inside
  failed their checksum.
- Covers are stored as small JPEG thumbnails under `config/covers`.
- Scheduled, consistent backups of the database, with restore from the web
  page or the command line (see [Backups](#backups-and-restore)).
- **Web interface** (light and dark, works on phones):
  - A **library switcher** in the top bar. Glossbox goes back to the library
    and view you used last.
  - Six ways to browse, chosen per library under **Admin → Libraries**;
    readers switch between them with tabs:

    | View | What you see |
    |---|---|
    | **Folders** (default) | The folders exactly as they are laid out on your drive, for example Time → 2020 → each issue |
    | **Titles** | Issues grouped by the title stored inside each file, then by year. Issues saved in the wrong folder still show up under the right title |
    | **Series folders** | Every folder that holds issues becomes its own series, however deep it sits. A year folder shows on its own, for example “2020” |
    | **Publishers** | Pick a publisher, then one of its titles, then a year |
    | **Years** | Pick a year to see everything released that year |
    | **All issues** | Every issue in the library in one big grid |

  - **Sorting:** lists of issues go by issue number when the files have
    numbers that don't repeat (most comics), otherwise by release date, oldest
    first. Grids of titles, folders or years go by release date, newest
    first. The **Sort** dropdown also offers volume then issue number, the
    title stored in the file, file or folder name, publisher, page count and
    recently added. Your choice is remembered in your browser for that
    library, view and kind of page.
  - **Filters:** narrow any view by publisher, year, genre, tag, story arc,
    character, writer, artist (penciller, inker, colourist or cover artist)
    or status (reads fine / worth a look / unreadable). Active filters show
    as chips you can remove, and stay on while you move between folders,
    views and pages. A filter only appears when the library has values for
    it. Clicking a writer, character, publisher and so on in an issue's
    details shows everything with that value.
  - Admins choose per library which views, sort options and filters are
    offered (**Admin → Libraries → Sort options and filters**). Magazine
    libraries start with publisher, year, tag, writer and status filters;
    comic libraries with all of them.
  - Folders use `folder.jpg` / `cover.jpg` / `poster.jpg` (or `.png`) as their
    cover if present, otherwise the newest issue's cover.
  - **Clicking an issue opens its details in a pop-up** over the grid: cover,
    details, any warning or error, **Read** and **Download**. Close it with the
    X, Esc, a click outside or the browser's Back button; you stay where you
    were. ‹ › (or the arrow keys) step through the issues on the page. The
    address holds `?item=`, so the link can be shared or refreshed.
- **Web reader** for PDFs and comic archives:
  - Modes: single page, two-page spread, vertical scroll. In a spread the
    cover and any wide page (a double-page scan) show on their own, and a
    pair never runs off the screen. Fit screen, fit width or fit height.
    Left-to-right or right-to-left.
  - **Zoom:** − / + buttons (click the percentage to reset), the `+` `-` `0`
    keys, Ctrl + mouse wheel or trackpad pinch, double-click or double-tap a
    spot, or pinch on a touch screen. Zoomed pages are fetched at a higher
    resolution so small text stays sharp. Scroll bars appear whenever the page
    is bigger than the window, and you can drag the page to move around. The
    zoom stays as you turn pages.
  - Keys: arrows turn pages; Page Up/Down and Space scroll a big page first,
    then turn; Home/End; `1` `2` `3` modes; `F` fit; `R` direction; Enter full
    screen; Esc back. On touch screens, tap the left or right third to turn
    pages and the middle to show or hide the controls (while zoomed in, a tap
    only shows or hides the controls).
  - The ← button (and Esc) take you back to where you opened the issue, with
    its pop-up open.
  - Pages are prepared on the server as JPEGs sized to your screen and cached
    in `config/cache/pages` (`GLOSSBOX_PAGE_CACHE_MB`). A damaged page shows a
    placeholder; the rest of the issue still reads.
  - Mode, fit and direction are remembered in your browser. Reading position
    is not saved yet.
- **Admin** menu (top right):
  - **Status** (`/admin`): library counts, a live scan progress bar (files
    done, percent, time left), last scan results, recently added covers,
    files that failed to read (with a plain-English reason), and the
    **Scan now / Retry failed / Full rescan** buttons.
  - **Libraries** (`/admin/libraries`): which browse views each library offers
    and which one opens first.
  - **Logs** and **Backups** pages, and the API docs.
- When an archive's cover page is damaged, the next pages are tried and the
  item gets a warning instead of an error.
- Times are shown in your time zone (`TZ`), on pages, in logs, scan reports
  and backup file names.
- Readable log files and per-scan reports, viewable and downloadable from
  the **Logs** page (see [Logs](#logs)).
- **Never writes to your library.** The scanner opens files read-only, and the
  example compose file mounts the shares read-only as well.
- Safety checks:
  - If a library folder is missing, the scan stops and the index is left alone.
  - If a library folder is suddenly empty (for example an unmounted share),
    nothing is removed from the index.
  - Synology `@eaDir`, `#recycle` and hidden folders are skipped.
  - One damaged file is recorded with its error and the scan carries on.

## Quick start (Docker Compose)

The image is published to `ghcr.io/ashenkeep/glossbox` by GitHub Actions, so
you only pull it. There is no building on your server.

1. Copy the example settings, and create the data folders:
   `cp .env.example .env && mkdir -p config logs backups`
   Creating them yourself makes your user (uid 1000) their owner. If Docker
   creates them, root owns them, and Glossbox cannot write there.
2. Edit `.env` and fill in your NAS address, share paths and a read-only NAS user.
3. If the GitHub package is private, log in once (see
   [Pulling a private image](#pulling-a-private-image)).
4. Start the container:
   `docker compose up -d`
5. Watch the first scan in the logs:
   `docker compose logs -f glossbox`
6. Open Glossbox (the first library opens; scan progress is under
   **Admin → Status**):
   `http://<host>:8080/`
   Use `http://`, not `https://`. Glossbox serves plain HTTP; HTTPS comes from
   a reverse proxy in front of it when it is exposed.

Everything Glossbox keeps is in plain folders next to the compose file:

| Folder | Inside the container | Holds |
|---|---|---|
| `./config` | `/config` | `glossbox.db` (the index, users and settings) and `covers/` |
| `./logs` | `/logs` | Log files and scan reports |
| `./backups` | `/backups` | Backup zips (can be a NAS share instead, see [Backups](#backups-and-restore)) |

Docker connects the library shares itself (CIFS volumes in `docker-compose.yml`),
so nothing has to be mounted on the host. If a share fails to mount, check the
share path and credentials. On some hosts the `cifs-utils` package also needs
to be installed.

## Builds and releases (GitHub Actions)

`.github/workflows/build.yml` runs on GitHub. **Releases are automatic:** the
version number in `pyproject.toml` is the trigger, and there is nothing to tag
by hand.

| You do | GitHub Actions does | Image tag published |
|---|---|---|
| Push any commit, any branch | lint, tests, then build | `ghcr.io/ashenkeep/glossbox:sha-<short commit>` |
| Push to `main` with a **new** version in `pyproject.toml` | lint, tests, build, then creates the `v<version>` git tag and a GitHub Release (notes taken from `CHANGELOG.md`) | `ghcr.io/ashenkeep/glossbox:<version>` plus the `sha-` tag |
| Push to `main` with an already-released version | lint, tests, then build | only the `sha-` tag; the version image is never overwritten |
| Open a pull request | lint, tests and a test build | nothing is published |

No floating tags (`latest`, `main`) are published, so compose files always pin
an exact version.

- **Each release** bumps the version in `pyproject.toml` and
  `src/glossbox/__init__.py`, adds a `CHANGELOG.md` section, and updates the
  `image:` tag in `docker-compose.yml`. The tests fail the build if any of
  these disagree, so a mismatched release can't be published.
- **To test one specific commit,** set the compose `image:` to its `sha-` tag.
  The tag is shown in the Actions run and on the repo's Packages page.
- The workflow uses the repository's built-in `GITHUB_TOKEN`. No extra secrets
  need setting up. A tag created by that token does not start a second build.

### Pulling a private image

If the repository is private, its package is private too, and the server must
log in before it can pull:

1. On GitHub, create a classic personal access token with only the
   `read:packages` scope.
   (Settings → Developer settings → Personal access tokens)
2. On the server:
   `docker login ghcr.io -u AshenKeep`
   and paste the token when it asks for a password.

Docker remembers the login for that user. Alternatively, make the package
public on its GitHub package settings page, and no login is needed.

## Configuration

All settings are environment variables. `.env.example` lists every one with an
explanation.

| Variable | Default | Meaning |
|---|---|---|
| `TZ` | `Etc/UTC` | Time zone for times on pages, logs, reports and backup names, e.g. `Australia/Perth` |
| `GLOSSBOX_LIBRARIES` | *(empty)* | Libraries as `Name=/path` or `Name=/path=kind`, separated by `;`. kind: `magazine` (default), `comic`, `book` |
| `GLOSSBOX_CONFIG_DIR` | `/config` | Where the database, covers and page cache live |
| `GLOSSBOX_HOST` | `0.0.0.0` | Address the web server listens on |
| `GLOSSBOX_PORT` | `8080` | Port the web server listens on |
| `GLOSSBOX_LOG_LEVEL` | `info` | `debug`, `info`, `warning`, `error` |
| `GLOSSBOX_SCAN_ON_START` | `true` | Scan when the app starts |
| `GLOSSBOX_SCAN_INTERVAL_MINUTES` | `60` | Rescan interval; `0` turns it off |
| `GLOSSBOX_COVER_WIDTH` | `600` | Cover thumbnail width in pixels (minimum 100) |
| `GLOSSBOX_LOG_DIR` | `/logs` | Where log files and scan reports are written |
| `GLOSSBOX_LOG_RETENTION_DAYS` | `14` | Days of log files and scan reports to keep (minimum 1) |
| `GLOSSBOX_BACKUP_DIR` | `/backups` | Where backup zips are written |
| `GLOSSBOX_BACKUP_INTERVAL_HOURS` | `24` | Make a backup when the newest is older than this; `0` = manual only |
| `GLOSSBOX_BACKUP_KEEP` | `7` | Number of backups to keep (minimum 1) |
| `GLOSSBOX_BACKUP_INCLUDE_COVERS` | `false` | Also back up cover thumbnails |
| `GLOSSBOX_PAGE_CACHE_MB` | `1024` | Disk space for the reader's page cache in `config/cache/pages`; oldest removed first; `0` = off |

Libraries in `GLOSSBOX_LIBRARIES` are added on start-up, and their path or kind
is updated if it changed. A library you remove from the list is **not** deleted
from the index; managing libraries moves to the admin page in a later step.

## Logs

Glossbox writes readable logs to the `logs` folder next to your compose file
(`/logs` inside the container), and shows them on the **Logs** page.

| File | What it holds |
|---|---|
| `glossbox.log` | Today's log. A new file starts at midnight UTC; older days are kept as `glossbox.log.YYYY-MM-DD` |
| `scans/<date>_<time>_<library>.log` | One report for each scan that added, updated or removed files, or hit errors or warnings. Every failed file is listed with a plain-English reason, the technical detail and how the file starts (RAR, zip, zeros...). Files read with a warning (partly damaged, wrong extension) get their own section |

- Files older than `GLOSSBOX_LOG_RETENTION_DAYS` (default 14) are deleted
  automatically.
- Hourly rescans that find nothing new write one line to `glossbox.log` and
  no report.
- Docker health checks, the status page's progress polling and cover-image
  requests are never logged, and
  image-library chatter is filtered out even at `debug` level.
- **On the Logs page,** you can read any file, show only warnings and errors,
  download a single file, or **Download all logs (zip)** for troubleshooting.
- Keep `GLOSSBOX_LOG_LEVEL` on `info` unless you are chasing a problem.
- If the folder is missing or not writable, Glossbox logs to the console only,
  and the Logs page shows a warning.

## Backups and restore

Glossbox backs up its database on a schedule (every 24 hours by default) and
keeps the newest 7. Each backup is one zip in the backups folder:

- `glossbox.db`: a consistent snapshot, taken with SQLite's online backup, so
  it is safe while Glossbox is running and scanning.
- `manifest.json`: Glossbox version, schema version, time, and counts.
- `covers/`: only with `GLOSSBOX_BACKUP_INCLUDE_COVERS=true`. Covers are left
  out by default because a rescan rebuilds them.

A backup is written under a temporary name and only renamed when complete, so
an interrupted backup (for example the NAS dropping) never looks like a good
one. The status page shows when the last backup ran, and warns if backups are
failing or overdue.

**On the Backups page** (`/backups`) you can see the schedule, **Back up now**,
download any backup, or **Restore** one. Restoring:

1. asks you to type `RESTORE` to confirm,
2. pauses scans and backups, and makes a fresh backup of the current state
   first, so you can undo the restore,
3. keeps the current database as `config/glossbox.db.before-restore-<time>`,
4. replaces the database with the backup's copy. Your library files are never
   touched. Run a scan afterwards so the index catches up.

A restore is refused while a scan is running, and a backup made by a newer
Glossbox (newer database schema) is refused until you upgrade.

**From the command line,** for example when the web page won't start:

```
docker compose stop glossbox
docker compose run --rm glossbox backups                      # list them
docker compose run --rm glossbox restore <backup-file> --yes  # restore one
docker compose start glossbox
```

**Backups on the NAS:** the end of `docker-compose.yml` has a commented-out
CIFS volume for this. Uncomment it, point `/backups` at it, and set the
`NAS_BACKUP_*` values in `.env`. It needs a read-write share, so give it a NAS
user that can write to that share only.

## Web pages and API (read-only, no login)

| Method | Path | What it does |
|---|---|---|
| GET | `/` | Opens the library you used last (or the first; `/admin` if there are none) |
| GET | `/library/{id}?view=&path=&q=&sort=&page=&f_*=` | Browse a library. `view`: `folders`, `titles`, `series`, `publishers`, `years`, `issues`. `path`: folder inside the library. `sort`: `number`, `volume`, `released-asc`, `released`, `title`, `name`, `name-desc`, `publisher`, `pages`, `recent`. Filters: `f_publisher` (`-` = none), `f_year` (`0` = unknown), `f_genre`, `f_tag`, `f_story_arc`, `f_character`, `f_writer`, `f_artist`, `f_status` (`ok`, `check`, `unreadable`) |
| GET | `/library/{id}/series?name=&year=` | Titles view: one title's years, or one year's issues |
| GET | `/library/{id}/folder-art?path=` | A folder's `folder.jpg` (or similar) |
| GET | `/admin/libraries` | Browse views per library (HTML) |
| GET | `/item/{id}` | One issue as a full page (for direct links), with Back to its folder |
| GET | `/item/{id}/panel` | The issue details for the pop-up (HTML fragment) |
| GET | `/item/{id}/download` | Download the original file |
| GET | `/read/{id}?back=` | Web reader. `back`: where its ← button goes (a path on this site) |
| GET | `/admin` | Status page: scans, progress, errors (HTML) |
| GET | `/logs` | Log files and scan reports (HTML) |
| GET | `/logs/view?file=` | Read a log file or scan report in the browser |
| GET | `/logs/download?file=` | Download one log file |
| GET | `/logs/download-all` | Download every log file as one zip |
| GET | `/backups` | Backups: schedule, list, back up now (HTML) |
| GET | `/backups/restore?file=` | Restore page for one backup, with confirmation (HTML) |
| GET | `/backups/download?file=` | Download one backup |
| GET | `/api/v1/libraries` | Libraries and their browse view settings |
| PUT | `/api/v1/libraries/{id}/views` | Set views, sort options and filters: JSON `{"enabled": ["folders", "titles"], "default": "folders", "sorts": ["number", "released"], "filters": ["publisher", "year"]}` (`sorts` and `filters` optional) |
| GET | `/api/v1/backups` | List backups (JSON) |
| POST | `/api/v1/backup` | Make a backup now |
| POST | `/api/v1/backups/restore` | Restore: JSON `{"file": "...", "confirm": "RESTORE"}` |
| GET | `/healthz` | Health check (used by the Docker `HEALTHCHECK`) |
| GET | `/api/v1/stats` | Item counts per library, the last scan of each, and progress of a running scan |
| GET | `/api/v1/items?library=&errors_only=&limit=&offset=` | List indexed items |
| GET | `/api/v1/items/{id}/cover` | Cover thumbnail (JPEG) |
| GET | `/api/v1/items/{id}/pages` | Number of pages |
| GET | `/api/v1/items/{id}/pages/{n}?w=` | Page `n` (from 1) as a JPEG about `w` pixels wide. `422` if the page is damaged |
| POST | `/api/v1/scan?library=&mode=` | Start a scan in the background. `mode`: `normal` (default), `retry-failed` or `full`. `409` if one is running |

Interactive API docs: `http://<host>:8080/docs`

## Command line

Inside the container (`docker compose exec glossbox glossbox <command>`):

| Command | What it does |
|---|---|
| `glossbox serve` | Run the web server and scheduled scans (the default) |
| `glossbox scan [--library NAME] [--full \| --retry-failed]` | Scan once and print a summary |
| `glossbox stats` | Print item counts per library |
| `glossbox backup` | Make a backup now |
| `glossbox backups` | List backups |
| `glossbox restore <file> --yes` | Restore a backup (stop the running container first) |

## Roadmap

1. Repo skeleton and read-only scanner (done)
2. **Web UI and reader** ← *this release*; next: login (admin and user roles),
   per-user library access, saved reading position
3. OPDS catalogue for Panels: browse by library, title and year, covers, downloads
4. Metadata editing, written into the files (ComicInfo.xml, PDF XMP, EPUB OPF)
5. Configurable naming and an organiser (rename and move files to the layout)
6. Downloads (Pressarr replacement)
7. Finer access control (by tag or title)

## Development

```
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt && pip install -e .
pytest            # tests build their own sample files
ruff check . && ruff format --check .
```

For CBR, CB7 and CBT support during development you need `libarchive` and
`unar` (which provides `lsar` and `unar`) installed on your machine. The
Docker image includes both.

To build the image locally for experiments: `docker build -t glossbox:dev .`
Normal builds happen on GitHub (see above).

See [docs/architecture.md](docs/architecture.md) for how the pieces fit together.
