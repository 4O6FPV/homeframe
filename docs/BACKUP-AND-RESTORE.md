# Back up and restore

There are two kinds of backup. Keep both: together they are a full restore,
and neither alone is.

| | **Backup file** (from the admin) | **Volume copy** (from the host) |
| --- | --- | --- |
| Boards, screens, TVs and their settings, rooms, people, rules, alerts, screensavers, albums, connection addresses | Yes | Yes |
| The picture files and uploaded manuals themselves | A list of them only | Yes |
| Passwords and tokens (Home Assistant, Frigate, MQTT, …) and screen keys | **No** — left out on purpose | Yes, encrypted, **with the key that opens them** |
| Safe to keep anywhere (cloud, email, git) | Yes | **No** — keep it private |

## The backup file

**Settings → Backups → Everything as one file → Download backup.** A `.json` file
you can keep anywhere, because it holds no credentials. It has everything
else Homeframe keeps: boards, screens, rooms, people, rules and alerts, and
every feature's settings (alarms, sleep, e-ink displays, cook mode, music
mode, chores, household records, the TVs and their notes). Only the sign-in accounts, API tokens
and invite links stay behind.

The same page can export or import **a single dashboard** (it arrives as a
draft), and shows the **Audit trail** of sensitive changes.

### Restoring it

**Settings → Backups → Restore from a file**, choose **Merge** or **Replace**, then
**Choose a backup file…**.

- **Merge** keeps what is here and adds the file's records.
- **Replace** makes each part of the server match the file.

The result lists what was restored and any picture files or manuals it
expected but could not find. Onto a **new** server, afterwards: enter the Home Assistant token
again under **Settings → Connections** (and any other connection's password or
key), and set each wall and TV up again under **Screens** — their keys were not
in the file. Onto the **same** server, screens keep working. When the result
says a restart is needed, restart Homeframe so alarms, sleep and cook mode read
what was restored.

## The volume copy

Everything is in one Docker volume (`homeframe_homeframe-data` if the folder is called
`homeframe`; `docker volume ls` shows it). Copy it while the server runs:

```bash
mkdir -p ~/homeframe-backups && chmod 700 ~/homeframe-backups
docker run --rm -v homeframe_homeframe-data:/data:ro -v ~/homeframe-backups:/out alpine:3 \
  sh -c 'tar czf /out/homeframe-data-$(date +%F).tgz -C /data . && chmod 600 /out/*.tgz'
```

`deploy/homeframe-backup.sh` does the same with a retention period, and
`deploy/homeframe-backup.timer` runs it nightly under systemd.

### Restoring it

```bash
docker compose stop server
docker run --rm -v homeframe_homeframe-data:/data -v ~/homeframe-backups:/in alpine:3 \
  sh -c 'rm -rf /data/* && tar xzf /in/homeframe-data-2026-01-31.tgz -C /data && chown -R 10001:10001 /data'
docker compose start server
```

(10001 is the user the server runs as inside the container.)

## Moving to a new server

Copy the repository and `.env` across and run `docker compose up -d` once (it
creates the volume), then restore the **volume copy** as above. Wall screens (Raspberry Pi and mini PC) on the same network
find the new address by themselves through the announce service. A browser
screen or tablet that was opened on the old address needs the new one: issue a
**New token** for it under **Screens** and open the new kiosk URL.
