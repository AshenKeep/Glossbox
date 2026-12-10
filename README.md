<p align="center"><img src="src/glossbox/static/logo.svg" alt="Glossbox" width="320"></p>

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
> browse and read them in the browser, and has an Admin area for scans, logs,
> backups and users. Everything needs signing in (see [Users and
> sign-in](#users-and-sign-in)). Put HTTPS (a reverse proxy) in front of it
> before exposing it beyond your network. OPDS for reading apps comes next.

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
  `Wired/2026/Summer - Wired 2026-06.pdf`. Comic file names give the issue
  number, volume and year too: `Saga 001 (2012).cbz`,
  `Saga #12 (of 6) (2019) (Digital).cbz`, `Batman v3 015 (2016).cbr`.
  Magazines named `<Title> - <date>` (`Esquire - 2012-05.pdf`,
  `Time - May 2012.pdf`) give the title and date, and month names work
  anywhere in a name (`Time Sept. 1999.pdf`). Folder
  names give the series: an ordering number at the front is dropped
  (`01. Batman`, `02) Robin`, `[03] Nightwing`, `01 Smallville` → Batman,
  Robin, Nightwing, Smallville; `100 Bullets` and `2000 AD` keep theirs), and
  so are years, volumes and issue ranges, which fill in the year and volume
  when the file name has none (`Lucifer (2000)` → Lucifer, 2000;
  `(2023-2024) Captain Marvel Vol 11` → Captain Marvel, volume 11, 2023;
  `Deadpool v1 01-69 (1997-2002)` → Deadpool, volume 1, 1997). These clean
  names are also what the Match tab and automatic matching search for.
  `<series> - Trades` (or `- TPB`, `- One-Shots`, `- Specials`) and
  `(Collection)` are dropped too (`The Boys - Trades` → The Boys). An
  `Annual` (or `Annuals`) subfolder becomes "<series> Annual", and files in
  `Specials`, `One-Shots`, `TPB`, `Trades` and similar subfolders are named by
  their file name or the series folder above. Folders keep showing their
  real names. The naming format will be configurable from the admin page later.
- Rescans are quick: unchanged files (same size and modified time) are skipped.
- **Moved or renamed files keep their entry.** When a file disappears from one
  place and the same file turns up elsewhere in the same library during a
  scan, it keeps its item number (links still work), cover, online matches,
  hand edits and review-list entry; only its path, and the details that come
  from folders, change. The same file means: same size, then the same content
  fingerprint (a hash of the size, start and end of the file), or, for entries
  scanned before 0.2.4 that have no fingerprint yet, the same modified time.
  If two files could fit, the file name decides; if it still isn't clear, it
  is treated as removed plus new rather than guessed. Fingerprints for older
  entries are filled in on normal scans, 1,000 files at a time. A file moved to
  another library starts fresh. Scan reports list moved files (old → new) and
  added files.
- **Libraries scan at the same time**, each on its own, so a long comics scan
  no longer holds up your magazines. The same library never scans twice at
  once.
- Scan reports cover the scan **and the whole library**: how many files are
  unreadable or worth a look overall, and a list of files still unreadable
  from earlier scans (they aren't re-read until they change, so they wouldn't
  show up otherwise).
- Three kinds of scan, for every library at once or one library at a time,
  from the buttons on Admin → Status, the API or the CLI:

  | Scan | What it reads |
  |---|---|
  | **Scan** / **Scan all** | New and changed files (also runs on start-up and on the schedule) |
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
- **Online metadata** for comics (Metron, Comic Vine, Grand Comics Database)
  and magazines (Wikidata, Internet Archive, Google Books): pick a match by
  hand with **Find metadata**, match a whole series at once, and new files
  are matched automatically when the match is certain. See
  [Online metadata](#online-metadata).
- Covers are stored as small JPEG thumbnails under `config/covers`.
- Scheduled, consistent backups of the database, with restore from the web
  page or the command line (see [Backups](#backups-and-restore)).
- **Web interface** (light and dark, works on phones):
  - A **library switcher** in the top bar. Opening Glossbox (or clicking the
    logo) shows the **Home** of the library you used last; picking a library
    from the switcher goes back to the view you used last there.
  - Seven ways to browse, chosen per library under **Admin → Libraries**;
    readers switch between them with tabs:

    | View | What you see |
    |---|---|
    | **Home** (default) | Shelves of covers, each scrolling sideways (arrows, or swipe): **Continue reading** (started, not finished), **Continue series** (the next unread issue of each series or title you've finished an issue of), **Recently added**, **Recent series** (series and titles that just got new issues, with a count), **Discover** (random issues you haven't opened) and **Read again** (finished). About 20 covers each, sized to the window; click a shelf's title for the whole list (up to 200). Empty shelves are left out. Admins pick the shelves per library (**Admin → Libraries → Home shelves**). The reading shelves are each person's own |
    | **Folders** | The folders exactly as they are laid out on your drive, for example Time → 2020 → each issue |
    | **Titles** | Issues grouped by the title stored inside each file, then by year. Issues saved in the wrong folder still show up under the right title |
    | **Series folders** | Every folder that holds issues becomes its own series, however deep it sits. A year folder shows on its own, for example “2020” |
    | **Publishers** | Pick a publisher, then one of its titles, then a year |
    | **Years** | Pick a year to see everything released that year |
    | **All issues** | Every issue in the library in one big grid |

  - **Sorting:** comic issues go by issue number when the files have numbers
    that don't repeat, otherwise by release date, oldest first. Magazine
    issues go newest first. Grids of titles, folders or years go by release
    date, newest first. The **Sort** dropdown also offers volume then issue
    number, the title stored in the file, file or folder name, publisher,
    page count and recently added.
  - **Your sort choice is remembered per folder** (and per title, publisher
    or year), in your browser. The top of a library has its own choice: A–Z
    there doesn't change the inside of a magazine. A folder you haven't set
    follows the nearest folder above it that you have set (so sorting Time
    oldest first also sorts its year folders and issues), and otherwise the
    defaults above.
  - **Folder path and Back:** the path at the top of every folder (each part
    clickable, the current folder in bold) and a **← Back** button that goes
    up one folder.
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
  - **Folder previews:** a folder uses `folder.jpg` / `cover.jpg` /
    `poster.jpg` (or `.png`) if present, otherwise the newest issue's cover.
    Wide or square pictures, such as publisher logos, are shown whole on a
    cover-shaped card in their own background colour instead of being cropped.
    The **⋮** button on a folder tile (on hover; always shown on touch
    screens) opens a picker for that folder:
    - **Choose:** Automatic, latest cover, first cover, a **collage** of the
      four newest covers, or any one issue's cover.
    - **Search:** covers from the metadata sites, or **publisher logos**
      (Wikidata, and Comic Vine with a key). **Google Images ↗** opens Google
      in a new tab with the folder name filled in (Google has no image search
      Glossbox can use directly); copy a picture's address from there.
    - **Link or upload:** paste a picture's address, or upload one from your
      computer or phone.

    Chosen pictures are kept in `config/art` (the library is never written
    to) and are included in backups. Pictures are checked and stored as JPEG
    (up to 20 MB in). Links to this server or your local network are refused,
    so a pasted link can't reach the NAS or router.
  - **Issue covers** show their number in the top corner (`#12`; magazines
    show the month, `May 12`). Hovering over a cover shows:
    - a circle (top left) to **select** it,
    - a pencil (top right) that opens the **Edit** tab,
    - a **Read** button in the middle (files that can be read),
    - the file type (bottom left) and a **⋮ menu** (bottom right) with
      Details, Edit, Match, Read, Download and Select.

    Folder tiles keep their count in the top corner, and their ⋮ (change the
    preview) is bottom right. On a phone or tablet the circle and ⋮ are
    always shown.
  - **Selecting several issues:** click the circles (Shift-click selects a
    range). While anything is selected, clicking a cover selects it instead of
    opening it, and a bar across the top offers:
    - **Select all on this page**,
    - **Edit together:** set the series, volume, year, publisher, imprint,
      format, age rating or language on all of them, and add names and tags
      (or replace them). Only what you fill in changes,
    - **Match:** put them at the front of the matcher queue,
    - **Download:** one zip of the original files, made while it downloads,
    - **Mark read** / **Mark unread** (see [Users and sign-in](#users-and-sign-in)).

    Up to 500 issues at a time, on the page you're on. Esc or ✕ clears the
    selection. **Mark read** / **Mark unread** are there too. Deleting
    files comes later, with file management (see the Roadmap).
  - **Clicking an issue opens its details in a pop-up** over the grid. Close
    it with the X, Esc, a click outside or the browser's Back button; you stay
    where you were. ‹ › (or the arrow keys) step through the issues on the
    page. The address holds `?item=`, so the link can be shared or refreshed.
    The pop-up (and an issue's own page) has tabs:
    - **Details:** cover, details, any warning or error, **Read**, **Download**.
    - **Edit:** change the title, series, issue, dates, publisher, summary,
      creators, characters and more. Names and tags are chips: type one and
      press Enter (or a comma), × removes it, Backspace in an empty box removes
      the last. What you type wins over the file and online matches and stays
      after rescans; fields you didn't change keep following the file and
      matches. Empty a field to drop your edit, or **Undo all my edits**.
      **Save** keeps the pop-up open; **Save & Close** closes it.
      **Quick Match** puts the issue at the front of the matcher queue (the
      result shows on the Match tab, or in the review list); **Re-scan**
      reads the file again now.
    - **Cover:** use a different cover: upload one, paste a link, or search the
      metadata sites (or Google Images). **Use the file's own cover** goes
      back. The file itself is never changed.
    - **Match:** search the metadata sites and pick a result, all inside the
      pop-up (see [Online metadata](#online-metadata)).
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
  - **Rotate:** the ⟳ menu (or `T`) turns the page on screen 90° clockwise;
    **Rotate all pages** (or `Shift`+`T`) turns every page, for an issue
    scanned sideways; **Reset rotation** undoes it. The server turns the
    image, so a rotated page fits the screen properly. Rotations are
    remembered per issue in your browser.
  - The ← button (and Esc) take you back to where you opened the issue, with
    its pop-up open.
  - Pages are prepared on the server as JPEGs sized to your screen and cached
    in `config/cache/pages` (`GLOSSBOX_PAGE_CACHE_MB`). A damaged page shows a
    placeholder; the rest of the issue still reads.
  - Mode, fit and direction are remembered in your browser. Reading position
    is not saved yet.
- **Admin** menu (top right):
  - **Status** (`/admin`): library counts, a live progress bar for each
    library that is scanning (files done, how many needed reading, time left
    based on recent speed), last scan results, recently added covers, files
    that failed to read (with a plain-English reason), **Scan all / Retry
    failed / Full rescan** for every library, and **Scan / Retry failed /
    Full** buttons on each library's row.
  - **Libraries** (`/admin/libraries`): which browse views each library offers
    and which one opens first.
  - **Metadata** (`/admin/metadata`): which online sources are set up, per
    library automatic matching and `.xml` files, the live matcher panel
    (progress, site countdowns, recent activity, up next), the review list and
    recent matches (with Undo).
  - **Logs** and **Backups** pages, and the API docs.
- When an archive's cover page is damaged, the next pages are tried and the
  item gets a warning instead of an error.
- Times are shown in your time zone (`TZ`), on pages, in logs, scan reports
  and backup file names.
- Readable log files and per-scan reports, viewable and downloadable from
  the **Logs** page (see [Logs](#logs)).
- **Never changes your files.** The scanner opens files read-only, and the
  example compose file mounts the shares read-only. The one exception you can
  switch on is a `.xml` file *next to* each matched file (see
  [Online metadata](#online-metadata)); the comic or magazine file itself is
  never touched.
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
6. Open Glossbox. The first visit asks you to create the **owner** account
   (the main admin); after that the first library opens, and scan progress is
   under **Admin → Status**:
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
| `GLOSSBOX_SESSION_DAYS` | `30` | How long a sign-in lasts before signing in again (minimum 1) |
| `GLOSSBOX_RECOVERY` | `false` | `true` + restart prints a one-time owner password reset link to the console (see [Forgotten owner password](#forgotten-owner-password)) |
| `GLOSSBOX_TRUSTED_PROXIES` | *(empty)* | Address(es) of your reverse proxy, comma-separated (or `*`). Glossbox then believes its `X-Forwarded-For` / `-Proto` headers, so it sees each visitor's real address (for the sign-in slow-down) and that the connection is HTTPS (sign-in cookies are then sent only over HTTPS) |
| `GLOSSBOX_METADATA_SOURCES` | all six | Online sources that may be used, comma-separated: `metron`, `comicvine`, `gcd`, `wikidata`, `internetarchive`, `googlebooks` |
| `GLOSSBOX_METADATA_OCR` | `true` | When matching a magazine with no date in its name or PDF text, read the date off its cover with OCR (ocrs). `false` = never. Give the container 2 GB of memory with this on (see below) |
| `GLOSSBOX_METADATA_AUTO` | `true` | Match new files automatically (certain matches only). `false` turns it off everywhere; per library on Admin → Metadata |
| `GLOSSBOX_METRON_API_TOKEN` | *(empty)* | API token from your free Metron account (profile → API Tokens). Needed for Metron |
| `GLOSSBOX_COMICVINE_API_KEY` | *(empty)* | Your free Comic Vine API key. Needed for Comic Vine |
| `GLOSSBOX_GCD_USERNAME` / `GLOSSBOX_GCD_PASSWORD` | *(empty)* | Optional Grand Comics Database login (raises its hourly limit) |
| `GLOSSBOX_GOOGLE_BOOKS_API_KEY` | *(empty)* | Google Books API key. Needed for Google Books (without one it refuses almost every request) |

### Memory and CPU limits

Two more settings in `.env` are read by `docker-compose.yml` itself, not by
Glossbox, and cap what the container may use:

| Variable | Default | Meaning |
|---|---|---|
| `GLOSSBOX_MEMORY_LIMIT` | `2g` | Most memory the container may use (Docker's `mem_limit`), e.g. `1g`, `1536m`, `4g` |
| `GLOSSBOX_CPU_LIMIT` | `0` | Most CPU cores it may use (Docker's `cpus`), e.g. `2` or `1.5`; `0` = no limit |

**1 GB is the minimum.** With OCR on (`GLOSSBOX_METADATA_OCR=true`, the
default) **2 GB is recommended**, so OCR of a scanned cover running next to a
scan and cover thumbnails doesn't run out of memory; if it does, Docker stops
the container and it restarts. More memory than that doesn't make OCR faster:
OCR speed comes from the CPU, so a CPU limit makes OCR (and scans) slower in
exchange for keeping the rest of the server responsive. Glossbox logs the
limits when it starts, warns when the memory limit is below these, and shows
them on Admin → Metadata. After changing either, run `docker compose up -d`
to apply it.

Libraries in `GLOSSBOX_LIBRARIES` are added on start-up, and their path or kind
is updated if it changed. A library you remove from the list is **not** deleted
from the index; managing libraries moves to the admin page in a later step.

## Users and sign-in

Everything in Glossbox needs signing in, apart from the sign-in page itself and
`/healthz` (for the Docker health check).

**The first visit** shows a setup page that creates the **owner**: the main
admin. Other admins can't delete, disable or demote the owner, or change its
password. After that, add people under **Admin → Users**.

**Roles and limits**

| | Owner / Admin | User |
|---|---|---|
| Libraries | All | Only the ones ticked for them |
| Admin pages (status, metadata, logs, backups, users) | Yes | No |
| Edit details, covers, matches | Yes | Only with **Can edit metadata** |
| Download files | Yes | Unless **Can download files** is off |
| Age rating limit | None | Optional: issues rated above the chosen level are hidden; issues with no rating are shown or hidden, as you choose |
| Hidden folders | None | Optional: folders (and everything in them) they don't see, per library |

Hidden issues, folders and libraries are left out everywhere for that user:
the grid, search, filters, folder previews and the API. Opening one directly
answers "not found".

**Reading progress** is kept per person. The web reader saves your page as
you read and opens where you stopped. Covers show a bar along the bottom:
**green** when finished, **yellow** for how far you are, none when unread.
**Mark as read / unread** is on each cover's ⋮ menu, on the Details tab, and
in the selection bar for many at once.

**Your account** (your name, top right → Account): change your password (your
other sessions are signed out) and sign out everywhere.

**How it's kept safe**

- Passwords are stored only as a one-way scrypt hash in `config/glossbox.db`
  (and so in backups); nobody, admins included, can read them back.
- A sign-in lasts `GLOSSBOX_SESSION_DAYS` (default 30). The cookie can't be
  read by scripts, and only a hash of it is stored, so a copy of the database
  can't be used to sign in. Admins can sign anyone (but the owner) out
  everywhere; a new password or disabling an account signs them out too.
- Every change made from a page carries a per-session token, so another
  website can't make your browser change things in Glossbox.
- After 5 wrong passwords for one name from one address within 15 minutes,
  that name waits 15 minutes there (30 for any names from one address).
  Behind a reverse proxy, set `GLOSSBOX_TRUSTED_PROXIES` so this counts real
  visitors, not the proxy.
- Sign-ins, failed sign-ins and account changes are logged (never passwords).
- Scripts and, later, reading apps can sign in with HTTP Basic (name and
  password with each request), with the same slow-down.

### Forgotten owner password

1. Set `GLOSSBOX_RECOVERY=true` in `.env`
   <sub>Turns on the one-time reset link.</sub>
2. `docker compose up -d`
   <sub>Restarts Glossbox with the setting.</sub>
3. `docker compose logs glossbox | grep -A3 "owner recovery"`
   <sub>The link is printed to the container console only, not the log files,
   so other admins can't take it from the Logs page.</sub>
4. Open `http://<host>:8080/recover/…` (the link) within 1 hour and set a new
   password.
   <sub>It works once. Every restart with recovery on makes a new link and
   cancels the old one.</sub>
5. Set `GLOSSBOX_RECOVERY=false` and `docker compose up -d` again.
   <sub>Glossbox logs a warning while recovery is on.</sub>

Another admin can reset a normal user's or admin's password on Admin → Users.

## Online metadata

Glossbox can look your issues up on these sites and save the details (title,
release date, publisher, summary, writers and artists, characters, story arcs
and more) into its database. They then show in an issue's details and work in
the sort options and filters.

| Site | For | What you need | Limits Glossbox keeps to |
|---|---|---|---|
| [Metron](https://metron.cloud) | comic issues | a free account and an API token (profile → API Tokens) | 20 requests a minute, 5,000 a day (it stays a little under both) |
| [Comic Vine](https://comicvine.gamespot.com/api/) | comic issues | a free API key | 200 requests per kind of lookup per hour; non-commercial use only |
| [Grand Comics Database](https://www.comics.org) | comic issues | nothing; a login raises the limit | an hourly limit; Glossbox sends at most one request every 2 seconds |
| [Wikidata](https://www.wikidata.org) | magazine and comic **titles** | nothing | one request a second |
| [Internet Archive](https://archive.org) | magazine issues it has scanned (mostly older ones) | nothing | one request a second |
| [Google Books](https://books.google.com) | the older magazines it holds | a free API key | one request a second |

There is no open database that lists every issue of current magazines.
Wikidata gives title-level facts (publisher, ISSN, country, language,
website), which go on every issue of that magazine at once; the Internet
Archive and Google Books only know the issues they hold.

**Setting up:** put the logins and keys in `.env` (see `.env.example`), then
`docker compose up -d` again. **Admin → Metadata** shows which sources are
ready and names anything missing. Logins and keys are only read from `.env`:
they are never shown on a page, never written to the database, logs or scan
reports, and never put in backups.

**Matching one issue:** open the issue and go to its **Match** tab (or press
**Find metadata**). Check the series, issue number and year (they come from
the file and its name), pick the sites to ask, and press **Search**; results
appear in the pop-up. Each result shows how well it fits
(out of 100) and a link to the record on the site; **Use this** saves it. The
issue's details then show **Online records** with links back to each site (the
credit Comic Vine and GCD ask for). **Remove** takes the details off again and
re-reads the file.

**Matching a whole series:** press **Find metadata** at the top of a series or
folder page (or **Match the whole series** on the Find metadata page), then
pick the series on a site. For comics, Glossbox fetches that series' issue list
and matches each of your files by its issue number in the background. For a
magazine on Wikidata, its details go on every issue straight away.

**Automatic matching:** new files found by a scan are looked up in the
background (Metron, then Comic Vine, then GCD for comics; Internet Archive,
then Google Books for magazines). A match is only saved when it is certain:
name, issue number and year fit, and no other result comes close. Everything
else goes on the **review list** on Admin → Metadata, with the closest results
to pick from, or **Skip**. A library's very first scan isn't matched
automatically, because every file is "new" then; press **Match unmatched
now** on Admin → Metadata to work through a library on purpose. Because each
site limits requests, a big library takes a while: each comic needs two
requests (search, then details), so Metron alone manages about 500 comics an
hour and about 2,000 a day. The matcher pauses while a backup is restored.

**Magazines are matched by date.** A different month counts strongly against a
result, and a record that only has a year (the Internet Archive often dates a
whole year as 1 January) can't be the automatic match for a monthly issue.
When a magazine's file name has no month, Glossbox reads the date from the
text inside the PDF (most digital magazines have it on the cover), and for
scans with no text, from the cover picture with OCR (ocrs, included in
the image; turn off with `GLOSSBOX_METADATA_OCR=false`). What's read is kept,
so each file is read once, and it only guides the search; it isn't saved as
the issue's date unless a match says so.

**Covers are compared.** When results are close, or to double-check a
magazine match, Glossbox fetches the best results' cover pictures and compares
them with your file's own cover. The same cover lifts a result's score (and
can make it the certain match); a clearly different one lowers it. Results
show "same cover as your file" or "different cover". Searches on the Match
tab compare the top five results.

**In the log:** each automatic match gets a line ("Matched … on Metron (score
96)"); review and no-match results are summed up every 10 minutes; a site
refusing (for example a wrong token, HTTP 401) is logged as a warning, the
same message at most once an hour. The Matcher panel's update requests are
left out of the access log.

**When a site says "too many requests"**, Glossbox leaves that site alone for
as long as the site asks, or else 1 minute, then 2, 4, 8... up to 6 hours if
it keeps refusing (a request that works starts the count again). The log says
so once, not on every try. Meanwhile the other sites are still asked; a file
that only that site could settle is parked with what was found so far and
tried again when the site is back, and the rest of the queue keeps moving.

**Watching it work:** the **Matcher** panel on Admin → Metadata updates every
few seconds: what it is doing now and which site it is asking, a progress bar
with time left, every site's state (ready, or paused with a countdown and the
reason) and how many requests it has used against its limits, the recent
activity (matched, to review, no match, parked), and the next files in the
queue with when each will be tried. Admin → Status shows a short version
while there is work queued.

**What is kept:** the database is the main store. The details you chose stay
on top of what the file says, even when a scan re-reads the file later.
Glossbox never takes the page count from a site (it must match the file).

**`.xml` files next to your files (optional, per library):** switch on
**Write a .xml file next to each matched file** on Admin → Metadata to have
Glossbox write the details in the ComicInfo layout (the one most comic apps
read) beside each matched file: `Saga 001.cbz` → `Saga 001.xml`. This keeps
the details if the database is ever lost, and Glossbox reads these files when
it scans. The comic or magazine file itself is not changed. Glossbox never
overwrites an `.xml` it didn't write, and Remove deletes only its own.

This needs the library mounted **read-write**. In `docker-compose.yml`:

1. In the library's `volumes:` line under the service, remove `:ro`.
   <sub>e.g. `- comics:/library/comics`</sub>
2. In that volume's `o:` options, change `ro,file_mode=0444,dir_mode=0555` to
   `rw,file_mode=0644,dir_mode=0755`.
   <sub>The NAS user in `.env` must be allowed to write to that share.</sub>
3. Recreate the volume so Docker uses the new options:
   `docker compose down && docker volume rm <folder>_comics && docker compose up -d`
   <sub>`<folder>` is the name of the folder the compose file is in; `docker volume ls` lists the exact name.</sub>

If the folder is still read-only, Admin → Metadata keeps working and the log
says the `.xml` couldn't be written.

Writing details *into* the comic files (ComicInfo.xml inside the archive) is
planned for later, once it has been checked with other apps that read them.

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

**Checking OCR and memory.** At start Glossbox logs the container's memory and
CPU limits (`Container resources: ...`), warns when memory is below the
recommendation, and warns when OCR is on but ocrs or its models are missing.
Each OCR logs the file, how long it took and the date it found, e.g.
`Read the cover of Time/1999/Time.pdf with OCR in 4.2s: found 1999-09`. A
failed OCR is a warning with ocrs's own error; if ocrs was killed (usually by
the memory limit) it says "most likely out of memory". If the whole container
runs out of memory, Docker stops it before Glossbox can log anything and it
restarts; to check after an unexpected restart:

```
docker inspect glossbox --format '{{.State.OOMKilled}}'
```

`true` means it ran out of memory: raise `GLOSSBOX_MEMORY_LIMIT`.

## Backups and restore

Glossbox backs up its database on a schedule (every 24 hours by default) and
keeps the newest 7. Each backup is one zip in the backups folder:

- `glossbox.db`: a consistent snapshot, taken with SQLite's online backup, so
  it is safe while Glossbox is running and scanning.
- `manifest.json`: Glossbox version, schema version, time, and counts.
- `art/`: pictures you chose (issue covers and folder previews).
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

## Web pages and API

Every path needs signing in except `/login`, `/setup`, `/recover/…`, `/static/…`
and `/healthz`. From a browser, sign in on `/login`; changes (POST, PUT,
DELETE) from a browser session must send the page's token in an
`X-CSRF-Token` header (the pages do this). Scripts can use HTTP Basic
(`curl -u name:password …`), which needs no token. Admin pages and
`/api/v1/users`, `/api/v1/scan`, `/api/v1/stats`, `/api/v1/metadata`, backups and
library settings are for admins; editing needs an admin or **Can edit
metadata**; downloads need **Can download files**.

| Method | Path | What it does |
|---|---|---|
| GET | `/` | Opens the library you used last (or the first; `/admin` if there are none) |
| GET | `/library/{id}?view=&path=&q=&sort=&page=&f_*=` | Browse a library. `view`: `home` (with `shelf=continue`, `next`, `recent`, `recent_series`, `discover` or `again` for one shelf's whole list), `folders`, `titles`, `series`, `publishers`, `years`, `issues`. `path`: folder inside the library. `sort`: `number`, `volume`, `released-asc`, `released`, `title`, `name`, `name-desc`, `publisher`, `pages`, `recent`. Filters: `f_publisher` (`-` = none), `f_year` (`0` = unknown), `f_genre`, `f_tag`, `f_story_arc`, `f_character`, `f_writer`, `f_artist`, `f_status` (`ok`, `check`, `unreadable`) |
| GET | `/library/{id}/series?name=&year=` | Titles view: one title's years, or one year's issues |
| GET | `/library/{id}/folder-art?path=` | A folder's `folder.jpg` (or similar) |
| GET | `/admin/libraries` | Browse views per library (HTML) |
| GET | `/admin/metadata?page=` | Online sources, matching settings, review list (HTML) |
| GET | `/item/{id}/metadata?series=&issue=&year=&source=&go=1` | Find metadata for one issue; searches only with `go=1`. `source` may repeat |
| GET | `/library/{id}/metadata?series=&year=&source=` | Look up a whole series or magazine title |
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
| PUT | `/api/v1/libraries/{id}/views` | Set views, sort options, filters and Home shelves: JSON `{"enabled": ["home", "folders", "titles"], "default": "home", "sorts": ["number", "released"], "filters": ["publisher", "year"], "shelves": ["continue", "next", "recent"]}` (`sorts`, `filters` and `shelves` optional) |
| POST | `/api/v1/items/{id}/metadata` | Apply a record: JSON `{"source": "metron", "source_id": "123"}` |
| POST | `/api/v1/items/{id}/metadata/remove` | Remove online details: JSON `{"source": "metron"}`, or `{}` for all; the file is re-read |
| POST | `/api/v1/items/{id}/metadata/skip` | Take an issue off the review list |
| POST | `/api/v1/libraries/{id}/metadata/series` | Match a series: JSON `{"series": "Saga", "source": "metron", "source_id": "55"}`. Comics are queued; Wikidata titles apply at once |
| POST | `/api/v1/libraries/{id}/metadata/queue` | Queue every unmatched file in a library for matching |
| PUT | `/api/v1/libraries/{id}/metadata/settings` | JSON `{"auto": true, "sidecar": false}` |
| POST | `/api/v1/metadata/queue/clear` | JSON `{"status": "none"}` (or `error`, `skipped`): clear those entries |
| GET | `/api/v1/metadata` | Sources (ready or what is missing, never the values), queue counts, matcher state |
| GET | `/item/{id}/panel` | The issue pop-up (Details, Edit, Cover, Match tabs) as an HTML fragment |
| POST | `/api/v1/items/{id}/edit` | Hand edits: JSON `{"fields": {"publisher": "DC"}, "lists": {"writer": ["Tom King"]}}` |
| POST | `/api/v1/items/{id}/quick-match` | Put one issue at the front of the matcher queue |
| POST | `/api/v1/items/{id}/rescan` | Read one file again now |
| GET | `/items/bulk-edit?ids=` | The Edit together form for the selected issues (HTML fragment) |
| POST | `/api/v1/items/bulk-edit` | Edit several issues: JSON `{"ids": [1, 2], "fields": {"publisher": "DC"}, "lists": {"tag": ["Event"]}, "lists_mode": "add"}` (`add` or `replace`); empty fields are left alone |
| POST | `/api/v1/items/match` | Queue several issues for matching, at the front: JSON `{"ids": [1, 2]}` |
| GET | `/items/download?ids=1,2,3` | The selected files as one zip (stored, not compressed; up to 500) |
| POST | `/api/v1/items/{id}/cover` | Use a picture from a link: JSON `{"url": "https://…"}` |
| POST | `/api/v1/items/{id}/cover/upload` | Use an uploaded picture (the request body is the image) |
| POST | `/api/v1/items/{id}/cover/reset` | Back to the file's own cover |
| GET | `/library/{id}/folder-art?path=&preview=` | A folder's preview picture (or a preview of one choice) |
| POST | `/api/v1/libraries/{id}/folder-art` | Folder preview: JSON `{"path": "Time", "mode": "collage"}`; modes `auto`, `latest`, `first`, `collage`, `issue` (+ `item_id`), `image` (+ `url`) |
| POST | `/api/v1/libraries/{id}/folder-art/upload?path=` | Folder preview from an uploaded picture |
| GET | `/api/v1/metadata/status` | Live matcher status: progress and time left, each site's pause and request use, recent activity, next files |
| GET | `/api/v1/backups` | List backups (JSON) |
| POST | `/api/v1/backup` | Make a backup now |
| POST | `/api/v1/backups/restore` | Restore: JSON `{"file": "...", "confirm": "RESTORE"}` |
| GET/POST | `/login` | Sign in (form: `username`, `password`, `next`) |
| POST | `/logout` | Sign out (form field `csrf`) |
| GET/POST | `/setup` | First-time setup: create the owner (only while there are no accounts) |
| GET/POST | `/recover/{token}` | Owner password reset, with `GLOSSBOX_RECOVERY=true` |
| GET | `/account` | Your account (HTML) |
| POST | `/api/v1/account/password` | Change your password: JSON `{"current": "…", "password": "…"}` |
| POST | `/api/v1/account/signout` | Sign yourself out everywhere |
| GET | `/admin/users`, `/admin/users/{id}` | Users list and one user's settings (HTML) |
| POST | `/api/v1/users` | Add: JSON `{"username": "kid", "password": "…", "role": "user", "libraries": [2]}` |
| PUT | `/api/v1/users/{id}` | Settings: JSON `{"role": "user", "disabled": false, "libraries": [2], "hidden": {"2": "Folder/One\nFolder/Two"}, "max_age_rating": "teen", "show_unrated": true, "can_download": true, "can_edit": false}`. Age levels: `everyone`, `ten`, `teen`, `mature`, `adult`, or empty for none |
| POST | `/api/v1/users/{id}/password` | Set someone's password: JSON `{"password": "…"}` (signs them out) |
| POST | `/api/v1/users/{id}/signout` | Sign someone out everywhere |
| DELETE | `/api/v1/users/{id}` | Delete an account (not the owner or yourself) |
| POST | `/api/v1/progress/{item_id}` | Reading position (the reader sends this): JSON `{"page": 12, "pages": 30}` |
| POST | `/api/v1/items/progress` | Mark read / unread: JSON `{"ids": [1, 2], "finished": true}` |
| GET | `/healthz` | Health check (used by the Docker `HEALTHCHECK`) |
| GET | `/api/v1/stats` | Item counts per library, the last scan of each, and progress of each running scan (`progress` is a list) |
| GET | `/api/v1/items?library=&errors_only=&limit=&offset=` | List indexed items |
| GET | `/api/v1/items/{id}/cover` | Cover thumbnail (JPEG) |
| GET | `/api/v1/items/{id}/pages` | Number of pages |
| GET | `/api/v1/items/{id}/pages/{n}?w=&rot=` | Page `n` (from 1) as a JPEG about `w` pixels wide, turned clockwise by `rot` (`0`, `90`, `180`, `270`). `422` if the page is damaged |
| POST | `/api/v1/scan?library=&mode=` | Start scans in the background: every library at once, or just `library` (by name). `mode`: `normal` (default), `retry-failed` or `full`. Libraries already scanning are skipped; `409` if none could start, `404` for an unknown library |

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
2. Web UI and reader (done); **logins** ← *this release*: owner, admins and
   users, per-user libraries, hidden folders, age rating, download and edit
   limits, reading progress. Later: single sign-on (OIDC, e.g. Authentik,
   Pocket ID, Keycloak), and app passwords for reading apps
3. OPDS catalogue for Panels: browse by library, title and year, covers, downloads
4. Metadata: online lookup into the database and optional `.xml` files (done);
   next: editing by hand, and writing into the files themselves
   (ComicInfo.xml inside archives, PDF XMP, EPUB OPF)
5. Configurable naming and an organiser (rename and move files to the layout);
   with it, deleting files (also for a selection)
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
