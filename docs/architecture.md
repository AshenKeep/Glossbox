# How Glossbox fits together

## The big picture

```
 NAS folders (your files)  ──read──▶  Scanner  ──writes──▶  SQLite index + covers
                                                              │
                                     Web app (FastAPI) ◀──reads┘
                                       ├─ Status page at / and JSON API (now)
                                       ├─ Admin and user web pages (Step 2)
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
| `src/glossbox/formats/` | One reader per file type (pdf, archive, epub) |
| `src/glossbox/covers.py` | Saves and deletes cover thumbnails |
| `src/glossbox/app.py` | Web app and the scan scheduler |
| `src/glossbox/statuspage.py` | The HTML status page at `/`, and the shared page style |
| `src/glossbox/logpages.py` | The Logs pages: list, view and download log files |
| `src/glossbox/logsetup.py` | Log format, daily log file, noise filters |
| `src/glossbox/reports.py` | Writes and prunes the per-scan reports |
| `src/glossbox/explain.py` | Turns technical read errors into plain English |
| `src/glossbox/backup.py` | Backups: snapshot, zip, prune, restore, schedule check |
| `src/glossbox/backuppages.py` | The Backups pages: list, back up now, restore confirmation |
| `src/glossbox/cli.py` | `glossbox serve / scan / stats` |

## Which metadata wins

For each field (title, series, issue, year...) the scanner picks, in order:

1. **ComicInfo.xml / EPUB OPF**: someone wrote these on purpose.
2. **Folder layout**: reliable when your library is tidy.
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
