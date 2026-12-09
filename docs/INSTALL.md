# Install the server

About ten minutes, most of it the first build.

## Before you start

- A machine that stays on, on the same home network as your screens, with
  [Docker](https://docs.docker.com/engine/install/) and the Docker Compose
  plugin (`docker compose version` should answer). A Linux host is what this is
  tested on. See [Known limits](#known-limits) for Docker Desktop and ARM.
- Home Assistant running, and its address (for example
  `http://homeassistant.local:8123`). No Home Assistant? Homeframe still works,
  as a calendar, weather and photo frame: see
  [Without Home Assistant](STANDALONE.md).

## In Home Assistant (easiest)

If your Home Assistant runs add-ons (Home Assistant OS or Supervised): Settings
→ Apps → Install app → ⋮ → **Repositories** (older versions: Settings → Add-ons →
Add-on store → ⋮ → Repositories), add this repository's URL,
install **Homeframe**, start it and press **Open Web UI**: the admin opens
inside Home Assistant, already signed in and connected to it, and the guided
setup does the rest. (Screens reach it on port 8095. Music Assistant also
uses 8095: when another app has the port, Homeframe picks a free one, such as
8541, and the admin's home page says which. To choose it yourself, change it
under the app's Configuration → Network.) The steps
below are for running it with Docker instead.

## 1. Get it and start it

The published image (x86-64 or ARM, signed, with the TV and tablet apps
inside) is the quickest start:

```bash
mkdir homeframe && cd homeframe
curl -fsSL -o compose.yml https://raw.githubusercontent.com/homeframe/homeframe/main/deploy/compose.release.yml
docker compose up -d
```

There is nothing to configure here. The time zone comes from Home Assistant,
and passwords, tokens and network settings are typed into the admin, which
keeps them encrypted. To pin a version, set
`HOMEFRAME_IMAGE=ghcr.io/homeframe/homeframe:<version>` in a `.env` file
next to `compose.yml`. The same file has the optional updater helper for
one-tap updates from the admin ([Updating Homeframe](help/server-updates.md)).

### Or build it from source

```bash
git clone https://github.com/homeframe/homeframe.git homeframe
cd homeframe
docker compose up -d
```

The first run builds the image (a minute or two; longer on a small machine).
A source build has no TV or tablet app inside: download the APKs from the
release page and upload them in the admin when you add a TV or tablet.
(`.env.example` lists the few things you *can* set, such as a different port.)

## 2. Check it is up

```bash
docker compose ps          # server should say "healthy" after ~30 seconds
curl http://localhost:8080/healthz
```

## 3. Open the admin

Go to **http://&lt;server&gt;:8080/admin**, where `<server>` is the machine's
name or IP address.

1. **Welcome** asks for the first account: a username, your name, and a
   password of at least 12 characters. This account is the admin. Nobody else
   can create one — the page closes for good once it exists.
2. **Guided setup** opens next (it lives under **Settings → System → Run setup again** if you
   ever want it again):
   - **Home Assistant** — type the address and paste a long-lived access token
     (in Home Assistant: your name at the bottom of the sidebar → **Security** →
     **Long-lived access tokens** → **Create token**). Press **Test**, then
     **Save**. No Home Assistant? Answer **No, not yet** to the question
     above the form ([Without Home Assistant](STANDALONE.md)).
     *Find it* asks the network for Home Assistant; from inside Docker it often
     finds nothing, so typing the address is normal.
   - **Rooms** — your Home Assistant areas, ticked to become rooms.
   - **People** — say which person is you, and give others a sign-in for their
     phone if you like.
   - **Connections** — Frigate, Immich, Plex and Overseerr, Music Assistant,
     MQTT, Mealie. Each is optional: press **Skip** for any you do not have.
   - **Pictures** — an album of photos for screens to show when resting.
   - **First screen** — see [ADD-A-SCREEN.md](ADD-A-SCREEN.md) or
     [ADD-A-TV.md](ADD-A-TV.md).

When the guide reaches **First screen** it gives every room a starter
**board** — what that room's screens show, built from what Home Assistant has
in it. Change any of them later under **Rooms & people → Rooms → Window**.

## Ports

| Port | What | Needed |
| --- | --- | --- |
| 8080 | The admin, the screens and the API (`HOMEFRAME_PORT` in `.env`) | Always |
| 8520 | The Android TV app's connection (`HOMEFRAME_TV_PORT`) | Only with TVs |
| 5353/udp | Network discovery (finding Home Assistant and new Pis; the **announce** service) | Nothing to open |
| 80, 443 | The optional HTTPS proxy (`tls` profile) | Only if you use it |

The server uses the host's network directly (`network_mode: host`), so these
are ports on the machine itself — there is no port mapping to change. To use
different ones, set `HOMEFRAME_PORT` / `HOMEFRAME_TV_PORT` in `.env`. If
another program already has one, the server stops with a line naming the port
and the setting to change (`port_in_use`) rather than starting half-way.

## The data volume

Everything the server knows — boards, screens, rooms, people, photos, the TV
records and the encrypted passwords and tokens — is in one Docker volume,
`<folder>_homeframe-data` (`homeframe_homeframe-data` if you cloned into `homeframe/`),
mounted at `/data` in the container. Removing the containers keeps it;
`docker compose down -v` deletes it. Back it up:
[BACKUP-AND-RESTORE.md](BACKUP-AND-RESTORE.md).

## The announce service

`docker compose up` also starts a small second container, **announce**. It
tells the screens "the server is here" on your network (mDNS, like a printer
advertising itself), so a Raspberry Pi whose server's address changes finds it
again by itself — you never need to give the server a fixed IP address.

Like the server it runs on the **host's network**, because a container on
Docker's private network cannot send these announcements to your home network.
It opens no ports and holds no data; it only announces the host's own addresses
and the port numbers. If you change `HOMEFRAME_PORT`, it follows.

**More than one network at home.** These announcements stay on the network
they are made on. A screen on another one (Wi-Fi on its own subnet, a VLAN for
smart home devices) is still found three ways, none of which you set up:

- every Raspberry Pi and mini PC screen that is already adopted announces the
  server's address on its own network (`_homeframe._tcp` with `relay=1` and
  the address in `url=`), and so does Home Assistant with the Homeframe
  integration. On by default; Settings → System → Raspberry Pi screens →
  **Help new screens find Homeframe** turns it off;
- a new screen asks DNS for `homeframe`, `homeframe.<your search domain>` and
  `homeframe.local` on port 8080 (no network is scanned);
- the screen's **Type the address instead**, with the address Add a screen
  shows.

A found address, however it was found, is only where a screen asks. Adoption
decides what it trusts ([ADD-A-SCREEN.md](ADD-A-SCREEN.md)). The screens still
have to be allowed to reach the server's port across your networks.

## HTTPS and reverse proxies

Plain HTTP on your home network works. For HTTPS — needed if you reach the
admin from outside the house — put a reverse proxy in front (Nginx Proxy
Manager, Traefik, Caddy, …) pointing at port 8080, with WebSockets allowed.
Then, in the admin, open **Settings → Network & sign-in** and set:

- **Reverse proxy address** — the proxy's IP address, so the server believes
  what it says about the real visitor. Without it every outside visitor looks
  like the proxy, and one stranger's wrong passwords could lock your account
  for everyone.
- **Secure cookies** — tick it once the admin is reached over https.
- **Names this server answers to** — every name and address the screens and
  the proxy use, including the one you are on now (the page refuses a list that
  would lock you out). Empty accepts any name.
- **Home networks** — your home's address ranges, for example
  `192.168.1.0/24`. Phones on these see the guest board, and "at home" presence
  rules work.

Some of these apply at once; for the rest the page says a restart is owed:
`docker compose restart server`.

If the proxy already makes phones sign in (Authelia or similar), Homeframe can
take that sign-in instead of asking again: see
[PROXY-SIGN-IN.md](PROXY-SIGN-IN.md).

A built-in Caddy proxy for HTTPS on your home network only is included as the
`tls` profile (`docker compose --profile tls up -d`, with `HOMEFRAME_HOSTNAME` set
in `.env`); see [Known limits](#known-limits).

## What stays in `.env`

Everything a household sets is in the admin. The environment keeps only how
the server is run; none of these needs changing on a normal install. A
`HADASH_` name still works for each, and the `HOMEFRAME_` one wins.

| Variable | What |
| --- | --- |
| `HOMEFRAME_PORT`, `HOMEFRAME_TV_PORT` | The ports (above). `HOMEFRAME_HOST` is the address listened on, `0.0.0.0` |
| `TZ` | Only to override the time zone; unset, Home Assistant's is used |
| `HOMEFRAME_LOG_LEVEL`, `HOMEFRAME_LOG_FORMAT` | `info` / `json`; `debug` or `console` for troubleshooting |
| `HOMEFRAME_DATA_DIR` | The data folder in the container, `/data` |
| `HOMEFRAME_RUNTIME_DIR`, `HOMEFRAME_ADMIN_DIR`, `HOMEFRAME_PLUGINS_DIR`, `HOMEFRAME_AGENT_DIR`, `HOMEFRAME_TV_DATA`, `HOMEFRAME_TV_APK_DIR`, `HOMEFRAME_TV_BUNDLED`, `HOMEFRAME_TABLET_DATA`, `HOMEFRAME_TABLET_APK_DIR` | Where the image keeps its parts; set by the image |
| `HOMEFRAME_SCAN_SOCKET`, `HOMEFRAME_ANNOUNCE`, `HOMEFRAME_ANNOUNCE_PORT`, `HOMEFRAME_ANNOUNCE_TV_PORT`, `HOMEFRAME_LOOP_WATCHDOG` | Wiring between the containers; set by `docker-compose.yml` and the add-on |
| `HOMEFRAME_SESSION_COOKIE_NAME`, `HOMEFRAME_LOGIN_MAX_ATTEMPTS`, `HOMEFRAME_LOGIN_WINDOW_SECONDS`, `HOMEFRAME_SERVICE_CALL_MAX_PER_MINUTE`, `HOMEFRAME_STREAM_NEGOTIATIONS_PER_MINUTE`, `HOMEFRAME_HA_RECONNECT_INITIAL_SECONDS`, `HOMEFRAME_HA_RECONNECT_MAX_SECONDS`, `HOMEFRAME_HA_REQUEST_TIMEOUT_SECONDS` | Safety limits and timings, with defaults meant to be left alone |
| `HOMEFRAME_TRUSTED_LOCAL_CIDRS`, `HOMEFRAME_ALLOWED_HOSTS`, `HOMEFRAME_TRUSTED_PROXY_IPS`, `HOMEFRAME_ALLOWED_EMBED_HOSTS`, `HOMEFRAME_COOKIE_SECURE`, `HOMEFRAME_SESSION_MAX_AGE_SECONDS`, `HOMEFRAME_SCAN_CIDRS` | Starting values only: **Settings → Network & sign-in** replaces them |
| `HOMEFRAME_IMAGE`, `HOMEFRAME_REPOSITORY`, `HOMEFRAME_INSTALL`, `HOMEFRAME_UPDATES_DIR` | What the image is and where its releases are, for **Settings → System → Updates**; set by the release image ([Updating Homeframe](help/server-updates.md)) |
| `HOMEFRAME_CRASH_REPORT_DSN` | Optional, for self-hosters: a Sentry DSN that **Send anonymous crash summaries** may send to. Unset, nothing is sent ([Reporting a problem](help/report-a-problem.md)) |
| `IMMICH_URL`, `IMMICH_KEY_FILE`, `HUB_LAN_URL`, `HA_TV_TOKEN_FILE` | From the old TV hub, copied in once (Connections → Immich, Settings → Network & sign-in → TVs) and then unused |

The TV hub's hand-made `bridge-token` and `activity-webhook` files are copied
into **Settings → Network & sign-in → TVs** the same way, once.

## Known limits

- **ARM servers** (a Raspberry Pi or an ARM NAS as the server): the image uses
  Debian's own `adb` there, which has not yet been tried against a TV. Walls,
  tablets and phones are unaffected.
- **Docker Desktop (Mac, Windows)**: host networking there does not reach your
  home network the way it does on Linux, so screens may not find the server by
  name. Typing its address works; a Linux machine is the tested setup.

## Next

- [Add a screen](ADD-A-SCREEN.md) · [Add a TV](ADD-A-TV.md)
- [Back up](BACKUP-AND-RESTORE.md) · [Upgrade](UPGRADE.md)
