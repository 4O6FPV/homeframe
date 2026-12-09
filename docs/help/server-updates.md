# Updating Homeframe

Homeframe shows every update in one place: **Settings**, then **System**, under **Updates**. It lists the server, your wall screens (Raspberry Pi and mini PC), and the app on each TV and tablet, with the version each one runs.

How the server itself updates depends on how you installed it.

## The Home Assistant add-on

Home Assistant installs add-on updates, not Homeframe. When a new version is out, **Updates** says so and **Update in Home Assistant** opens the add-on's page there, where you press **Update**. Home Assistant can take a backup of the add-on as it updates it (the box beside **Update**): to go back a version, restore that backup from **Settings**, **System**, **Backups** in Home Assistant.

Homeframe makes no call of its own to check: it asks Home Assistant's Supervisor, which already knows.

## Docker

### The update check

Once a day Homeframe asks GitHub for the project's newest release. That is the only call it makes for this, and it carries nothing about your home: no account, no id, no address, not even the version you run. The release notes it shows are the project's changelog for that version.

Under **When a new version comes out** you choose:

- **Tell me** (the default): check once a day and say so in **Updates**.
- **Install security fixes**: the same, and a fix release marked as a security fix installs by itself, through the updater helper below. Only a release that changes the last number (0.4.1 to 0.4.2) installs this way; anything bigger always waits for you. Without the helper, it is only announced.
- **Don't check**: Homeframe never asks GitHub. Look at the project's releases page yourself now and then: only the newest version gets security fixes.

Nothing ever installs without your say-so: either you press **Install**, or you chose **Install security fixes** in advance.

### Updating by hand (no helper)

**Updates** shows the exact lines for the newest version. With the release compose file (`deploy/compose.release.yml`, saved as `compose.yml` in its own folder):

1. Optional, to check the image is the project's own: the `cosign verify` line shown, which checks the image was signed by the project's release workflow.
2. In `.env` beside `compose.yml`, set `HOMEFRAME_IMAGE=ghcr.io/<owner>/homeframe:<version>`.
3. `docker compose pull server announce` and `docker compose up -d server announce`.

**Before you update, take a volume copy** ([Back up and restore](../BACKUP-AND-RESTORE.md)): a new version can bring your data forward to a newer format, and an older version will not read it back.

### One-tap updates: the updater helper (optional)

The helper is a small extra container you can run beside Homeframe. With it, **Updates** shows **Install** and, after an update, **Roll back**.

Start it from the folder with your `compose.yml`:

```bash
docker compose --profile updater up -d
```

What it does when you press **Install**:

1. It looks up the newest release on GitHub itself, and refuses anything that is not that release.
2. It checks the release's signature with cosign: the image must be signed by the project's own release workflow, for exactly that version. Anything else is refused before it is downloaded.
3. It downloads the image by its digest, stops the server, copies your data volume, points `HOMEFRAME_IMAGE` in `.env` at the new image, and starts the server again.
4. If the new version is not healthy within four minutes, it puts the old image and the data copy back by itself.

**Roll back** goes back to the image the helper replaced (recorded by its digest, so it is exactly that one), with the data copy it took then. Changes made since that update are not in that copy; the helper keeps a copy of the data as it was just before the rollback (`data-before-rollback.tar.gz` in its own volume) until the next update, in case you need something from it. **Roll back** is offered for 30 days after an update; after that, go back by hand.

If anything goes wrong part way, the helper starts the server again on the version it had, so it is never left stopped. It refuses to update when the data folder holds anything but files and folders, or when there is not enough free space for the copy, and says why. It takes at most one request a minute.

**The risk, plainly.** The helper needs the Docker socket, and a container with the Docker socket can do anything on that machine as root. It is built to be told as little as possible: it has no port and no API, the Homeframe server can only leave it a note asking for "the newest release" or "go back", and it decides for itself what that means. Even a Homeframe server that someone had broken into could only make it install a genuine, signed Homeframe release or go back one version. Still, if you would rather no container had the Docker socket, don't run it: updating by hand takes two commands.

The helper's own calls: GitHub (the release and its list of image digests), the GitHub container registry (the image), and Sigstore's public servers (to check the signature).

Settings for the helper, in `.env`:

| Setting | What it does |
| --- | --- |
| `HOMEFRAME_UPDATER_BACKUP=0` | No data copy before an update. Saves disk space; a rollback then cannot bring the data back. |
| `HOMEFRAME_DIR` | The folder with `compose.yml`, when `docker compose` is run from somewhere else. |

The copy needs as much free space as your data volume. Only the latest copy is kept.

## Built from source

The same daily check and the same choices. **Updates** shows the lines: `git pull`, `deploy/build.sh`, `docker compose up -d`. Every build is kept under its commit, so going back is `HOMEFRAME_BUILD=<tag> docker compose up -d server announce` ([Upgrade](../UPGRADE.md)).

## Screens, TVs and tablets

Your screens update from your own server, never from the internet:

- **Raspberry Pi and mini PC screens** take the screen software the server carries, signed by your server ([Screen updates](screen-updates.md)).
- **TVs and tablets** run the Homeframe app the server carries. **Updates** marks one that is older than the server; update the TVs under **The TV app** on the same page, and a tablet from its own page.

So the order is always: update the server, then the screens follow from it.
