# Users and sign-in

Everything in Glossbox needs signing in, apart from the sign-in page itself and
`/healthz` (for the Docker health check).

**The first visit** shows a setup page that creates the **owner**: the main
admin. Other admins can't delete, disable or demote the owner, or change its
password. After that, add people under **Admin → Users**.

**Roles and limits**

| | Owner / Admin | User |
|---|---|---|
| Libraries | All | Only the ones ticked for them |
| Admin pages (status, metadata, logs, backups, users) | Yes | No |
| Edit details, covers, matches | Yes | Only with **Can edit metadata** |
| Download files | Yes | Unless **Can download files** is off |
| Age rating limit | None | Optional: issues rated above the chosen level are hidden; issues with no rating are shown or hidden, as you choose |
| Hidden folders | None | Optional: folders (and everything in them) they don't see, per library |

Hidden issues, folders and libraries are left out everywhere for that user:
the grid, search, filters, folder previews and the API. Opening one directly
answers "not found".

**Reading progress** is kept per person. The web reader saves your page as
you read and opens where you stopped. Covers show a bar along the bottom:
**green** when finished, **yellow** for how far you are, none when unread.
**Mark as read / unread** is on each cover's ⋮ menu, on the Details tab, and
in the selection bar for many at once.

**Your account** (your name, top right → Account): change your password (your
other sessions are signed out) and sign out everywhere.

**How it's kept safe**

- Passwords are stored only as a one-way scrypt hash in `config/glossbox.db`
  (and so in backups); nobody, admins included, can read them back.
- A sign-in lasts `GLOSSBOX_SESSION_DAYS` (default 30). The cookie can't be
  read by scripts, and only a hash of it is stored, so a copy of the database
  can't be used to sign in. Admins can sign anyone (but the owner) out
  everywhere; a new password or disabling an account signs them out too.
- Every change made from a page carries a per-session token, so another
  website can't make your browser change things in Glossbox.
- After 5 wrong passwords for one name from one address within 15 minutes,
  that name waits 15 minutes there (30 for any names from one address).
  Behind a reverse proxy, set `GLOSSBOX_TRUSTED_PROXIES` so this counts real
  visitors, not the proxy.
- Sign-ins, failed sign-ins and account changes are logged (never passwords).
- **Account and admin changes only happen on the web pages.** Scripts and,
  later, reading apps can sign in with HTTP Basic (name and password with each
  request, same slow-down), but then Glossbox is **read-only**: no passwords,
  accounts, sign-outs, backups (not even downloading one), scans, settings or
  edits. Saving reading progress is the only change they may make.

### Forgotten owner password

1. Set `GLOSSBOX_RECOVERY=true` in `.env`
   <sub>Turns on the one-time reset link.</sub>
2. `docker compose up -d`
   <sub>Restarts Glossbox with the setting.</sub>
3. `docker compose logs glossbox | grep -A3 "owner recovery"`
   <sub>The link is printed to the container console only, not the log files,
   so other admins can't take it from the Logs page.</sub>
4. Open `http://<host>:8080/recover/…` (the link) within 1 hour and set a new
   password.
   <sub>It works once. Every restart with recovery on makes a new link and
   cancels the old one.</sub>
5. Set `GLOSSBOX_RECOVERY=false` and `docker compose up -d` again.
   <sub>Glossbox logs a warning while recovery is on.</sub>

Another admin can reset a normal user's or admin's password on Admin → Users.
