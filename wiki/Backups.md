# Backups and restore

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
