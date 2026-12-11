# How Glossbox fits together

## The big picture

```
 NAS folders (your files)  ──read──▶  Scanner  ──writes──▶  SQLite index + covers
                                                              │
                                     Web app (FastAPI) ◀──reads┘
                                       ├─ Library pages, reader, Admin and JSON API (now)
                                       ├─ Login and per-user access (next)
                                       └─ OPDS feed for Panels (Step 3)
```

- **Your files are the source of truth.** The database is an index: a fast
  lookup of what is on disk. Delete it and a rescan rebuilds it. Only things
  that do not live in files (users, who can see which library, settings) need
  a backup. Glossbox makes those itself (see Backups below).
- **The scanner is read-only in Step 1.** Writing metadata into files arrives
  in Step 4, behind an explicit admin action.

## Source layout

| Path | Role |
|---|---|
| `src/glossbox/config.py` | Reads `GLOSSBOX_*` environment variables |
| `src/glossbox/db.py` | Database schema, migrations, library sync |
| `src/glossbox/scanner.py` | Walks libraries, decides what changed, updates the index |
| `src/glossbox/pathhints.py` | Works out title, year and issue from the folder layout |
| `src/glossbox/home.py` | A library's Home tab: the shelf queries (reading progress, newest, random) and their rows of covers |
| `src/glossbox/auth.py` | Passwords (scrypt), sessions, the signed-in user (`current()`), what each user may see (`access_sql`, `User.sees_item`), the sign-in slow-down, owner recovery |
| `src/glossbox/userpages.py` | The middleware that checks every request, and the sign-in, setup, recovery, Account and Admin → Users pages and APIs, reading progress |
| `src/glossbox/selection.py` | Actions on several issues: the Edit together form and merge rules, the streamed zip download |
| `src/glossbox/formats/` | One reader per file type (pdf, archive, epub) |
| `src/glossbox/covers.py` | Saves and deletes cover thumbnails |
| `src/glossbox/app.py` | Web app and the scan scheduler |
| `src/glossbox/layout.py` | Shared page frame: top bar, library switcher, search, Admin menu, theme toggle, icons |
| `src/glossbox/browse.py` | The four browse views (folders, titles, series folders, all issues) and their per-library settings |
| `src/glossbox/librarypages.py` | Admin → Libraries: which views each library offers |
| `src/glossbox/metadata/` | Online metadata: `http.py` (requests, pacing, key redaction), `base.py` (types, scoring), `comics.py` (Metron, Comic Vine, GCD), `magazines.py` (Wikidata, Internet Archive, Google Books), `store.py` (save, re-apply, undo), `sidecar.py` (`.xml` files), `service.py` (search, apply, background matcher) |
| `src/glossbox/art.py` | Chosen pictures: storing, safe downloads (public hosts only), issue cover overrides, folder preview choices, collages |
| `src/glossbox/artpages.py` | The issue tabs (Details, Edit, Cover, Match) and the folder preview picker |
| `src/glossbox/metadatapages.py` | Find metadata, Match a series, Admin → Metadata |
| `src/glossbox/static/metadata.js` | The live matcher panel (Admin → Metadata) and its short version (Admin → Status) |
| `src/glossbox/ui.py` | The issue details page |
| `src/glossbox/reader.py` | The reader page shell (behaviour is in `static/reader.js`) |
| `src/glossbox/pages.py` | Serves pages to the reader: render, resize, disk cache |
| `src/glossbox/static/` | `app.css` / `app.js` (site style, issue pop-up), `reader.css` / `reader.js` (the reader), logo and icons |
| `src/glossbox/timefmt.py` | Shows stored UTC times in the local zone (`TZ`) |
| `src/glossbox/statuspage.py` | The Admin status page at `/admin`, with the scan progress bar |
| `src/glossbox/logpages.py` | The Logs pages: list, view and download log files |
| `src/glossbox/logsetup.py` | Log format, daily log file, noise filters |
| `src/glossbox/reports.py` | Writes and prunes the per-scan reports |
| `src/glossbox/explain.py` | Turns technical read errors into plain English |
| `src/glossbox/backup.py` | Backups: snapshot, zip, prune, restore, schedule check |
| `src/glossbox/backuppages.py` | The Backups pages: list, back up now, restore confirmation |
| `src/glossbox/cli.py` | `glossbox serve / scan / stats` |

## Which metadata wins

For each field (title, series, issue, year...) the scanner picks, in order:

0. **Online details you chose** (or a certain automatic match): applied on
   top of everything below, and re-applied whenever the file is re-read.
1. **ComicInfo.xml / EPUB OPF**, or a Glossbox `.xml` next to a file that
   has no metadata inside: someone wrote these on purpose.
2. **Folder layout and file name**: reliable when your library is tidy.
3. **PDF info dictionary**: often junk left by the tool that made the PDF
   ("Microsoft Word - draft.docx"), so it is used last. Known junk titles
   are dropped.

The `meta_source` column records where an item's metadata came from
(for example `comicinfo+path`).

## Users and access (schema ready, enforced from Step 2)

- `users.role` is `admin` or `user`.
- Admins see every library and the admin pages.
- Normal users see only the libraries linked to them in `user_libraries`.
- Finer control by tag or title is planned for later.

## Reading archives

- **What a file is** comes from its first bytes (`formats/sniff.py`), not its
  extension. A RAR archive named `.cbz` is read as RAR and gets a warning
  suggesting the right extension. A file that is empty or all zero bytes is
  reported as "most likely an incomplete download".
- **Zip (CBZ, EPUB)** is read with Python's built-in `zipfile`.
- **RAR, 7z and tar** are read with libarchive (the library behind `bsdtar`)
  first.
- **When libarchive can't open an archive** (for example older "solid" RAR
  files), Glossbox calls The Unarchiver's tools directly: `lsar -j` lists the
  contents as JSON, and `unar -o - -i <n>` streams single files (the cover
  and `ComicInfo.xml`) to memory. Both are LGPL, with no non-free code.
- **After a fallback read,** `lsar -t` checks every file in the archive. If
  some fail their checksum, the item is still indexed but carries a warning
  ("partly damaged").
- Nothing is extracted to disk. Only the cover image and `ComicInfo.xml`
  are read into memory, and each with a size cap.

## Browsing

- Browse views are built from the index, never by listing the NAS, so they
  are quick on large libraries. The Folders view works out the folders from
  each item's path; the only disk check is for folder art (`folder.jpg`
  and similar), remembered for 10 minutes.
- Per-library view settings are stored in the `settings` table as
  `library.<id>.views` (JSON), so they are included in backups.
- The last library, each library's last view and the sort picked for each
  library, view and kind of page (grid of groups or list of issues) are kept
  in browser cookies (`glossbox_library`, `glossbox_view_<id>`,
  `glossbox_sort_<id>_<view>_<groups|issues>`). With logins they will move to
  the user's account.
- Issue lists default to issue number only when the numbers don't repeat.
  Magazines named `03 - Time 2020-03` get issue "03" from the file name every
  year, so across years they fall back to release date.
- Clicking an issue opens `/item/<id>/panel` in a pop-up (`static/app.js`)
  and adds `?item=<id>` to the address with `history.pushState`, so Back
  closes it and the link reopens it. The full `/item/<id>` page remains for
  direct links.

## Scanning

- Each library scans on its own thread with its own database connection, so
  libraries scan at the same time. The scanner keeps a list of libraries
  being scanned; starting one that is already scanning is skipped. A restore
  pauses scanning (no new scans start; it refuses to begin while any run).
- Every file read is committed straight away. The slow part, reading the
  file, never happens while a scan holds SQLite's write lock, so parallel
  scans don't block each other or time out.
- PDFs are still read one at a time across all scans (PDFium isn't
  thread-safe), so two magazine libraries won't gain much from running
  together; archives (comics) do.
- Files are listed folder by folder, and each is checked (size, modified
  time) right after its folder is listed. On a CIFS/SMB share the listing
  brings those details with it and the client caches them briefly; checking
  a file minutes later costs a fresh trip to the NAS. The full list is
  still collected first so progress can show "x of y".
- Time left is worked out from the last three minutes of progress, not the
  average since the start: unchanged files take milliseconds and files that
  need reading take much longer, so the overall average swings about.
- Reports include the whole library's state after the scan (counts and the
  files still unreadable from earlier scans), not just this scan's files.

## Metadata

- Single values live on `items` (title, series, issue, volume, year, month,
  release date, publisher, imprint, age rating, language, format...).
- Lists live in `item_meta (item_id, field, value)`: writer, penciller,
  inker, colorist, letterer, cover_artist, editor, genre, tag, story_arc,
  character, team, location. ComicInfo fills all of them; a PDF's Author
  becomes `writer` and its Keywords become `tag`.
- `items.meta_version` records which version of the scanner indexed a file.
  When the scanner learns to store more (version 2 added the fields above), a
  normal scan re-reads, once, the files whose metadata came from inside them
  (ComicInfo or PDF info). Files named only by their path aren't re-read,
  because they have nothing more to give.
  Version 3 reads issue numbers from comic-style file names; files already
  indexed get them from their name alone, without being read again.
  Versions 4–6 refine the path reading the same way (`refresh_from_name`);
  version 6: `pathhints.folder_info()` strips ordering numbers (including
  zero-padded ones like `01 `), `(YYYY)` / `(YYYY-YYYY)` / `(YYYY-)` years,
  `Vol N` / `vN` and `01-69` issue ranges from the series folder, giving the
  search name plus a start year and volume used when the file name has none;
  a `<prefix> - <rest>` name only takes the prefix as the issue when it looks
  like one.

## Moves, renames and fingerprints

`items.fingerprint` (migration v6) is a SHA-1 of the file size plus its first
and last 16 KB. It is written whenever a file is read, and filled in for
older entries on normal scans (1,000 a scan). Before indexing, a scan pairs
entries whose path vanished with files that are new to the index
(`scanner.find_moves`): same size, then equal fingerprints when the old entry
has one, else modified times within a second; if several fit, the same file
name decides; anything still ambiguous is left as removed + added. A paired
entry gets its `rel_path` updated (keeping its id, so `item_meta` rows aside,
everything keyed by item id stays: covers, online records, hand edits, queue
entries) and is then re-read so folder-derived fields follow the new path.

## Sort memory

Browse pages set a scope (`Page.set_scope`): the folder path, `title:<name>`,
`publisher:<name>` or `year:<n>`; "" is the top of the library. The chosen
sort is a cookie `glossbox_sort_<library>_<view>_<level>_<scope key>` (scope
key = "root" or 12 hex of SHA-1). Lookup goes this scope, then parent
folders (where a choice for either level counts), never the root's. Defaults:
comic issues by number when usable, else oldest first; magazine issues newest
first; grids newest first.

## Hand edits and chosen pictures

The Edit tab stores only changed fields in an `item_external` row with source
`manual`, applied after title-level and issue-level records, so it always
wins and survives re-reads and new matches. A replacement issue cover is
`config/art/items/<id>.jpg`, served by `/api/v1/items/{id}/cover` in place of
the thumbnail; `cover_file = 'override'` marks items whose file has no cover of
its own. Folder preview choices are settings `folderart.<library>.<path key>`;
uploaded or downloaded folder pictures are `config/art/folders/<library>/<path
key>.jpg`; collages are cached in `config/cache/folder-art`. `config/art` is in
every backup. Downloads (`art.fetch_image`) only reach public hosts: the
address and every redirect are resolved and refused if not globally routable.

## Magazine matching

`Query.kind` is the library kind. For magazines, `base.score` gives +20 for
the same month and −25 for a different one, −15 when the candidate has no
month or a year-only date (`YYYY`, `YYYY-01-01`), and issue numbers count ±10
instead of ±30, so name + year + month reaches 95 (certain) only for the right
month. `Candidate.cover_bonus` is added last: `metadata/covers.py` computes a
64-bit difference hash of the file's cover (thumbnail or chosen cover) and of
a result's cover picture (downloaded with `art.fetch_image`, cached in memory);
12 bits or fewer apart = +25, 26 or more = −20. The matcher compares the top
three when nothing is certain but the best scores 50+, and re-checks a
magazine's certain match. `metadata/covertext.py` fills a missing year/month
(and issue) for magazine PDFs from the text of the first two pages
(pypdfium2), or, with no text, from OCR of page one rendered 1600 px wide
and read by `python -m glossbox.metadata.ocrworker <png>` in a subprocess
(120 s limit). The worker runs RapidOCR (PP-OCRv6 small detection and
recognition plus the mobile direction classifier, all shipped inside the
`rapidocr` wheel) on onnxruntime, passing every model by file path so RapidOCR
never downloads anything; it sets `ORT_DISABLE_TELEMETRY=1` before importing
onnxruntime and calls `onnxruntime.disable_telemetry_events()`. A subprocess
keeps the ~600 MB the models use while working out of the server, and an OOM
kill ends only the worker. `covertext.ocr_engine()` returns the worker
command, or None (OCR skipped) when rapidocr, onnxruntime or a model file is
missing. Dates in other years than the folder's are ignored; a double issue
("January/February") counts as its first month (`pathhints.month_year`).
Results are kept in `item_text` (migration v7); `read()` returns `"skip"` when
OCR was wanted but couldn't run, and `store()` never keeps that, so the file
is read again later. Migration v9 deleted the `ocr` and `none` rows left by
the earlier ocrs engine so those covers are read again.

**OCR in the image.** `rapidocr`, `onnxruntime` and their dependencies are
pinned in `requirements.txt` (they also form the optional `ocr` extra in
`pyproject.toml`); `libstdc++6` is installed for onnxruntime and OpenCV. The
image sets `ORT_DISABLE_TELEMETRY=1`. `docker/ocr-selftest.py` runs during the
build with `--network=none`, as the `glossbox` user (bind-mounted, not copied
in): it draws "MAY 2012", runs the worker, and fails the build unless it reads
it back, or if onnxruntime mentions telemetry on stderr.

**Container limits.** `docker-compose.yml` sets `mem_limit` and `cpus` from
`GLOSSBOX_MEMORY_LIMIT` / `GLOSSBOX_CPU_LIMIT`. `resources.py` reads them back
from the cgroup (`memory.max` and `cpu.max`, or the cgroup v1 files), logs
them at `serve` start, warns below 1 GB (2 GB with OCR on), and Admin →
Metadata shows them. `serve` also warns when OCR is on but
`covertext.ocr_engine()` is None, and `ocr_text` logs that once per process.
`Metadata.cover_words` logs each fresh OCR with its duration and the date
`covertext.hints` found; a worker exit by SIGKILL (-9) is reported as "most
likely out of memory".

## Online metadata

- **Tables (migration v4):** `item_links (item_id, source, source_id, url)`
  for every site record an issue is linked to (including the Comic Vine and
  GCD IDs Metron reports); `item_external (item_id, source, source_id,
  method, score, data)` holds the record that was applied, as JSON, so a
  rescan can put it back (`store.reapply`, called from `_index_file`);
  `match_queue (item_id, status, pin_source, pin_series, candidates, note)`
  is the matcher's work list and the review list.
- One issue-level record per issue: applying Comic Vine replaces Metron, and
  so on. Title-level records (Wikidata) sit alongside and go on every issue
  with the same series in the library. The page count is never taken from a
  site.
- **Scoring** (`base.score`, 0–100): name similarity up to 50 (accents,
  punctuation, "The" and "(2016)" ignored), issue number +30 or −30, year +15
  exact, +8 one off, −15 further, month +5. **Certain** = at least 90 and 15
  ahead of the next result. Review candidates must score 50 or more.
- **Matcher thread** (`service.Metadata`): takes the oldest `pending` row
  whose `next_try` has passed, tries the sources in `AUTO_ORDER` for the
  library kind, saves a certain match or marks `review` / `none` / `error`. A
  pinned row (series match) looks the issue number up in that series' issue
  list, fetched once and cached. It pauses during a restore.
- **Cool-downs** (migration v5, `Pace.limited`): a 429 pauses that one source
  (`Pace.blocked_until`) for the site's Retry-After, else 60 s doubling per
  refusal up to 6 h; a successful request resets the doubling. Hitting
  Glossbox's own per-window limit pauses it until the window frees up. A
  paused source is skipped, not waited for. If no other source settles the
  file, the row is parked: `next_try` = when the source is back, `tried` =
  sources already asked, `candidates` = their results so far, so nothing is
  fetched twice. In 0.2.1 a refusal made the thread sleep and retry the same
  row, so one refusing site stopped the whole queue.
- **Status** (`Metadata.status()`, `/api/v1/metadata/status`, drawn by
  `static/metadata.js`): matcher state and current source, run counters
  (reset when the queue starts again after being idle), time left from the
  run's rate over files that aren't parked, per-source pause and request use
  from each `Pace`'s history, the last 40 outcomes (kept in memory only) and
  the next 10 rows.
- New items reach the queue through `Scanner.on_new_items`, only for
  libraries that already had items before the scan, and only where automatic
  matching is on (`settings` key `library.<id>.metadata` = `{auto, sidecar}`).
- **Requests** use the standard library only (`urllib`), HTTPS only, with a
  `Glossbox/<version>` User-Agent, a 30 s timeout and a `Pace` per source
  (minimum gap plus per-window counts; Comic Vine per resource). API keys are
  replaced with `***` in any URL that reaches a log or error message, and
  `Settings` keeps the secrets out of `repr()`.
- **Sidecars** (`<stem>.xml`) are ComicInfo with a `Written by Glossbox` note;
  written atomically through a temp file, never over a file without that
  note, and removed on undo only if they carry it.

## Filters and per-library choices

- Filters are query parameters (`f_publisher=Marvel`) turned into SQL
  `WHERE` clauses; list fields use `EXISTS` on `item_meta`. Matching ignores
  letter case. Filters only apply if the library offers them.
- The values (and counts) shown in each filter cover the whole library.
- Per-library views, sort options and filters are one JSON value in
  `settings` (`library.<id>.views`), so backups include them.

## The web reader

- The browser asks for one page at a time:
  `/api/v1/items/<id>/pages/<n>?w=<width>`. The width is rounded up to one of
  a few fixed sizes (480 to 2560 px) so cached pages get reused.
- **PDF** pages are rendered by PDFium at that width. PDFium is not
  thread-safe, so every PDFium call (scanner and reader) holds one lock.
- **Archive** pages are read from the archive and scaled down if wider than
  asked; a JPEG that is already small enough is sent as it is. libarchive has
  to read through the archive to reach a page, so the next few pages are read
  in the same pass and cached too.
- Prepared pages go in `config/cache/pages/<item>-<mtime>-<size>/`, so a
  changed file never shows stale pages. When the cache is over
  `GLOSSBOX_PAGE_CACHE_MB`, the least recently used pages are deleted.
- Only one request at a time prepares pages for the same item, so a fast
  page-turner doesn't start several reads of the same archive.
- In spreads, the reader notes which pages are wider than tall as they load
  and shows those on their own, re-pairing the pages after them.
- Zoom multiplies the size the fit mode gives; the page is then re-fetched at
  the next larger width (up to 4000 px) so text stays sharp.
- The reader asks for each page at the width it will be drawn, from the
  page's shape once known (assumed portrait until then; a wider page is
  fetched again at the right size).
- Rotation (`rot=90/180/270`) is done on the server, so the turned page is
  sized and cached like any other (`…-r90.jpg`).
- The reader itself is plain JavaScript with no build step. It keeps only
  display preferences (mode, fit, direction) in the browser. Saving the
  reading position needs logins, so it comes with them.

## Builds

GitHub Actions (`.github/workflows/build.yml`) runs the linter and tests, then
builds the image and publishes it to `ghcr.io/ashenkeep/glossbox`:
- a `sha-<commit>` tag for every push,
- a `<version>` tag, the git tag `v<version>` and a GitHub Release when `main`
  receives a version number (in `pyproject.toml`) that hasn't been released yet.

Servers only ever pull a pinned tag.

## Backups

- `backup.create_backup` snapshots the live database with SQLite's online
  backup API, which gives a consistent copy even while scans are writing.
  It zips the snapshot with a manifest under a temporary name, then renames
  the file when complete.
- The scheduler checks every 10 minutes whether the newest backup is older
  than `GLOSSBOX_BACKUP_INTERVAL_HOURS`. Using the newest file's age, rather
  than a timer, means restarts don't skip or repeat backups.
- A restore holds the scanner lock (no scan can start), makes a safety
  backup, swaps the database file, then runs migrations so an older backup
  works with the current code.

## Issue tiles and selection

`browse._item_tile()` draws an issue as a `div.tile[data-id]`: the cover is an
`a.cover-link[data-item]` (opens the pop-up; `data-item` appears once per
issue so ← and → in the pop-up can step through the page), and the hover
controls are siblings of it (buttons can't sit inside a link): `.t-sel`
(select), `.t-edit` (pop-up on the Edit tab), `.t-read`, `.t-fmt`, `.t-more`
(⋮ menu, drawn by `app.js`). `tile_number()` gives the corner badge. The
bottom edge is left free for a reading-progress bar once there are logins.

Selection lives in the page (`app.js`): a capture-phase click handler turns
cover clicks into select toggles while anything is selected, and the bar
calls `/items/bulk-edit` (form) and `/api/v1/items/bulk-edit`,
`/api/v1/items/match`, `/items/download`. Edit together saves each issue
through `Metadata.save_edit`, so it becomes the same "manual" record a
single-issue edit makes; names are merged with what each issue has unless
"replace" is chosen. Match selected and Quick Match call `Metadata.enqueue(...,
first=True)`, which stamps `updated_at` with 1970 so the queue (ordered by
`updated_at`) takes them next. The zip is written by `zipfile` into a small
sink and streamed as it is made (`ZIP_STORED`, zip64, data descriptors), so
neither the disk nor memory holds the whole zip.

The Edit tab's list inputs carry `data-chips`; `app.js` hides the real input
and draws chips that keep it filled as "a, b, c", so saving is unchanged.

## Logins and access

`userpages.install()` adds one HTTP middleware. For every request outside
`PUBLIC` (`/login`, `/setup`, `/recover/…`, `/static/…`, `/healthz`,
`/favicon.ico`) it resolves the user from the session cookie (the database
keeps `sha256(token)` in `sessions`) or HTTP Basic, then:

1. no user: HTML GETs are sent to `/setup` (no accounts yet) or `/login?next=`;
   anything else gets 503 / 401 JSON;
2. a browser session changing something (POST/PUT/PATCH/DELETE) must send the
   session's `csrf` value as `X-CSRF-Token` (`app.js` wraps `fetch` to add it
   from `<meta name=csrf-token>`; the reader gets it in its config; `/logout`
   checks a form field instead);
3. `_RULES` (path + method → `admin`, `edit` or `download`) decides what the
   role and limits allow;
4. a user signed in with HTTP Basic may only read: any POST/PUT/PATCH/DELETE
   other than `BASIC_MAY_CHANGE` (reading progress), and anything under
   `BACKUP_PATHS`, answers 403 `GUI_ONLY`, so passwords, accounts, backups and
   settings change only from a browser session (with its CSRF token);
5. the user is put in `auth.CURRENT` (a context variable) for the request.

Which issues a user sees is decided in one place, `auth.User`: `access_sql()`
gives the `AND …` clause (allowed libraries, hidden folder prefixes, age-rating
rank via a `CASE` over `items.age_rating`) that `browse.filter_sql`,
`filter_options`, `nav_libraries`, `/api/v1/items` and `art.folder_items` add;
`sees_item()` / `sees_library()` / `sees_folder()` guard `get_item`,
`get_library` and the folder picture route, which answer 404 for hidden things.
Admins (and code running outside a request, such as the scanner and matcher)
get no restriction. Layout, tabs and tiles read `auth.current()` to leave out
what the user can't use.

Tests run as the owner by default (`conftest._signed_in_as_owner` stubs
`userpages.resolve`); tests marked `real_auth` (tests/test_v030.py) use real
sign-in.

Reading progress is `reading_progress (user_id, item_id, page, pages,
finished)`; the reader posts the furthest page shown (debounced) and opens at
the saved page unless finished; `User.progress()` loads a user's rows once per
request for the tile bars.

Owner recovery: `GLOSSBOX_RECOVERY=true` makes `cli serve` call
`auth.announce_recovery()`, which stores a hashed single-use token (1 hour) in
`recovery_links` and prints the link with `print()` to stderr, so it reaches
`docker compose logs` but not the log files that admins can read on /logs.

## Home shelves

`home.home_page()` draws the shelves in `browse.SHELVES` that the library's
view config lists under `shelves` (saved with the views on Admin →
Libraries; configs saved before 0.3.1 have no `shelves` key, so
`view_config` adds `home` in front and makes it the default). Each shelf is a
query limited by `auth.access_sql()`: continue / read again join
`reading_progress` for the signed-in user (`finished` 0 / 1, newest first),
recently added orders by `added_at`, discover takes `ORDER BY RANDOM()` among
issues with no progress row, recent series groups by `TITLE_KEY` by newest
`added_at`. Continue series takes the series with a finished issue (most
recently read first), orders each series' issues (issue number when usable,
else release date) and picks the first unfinished issue after the furthest
finished one, skipping it if it is already started. Rows are
`.grid.shelf-row` (a flex row that scrolls sideways; still `.grid`, so the
pop-up's ‹ › keep working); `?view=home&shelf=<key>` shows a whole shelf.

## Documentation

User documentation is the GitHub wiki, kept in `wiki/` (one Markdown file per
page; `Home.md`, `_Sidebar.md` and `_Footer.md` are the wiki's front page,
sidebar and footer; links between pages are written as `[text](Page-Name)`).
`.github/workflows/wiki.yml` mirrors the folder into `<repo>.wiki.git` on
pushes to `main` that touch it (rsync with `--delete`, using `GITHUB_TOKEN`
with `contents: write`). `tests/test_docs.py` checks the links between pages,
the README's links into the wiki, the sidebar, and that every `GLOSSBOX_*`
setting read by `config.py` or `docker-compose.yml` is on the Configuration
page and in `.env.example`.

Backup uploads (`/api/v1/backups/upload`, and `/setup/restore` while there are
no accounts, which is in `PUBLIC`) stream the body into a temporary file in
the backup folder (`backup.upload_target`), then `backup.adopt_upload` runs
`check_backup` (zip, only `glossbox.db` / `manifest.json` / `covers/` / `art/`,
schema not newer, CRCs, SQLite header) and renames it to
`glossbox-backup-<time>-uploaded.zip`. Restoring goes through the same
`run_restore` as the Restore page (scans paused, safety backup first, then
migrate and sync libraries).
