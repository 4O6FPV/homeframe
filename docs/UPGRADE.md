# Upgrade

**Settings → System → Updates** in the admin says when a new version is out
and shows the exact lines for your install, or installs it with one tap if you
run the optional updater helper ([Updating Homeframe](help/server-updates.md)).
This page is the by-hand version for an install built from source.

## Before you upgrade

Take a **volume copy** ([BACKUP-AND-RESTORE.md](BACKUP-AND-RESTORE.md#the-volume-copy)).
An upgrade can bring your data forward to a newer format, and an older version
will not read it back (see [Going back](#going-back-a-version)).

## Upgrade

From the folder you cloned into:

```bash
git pull
deploy/build.sh            # builds, and tags the image with the commit it came from
docker compose up -d
```

`deploy/build.sh` names every build twice: `homeframe-local/server:<commit>`, which is
kept, and `homeframe-local/server:latest`, which moves to the newest build. That is what
makes going back possible. (`docker compose up -d --build` also works, but
leaves the previous build with no name to go back to.)

What happens when the new version starts:

- **Data is brought forward by itself.** Each stored record carries a format
  version and is upgraded the first time it is read, then written back. There
  is no separate migration command, and an interrupted upgrade cannot leave a
  half-written record.
- Screens reload onto the new version the next time they are idle (30 seconds
  without a touch).
- The Raspberry Pi agent is not upgraded automatically. To bring a Pi up to the
  server's version, use **Reinstall agent** from its menu under **Screens**.
- Check the foot of the admin: it shows the backend version and build.

Check the logs if something looks wrong:

```bash
docker compose logs server
```

## Going back a version

List the builds you have, newest first:

```bash
docker images homeframe-local/server
```

Start an earlier one by its tag:

```bash
HOMEFRAME_BUILD=<tag> docker compose up -d server announce
```

(or put `HOMEFRAME_BUILD=<tag>` in `.env` to keep it across restarts; remove it to
return to `latest`).

If the newer version had already upgraded some records, the older one refuses
them with a message saying the data is newer than it supports ("Upgrade
Homeframe"). In that case restore the volume copy you took before upgrading, then
start the older version.
