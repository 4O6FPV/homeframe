"""Devices people already own, adopted as screens (#148).

One entry per device: how Homeframe gets onto it, what it is told before the
admin starts (its limits), the steps, and where each fact was read. Homeframe
has none of this hardware. Every entry is built from the vendor's own pages,
the device's Home Assistant integration and, where the vendor is silent, a
named community guide; all read on 2026-12-12. So every entry's level is
"beta, not yet reported" (docs/HARDWARE.md): nobody has run it yet, and the
admin says so and asks for a device report.

`way` is how the screen shows Homeframe:

  app      the Homeframe tablet app, installed over ADB. Needs Android 9
           (the app's minSdk, `MIN_APP_SDK`; a test holds it to the build file).
  browser  a browser or a kiosk app on the device opens the screen's page.
           Needs a WebView of version 93 or later for the boards; an older one
           shows the basic view (docs/BASIC-FACE.md).
  none     nothing documented puts a page or an app on it.

A device's relays, buttons and sensors are never driven from here: they are
the entities its own Home Assistant integration makes, and the admin links
them to the screen (`Panel.own_entities`).

E-readers are e-ink displays, with their own records and catalog
(eink/readers.py); the admin's guide lists them beside these.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

#: The tablet app's minSdk (tv-app/tablet/build.gradle.kts): Android 9 (Fire OS 7).
MIN_APP_SDK = 28
#: The oldest Chrome or WebView that runs the boards (docs/HARDWARE.md).
MIN_WEBVIEW = 93
READ_ON = "2026-12-12"

Way = Literal["app", "browser", "none"]
Group = Literal["wall_panel", "photo_frame"]


@dataclass(frozen=True)
class Source:
    label: str
    url: str


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    group: Group
    #: Android as the device ships it, in words, and its API level (None: not confirmed).
    android: str
    api: int | None
    #: The glass: pixels and inches (None where the sources do not say).
    width: int | None
    height: int | None
    inches: float | None
    #: The tier an `auto` screen of this device gets (panels/tiering.py).
    tier: Literal["standard", "low"]
    #: Shown before the admin starts. Each is one sentence.
    limits: tuple[str, ...]
    steps: tuple[str, ...]
    #: What its relays, buttons and sensors are in Home Assistant.
    entities: str
    sources: tuple[Source, ...]
    #: A Frame: photos only (docs/help/frames.md).
    frame: bool = False
    #: Set where `api` alone does not decide (nothing documented installs an app).
    way_override: Way | None = None
    #: The device must keep its maker's home app (a Shelly Wall Display: another
    #: home app "effectively bricks the device"). The tablet setup never makes
    #: Homeframe the home app or the device owner there (panels/android.py).
    keep_home: bool = False

    @property
    def way(self) -> Way:
        if self.way_override:
            return self.way_override
        return "app" if self.api is not None and self.api >= MIN_APP_SDK else "browser"

    @property
    def ppi(self) -> int | None:
        if not (self.width and self.height and self.inches):
            return None
        return round((self.width**2 + self.height**2) ** 0.5 / self.inches)

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "group": self.group,
            "android": self.android,
            "way": self.way,
            "frame": self.frame,
            "keep_home": self.keep_home,
            "width": self.width,
            "height": self.height,
            "inches": self.inches,
            "ppi": self.ppi,
            "tier": self.tier,
            "level": "beta",
            "limits": list(self.limits),
            "steps": list(self.steps),
            "entities": self.entities,
            "sources": [{"label": s.label, "url": s.url} for s in self.sources],
            "read_on": READ_ON,
        }


_SONOFF = Source("Sonoff: NSPanel Pro", "https://help.sonoff.tech/docs/nspanel-pro/")
_BLAKADDER = Source("Blakadder: NSPanel Pro sideloading", "https://blakadder.com/nspanel-pro-sideload/")
_BLAKADDER_WEBVIEW = Source(
    "Blakadder: updating the WebView", "https://blakadder.com/android-panel-webview"
)
_PRO_TOOLS = Source("NSPanel Pro Tools", "https://github.com/seaky/nspanel_pro_tools_apk")
_SONOFFLAN = Source(
    "SonoffLAN: devices", "https://github.com/AlexxIT/SonoffLAN/blob/master/DEVICES.md"
)
_SHELLY_LOG = Source(
    "Shelly: Wall Display changelog", "https://github.com/ShellyGroup/Wall-Display-Changelog"
)
_SHELLY_HA = Source(
    "Home Assistant: Shelly", "https://www.home-assistant.io/integrations/shelly/"
)
_SHELLY_ADB = Source(
    "Homey community: developer options on a Wall Display XL",
    "https://community.homey.app/t/homey-dashboard-on-shelly-wall-display-xl/148816",
)
_FRAMEO_ADB = Source(
    "Frameo: How to enable ADB on your frame",
    "https://support.frameo.com/hc/en-us/articles/6126183308434--How-to-Enable-ADB-on-Your-Frame",
)
_IMMICH_KIOSK = Source(
    "Immich Kiosk: Frameo frames", "https://immich-kiosk-docs.pages.dev/misc/frameo"
)

_NSPANEL_LIMITS = (
    "It runs Android 8.1, and the Homeframe app needs Android 9: it is a browser screen.",
    "Its own WebView is version 61, which shows the basic view (the time, the weather, the "
    "room's lights). The full boards need version 93 or later; replacing the WebView is a "
    "community method that needs Xposed, and it is at your own risk.",
    "ADB is locked on newer firmware: from 1.3.2 it needs the panel paired in eWeLink, and "
    "from 1.4 developer mode needs a workaround at recovery.",
    "It has no relays and no buttons. Its light and proximity sensors reach Home Assistant "
    "only through NSPanel Pro Tools.",
)
_NSPANEL_STEPS = (
    "In the eWeLink app, open the panel's settings and tap its Device ID eight times to turn "
    "on developer mode. Then connect: adb connect <the panel's address>:5555.",
    "Install a kiosk browser with ADB (Fully Kiosk Browser or WallPanel). NSPanel Pro Tools "
    "can start it after every restart.",
    "Add it here as a kiosk app, or open this server's /pair page in that browser and type "
    "the code it shows.",
    "On the screen's page, choose this device under Device, so it is drawn at the right tier.",
)
_NSPANEL_ENTITIES = (
    "With NSPanel Pro Tools publishing to your MQTT broker: its proximity and light sensors, "
    "and two switches for its spare outputs. Link them on the screen's page."
)

_SHELLY_LIMITS = (
    "Shelly's own way to add an app is its app store (firmware 2.6.0 and later), and "
    "Homeframe is not in it. Installing over ADB uses developer options that owners reported "
    "on firmware 2.5; later firmware may not have them.",
    "It must keep Shelly's own home screen: Shelly says a display with another home app is "
    "effectively bricked. Choose this device in the tablet setup's first step, and "
    "Homeframe leaves the home screen alone and refuses to be made the device owner.",
    "Shelly does not repair a display that was modified.",
    "After a restart the display opens Shelly's own screen first; Shelly's firmware starts "
    "the app that was running again.",
)
_SHELLY_STEPS = (
    "On the display, open Settings, then About device, and unlock Developer options as the "
    "community guide below shows. Turn on ADB over Wi-Fi (port 5555).",
    "Here, set it up as a tablet. In the first step choose this device, so its home screen is "
    "left alone; then give that address. Homeframe installs its app and pairs it.",
    "On the screen's page, link its relay and buttons under Its own controls.",
)
_SHELLY_ENTITIES = (
    "From Home Assistant's Shelly integration: the relay as a switch (as a climate entity "
    "instead when the display runs its thermostat), each button as an event entity, and "
    "its sensors."
)

_FRAMEO_RISK = (
    "Frameo says ADB is at your own risk, can make the frame unusable, and is not supported."
)

DEVICES: tuple[Device, ...] = (
    Device(
        id="nspanel_pro",
        name="Sonoff NSPanel Pro (86 type)",
        group="wall_panel",
        android="Android 8.1",
        api=27,
        width=480, height=480, inches=3.95,
        tier="low",
        limits=_NSPANEL_LIMITS,
        steps=_NSPANEL_STEPS,
        entities=_NSPANEL_ENTITIES,
        sources=(_SONOFF, _BLAKADDER, _BLAKADDER_WEBVIEW, _PRO_TOOLS),
    ),
    Device(
        id="nspanel_pro_120",
        name="Sonoff NSPanel Pro (120 type)",
        group="wall_panel",
        android="Android 8.1",
        api=27,
        width=750, height=1334, inches=4.7,
        tier="low",
        limits=_NSPANEL_LIMITS,
        steps=_NSPANEL_STEPS,
        entities=_NSPANEL_ENTITIES,
        sources=(_SONOFF, _BLAKADDER, _BLAKADDER_WEBVIEW, _PRO_TOOLS),
    ),
    Device(
        id="nspanel_pro_gen2",
        name="Sonoff NSPanel Pro Gen2",
        group="wall_panel",
        android="Android version not confirmed",
        api=None,
        width=480, height=480, inches=3.95,
        tier="low",
        limits=(
            "Nobody has confirmed which Android it runs, so treat it as the NSPanel Pro: a "
            "browser screen, by the same steps, which may not all apply.",
            "Its WebView may be too old for the full boards; then it shows the basic view.",
        ),
        steps=_NSPANEL_STEPS,
        entities=(
            "Its two relays are two switches in Home Assistant through SonoffLAN. Link them "
            "on the screen's page."
        ),
        sources=(_SONOFFLAN, _BLAKADDER),
    ),
    Device(
        id="shelly_wall_display_xl",
        keep_home=True,
        name="Shelly Wall Display XL",
        group="wall_panel",
        android="Android 11",
        api=30,
        width=1280, height=752, inches=10.1,
        tier="standard",
        limits=_SHELLY_LIMITS,
        steps=_SHELLY_STEPS,
        entities=_SHELLY_ENTITIES + " Its four buttons each send a single press.",
        sources=(
            Source("Shelly: Wall Display XL",
                   "https://kb.shelly.cloud/knowledge-base/shelly-wall-display-xl"),
            _SHELLY_LOG, _SHELLY_HA, _SHELLY_ADB,
        ),
    ),
    Device(
        id="shelly_wall_display_x2i",
        keep_home=True,
        name="Shelly Wall Display X2i",
        group="wall_panel",
        android="Android 11",
        api=30,
        width=1440, height=720, inches=6.9,
        tier="low",
        limits=_SHELLY_LIMITS,
        steps=_SHELLY_STEPS,
        entities=_SHELLY_ENTITIES,
        sources=(
            Source("Shelly: Wall Display X2i",
                   "https://kb.shelly.cloud/knowledge-base/shelly-wall-display-x2i"),
            _SHELLY_LOG, _SHELLY_HA, _SHELLY_ADB,
        ),
    ),
    Device(
        id="shelly_wall_display",
        name="Shelly Wall Display (first model) and X2",
        group="wall_panel",
        android="Android 7 or 8.1",
        api=27,
        width=None, height=None, inches=None,
        tier="low",
        way_override="none",
        limits=(
            "It cannot be a Homeframe screen: Shelly's app store is only on the newer "
            "models, and its own screen opens Home Assistant, not another address.",
            "Owners who opened the first model to install software got its WebView no "
            "newer than version 93 and lost Shelly's repair service.",
        ),
        steps=(
            "Keep it as it is. Its relay and sensors are in Home Assistant through the "
            "Shelly integration, and a room's board can show them like any other entity.",
        ),
        entities=_SHELLY_ENTITIES,
        sources=(
            Source("Shelly: Wall Display",
                   "https://kb.shelly.cloud/knowledge-base/shelly-wall-display"),
            _SHELLY_LOG,
            Source(
                "Home Assistant community: apps on the Wall Display",
                "https://community.home-assistant.io/t/"
                "installing-3rd-party-apps-firmware-on-shelly-wall-display/657440",
            ),
        ),
    ),
    Device(
        id="frameo_11",
        name="Frameo photo frame, Android 11 or later",
        group="photo_frame",
        android="Android 11 or later",
        api=30,
        width=None, height=None, inches=None,
        tier="low",
        frame=True,
        limits=(
            _FRAMEO_RISK,
            "ADB starts over a USB cable, and ADB over Wi-Fi turns off again when the frame "
            "restarts, so Homeframe cannot update its app by itself afterwards.",
            "The setup makes Homeframe the frame's home app in place of Frameo, as owners do "
            "by hand, so the frame starts in Homeframe. The way back is choosing Frameo as "
            "the home app again in Android's settings.",
            "Some Android 11 frames refuse an install over ADB.",
        ),
        steps=(
            "On the frame: Settings, About, join the Beta program, then turn on ADB access.",
            "Connect it to a computer by USB and run: adb tcpip 5555.",
            "Here, set it up as a tablet. In the first step choose this device; then give the "
            "frame's address and port 5555. Homeframe installs its app and pairs it.",
            "On the screen's page, make it a Frame.",
        ),
        entities="None of its own.",
        sources=(
            _FRAMEO_ADB, _IMMICH_KIOSK,
            Source("ImmichFrame: Frameo frames (discussion 406)",
                   "https://github.com/immichFrame/ImmichFrame/discussions/406"),
        ),
    ),
    Device(
        id="frameo_old",
        name="Frameo photo frame, Android 6 to 10",
        group="photo_frame",
        android="Android 6 to 10",
        # Most of these frames run Android 6 to 8.1, below the app's Android 9.
        api=27,
        width=None, height=None, inches=None,
        tier="low",
        frame=True,
        limits=(
            "On Android 6 to 8.1 it is too old for the Homeframe app, which needs Android 9. "
            "A frame on Android 9 or 10 can take the app with the steps for the Android 11 "
            "frames; not yet tried on one.",
            "Its own WebView (version 61 on the frames reported) is too old to show a "
            "Frame's photos. Owners replaced it only with root.",
            "So it is worth doing only on a frame you are ready to root. Otherwise it shows "
            "the basic view: the time, the weather and the room's lights, and no photos.",
            _FRAMEO_RISK,
        ),
        steps=(
            "On the frame: Settings, About, join the Beta program, then turn on ADB access.",
            "Install a kiosk browser with ADB and start it: adb shell monkey -p <its "
            "package> -c android.intent.category.LAUNCHER 1.",
            "Open this server's /pair page in it and type the code it shows here.",
        ),
        entities="None of its own.",
        sources=(
            _FRAMEO_ADB, _IMMICH_KIOSK,
            Source(
                "Home Assistant community: a Frameo as a wall dashboard",
                "https://community.home-assistant.io/t/"
                "frameo-as-hass-wall-mounted-dashboard/1026111",
            ),
        ),
    ),
)

BY_ID: dict[str, Device] = {device.id: device for device in DEVICES}


def get(device_id: str | None) -> Device | None:
    return BY_ID.get(device_id or "")


def catalog() -> list[dict]:
    return [device.public() for device in DEVICES]
