# Adopting screens that already run a kiosk app

Issue #51. Most Home Assistant households with a wall tablet already run a
kiosk app on it. Asking them to reinstall before they can try Homeframe turns
a five-minute job into an evening. So Homeframe adopts the screen as it is:
it drives the app through the app's own documented interface, and the screen
is treated like any other on the Screens page.

## The apps

| App | Reached through | Found by | Show a board | Screen off | Brightness | Reload | Battery |
|---|---|---|---|---|---|---|---|
| Fully Kiosk Browser | its REST API (address and password) | the network sweep (port 2323) | yes, kept across restarts | yes | yes | yes | yes |
| FreeKiosk | MQTT, `freekiosk/<name>/…` | its retained `availability` and `state` | yes, kept across restarts (`set/mode`) | yes (dims to black without device owner, device admin or accessibility) | yes | yes | yes |
| TouchKio (Pi) | MQTT, `touchkio/rpi_<id>/…` | its retained `kiosk/state` | yes, sent again after a restart | yes | where the backlight allows | yes | where the hardware has one |
| WallPanel | MQTT, `wallpanel/<base>/…` | its retained `connection` and `state` | yes, sent again after it reconnects | **no** | yes | yes | yes |
| Panel Assistant | Home Assistant entities (`light.<panel>_screen`, `button.<panel>_reload_dashboard`) | the entities its integration makes | **no**, Home Assistant dashboards only | yes | yes | yes | **no** |

The sources for every topic and entity name are listed at the top of
`backend/homeframe/kiosk/apps.py`. What an app cannot do is said there in one
sentence, and the admin shows that sentence beside the app before the screen
is added, never after something fails to happen.

None of these apps advertises itself over mDNS or DNS-SD in its documentation,
so discovery reads what they already publish: retained MQTT messages on the
broker Homeframe uses for Home Assistant, and Home Assistant's entity
registry. A screen under a non-default topic is added by hand with its topic
and is followed from then on.

## The interface

Every app sits behind one adapter (`kiosk/adapter.py`):

- `set_url(url, durable)`: open a page; `durable` asks for it to survive the
  app restarting, where the app can say that.
- `screen(on)`, `brightness(percent)`, `reload()`.
- `status()`: online, version, battery and charging, screen on, brightness,
  the page it reports. `None` is "it did not say", never healthy or broken.

A verb an app cannot do raises `KioskUnsupported` with the catalog's
sentence. The driver checks the catalog first and never sends a guess.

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
It is shredded when the screen is deleted. Nothing else about an app is
secret: MQTT apps use Homeframe's own broker connection, and Panel Assistant
uses Homeframe's Home Assistant connection.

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
(`tests/unit/test_kiosk_adapters.py`). Adoption, the driver, the switch and
Fully's adapter are tested end to end with a fake broker and the fake Fully
tablet (`tests/integration/test_kiosk_adopt.py`). No test talks to a device.

## Not done

- FreeKiosk's REST API (an alternative to MQTT, with an API key) is not used:
  MQTT gives discovery with nothing to type, and one transport is one thing
  to keep right.
- Kiosk Satellite is not adopted; #51 names the five apps above.
- Fully Kiosk tablets are not discovered over MQTT, although Fully can
  publish there; the network sweep already finds them.
