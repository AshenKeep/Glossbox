# Web pages, API and command line

Every path needs signing in except `/login`, `/setup`, `/recover/…`, `/static/…`
and `/healthz`. From a browser, sign in on `/login`; changes (POST, PUT,
DELETE) from a browser session must send the page's token in an
`X-CSRF-Token` header (the pages do this). Scripts can use HTTP Basic
(`curl -u name:password …`), which needs no token, but **can only read**:
every change (POST, PUT, DELETE) answers 403 "Changes can only be made on
Glossbox's web pages", except saving reading progress (`/api/v1/progress/…`
and `/api/v1/items/progress`), and the backup pages and downloads are refused
too. Passwords, accounts, backups, scans and settings are changed only on the
web pages, signed in in a browser. Admin pages and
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
| POST | `/api/v1/backups/upload` | Upload a backup (the request body is the zip). It is checked and kept as `glossbox-backup-<time>-uploaded.zip`; answers `{"file": "…"}` |
| POST | `/setup/restore` | First-time setup only (no accounts yet): upload and restore a backup (the request body is the zip) |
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
