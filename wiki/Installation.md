# Installation

The image is published to `ghcr.io/ashenkeep/glossbox` by GitHub Actions, so
you only pull it. There is no building on your server.

1. Copy the example settings, and create the data folders:
   `cp .env.example .env && mkdir -p config logs backups`
   Creating them yourself makes your user (uid 1000) their owner. If Docker
   creates them, root owns them, and Glossbox cannot write there.
2. Edit `.env` and fill in your NAS address, share paths and a read-only NAS user.
3. If the GitHub package is private, log in once (see
   [Pulling a private image](Installation#pulling-a-private-image)).
4. Start the container:
   `docker compose up -d`
5. Watch the first scan in the logs:
   `docker compose logs -f glossbox`
6. Open Glossbox. The first visit asks you to create the **owner** account
   (the main admin); after that the first library opens, and scan progress is
   under **Admin → Status**:
   `http://<host>:8080/`
   Use `http://`, not `https://`. Glossbox serves plain HTTP; HTTPS comes from
   a reverse proxy in front of it when it is exposed.

Everything Glossbox keeps is in plain folders next to the compose file:

| Folder | Inside the container | Holds |
|---|---|---|
| `./config` | `/config` | `glossbox.db` (the index, users and settings) and `covers/` |
| `./logs` | `/logs` | Log files and scan reports |
| `./backups` | `/backups` | Backup zips (can be a NAS share instead, see [Backups](Backups)) |

Docker connects the library shares itself (CIFS volumes in `docker-compose.yml`),
so nothing has to be mounted on the host. If a share fails to mount, check the
share path and credentials. On some hosts the `cifs-utils` package also needs
to be installed.

## Moving from another Glossbox

On the first page of a new instance you can restore a backup from your old
server instead of creating an owner; see [Moving to a new
server](Backups#moving-to-a-new-server-or-starting-over).

## Updating

1. Back up first: **Admin → Backups → Back up now**.
   <sub>Some versions move the database to a new format; a backup lets you go back.</sub>
2. Copy the new `docker-compose.yml` (or change its `image:` tag to the new
   version) and add any new settings from `.env.example` you want to change.
   <sub>The [Changelog](https://github.com/AshenKeep/glossbox/blob/main/CHANGELOG.md) lists new settings for each version.</sub>
3. `docker compose pull && docker compose up -d`
   <sub>Pulls the new image and restarts Glossbox with it.</sub>

### Pulling a private image

If the repository is private, its package is private too, and the server must
log in before it can pull:

1. On GitHub, create a classic personal access token with only the
   `read:packages` scope.
   (Settings → Developer settings → Personal access tokens)
2. On the server:
   `docker login ghcr.io -u AshenKeep`
   and paste the token when it asks for a password.

Docker remembers the login for that user. Alternatively, make the package
public on its GitHub package settings page, and no login is needed.
