# Configuration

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
| `GLOSSBOX_RECOVERY` | `false` | `true` + restart prints a one-time owner password reset link to the console (see [Forgotten owner password](Users-and-Sign-in#forgotten-owner-password)) |
| `GLOSSBOX_TRUSTED_PROXIES` | *(empty)* | Address(es) of your reverse proxy, comma-separated (or `*`). Glossbox then believes its `X-Forwarded-For` / `-Proto` headers, so it sees each visitor's real address (for the sign-in slow-down) and that the connection is HTTPS (sign-in cookies are then sent only over HTTPS) |
| `GLOSSBOX_METADATA_SOURCES` | all six | Online sources that may be used, comma-separated: `metron`, `comicvine`, `gcd`, `wikidata`, `internetarchive`, `googlebooks` |
| `GLOSSBOX_METADATA_OCR` | `true` | When matching a magazine with no date in its name or PDF text, read the date off its cover with OCR (RapidOCR, runs offline). `false` = never. Give the container 2 GB of memory with this on (see [below](#settings-for-docker-compose-port-memory-and-cpu)) |
| `GLOSSBOX_METADATA_AUTO` | `true` | Match new files automatically (certain matches only). `false` turns it off everywhere; per library on Admin → Metadata |
| `GLOSSBOX_METRON_API_TOKEN` | *(empty)* | API token from your free Metron account (profile → API Tokens). Needed for Metron |
| `GLOSSBOX_COMICVINE_API_KEY` | *(empty)* | Your free Comic Vine API key. Needed for Comic Vine |
| `GLOSSBOX_GCD_USERNAME` / `GLOSSBOX_GCD_PASSWORD` | *(empty)* | Optional Grand Comics Database login (raises its hourly limit) |
| `GLOSSBOX_GOOGLE_BOOKS_API_KEY` | *(empty)* | Google Books API key. Needed for Google Books (without one it refuses almost every request) |

### Settings for Docker Compose: port, memory and CPU

These settings in `.env` are read by `docker-compose.yml` itself, not by
Glossbox:

| Variable | Default | Meaning |
|---|---|---|
| `GLOSSBOX_HOST_PORT` | `8080` | The port on your server that Glossbox is reached on (`http://<host>:<port>/`). Glossbox inside the container always uses 8080 |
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
