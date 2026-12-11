<p align="center"><img src="src/glossbox/static/logo.svg" alt="Glossbox" width="320"></p>

# Glossbox

A self-hosted, magazine-first library server. Comics and books are supported
too. Glossbox keeps your files in a normal, browsable folder structure, so they
stay usable even if Glossbox is gone, and you browse and read them in the
browser. OPDS for reading apps (such as Panels) comes next.

Where Glossbox differs from most comic and magazine servers: it will **manage**
the files, not just read them. That means writing metadata into the files
themselves and organising them into a folder layout you choose. Eventually it
will also handle downloads, to replace Pressarr.

> **Status: early.** Glossbox scans your libraries **read-only** and never
> changes your files. Everything needs signing in. Put HTTPS (a reverse proxy)
> in front of it before exposing it beyond your network.

**📖 Full documentation is in the [wiki](https://github.com/AshenKeep/glossbox/wiki).**

## What it does

- Reads **PDF, CBZ, CBR, CB7, CBT and EPUB**, with covers, and understands
  folder layouts like `Wired/2026/03 - Wired 2026-03.pdf` and comic names like
  `Saga 001 (2012).cbz` ([Libraries and files](https://github.com/AshenKeep/glossbox/wiki/Libraries-and-Files))
- Quick hourly rescans; moved or renamed files keep their entry; never
  changes your files
- **Browse** with a Home tab of shelves (continue reading, next in series,
  recently added, discover), folders, titles, publishers and years, with
  sorting, filters, selection and editing ([Browsing](https://github.com/AshenKeep/glossbox/wiki/Browsing))
- **Web reader** for PDFs and comics, with spreads, zoom and saved reading
  position ([Web reader](https://github.com/AshenKeep/glossbox/wiki/Reader))
- **Online metadata** from Metron, Comic Vine, GCD, Wikidata, Internet
  Archive and Google Books, matched by hand or automatically ([Online metadata](https://github.com/AshenKeep/glossbox/wiki/Online-Metadata))
- **Users:** an owner, admins and users, with per-user libraries, hidden
  folders, age limits and reading progress ([Users and sign-in](https://github.com/AshenKeep/glossbox/wiki/Users-and-Sign-in))
- Scheduled **backups** with restore, upload and download; a new server can
  start from an old one's backup ([Backups](https://github.com/AshenKeep/glossbox/wiki/Backups))
- Readable **logs** and scan reports

## Quick start (Docker Compose)

1. `cp .env.example .env && mkdir -p config logs backups`
   <sub>Creating the folders yourself makes your user (uid 1000) their owner.</sub>
2. Edit `.env`: your NAS address, share paths and a read-only NAS user.
   <sub>`.env.example` explains every setting.</sub>
3. `docker compose up -d`
   <sub>Pulls the pinned image from `ghcr.io/ashenkeep/glossbox` and starts it.</sub>
4. Open `http://<host>:8080/` and create the **owner** account.
   <sub>The first visit shows the setup page. Moving from another Glossbox?
   Restore its backup there instead.</sub>

More: [Installation](https://github.com/AshenKeep/glossbox/wiki/Installation) (updating, private images) and
[Configuration](https://github.com/AshenKeep/glossbox/wiki/Configuration) (every setting).

## Documentation

| | |
|---|---|
| [Installation](https://github.com/AshenKeep/glossbox/wiki/Installation) | Docker Compose, first start, updating |
| [Configuration](https://github.com/AshenKeep/glossbox/wiki/Configuration) | Every setting, memory and CPU limits |
| [Users and sign-in](https://github.com/AshenKeep/glossbox/wiki/Users-and-Sign-in) | Roles, limits, reading progress, forgotten owner password |
| [Libraries and files](https://github.com/AshenKeep/glossbox/wiki/Libraries-and-Files) | Formats, folder and file names, scans |
| [Browsing](https://github.com/AshenKeep/glossbox/wiki/Browsing) | Home, views, sorting, filters, selecting, editing |
| [Web reader](https://github.com/AshenKeep/glossbox/wiki/Reader) | Modes, zoom, keys |
| [Online metadata](https://github.com/AshenKeep/glossbox/wiki/Online-Metadata) | Sites, keys, matching, OCR |
| [Admin pages](https://github.com/AshenKeep/glossbox/wiki/Admin-Pages) | Status, libraries, metadata, users |
| [Logs](https://github.com/AshenKeep/glossbox/wiki/Logs) · [Backups](https://github.com/AshenKeep/glossbox/wiki/Backups) | Running it |
| [API and command line](https://github.com/AshenKeep/glossbox/wiki/API) | Every web page and API call, CLI commands |
| [Builds and releases](https://github.com/AshenKeep/glossbox/wiki/Builds-and-Releases) | How images and this wiki are published |
| [Roadmap](https://github.com/AshenKeep/glossbox/wiki/Roadmap) · [Development](https://github.com/AshenKeep/glossbox/wiki/Development) | The project |

The wiki pages live in [`wiki/`](wiki) in this repository and are copied to the
wiki on every push, so they always match the code. [CHANGELOG.md](CHANGELOG.md)
lists what changed in each version, and [docs/architecture.md](docs/architecture.md)
how the code fits together.
