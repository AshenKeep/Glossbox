# Online metadata

Glossbox can look your issues up on these sites and save the details (title,
release date, publisher, summary, writers and artists, characters, story arcs
and more) into its database. They then show in an issue's details and work in
the sort options and filters.

| Site | For | What you need | Limits Glossbox keeps to |
|---|---|---|---|
| [Metron](https://metron.cloud) | comic issues | a free account and an API token (profile → API Tokens) | 20 requests a minute, 5,000 a day (it stays a little under both) |
| [Comic Vine](https://comicvine.gamespot.com/api/) | comic issues | a free API key | 200 requests per kind of lookup per hour; non-commercial use only |
| [Grand Comics Database](https://www.comics.org) | comic issues | nothing; a login raises the limit | an hourly limit; Glossbox sends at most one request every 2 seconds |
| [Wikidata](https://www.wikidata.org) | magazine and comic **titles** | nothing | one request a second |
| [Internet Archive](https://archive.org) | magazine issues it has scanned (mostly older ones) | nothing | one request a second |
| [Google Books](https://books.google.com) | the older magazines it holds | a free API key | one request a second |

There is no open database that lists every issue of current magazines.
Wikidata gives title-level facts (publisher, ISSN, country, language,
website), which go on every issue of that magazine at once; the Internet
Archive and Google Books only know the issues they hold.

**Setting up:** put the logins and keys in `.env` (see `.env.example`), then
`docker compose up -d` again. **Admin → Metadata** shows which sources are
ready and names anything missing. Logins and keys are only read from `.env`:
they are never shown on a page, never written to the database, logs or scan
reports, and never put in backups.

**Matching one issue:** open the issue and go to its **Match** tab (or press
**Find metadata**). Check the series, issue number and year (they come from
the file and its name), pick the sites to ask, and press **Search**; results
appear in the pop-up. Each result shows how well it fits
(out of 100) and a link to the record on the site; **Use this** saves it. The
issue's details then show **Online records** with links back to each site (the
credit Comic Vine and GCD ask for). **Remove** takes the details off again and
re-reads the file.

**Matching a whole series:** press **Find metadata** at the top of a series or
folder page (or **Match the whole series** on the Find metadata page), then
pick the series on a site. For comics, Glossbox fetches that series' issue list
and matches each of your files by its issue number in the background. For a
magazine on Wikidata, its details go on every issue straight away.

**Automatic matching:** new files found by a scan are looked up in the
background (Metron, then Comic Vine, then GCD for comics; Internet Archive,
then Google Books for magazines). A match is only saved when it is certain:
name, issue number and year fit, and no other result comes close. Everything
else goes on the **review list** on Admin → Metadata, with the closest results
to pick from, or **Skip**. A library's very first scan isn't matched
automatically, because every file is "new" then; press **Match unmatched
now** on Admin → Metadata to work through a library on purpose. Because each
site limits requests, a big library takes a while: each comic needs two
requests (search, then details), so Metron alone manages about 500 comics an
hour and about 2,000 a day. The matcher pauses while a backup is restored.

**Magazines are matched by date.** A different month counts strongly against a
result, and a record that only has a year (the Internet Archive often dates a
whole year as 1 January) can't be the automatic match for a monthly issue.
When a magazine's file name has no month, Glossbox reads the date from the
text inside the PDF (most digital magazines have it on the cover), and for
scans with no text, from the cover picture with OCR (RapidOCR, included in
the image; turn off with `GLOSSBOX_METADATA_OCR=false`). It reads dates set
over a photo, such as "JANUARY/FEBRUARY 2013" in a masthead. A double issue
counts as its first month (January here), the way catalogues list it. What's
read is kept, so each file is read once, and it only guides the search; it
isn't saved as the issue's date unless a match says so. If OCR couldn't run
(not installed, failed or out of memory), nothing is kept and the file is
read again next time.

**OCR stays on your server.** The OCR models come inside the image, so nothing
is downloaded, and the usage telemetry built into onnxruntime (the engine that
runs the models) is switched off. Each cover is read in a separate short
process (about 600 MB of memory while it runs, freed straight after).

**The Match tab's Month box.** For magazines, the Match tab and the Find
metadata page have a Month box next to Year. It is filled in from the file
name (for example `Title - 2013-05` gives May), and the search uses whatever
it shows; pick **Any** to search the whole year.

**Covers are compared.** When results are close, or to double-check a
magazine match, Glossbox fetches the best results' cover pictures and compares
them with your file's own cover. The same cover lifts a result's score (and
can make it the certain match); a clearly different one lowers it. Results
show "same cover as your file" or "different cover". Searches on the Match
tab compare the top five results.

**In the log:** each automatic match gets a line ("Matched … on Metron (score
96)"); review and no-match results are summed up every 10 minutes; a site
refusing (for example a wrong token, HTTP 401) is logged as a warning, the
same message at most once an hour. The Matcher panel's update requests are
left out of the access log.

**When a site says "too many requests"**, Glossbox leaves that site alone for
as long as the site asks, or else 1 minute, then 2, 4, 8... up to 6 hours if
it keeps refusing (a request that works starts the count again). The log says
so once, not on every try. Meanwhile the other sites are still asked; a file
that only that site could settle is parked with what was found so far and
tried again when the site is back, and the rest of the queue keeps moving.

**Watching it work:** the **Matcher** panel on Admin → Metadata updates every
few seconds: what it is doing now and which site it is asking, a progress bar
with time left, every site's state (ready, or paused with a countdown and the
reason) and how many requests it has used against its limits, the recent
activity (matched, to review, no match, parked), and the next files in the
queue with when each will be tried. Admin → Status shows a short version
while there is work queued.

**What is kept:** the database is the main store. The details you chose stay
on top of what the file says, even when a scan re-reads the file later.
Glossbox never takes the page count from a site (it must match the file).

**`.xml` files next to your files (optional, per library):** switch on
**Write a .xml file next to each matched file** on Admin → Metadata to have
Glossbox write the details in the ComicInfo layout (the one most comic apps
read) beside each matched file: `Saga 001.cbz` → `Saga 001.xml`. This keeps
the details if the database is ever lost, and Glossbox reads these files when
it scans. The comic or magazine file itself is not changed. Glossbox never
overwrites an `.xml` it didn't write, and Remove deletes only its own.

This needs the library mounted **read-write**. In `docker-compose.yml`:

1. In the library's `volumes:` line under the service, remove `:ro`.
   <sub>e.g. `- comics:/library/comics`</sub>
2. In that volume's `o:` options, change `ro,file_mode=0444,dir_mode=0555` to
   `rw,file_mode=0644,dir_mode=0755`.
   <sub>The NAS user in `.env` must be allowed to write to that share.</sub>
3. Recreate the volume so Docker uses the new options:
   `docker compose down && docker volume rm <folder>_comics && docker compose up -d`
   <sub>`<folder>` is the name of the folder the compose file is in; `docker volume ls` lists the exact name.</sub>

If the folder is still read-only, Admin → Metadata keeps working and the log
says the `.xml` couldn't be written.

Writing details *into* the comic files (ComicInfo.xml inside the archive) is
planned for later, once it has been checked with other apps that read them.
