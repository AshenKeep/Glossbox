# Logs

Glossbox writes readable logs to the `logs` folder next to your compose file
(`/logs` inside the container), and shows them on the **Logs** page.

| File | What it holds |
|---|---|
| `glossbox.log` | Today's log. A new file starts at midnight UTC; older days are kept as `glossbox.log.YYYY-MM-DD` |
| `scans/<date>_<time>_<library>.log` | One report for each scan that added, updated or removed files, or hit errors or warnings. Every failed file is listed with a plain-English reason, the technical detail and how the file starts (RAR, zip, zeros...). Files read with a warning (partly damaged, wrong extension) get their own section |

- Files older than `GLOSSBOX_LOG_RETENTION_DAYS` (default 14) are deleted
  automatically.
- Hourly rescans that find nothing new write one line to `glossbox.log` and
  no report.
- Docker health checks, the status page's progress polling and cover-image
  requests are never logged, and
  image-library chatter is filtered out even at `debug` level.
- **On the Logs page,** you can read any file, show only warnings and errors,
  download a single file, or **Download all logs (zip)** for troubleshooting.
- Keep `GLOSSBOX_LOG_LEVEL` on `info` unless you are chasing a problem.
- If the folder is missing or not writable, Glossbox logs to the console only,
  and the Logs page shows a warning.

**Checking OCR and memory.** At start Glossbox logs the container's memory and
CPU limits (`Container resources: ...`), warns when memory is below the
recommendation, and warns when OCR is on but RapidOCR or its models are missing.
Each OCR logs the file, how long it took and the date it found, e.g.
`Read the cover of Time/1999/Time.pdf with OCR in 4.2s: found 1999-09`. A
failed OCR is a warning with the OCR worker's own error; if it was killed
(usually by the memory limit) it says "most likely out of memory". If the whole container
runs out of memory, Docker stops it before Glossbox can log anything and it
restarts; to check after an unexpected restart:

```
docker inspect glossbox --format '{{.State.OOMKilled}}'
```

`true` means it ran out of memory: raise `GLOSSBOX_MEMORY_LIMIT`.
