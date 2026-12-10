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

## Getting started

- [Installation](Installation): Docker Compose, first start, updating
- [Configuration](Configuration): every setting in `.env`, memory and CPU limits
- [Users and sign-in](Users-and-Sign-in): the owner, admins and users, limits,
  reading progress, forgotten passwords

## Using Glossbox

- [Libraries and files](Libraries-and-Files): supported formats, how folders
  and file names are read, scans and safety checks
- [Browsing](Browsing): Home shelves, views, sorting, filters, folder previews,
  selecting, the issue pop-up and editing
- [Web reader](Reader): modes, zoom, keys, rotation
- [Online metadata](Online-Metadata): matching issues on Metron, Comic Vine,
  GCD, Wikidata, Internet Archive and Google Books, OCR, `.xml` files
- [Admin pages](Admin-Pages): status, libraries, metadata, users

## Running it

- [Logs](Logs): log files, scan reports, checking OCR and memory
- [Backups and restore](Backups)
- [Web pages, API and command line](API)
- [Builds and releases](Builds-and-Releases): how images are published, and
  how this wiki is updated

## Project

- [Roadmap](Roadmap)
- [Development](Development)
- [Changelog](https://github.com/AshenKeep/glossbox/blob/main/CHANGELOG.md)
