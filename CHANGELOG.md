# Changelog

All notable changes to Glossbox are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## [0.3.4] - 2026-12-11

### Changed
- **OCR now uses RapidOCR instead of ocrs.** ocrs found almost no text on
  photo covers (one real cover gave a handful of stray letters); RapidOCR,
  which runs PaddleOCR's PP-OCR models, reads the same cover's
  "JANUARY/FEBRUARY 2013" and every cover line. The models ship inside the
  package, so nothing is downloaded when Glossbox runs. Each cover is read in
  a separate short process (about 600 MB while it works, freed straight
  after), so running out of memory can only stop that process, never
  Glossbox. The image no longer builds ocrs from Rust source; it is about
  300 MB bigger (onnxruntime and OpenCV).
- **onnxruntime's telemetry is switched off.** Microsoft's onnxruntime builds
  set up usage telemetry on Linux too; Glossbox sets `ORT_DISABLE_TELEMETRY=1`
  (in the image and in the OCR process itself) and turns its events off. The
  image build fails if telemetry shows up again.
- Covers already read by ocrs are read once more with RapidOCR (database
  update v9). Text read from inside PDFs is kept.

### Added
- **Month box on the Match tab** and the Find metadata page, for magazines.
  It's filled in from the file name (`Title - 2013-05` gives May) and the
  search uses what it shows; **Any** searches the whole year. Before, the
  month was used without being shown, so the form looked empty.

### Fixed
- A double issue ("January/February 2013", "Jan-Feb", "July & August") now
  counts as its first month, the way catalogues list it, instead of the
  second, in file names, folder names and on covers.
- When OCR was wanted but couldn't run (not installed, failed, out of memory),
  the cover was remembered as having no text and never read again. Now
  nothing is kept and it's read next time.

### Documentation
- Wiki pages Online Metadata, Configuration and Logs, `.env.example` and
  `docs/architecture.md` describe RapidOCR, the telemetry switch, the Month
  box and double issues. `third_party/ocr-models.txt` lists the OCR licences
  (Apache 2.0 models and code, MIT onnxruntime).

## [0.3.3] - 2026-12-11

### Changed
- **Scripts and apps can only read.** Signed in with HTTP Basic (a username
  and password sent with each request), Glossbox now refuses every change
  with "Changes can only be made on Glossbox's web pages": passwords,
  accounts, sign-outs, backups (including downloading one), scans, settings
  and edits. Saving reading progress is the one change still allowed, for
  reading apps. Everything else is done on the web pages, signed in in a
  browser.

### Added
- **Upload a backup** on the Backups page: it's checked (a real Glossbox
  backup, not from a newer version, not damaged, holding a database), kept in
  the backup folder as `glossbox-backup-<time>-uploaded.zip`, and its Restore
  page opens. Invalid files are refused and nothing is kept. Up to 4 GB.
- **Restore a backup on a new instance's setup page** ("Moving from another
  Glossbox?"), instead of creating an owner: accounts, settings, matches,
  edits, pictures and reading progress come across; then sign in with an
  account from the backup. Only while the new instance has no accounts.
- Backups are now checked more strictly before any restore: only the files a
  Glossbox backup holds, and a real database inside.

### Fixed
- The Backups page's settings box wasn't closed properly, so everything below
  it sat inside it.

### Documentation
- **Documentation moved to the [wiki](https://github.com/AshenKeep/glossbox/wiki).**
  The README is now a short overview with a quick start and links. The pages
  live in `wiki/` in the repository, and `.github/workflows/wiki.yml` copies
  them to the GitHub wiki on every push to `main` that changes them, so the
  wiki always matches the code. If the wiki hasn't been created yet (GitHub
  needs a first page saved by hand on the Wiki tab), the job says so and how
  to fix it instead of failing with a checkout error. A new test checks that
  every setting is on the wiki's Configuration page and in `.env.example`,
  and that the wiki's links work.

- `GLOSSBOX_HOST_PORT` (the port on your server) is now documented.
- Stale documentation: the reader page said reading position wasn't saved
  (it is, since 0.3.0), and the roadmap still listed editing by hand as to do.

## [0.3.2] - 2026-12-10

### Fixed
- **Home shelf covers were far too big** with real cover pictures: a cover
  stretched to its picture's size. Shelf covers now have a fixed width that
  follows the window (about 165 px on a wide screen, down to about 105 px on
  a phone), and long names on shelves are cut off with "…".
- **The top bar was wider than a phone screen** since the account menu was
  added in 0.3.0. On phones the logo shows without the word "Glossbox" and
  the search box shrinks, so everything fits.

## [0.3.1] - 2026-12-10

### Added
- **Home tab** in every library, like Audiobookshelf's home screen: shelves
  of covers that scroll sideways (arrows on the row, swipe on touch):
  Continue reading, Continue series (the next unread issue of each series or
  title you've finished an issue of), Recently added, Recent series (stacked
  cover with a count), Discover (random unopened issues) and Read again.
  About 20 covers per shelf; a shelf's title opens the whole list (up to
  200). Empty shelves are left out, and everything respects each person's
  libraries, hidden folders and age limit.
- **Admin → Libraries → Home shelves:** choose which shelves each library's
  Home shows.

### Changed
- Home is the first view of every library, and opening Glossbox (or clicking
  the logo) shows the Home of the library you used last. Libraries set up
  before 0.3.1 get Home added in front of their views; an admin can turn it
  off or choose another first view under Admin → Libraries.
- A search typed while on Home searches every issue of the library.

## [0.3.0] - 2026-12-10

### Added
- **Sign-in.** Everything needs signing in (apart from the sign-in page and
  `/healthz`). The first visit creates the **owner** account: the main admin,
  which other admins can't delete, disable, demote or change the password of.
- **Admin → Users:** add people as admin or user; per user: the libraries they
  see, hidden folders, an age-rating limit (with a choice for unrated issues),
  no downloads, and whether they may edit metadata. Reset passwords, disable,
  delete, sign out everywhere; last sign-in shown.
- **Account page:** change your password, sign out everywhere.
- **Reading progress per person:** the web reader saves your page and reopens
  there; covers show a bar (green = finished, yellow = how far); Mark as read /
  unread on the ⋮ menu, the Details tab and the selection bar.
- **Forgotten owner password:** `GLOSSBOX_RECOVERY=true` + restart prints a
  one-time reset link (1 hour) to the console only, not the log files.
- New settings: `GLOSSBOX_SESSION_DAYS` (default 30), `GLOSSBOX_RECOVERY`
  (default false), `GLOSSBOX_TRUSTED_PROXIES` (your reverse proxy's address,
  so Glossbox sees real visitor addresses and HTTPS).
- Security: passwords stored only as scrypt hashes; session cookies scripts
  can't read, stored only as hashes; a per-session token on every change made
  from a page; a slow-down after wrong passwords; sign-ins and account
  changes logged (never passwords). HTTP Basic for scripts (and, later,
  reading apps).

### Changed
- Users who aren't admins don't see the Admin menu, the Edit / Cover / Match
  tabs (unless allowed to edit) or Download buttons (if downloads are off).
- The database moves to schema v8 (accounts, sessions, hidden folders,
  reading progress). Back up before upgrading if you want to be able to go
  back to 0.2.x.

### Fixed
- The empty box next to (or under) **Filters**: the filter bar's holder for
  active filters picked up the new Edit-tab chip style from 0.2.7. It now has
  its own style and only shows when a filter is set.
- The Genre, Character, Writer and Artist filter boxes (and other plain text
  and password boxes) had the browser's default look instead of matching the
  dropdowns.

## [0.2.7] - 2026-12-09

### Added
- **Issue covers in the grid work like Audiobookshelf's:** the issue number
  in the top corner (`#12`; magazines show the month, `May 12`); on hover a
  select circle (top left), an edit pencil (top right, opens the Edit tab), a
  Read button in the middle, the file type (bottom left) and a ⋮ menu (bottom
  right: Details, Edit, Match, Read, Download, Select). On touch screens the
  circle and ⋮ always show. Folder tiles: count top right, ⋮ bottom right.
- **Select several issues** with the circles (Shift-click for a range). A bar
  across the top: Select all on this page, **Edit together** (series, volume,
  year, publisher, imprint, format, age rating, language; add or replace
  names and tags; empty fields are left alone), **Match** (front of the
  matcher queue) and **Download** (one zip, streamed, files stored as they
  are). Up to 500 at a time.
- **Edit tab:** names and tags are chips (Enter or comma adds, × removes);
  **Save** keeps the pop-up open, **Save & Close** closes it; **Quick Match**
  (front of the matcher queue) and **Re-scan** (read the file again now).

### Changed
- Folder names ending in `- Trades`, `- TPB`, `- One-Shots`, `- Specials` or
  with `(Collection)` give the series without that (`The Boys - Trades` →
  "The Boys"). Existing entries are corrected on the next scan from their
  names alone.

### Planned (with logins and file management)
- Mark as read / unread (also for a selection), a reading-progress bar along
  the bottom of each cover, and deleting files. The tiles leave room for them.

## [0.2.6] - 2026-12-08

### Fixed
- **OCR never ran in 0.2.5:** the model folder in the image could only be
  opened by root, so Glossbox (which runs as uid 1000) logged "ocrs or its
  models are missing". The folder is readable now, and the build's OCR test
  runs as the app user, so this can't slip through again.
- **Search names from folders.** Years, volumes, issue ranges and
  zero-padded ordering numbers are taken out of folder names, so the Match tab
  and automatic matching search for the series itself:
  `01 Smallville - Season 11 01-69 (2012-2013)` → "Smallville - Season 11",
  `(2023-2024) Captain Marvel Vol 11` → "Captain Marvel" (volume 11),
  `Lucifer (2000)` → "Lucifer", `Superwoman (2016-)` → "Superwoman". The years
  and volume fill in the year and volume when the file name has none.
  `100 Bullets`, `52` and `2000 AD` keep their names. Existing entries are
  corrected on the next scan without reading the files.
- **`Name #1 - Subtitle` files** (such as `Before Watchmen #1 - Minutemen`)
  were given the issue number "Before Watchmen #1". The part before " - " now
  only counts as an issue when it looks like one (`03`, `#3`, `No. 3`, a month
  or season, or a short prefix before a date).

## [0.2.5] - 2026-12-08

### Added
- **Magazines without a date in their name** get it from the text inside the
  PDF (most digital magazines have it on the cover), or for scans from the
  cover picture with **OCR** (ocrs, now in the image). Used to guide the
  search; read once and kept. `GLOSSBOX_METADATA_OCR=false` turns OCR off.
  Admin → Metadata says whether OCR is available.
- **Memory and CPU limits** for the container, set in `.env`:
  `GLOSSBOX_MEMORY_LIMIT` (default `2g`) and `GLOSSBOX_CPU_LIMIT` (default
  `0`, no limit). 1 GB is the minimum and 2 GB is recommended with OCR on.
  Glossbox logs the limits at start, warns when memory is below these, and
  shows them on Admin → Metadata.
- **OCR in the logs:** each OCR logs how long it took and the date it found;
  a warning at start (and once while matching) if OCR is on but ocrs or its
  models are missing; a failed OCR shows ocrs's error, and "most likely out of
  memory" when ocrs was killed. The README shows how to check whether Docker
  stopped the container for running out of memory.
- **Cover comparison:** the best search results' cover pictures are compared
  with the file's own cover. The same cover raises a result's score (and can
  make it the automatic match); a clearly different one lowers it. Results say
  "same cover as your file" or "different cover".

### Fixed
- **`Esquire - 2012-05.pdf`-style names** were read as issue "Esquire" with
  the title "2012-05". `<Title> - <date>` now gives the title and date, and
  month names are understood (`Time - May 2012`, `Time Sept. 1999`). Existing
  entries are corrected on the next scan without reading the files.
- **Magazines are matched by month:** a different month counts strongly
  against a result, and a year-only record (such as an Internet Archive item
  dated 1 January) can no longer score high for a May issue.
- **Wide folder pictures were cropped** (a Marvel logo showed as "L C"). Wide
  or square pictures are now shown whole on a cover-shaped card in their own
  background colour, including pictures chosen in 0.2.4 and `folder.jpg` files.

### Changed
- On comic libraries, the view descriptions use comic examples (DC Comics →
  Batman, Superman) instead of Time.
- The image includes the ocrs OCR engine (written in Rust, MIT/Apache 2.0,
  about 12 MB) and its two models (about 12 MB, CC BY-SA 4.0, see
  `third_party/ocrs-models.txt`). ocrs is compiled from a pinned version in a
  build stage; the models come from a fixed commit and are checked against
  their SHA-256. Nothing is downloaded at run time, and the image build stops
  unless ocrs reads a test picture correctly. Tesseract is not used.
- Database migration v7 (a table for words read from covers).

## [0.2.4] - 2026-12-08

### Added
- **Move detection.** A file moved or renamed within a library keeps its item
  number, cover, online matches, hand edits and review-list entry. Recognised
  by size plus a small content fingerprint (or, for entries from before this
  version that have none yet, the modified time; the file name breaks ties;
  unclear cases are treated as new). Fingerprints for existing entries are
  filled in over the next normal scans, 1,000 at a time.
- **Scan reports** list moved files (old → new) and added files, and count
  "Moved".
- **Tabs in the issue pop-up and issue page:** Details, **Edit** (change any
  detail by hand; wins over the file and matches and survives rescans),
  **Cover** (upload, paste a link, or search the metadata sites or Google
  Images; back to the file's own cover any time) and **Match** (search and
  pick a match without leaving the pop-up).
- **Folder preview picker:** a ⋮ button on each folder tile. Automatic,
  latest cover, first cover, a 2×2 collage, any one issue's cover, a cover or
  publisher logo found on the metadata sites (Wikidata, Comic Vine), a link,
  or an upload. Pictures are stored in `config/art` and included in backups.
- **Folder path and Back button:** a clearer path at the top of every folder,
  ending with the current folder, and ← Back going up one folder.
- **Matcher in the log:** one line per automatic match, a 10-minute summary of
  review and no-match results, and site errors (such as a rejected token) as
  warnings, once an hour at most.

### Changed
- **Sort choices are remembered per folder** (and per title, publisher and
  year). The top level keeps its own choice, so A–Z there no longer changes
  the inside of every magazine. A folder you haven't set follows the nearest
  folder above it that you have. Choices from earlier versions aren't carried
  over.
- **Magazine issues are listed newest first** by default.
- **Series names from folders:** ordering numbers are dropped (`01. Batman` →
  Batman), `Annual` subfolders become "<series> Annual", and files in
  `Specials`, `One-Shots`, `TPB` and similar folders take their name from the
  file or the folder above. A file named just `01.cbz` gets issue 01. Existing
  entries are updated on the next scan without reading the files.
- Folder art without a `folder.jpg` now shows the newest cover from anywhere
  inside the folder (also on the folder-art address).
- The Matcher panel's update requests are no longer written to the access log.
- Database migration v6 (a fingerprint column).

## [0.2.3] - 2026-12-06

### Changed
- **Metron signs in with an API token.** Set `GLOSSBOX_METRON_API_TOKEN` to a
  token from your Metron profile (API Tokens → Generate Token); Glossbox sends
  it as `Authorization: Bearer`. Metron is retiring username/password logins
  for its API, so `GLOSSBOX_METRON_USERNAME` and `GLOSSBOX_METRON_PASSWORD`
  are no longer used (a warning is logged if they are still set), and your
  Metron password no longer needs to be in `.env`.

## [0.2.2] - 2026-12-06

### Fixed
- **The metadata matcher stalled when one site refused requests.** With no
  Google Books key, Google refused every request, and the matcher retried the
  same magazine every minute for over a day, so nothing else in the queue
  moved (and the log filled with 1,400 identical lines a day). Now a site that
  refuses is paused on its own and skipped; the other sites are still asked;
  a file only that site could settle is parked until the site is back, with
  the results found so far kept; and the rest of the queue keeps moving.
- **Proper back-off:** a refusing site is left alone for as long as it asks,
  or 1, 2, 4, 8... minutes up to 6 hours if it keeps refusing. Logged once per
  pause instead of every minute.

### Added
- **Live matcher panel** on Admin → Metadata: what it is doing and which site
  it is asking, a progress bar with time left, each site's state (ready, or
  paused with a live countdown and the reason) and its requests used against
  its limits, recent activity (matched, to review, no match, parked), and the
  next files with when each will be tried. A short version shows on Admin →
  Status while work is queued. Data at `GET /api/v1/metadata/status`.

### Changed
- **Google Books needs `GLOSSBOX_GOOGLE_BOOKS_API_KEY`.** Without a key Google
  shares one tiny quota between everyone, so it was almost never usable.
  Admin → Metadata shows it as needing the key.
- Database migration v5 (two new columns on the matching queue).

## [0.2.1] - 2026-12-05

### Added
- **Online metadata.** Comics: Metron, Comic Vine and the Grand Comics
  Database. Magazines: Wikidata (title details: publisher, ISSN, country,
  language, website), the Internet Archive and Google Books (issues they
  hold). Details are saved in the database, show in an issue's details and
  work in the sort options and filters.
- **Find metadata** button on every issue: check the series, issue and year,
  pick the sites, search, and **Use this** on the right result. Each result
  shows how well it fits (out of 100) and links to the site. **Online
  records** in the issue details link back to each site; **Remove** takes the
  details off again.
- **Match a whole series** from a series or folder page: pick the series on a
  site and Glossbox matches your issues by number in the background. For a
  magazine on Wikidata, the details go on every issue at once.
- **Automatic matching of new files**, saving only certain matches (name,
  issue number and year fit, nothing else close). The rest go to a **review
  list** on the new **Admin → Metadata** page, with the closest results to
  pick from. Switchable per library, or everywhere with
  `GLOSSBOX_METADATA_AUTO`. **Match unmatched now** works through a whole
  library on request.
- **Optional `.xml` file next to each matched file** (ComicInfo layout, e.g.
  `Saga 001.cbz` → `Saga 001.xml`), per library. Glossbox reads these when it
  scans. The comic file itself is never changed, an `.xml` Glossbox didn't
  write is never overwritten, and the library must be mounted read-write for
  this.
- **Issue numbers from comic file names:** `Saga 001 (2012)`,
  `Saga #12 (of 6) (2019)`, `Batman v3 015 (2016)` now give the issue, volume
  and year. Files already in the library get them from their name on the next
  scan, without being read again.
- New settings: `GLOSSBOX_METADATA_SOURCES`, `GLOSSBOX_METADATA_AUTO`,
  `GLOSSBOX_METRON_USERNAME`, `GLOSSBOX_METRON_PASSWORD`,
  `GLOSSBOX_COMICVINE_API_KEY`, `GLOSSBOX_GCD_USERNAME`,
  `GLOSSBOX_GCD_PASSWORD`, `GLOSSBOX_GOOGLE_BOOKS_API_KEY`. Logins and keys
  are read from `.env` only: never shown on a page, stored in the database,
  logged or backed up.

### Changed
- Glossbox keeps under each site's published request limits (Metron 20 a
  minute and 5,000 a day; Comic Vine 200 per kind of lookup an hour) and waits
  when a site says to slow down.
- A `Name - Something` file name is only read as "issue - title" when the
  first part looks like an issue (a number, month or season, or a date
  follows), so `Superman - Man of Steel 019.cbr` is no longer issue
  "Superman".
- Database migration v4 (new tables only; nothing existing changes).
- The image lists `ca-certificates` explicitly, as the metadata sites are
  reached over HTTPS.

## [0.2.0] - 2026-12-05

### Added
- **Scan one library at a time:** each library's row on Admin → Status has
  its own **Scan / Retry failed / Full** buttons. The top buttons are now
  **Scan all / Retry failed / Full rescan** for every library.
- **Libraries scan at the same time**, each on its own thread, with a
  progress bar each. A long comics scan no longer holds up magazines.
  Starting a library that is already scanning is skipped.
- **Scan reports show the whole library**, not only the files read in that
  scan: total items, unreadable, worth a look (by type), and a list of files
  **still unreadable from earlier scans**. Before, a scan that skipped your
  broken files reported "0 errors" even though they were still broken.
- **Rotate in the reader:** the ⟳ menu or `T` turns the page(s) on screen
  90° clockwise; **Rotate all pages** (`Shift`+`T`) for issues scanned
  sideways; **Reset rotation**. The server turns the image so it fits
  properly; rotations are remembered per issue in the browser. The page API
  takes `rot=0|90|180|270`.
- **New logo and icons:** fanned pages with a magenta "G", in the top bar
  (following the light or dark theme), as the browser icon and as a phone
  home-screen icon.

### Changed
- **Magenta accent** across the site and reader, replacing blue. Buttons use
  a deeper magenta so white text stays easy to read.
- **Time left** is based on the last three minutes of progress instead of
  the average since the start, so it no longer swings between skipped files
  and files that need reading. Progress also shows how many files were
  actually read.
- The reader asks for each page at the width it will be drawn, from the
  page's shape, instead of always the full window width (pages were
  sometimes requested 4000 px wide).
- `GET /api/v1/stats`: `progress` is now a list (one entry per library
  scanning) and `scanning` lists the libraries; `scanning_library` and
  `scan_mode` are gone.

### Fixed
- **Scans with nothing to do were about 4× slower since 0.1.6** (about 24 s
  instead of 6–8 s for 20,000 files on the NAS). The file list for the
  progress bar was built first and each file checked minutes later, missing
  the NAS client's short-lived cache of file details. Each file is checked
  again as its folder is listed. (Likely cause, confirmed in the code; the
  hourly scan time in the log will show whether it's back to normal.)
- Scans now save each file as soon as it's read, so a scan never holds the
  database's write lock while reading slow files (needed for parallel
  scans).

## [0.1.9] - 2026-12-05

### Added
- **More metadata from comics:** writer, penciller, inker, colourist,
  letterer, cover artist, editor, genre, tags, story arc, characters, teams,
  locations, imprint, age rating, language and format (TPB, one-shot...) are
  now read from ComicInfo. From PDFs, the author and keywords are read as
  writer and tags. They show in the issue details.
- **Filters** on every view: publisher, year, genre, tag, story arc,
  character, writer, artist and status (reads fine / worth a look /
  unreadable). Active filters show as chips with ✕, and stay on while you
  browse folders, switch views and change pages. A filter only shows when
  the library has values for it.
- In the issue details, publishers, release years, writers, artists,
  genres, tags, story arcs and characters are links that show everything
  with that value.
- **Publishers** view (publisher → titles → years → issues) and **Years**
  view (year → everything released that year).
- **More sort options:** volume then issue number, the title stored in the
  file, publisher, and page count.
- **Admin → Libraries → Sort options and filters:** choose per library which
  sort options and filters readers get. Magazine libraries start with
  publisher, year, tag, writer and status filters; comic libraries with all.
  Filters with no values yet are marked.

### Changed
- Database version 3. On the first normal scan after upgrading, files whose
  metadata comes from inside them (ComicInfo or PDF info) are read again
  once to pick up the new fields, so that scan takes longer than usual.
  Files with no embedded metadata are skipped.
- "Issue number" is only the default when numbers don't repeat. Two #1
  issues from different volumes now fall back to release date.
- In the issue details, "Format" is now "File type", and "Format" holds the
  ComicInfo format (TPB, one-shot...).

## [0.1.8] - 2026-12-05

### Added
- **Issue details pop-up:** clicking an issue cover opens its details over
  the grid instead of a new page. Close with the X, Esc, a click outside or
  the browser's Back button, and you stay where you were. ‹ › buttons and
  the arrow keys step through the issues on the page. The address holds
  `?item=<id>`, so refreshing or sharing the link reopens it.
- The reader's ← button (and Esc) return to where the issue was opened, with
  its pop-up open. The full issue page (direct links) has a **Back to
  <folder>** button.
- **Zoom in the reader:** − / + buttons and the zoom level (click to reset),
  the `+` `-` `0` keys, Ctrl + mouse wheel or trackpad pinch, double-click
  or double-tap a spot, pinch on touch screens. Zoomed pages are fetched at a
  higher resolution (up to 4000 px wide) so small text stays sharp. The zoom
  stays as you turn pages; each page starts at its top corner.
- **Scroll bars** in the reader whenever the page is bigger than the window,
  and drag-to-move on a zoomed page. Page Down and Space scroll the rest of a
  big page before turning.
- **Sort by issue number:** lists of issues default to issue number when the
  files have numbers that don't repeat, otherwise release date (oldest
  first). Grids of titles, folders and years default to release date, newest
  first. New sorts: Issue number; Release date, oldest first.
- **Sort choice remembered** in the browser, per library, view and kind of
  page.

### Changed
- View descriptions on Admin → Libraries, the tab tooltips and the docs are
  written in plain English, without comparisons to other apps.
- Examples use *Time* magazine.

### Fixed
- **Wide pages in Spread mode:** a double-page scan (wider than tall) now
  shows on its own instead of being paired, so two wide pages no longer run
  off the screen. The pages after it are re-paired.
- On Fit height, a two-page spread that is wider than the window shrinks to
  fit instead of running off the side.
- Wide pages were fetched at a portrait page's width and looked blurry.

## [0.1.7] - 2026-12-05

### Added
- **Browse views**, chosen per library by an admin. Readers switch between
  the views that are on with tabs above the covers:
  - **Folders** (default): the folders exactly as they are on disk, like
    Ubooquity. Time → 2020 → issues, with breadcrumbs back up each level.
    A folder uses `folder.jpg`, `folder.png`, `cover.jpg`, `cover.png`,
    `poster.jpg` or `poster.png` from inside it as its cover if there is one,
    otherwise the newest issue's cover.
  - **Titles**: grouped by title or series from the files' metadata, then by
    year, then issues, like Kavita and Audiobookshelf's Series page. A
    misfiled issue still shows with its title. Magazine issues are named by
    month ("March 2020") or edition ("Summer 2021"); comics by number ("#7").
  - **Series folders**: every folder that holds files is a series, at any
    depth, like Komga.
  - **All issues**: every issue in one grid, like Audiobookshelf's Library
    page.
- Sorting in every view: name A–Z / Z–A, recently added, newest release.
- Search from the top bar searches inside the folder you are in (Folders
  view) or the whole library.
- **Admin → Libraries** (`/admin/libraries`): turn views on or off per
  library and pick the one that opens first. Also on the API as
  `GET /api/v1/libraries` and `PUT /api/v1/libraries/<id>/views`.
- An issue's breadcrumbs follow the view you browse with (folder path,
  title and year, or series folder).

### Fixed
- The Glossbox logo, and opening the site fresh, always went to the first
  library (Comics). They now go back to the library you used last, in the
  view you used last. Both are remembered in a browser cookie.

## [0.1.6] - 2026-12-04

### Added
- **New web interface** with its own stylesheet (Tabler-style look, no Tabler
  files used), light and dark themes, and a phone-friendly layout.
- **Library switcher** in the top bar, like Audiobookshelf: pick a library
  and its titles are shown as a cover grid, grouped by series or title, with
  search, sorting (name, recently added, year) and pages of 60.
- **Series and issue pages:** a series lists its issues in order; an issue
  shows its cover, details, any warning or error, and **Read** and
  **Download** buttons.
- **Web reader** (`/read/<id>`) for PDFs, CBZ/CBR/CB7/CBT and the other
  supported archives. Modes: single page, two-page spread (cover alone, then
  pairs), and vertical scroll. Fit screen, fit width or fit height.
  Left-to-right or right-to-left. Keyboard (arrows, Page Up/Down, Space,
  Home/End, 1/2/3 for modes, F fit, R direction, Enter full screen, Esc back),
  tap zones, a page slider, and controls that hide while you read. Mode, fit
  and direction are remembered in the browser. Reading position is not saved
  yet; that comes later.
- **Page API:** `GET /api/v1/items/<id>/pages` (page count) and
  `GET /api/v1/items/<id>/pages/<n>?w=<width>` (the page as a JPEG). The
  server prepares pages at a few fixed widths and caches them in
  `./config/cache/pages`, limited by the new `GLOSSBOX_PAGE_CACHE_MB`
  (default 1024; 0 turns it off). A damaged page shows a placeholder
  instead of breaking the reader.
- **Scan progress bar** on the Admin status page: files done out of total,
  percent and an estimated time left, updated every 2 seconds. The scanner
  now counts the files first. Progress is also in `GET /api/v1/stats` and
  written to the log every 2 minutes.
- **Local time zone:** set `TZ` (for example `Australia/Perth`). Web pages,
  log lines, scan reports and backup file names use local time, with the
  zone shown. Times are still stored in UTC. Log files roll over at local
  midnight.
- **Cover fallback:** when the first page of an archive is damaged, the next
  pages (up to 6) are tried, and the item gets a warning saying which page
  was used. These files were errors before.
- **Warnings by type** summary at the top of scan reports (wrong extension,
  damaged files inside, cover replaced, other).

### Changed
- The status page moved to **`/admin`**; Status, Logs, Backups and API docs
  are in the **Admin** menu at the top right. `/` now opens the first
  library.
- PDF rendering is serialised with a lock, because PDFium is not
  thread-safe and the scanner and reader can now use it at the same time.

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
