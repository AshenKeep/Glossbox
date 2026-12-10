# Libraries and files

What Glossbox reads, how it understands your folders and file names, and how scans work.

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
- Covers are stored as small JPEG thumbnails under `config/covers`.
- Scheduled, consistent backups of the database, with restore from the web
  page or the command line (see [Backups](Backups)).
- When an archive's cover page is damaged, the next pages are tried and the
  item gets a warning instead of an error.
- Times are shown in your time zone (`TZ`), on pages, in logs, scan reports
  and backup file names.
- Readable log files and per-scan reports, viewable and downloadable from
  the **Logs** page (see [Logs](Logs)).
- **Never changes your files.** The scanner opens files read-only, and the
  example compose file mounts the shares read-only. The one exception you can
  switch on is a `.xml` file *next to* each matched file (see
  [Online metadata](Online-Metadata)); the comic or magazine file itself is
  never touched.
- Safety checks:
  - If a library folder is missing, the scan stops and the index is left alone.
  - If a library folder is suddenly empty (for example an unmounted share),
    nothing is removed from the index.
  - Synology `@eaDir`, `#recycle` and hidden folders are skipped.
  - One damaged file is recorded with its error and the scan carries on.
