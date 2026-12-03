# Homeframe

**Beta.** If the install or the first start goes wrong, please open an issue
on the project's GitHub page with the add-on's log.

Press **Open Web UI** (or turn on **Show in sidebar** and use **Homeframe** in
Home Assistant's sidebar). The admin opens inside Home Assistant, already
signed in: each Home Assistant administrator gets a Homeframe admin account of
their own the first time. Homeframe is already connected to this Home
Assistant — the guide skips that step — and its time zone is Home
Assistant's. Everything else (rooms, people, cameras, photos, screens, TVs) is
set up in the guide.

Data lives in the add-on's own storage and is included in Home Assistant
backups. The admin's **Settings → Backups** makes a copy you can keep elsewhere.

Ports: 8095 for screens (and the admin opened directly, at
`http://<home-assistant>:8095/admin`), 8520 for the TV app, on the host's
network. Music Assistant's web UI also uses 8095. If another app already has
one of these ports, Homeframe still starts: it picks a free port (8541 for
screens, 8521 for TVs, or the next free one), keeps using it after restarts,
and says which on the admin's home page and in the log. To choose the port
yourself, change it under the app's **Configuration → Network** and restart
the app: Homeframe listens on what you set there. Clearing the TV port turns
the TV listener off. Whatever the admin tells a
screen to open uses this address, never Home Assistant's.

To have Home Assistant automations raise alerts, show cameras and announce on
the screens, also install the **Homeframe integration** (Settings →
Marketplace → Add from link, this same repository; or, with an older Home
Assistant, HACS → Custom repositories, type Integration) and restart Home
Assistant. The add-on offers the integration by itself: Settings → Devices &
services shows **Homeframe — discovered**; press **Add**, then **Submit**. No
token to copy. The add-on runs Homeframe; the integration is how Home
Assistant talks to it. See
docs/HOME-ASSISTANT.md in the repository.
