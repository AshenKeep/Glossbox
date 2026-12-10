# Admin pages

Only admins (and the owner) see the **Admin** menu.

- **Admin** menu (top right):
  - **Status** (`/admin`): library counts, a live progress bar for each
    library that is scanning (files done, how many needed reading, time left
    based on recent speed), last scan results, recently added covers, files
    that failed to read (with a plain-English reason), **Scan all / Retry
    failed / Full rescan** for every library, and **Scan / Retry failed /
    Full** buttons on each library's row.
  - **Libraries** (`/admin/libraries`): which browse views each library offers,
    which one opens first, its Home shelves, sort options and filters.
  - **Metadata** (`/admin/metadata`): which online sources are set up, per
    library automatic matching and `.xml` files, the live matcher panel
    (progress, site countdowns, recent activity, up next), the review list and
    recent matches (with Undo).
  - **Users** (`/admin/users`): accounts, their libraries and limits (see
    [Users and sign-in](Users-and-Sign-in)).
  - **Logs** and **Backups** pages, and the API docs.
- Times are shown in your time zone (`TZ`), on pages, in logs, scan reports
  and backup file names.
- Readable log files and per-scan reports, viewable and downloadable from
  the **Logs** page (see [Logs](Logs)).
