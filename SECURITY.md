# Security

Homeframe runs inside your home network, holds the keys to your Home Assistant,
and installs software on the screens around your house. Security reports are
taken seriously and answered first.

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Report it privately through GitHub: on this repository, open the **Security**
tab and choose **Report a vulnerability** (GitHub's private vulnerability
reporting). Only the maintainers see it.

Include what you can of:

- what an attacker can do, and from where (the same Wi-Fi, a screen, the
  internet through a reverse proxy, a Home Assistant user, …);
- the steps to reproduce it, or a proof of concept;
- the Homeframe version (the admin's footer, or `GET /healthz`), and how it is
  installed (Docker, the Home Assistant add-on, the demo image).

What happens next:

| When | What |
| --- | --- |
| within 3 days | we confirm we have it |
| within 14 days | we say whether it is a vulnerability, and how serious |
| as soon as a fix is ready | a release with the fix, then a GitHub security advisory crediting you (unless you would rather not be named) |

We ask you to give us up to 90 days before you publish details, and we will
not take legal action against good-faith research that respects people's
privacy and stays within your own installation.

## Supported versions

Homeframe is young: only the **latest release** gets security fixes. The
admin tells you when a new one is out, and updating is one click for the
add-on or `docker compose pull && docker compose up -d` for Docker
([docs/UPGRADE.md](docs/UPGRADE.md)).

## The security model, in short

What Homeframe protects, and how. The details live next to the code that does
it; each point names where.

**Credentials stay on the server.**

- Home Assistant's token and every other service's password (Frigate, Immich,
  MQTT, Plex, …) are stored encrypted on the server
  (`backend/homeframe/storage/secrets.py`) and are never sent to a browser, a
  screen or the TV app. Screens get only what they show.
- Only the server talks to Home Assistant. A screen cannot call a service its
  board does not have.

**People sign in; screens have keys.**

- The admin needs an account: passwords are hashed, sessions are cookies with
  a CSRF token on every change, and sign-in and service calls are
  rate-limited and audit-logged (docs/REQUIREMENTS.md, section F).
- Each screen has its own key, which the admin can revoke on its own. A lock,
  a garage door or an alarm can ask for a PIN on the screen.
- Signing in through a reverse proxy (Authelia, Authentik, …) is optional and
  documented in [docs/PROXY-SIGN-IN.md](docs/PROXY-SIGN-IN.md).

**Pairing a new screen.**

- A new screen shows a six-letter code; somebody at the admin types it. The
  code proves a person can see the screen. It is single-use, lives ten
  minutes, and attempts are limited; the code is not the credential, so a code
  read off a wall cannot collect the screen's key anywhere else
  (`backend/homeframe/panels/pairing.py`).
- A screen flashed from a Homeframe image also shows a **setup key**, which
  the admin types with the code. It proves to the screen that the server
  adopting it is the one its owner chose, not another machine answering on
  the network, and it seals the screen's key and update key on the way, so
  nothing in the middle of plain HTTP can read or replace them.
- How a new screen found the server's address never matters to that: the
  server's own announcement, one relayed by an adopted screen or by Home
  Assistant for a network the server's does not reach, a DNS name or a typed
  address are all only places to ask. A relayed announcement is unauthenticated
  like any mDNS record, and is treated that way: its URL is checked for shape,
  health-checked, and then has to pass the setup key like any other
  (`docs/ADD-A-SCREEN.md`, "How that screen finds the server").

**Signed updates.**

- The server signs the Raspberry Pi screen software with its own ed25519 key.
  A Pi pins that key when it is installed, and checks every over-the-air
  update against it before unpacking anything; an older signed bundle is
  refused too (`backend/homeframe/provision/updatekey.py`,
  [docs/help/screen-updates.md](docs/help/screen-updates.md)).
- The TV and tablet apps are signed with the project's release key, in CI,
  from repository secrets; Android refuses an update signed by any other key.
  Each release publishes `SHA256SUMS.txt` for its files, signed with
  Sigstore, and every container image is signed and carries its build
  provenance and SBOM. How to check them: [docs/RELEASING.md](docs/RELEASING.md),
  "Verifying a release".

**Looking inside a screen.**

- A screen from a Homeframe image has no login and runs no SSH server. An
  admin (and only an admin) can ask a screen for a device report, which the
  screen redacts before it leaves, or turn on SSH for a dedicated user for a
  set time, an hour unless chosen and a day at most.
- The screen's root helper turns SSH on only for a request signed with the
  server's update key, the key it checks updates against. The screen's own
  key, the screen's software and anything on the network path cannot ask for
  it. The server sends a public key or the hash of a one-time password, and
  stores neither the password nor its hash. The time limit is kept and
  enforced on the screen, through restarts
  ([docs/SCREEN-SUPPORT.md](docs/SCREEN-SUPPORT.md)).

**What is out of scope.**

- Homeframe trusts your home network about as much as Home Assistant does.
  The admin's own page is the root of trust for setting up a screen: if
  someone can change the page you read from, they can change what you type.
  Use HTTPS ([docs/help/https-and-domain.md](docs/help/https-and-domain.md))
  if you do not trust the network, and never expose the server to the
  internet without a reverse proxy and sign-in in front of it
  ([docs/help/remote-access.md](docs/help/remote-access.md)).
- Installing and updating the TV and tablet apps uses Android's developer mode
  (ADB) over your network. Anything on your network that can reach a device's
  ADB port can ask to control it; Android asks on the screen before it trusts
  a new computer, so only accept the prompt for your Homeframe server.
- The security of Home Assistant, Frigate and your other services is theirs.
