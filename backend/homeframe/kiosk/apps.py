"""The kiosk apps Homeframe can adopt, and what each one can be asked to do.

One entry per app: how Homeframe reaches it, what it can do through its
documented interface, and, for what it cannot, the sentence the admin shows.
The capability flags are the contract the driver (kiosk/bridge.py) obeys: a
directive for something an app cannot do is dropped, never sent as a guess.

Sources, read when this was written (December 2026):

- Fully Kiosk Browser: its REST API (fully/client.py has the details).
- FreeKiosk: docs/MQTT.md in RushB-fr/freekiosk — `{base}/{id}/set/{entity}`,
  a retained JSON `state`, a retained `availability`; or its REST API,
  docs/rest-api.md (kiosk/freekiosk_rest.py, #72).
- TouchKio: js/integration.js in leukipp/touchkio — `touchkio/rpi_<id>/…`,
  `display/power/set`, `display/brightness/set`, `page_url/set`,
  `refresh/execute`, retained `…/state` topics, `kiosk/state` "Terminated"
  as its last will.
- WallPanel: website/docs/remote-control in TheTimeWalker/wallpanel-android —
  JSON commands on `wallpanel/{base}/command`, a `state` JSON, retained
  `connection` online/offline, `sensor/battery`.
- Panel Assistant: its Home Assistant integration's entities (the `Screen`
  light, the `Reload dashboard` button, the `Panel Assistant version` and
  `Status` sensors) in panel-assistant/ha-integration.
- Kiosk Satellite (#84): its ESPHome entities as kiosksatellite.com/docs/esphome
  lists them (the `Screen` light, the `Reload page` button, the `Current page`,
  `App version`, `Battery`, `Charging` and `Remote admin` sensors), and its
  Remote API (kiosksatellite.com/docs/remote-api): `POST /api/login` with
  `ttl_days`, `POST /api/commands/loadUrl`, the unauthenticated
  `GET /api/health`, port 2324.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

AppId = Literal[
    "fully", "freekiosk", "kiosk_satellite", "panel_assistant", "touchkio", "wallpanel"
]
Transport = Literal["rest", "mqtt", "home_assistant"]
Capability = Literal["set_url", "screen_on", "screen_off", "brightness", "reload", "battery"]

CAPABILITIES: tuple[Capability, ...] = (
    "set_url",
    "screen_on",
    "screen_off",
    "brightness",
    "reload",
    "battery",
)


@dataclass(frozen=True)
class KioskApp:
    id: AppId
    name: str
    transport: Transport
    #: What it can do. Absent means it cannot, and `missing` says why.
    can: frozenset[Capability]
    #: Capability -> the sentence the admin shows for one it cannot do.
    missing: dict[str, str] = field(default_factory=dict)
    #: Capability -> a caveat for one it can, said beside it.
    caveats: dict[str, str] = field(default_factory=dict)
    #: The help article (docs/help/<name>.md).
    help: str = ""
    #: The first topic level its MQTT topics live under by default.
    topic_prefix: str | None = None
    #: Android: the Homeframe tablet app does more on the same screen.
    android: bool = False
    #: Whether the page set through it survives the app restarting. When not,
    #: the driver sends it again when the app comes back.
    durable_url: bool = True
    #: What the app keeps doing itself on the screen ("voice", "speaker"): the
    #: screen's page says so, and Homeframe does not set them up there.
    handles: tuple[str, ...] = ()
    #: Also reachable through the app's own REST API, for a house with no
    #: MQTT broker (kiosk/freekiosk_rest.py).
    rest: bool = False

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "transport": self.transport,
            "capabilities": {
                capability: {
                    "available": capability in self.can,
                    "note": (
                        self.caveats.get(capability)
                        if capability in self.can
                        else self.missing.get(capability)
                    ),
                }
                for capability in CAPABILITIES
            },
            "help": self.help,
            "topic_prefix": self.topic_prefix,
            "android": self.android,
            "durable_url": self.durable_url,
            "handles": list(self.handles),
            "rest": self.rest,
        }


APPS: dict[str, KioskApp] = {
    app.id: app
    for app in (
        KioskApp(
            id="fully",
            name="Fully Kiosk Browser",
            transport="rest",
            can=frozenset(CAPABILITIES),
            help="fully-kiosk",
            android=True,
        ),
        KioskApp(
            id="freekiosk",
            name="FreeKiosk",
            transport="mqtt",
            can=frozenset(CAPABILITIES),
            caveats={
                "screen_off": (
                    "A true screen off needs FreeKiosk's device owner, device admin or "
                    "accessibility permission. Without one, FreeKiosk dims the screen to black."
                ),
            },
            help="freekiosk",
            topic_prefix="freekiosk",
            android=True,
            rest=True,
        ),
        KioskApp(
            id="kiosk_satellite",
            name="Kiosk Satellite",
            transport="home_assistant",
            can=frozenset(CAPABILITIES),
            caveats={
                "set_url": (
                    "Through Kiosk Satellite's remote admin, with its admin password. "
                    "Without it, add the screen's address in Kiosk Satellite as a custom "
                    "page and pick it as the default dashboard; the help says how."
                ),
                "battery": "Only on a device with a battery.",
            },
            help="kiosk-satellite",
            android=True,
            # loadUrl lasts until the app restarts; its Current page sensor
            # says when it is back on its own dashboard, and the page is sent again.
            durable_url=False,
            handles=("voice", "speaker"),
        ),
        KioskApp(
            id="panel_assistant",
            name="Panel Assistant",
            transport="home_assistant",
            can=frozenset({"screen_on", "screen_off", "brightness", "reload"}),
            missing={
                "set_url": (
                    "Panel Assistant shows Home Assistant dashboards only, so it cannot "
                    "show a Homeframe board. Switch the panel to the Homeframe app for that."
                ),
                "battery": "Panel Assistant does not report a battery.",
            },
            help="panel-assistant",
            android=True,
        ),
        KioskApp(
            id="touchkio",
            name="TouchKio",
            transport="mqtt",
            can=frozenset(CAPABILITIES),
            caveats={
                "set_url": (
                    "TouchKio returns to its own start page when it restarts. Homeframe "
                    "sends the board again when it sees that."
                ),
                "brightness": "Only on a display whose backlight TouchKio can set.",
                "battery": "Only on hardware with a battery.",
            },
            help="touchkio",
            topic_prefix="touchkio",
            durable_url=False,
        ),
        KioskApp(
            id="wallpanel",
            name="WallPanel",
            transport="mqtt",
            can=frozenset({"set_url", "screen_on", "brightness", "reload", "battery"}),
            missing={
                "screen_off": (
                    "WallPanel cannot turn the screen off. It sleeps after Android's own "
                    "display timeout, and the board goes dark on its schedule."
                ),
            },
            caveats={
                "set_url": (
                    "WallPanel returns to its launch page when it restarts. Homeframe "
                    "sends the board again when it reconnects."
                ),
            },
            help="wallpanel",
            topic_prefix="wallpanel",
            android=True,
            durable_url=False,
        ),
    )
}

#: The apps an adopted screen (`kind == "kiosk"`) can run: all but Fully, which
#: keeps its own kind and bridge.
ADOPTED: tuple[str, ...] = (
    "freekiosk", "kiosk_satellite", "panel_assistant", "touchkio", "wallpanel"
)


def get(app_id: str | None) -> KioskApp | None:
    return APPS.get(app_id or "")


def catalog() -> list[dict]:
    return [app.public() for app in APPS.values()]
