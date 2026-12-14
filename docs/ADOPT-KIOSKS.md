# Adopting screens that already run a kiosk app

Issue #51; Kiosk Satellite, #84. Most Home Assistant households with a wall tablet already run a
kiosk app on it. Asking them to reinstall before they can try Homeframe turns
a five-minute job into an evening. So Homeframe adopts the screen as it is:
it drives the app through the app's own documented interface, and the screen
is treated like any other on the Screens page.

## The apps

| App | Reached through | Found by | Show a board | Screen off | Brightness | Reload | Battery |
|---|---|---|---|---|---|---|---|
| Fully Kiosk Browser | its REST API (address and password) | the network sweep (port 2323) | yes, kept across restarts | yes | yes | yes | yes |
| FreeKiosk | MQTT, `freekiosk/<name>/…`, or its REST API (address and API key) | its retained `availability` and `state` | yes, kept across restarts (`set/mode`) | yes (dims to black without device owner, device admin or accessibility) | yes | yes | yes |
| TouchKio (Pi) | MQTT, `touchkio/rpi_<id>/…` | its retained `kiosk/state` | yes, sent again after a restart | yes | where the backlight allows | yes | where the hardware has one |
| WallPanel | MQTT, `wallpanel/<base>/…` | its retained `connection` and `state` | yes, sent again after it reconnects | **no** | yes | yes | yes |
| Panel Assistant | Home Assistant entities (`light.<panel>_screen`, `button.<panel>_reload_dashboard`) | the entities its integration makes | **no**, Home Assistant dashboards only | yes | yes | yes | **no** |
| Kiosk Satellite | its ESPHome entities in Home Assistant (`light.<node>_screen`, `button.<node>_reload_page`, `sensor.<node>_current_page`); the page through its Remote API (port 2324) | its ESPHome device in Home Assistant; the network sweep (port 2324, `GET /api/health`) | with its remote admin password: yes, sent again after a restart. Without it: set by hand, as a custom page picked as the default dashboard | yes | yes | yes | where the device has one |

The sources for every topic and entity name are listed at the top of
`backend/homeframe/kiosk/apps.py`. What an app cannot do is said there in one
sentence, and the admin shows that sentence beside the app before the screen
is added, never after something fails to happen.

Discovery reads what the apps already publish: retained MQTT messages on the
broker Homeframe uses for Home Assistant, and Home Assistant's entity
registry. A screen under a non-default topic is added by hand with its topic
and is followed from then on. Kiosk Satellite is found in Home Assistant (an
ESPHome device whose Screen light sits beside a Current page sensor, or whose
maker Home Assistant names `kiosk_satellite`), and the network sweep also
knocks on its remote admin's port 2324 and keeps an address whose
unauthenticated `GET /api/health` answers with a JSON object. It also
announces `_kiosk-satellite._tcp` over mDNS; Homeframe does not listen for that
yet, since the sweep already finds it on routed networks too.

## The interface

Every app sits behind one adapter (`kiosk/adapter.py`):

- `set_url(url, durable)`: open a page; `durable` asks for it to survive the
  app restarting, where the app can say that.
- `screen(on)`, `brightness(percent)`, `reload()`.
- `status()`: online, version, battery and charging, screen on, brightness,
  the page it reports. `None` is "it did not say", never healthy or broken.

A verb an app cannot do raises `KioskUnsupported` with the catalog's
sentence. The driver checks the catalog first and never sends a guess.
Kiosk Satellite's adapter also says, per screen, whether it can set the page
(`can("set_url")`): only with its remote admin token. The bridge asks the
adapter, so a screen without the token is driven in every other way and is
never sent a page it cannot take.

Fully Kiosk keeps its own kind (`fully`) and its own driver (`fully/bridge.py`),
which grew around real tablets and is not touched by this work. It also speaks
the adapter interface (`kiosk/fully.py`), so the five apps are described and
tested as one family and the admin offers Fully from the same "Kiosk app"
chooser, through its existing form.

## Adoption and pairing

Adopting makes an ordinary screen record of kind `kiosk` with `kiosk_app` and
`kiosk_ref` (the topic root or the Home Assistant device id), issues its
token, and sends the app the screen's own page, `/panel?token=…`. Opening that
page is the pairing: there is no code to type on the screen. The page carries
the token, so it lives in the encrypted secret store (`kiosk.<id>.url`), never
in the record, a log line or an API response after the one that creates it.
It is shredded when the screen is deleted. A FreeKiosk added through its REST
API (#72, kiosk/freekiosk_rest.py) has the reference `rest:<host>:<port>` (an IPv6
host in brackets, in its short form), and
its address and API key are kept the same way (`kiosk.<id>.remote`). MQTT apps use Homeframe's own
broker connection, and Panel Assistant and Kiosk Satellite use Homeframe's
Home Assistant connection.

Kiosk Satellite's page goes through its remote admin instead (its Remote API:
`POST /api/login` with `ttl_days`, then `POST /api/commands/loadUrl`). The
admin password is typed in the adopt form or later on the screen's page,
used once to log in, and never kept; the long-lived token it returns is
kept with the remote admin's address in the encrypted store
(`kiosk.<id>.remote`) and shredded with the screen or when the Homeframe app
takes it over. The address Home Assistant reports (its Remote admin sensor,
else its IPv4 address and port 2324) wins over the stored one, so a new DHCP
lease does not break it. Without the password, the screen is adopted and
driven, and the admin is shown how to set its page by hand: the screen's
address as a custom page, picked as the default dashboard.
`loadUrl` does not change the app's start page, and the setting that does is
not documented, so the page is not durable: the bridge sends it again when
the Current page sensor shows another server.

An app that is off when it is adopted is sent its page when it answers.

## Once adopted

The driver (`kiosk/bridge.py`) subscribes as the screen's agent on the
directive bus, exactly as the Fully bridge does for a Fully tablet. So:

- **Board choice** works as for any screen: the page is Homeframe's runtime,
  which follows its board, its room's board and presence rules over its own
  connection.
- **Schedules and presence wake**: the screen scheduler's transitions reach
  the app as screen and brightness commands. Each poll also compares the
  scheduler's decision with what the app reports and sends only a difference;
  an app that does not report its screen gets the decision once per change.
- **Home Assistant**: the screen gets the same MQTT entities as every screen,
  and their commands reach the app the same way.
- **Health**: each poll is the screen's heartbeat, and what the app said is
  kept as `kiosk_health` and judged by `core/screen_status.py`.
- **The page stays ours**: when an app reports a page on another server it is
  sent back; an app that cannot say where it is and whose page does not
  survive a restart (TouchKio, WallPanel) is sent the page again when it comes
  back online.

A reload directive (a board was published) goes through the app only when
the page itself is not connected: the connected page reloads itself, and
TouchKio's refresh also lights its display, which a publish at night must not
do. Screenshots, remote taps and USB screen restarts are refused with a
sentence that points to the Homeframe app.

Kiosk Satellite is its own voice satellite and speaker in Home Assistant
(its device's `assist_satellite` and `media_player`). The catalog says so
(`handles`), the health record carries those two entity ids, and the
screen's page lists them as handled by Kiosk Satellite. Homeframe does not
set up voice or a speaker on such a screen.

## Switching to the Homeframe app

On Android, the Homeframe tablet app does more on the same screen (camera,
voice, battery care, face wake, screenshots). The admin says so on the app's
row and on the screen's page. The switch is pairing by code onto the existing
screen (**Replace a screen**): the record keeps its room, board and schedule,
becomes an agent screen, and the kiosk driver lets go of it and shreds its
stored page. For TouchKio, the admin points to the Homeframe Pi image instead.

## Testing

Each app's messages are recorded in `backend/tests/fixtures/kiosk` from its
documentation and source, and the adapters are tested against them
(`tests/unit/test_kiosk_adapters.py`, `tests/unit/test_kiosk_satellite.py`,
whose remote admin is an httpx MockTransport). Adoption, the driver, the switch and
Fully's adapter are tested end to end with a fake broker and the fake Fully
tablet (`tests/integration/test_kiosk_adopt.py`). No test talks to a device.

## Not done

- FreeKiosk through its REST API is found only when the admin asks. FreeKiosk
  announces nothing on the network (its repository at 3c39e7b, read
  2026-12-12, has no mDNS, NSD, zeroconf or SSDP code), so it is not in what
  was found. Under **REST API (address + API key)**, **Look for FreeKiosk on
  this network** (#271, `kiosk/freekiosk_find.py`) asks port 8080 on every
  address of the server's own networks with one `GET /api/info` each, no key
  sent, 32 at once, 0.8 s to connect and 1.5 s to answer, 25 s at most, three
  looks a minute. It keeps only FreeKiosk's own answers (read in its
  `KioskHttpServer.kt` at 8065c68): without a key, `/api/info` with the
  tablet's name; with one, a 401 from `realm="FreeKiosk"`, listed as
  "FreeKiosk with an API key". **Use this one** fills in the address (and the
  name, when it reported one); the key is still typed, and **Test** runs as
  for a typed address. **Where it looks:** only private IPv4 networks
  (10/8, 172.16/12, 192.168/16) the server itself is on, from the host's
  interfaces as Found on your network reads them; a network larger than a /22
  is narrowed to the /24 around the server; at most 1024 addresses; never the
  server's own address, the networks around known screens, the admin's extra
  networks or anything public. On Docker's own network with no shared scan
  socket it looks nowhere and says so. A FreeKiosk on another port or another
  network is still typed. Tested in `tests/unit/test_freekiosk_find.py` (the
  range limits, what is kept, one real exchange) and
  `tests/integration/test_kiosk_adopt.py`; not run against a real FreeKiosk.
  A wrong typed address still says which part is wrong: no answer at the
  address, an API key that was not typed ("This FreeKiosk asks for an API
  key"), a wrong key, control commands switched off, or something that is not
  FreeKiosk.
- Kiosk Satellite's start page setting is not changed: its key is not
  documented, so the page is sent again after a restart instead.
- Kiosk Satellite without Home Assistant (its remote admin alone) is not
  adopted: its documented Home Assistant link is ESPHome, and that is what
  drives the screen.
- Kiosk Satellite's mDNS announcement (`_kiosk-satellite._tcp`) is not
  listened for; the network sweep finds it.
- Fully Kiosk tablets are not discovered over MQTT, although Fully can
  publish there; the network sweep already finds them.
