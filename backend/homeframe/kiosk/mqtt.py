"""FreeKiosk, TouchKio and WallPanel, over the MQTT broker Homeframe already uses.

All three publish their state as retained messages under a topic root of
their own and take commands under the same root, so one listener on the
server's broker connection (mqtt/bridge.py `listen`) hears every one of them:

- it keeps the latest message on each topic an adopted or adoptable app
  speaks on (bounded, small payloads only), which is what an adapter's
  `status` reads; nothing is polled over the network;
- the roots it has heard from are the "found" list: a FreeKiosk, TouchKio or
  WallPanel on the house's broker shows up on the Screens page without
  anyone typing anything, under the app's default topic prefix. A screen set
  to a different prefix is added by hand, and followed from then on.

The topic names are the apps' own documented ones (kiosk/apps.py lists the
sources). Commands are published, never retained.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.kiosk.adapter import (
    KioskAdapter,
    KioskError,
    KioskStatus,
    clamp_percent,
)
from homeframe.kiosk.apps import APPS, KioskApp

log = get_logger(__name__)

#: The topics each app speaks on, under its root (`<prefix>/<id>`).
SUFFIXES: dict[str, tuple[str, ...]] = {
    "freekiosk": ("availability", "state"),
    "touchkio": (
        "kiosk/state",
        "page_url/state",
        "display/power/state",
        "display/brightness/state",
        "battery_level/state",
        "app/version/state",
    ),
    "wallpanel": ("connection", "state", "sensor/battery"),
}
#: A state message bigger than this is not one of these apps' (FreeKiosk's
#: pictures go to their own topics, which are never subscribed).
MAX_PAYLOAD = 16 * 1024
#: Topics kept at most: a broker full of kiosks is still a bounded memory.
MAX_TOPICS = 2000
#: With no availability message, a state this recent still means "online".
FRESH_STATE_SECONDS = 120.0

NOT_CONNECTED = (
    "Homeframe is not connected to an MQTT broker. Set one up under Settings → "
    "Connections → MQTT broker, the same broker the screen app uses."
)


@dataclass(frozen=True)
class Heard:
    payload: str
    at: float


def default_filters(app_id: str) -> list[str]:
    prefix = APPS[app_id].topic_prefix
    return [f"{prefix}/+/{suffix}" for suffix in SUFFIXES[app_id]]


class KioskMqtt:
    """The latest word from every kiosk app on the broker, and a way to answer."""

    KEY = "kiosk"

    def __init__(self, bridge, *, clock: Callable[[], float] = time.time) -> None:
        self._bridge = bridge
        self._clock = clock
        self._heard: dict[str, Heard] = {}
        #: root -> app id, for every root a message arrived under.
        self._roots: dict[str, str] = {}
        #: Roots followed outside the default prefixes (screens added by hand).
        self._followed: dict[str, str] = {}

    def start(self) -> None:
        filters = [topic for app in SUFFIXES for topic in default_filters(app)]
        self._bridge.listen(self.KEY, filters, self._on_message)

    @property
    def connected(self) -> bool:
        return bool(getattr(self._bridge, "connected", False))

    def follow(self, app_id: str, root: str) -> None:
        """Hear a root whatever its prefix (one added by hand)."""
        if app_id not in SUFFIXES:
            return
        prefix = APPS[app_id].topic_prefix
        if root.count("/") == 1 and root.split("/", 1)[0] == prefix:
            return  # Already heard under the default filters.
        self._followed[root] = app_id
        self._bridge.listen(
            f"{self.KEY}:{root}",
            [f"{root}/{suffix}" for suffix in SUFFIXES[app_id]],
            self._on_message,
        )

    def unfollow(self, root: str) -> None:
        if self._followed.pop(root, None) is not None:
            self._bridge.listen(f"{self.KEY}:{root}", [], self._on_message)

    def _app_for(self, topic: str) -> tuple[str, str] | None:
        """(app id, root) for a topic, or None when it is nobody's we know."""
        for root, app_id in self._followed.items():
            if topic.startswith(root + "/") and topic[len(root) + 1 :] in SUFFIXES[app_id]:
                return app_id, root
        parts = topic.split("/", 2)
        if len(parts) < 3:
            return None
        for app_id, suffixes in SUFFIXES.items():
            if parts[0] == APPS[app_id].topic_prefix and parts[2] in suffixes:
                return app_id, f"{parts[0]}/{parts[1]}"
        return None

    def _on_message(self, topic: str, payload: str) -> None:
        if len(payload) > MAX_PAYLOAD:
            return
        found = self._app_for(topic)
        if found is None:
            return
        if topic not in self._heard and len(self._heard) >= MAX_TOPICS:
            log.warning("kiosk_mqtt_topics_full", topic_count=len(self._heard))
            return
        self._heard[topic] = Heard(payload, self._clock())
        self._roots[found[1]] = found[0]

    # --- what adapters and the found list read ------------------------------

    def latest(self, topic: str) -> Heard | None:
        return self._heard.get(topic)

    def age(self, heard: Heard | None) -> float | None:
        return None if heard is None else self._clock() - heard.at

    def roots(self) -> dict[str, str]:
        """Every root heard from: root -> app id."""
        return dict(self._roots)

    def publish(self, topic: str, payload: str) -> None:
        if not self._bridge.send(topic, payload):
            raise KioskError(NOT_CONNECTED)


def _json(heard: Heard | None) -> dict[str, Any]:
    if heard is None:
        return {}
    try:
        value = json.loads(heard.payload)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _get(data: dict[str, Any], *path: str) -> Any:
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)  # type: ignore[assignment]
    return data


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "on", "1", "false", "off", "0"):
        return value.strip().lower() in ("true", "on", "1")
    return None


def _text(value: Any, limit: int = 64) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text[:limit] if text and text.lower() not in ("null", "none", "unknown") else None


class MqttAdapter(KioskAdapter):
    def __init__(self, app: KioskApp, hub: KioskMqtt, root: str) -> None:
        super().__init__(app)
        self._hub = hub
        self.root = root.rstrip("/")

    def _topic(self, suffix: str) -> str:
        return f"{self.root}/{suffix}"

    def _heard(self, suffix: str) -> Heard | None:
        return self._hub.latest(self._topic(suffix))

    def _send(self, suffix: str, payload: str) -> None:
        self._hub.publish(self._topic(suffix), payload)

    def _not_heard(self) -> KioskStatus:
        if not self._hub.connected:
            return KioskStatus(online=False, reason=NOT_CONNECTED)
        return KioskStatus(
            online=False,
            reason=(
                f"No word from {self.app.name} on MQTT yet. Check that its MQTT settings "
                "name the same broker as Homeframe, and its topic."
            ),
        )

    def _offline(self) -> KioskStatus:
        return KioskStatus(
            online=False,
            reason=f"{self.app.name} says it is offline: its connection to the broker closed.",
        )


class FreeKioskAdapter(MqttAdapter):
    """`freekiosk/<id>`: a retained `availability` and a JSON `state` every 30 s."""

    def __init__(self, hub: KioskMqtt, root: str) -> None:
        super().__init__(APPS["freekiosk"], hub, root)

    async def status(self) -> KioskStatus:
        availability = self._heard("availability")
        state_heard = self._heard("state")
        if availability is None and state_heard is None:
            return self._not_heard()
        said = availability.payload.strip().lower() if availability else None
        if said == "offline":
            return self._offline()
        age = self._hub.age(state_heard)
        if said != "online" and (age is None or age > FRESH_STATE_SECONDS):
            return self._not_heard()
        state = _json(state_heard)
        return KioskStatus(
            online=True,
            app_version=_text(_get(state, "device", "version")),
            battery_level=clamp_percent(_get(state, "battery", "level")),
            charging=_bool(_get(state, "battery", "charging")),
            screen_on=_bool(_get(state, "screen", "on")),
            brightness=clamp_percent(_get(state, "screen", "brightness")),
            current_url=_text(_get(state, "webview", "currentUrl"), 2048),
            device_name=self.root.split("/")[-1],
        )

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        if durable:
            # `mode` keeps the page across an app restart; `url` only opens it.
            self._send("set/mode", json.dumps({"mode": "webview", "url": url}))
        else:
            self._send("set/url", url)

    async def screen(self, on: bool) -> None:
        self._send("set/screen", "ON" if on else "OFF")

    async def brightness(self, percent: int) -> None:
        self._send("set/brightness", str(max(0, min(100, int(percent)))))

    async def reload(self) -> None:
        self._send("set/reload", "PRESS")


class TouchKioAdapter(MqttAdapter):
    """`touchkio/rpi_<id>`: one retained `…/state` per entity; its last will
    sets `kiosk/state` to `Terminated`."""

    def __init__(self, hub: KioskMqtt, root: str) -> None:
        super().__init__(APPS["touchkio"], hub, root)

    async def status(self) -> KioskStatus:
        kiosk = self._heard("kiosk/state")
        if kiosk is None:
            return self._not_heard()
        if kiosk.payload.strip().lower() == "terminated":
            return self._offline()

        def text(suffix: str, limit: int = 64) -> str | None:
            heard = self._heard(suffix)
            return _text(heard.payload, limit) if heard else None

        version = text("app/version/state")
        return KioskStatus(
            online=True,
            app_version=version.removeprefix("touchkio-").removeprefix("v") if version else None,
            battery_level=clamp_percent(text("battery_level/state")),
            screen_on=_bool(text("display/power/state")),
            brightness=clamp_percent(text("display/brightness/state")),
            current_url=text("page_url/state", 2048),
            device_name=self.root.split("/")[-1],
        )

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        # TouchKio has no start-page setting over MQTT: the bridge sends the
        # page again when it sees TouchKio on another one (kiosk/bridge.py).
        self._send("page_url/set", url)

    async def screen(self, on: bool) -> None:
        self._send("display/power/set", "ON" if on else "OFF")

    async def brightness(self, percent: int) -> None:
        self._send("display/brightness/set", str(max(1, min(100, int(percent)))))

    async def reload(self) -> None:
        self._send("refresh/execute", "PRESS")


#: WallPanel's brightness is Android's, 1..255.
WALLPANEL_MAX_BRIGHTNESS = 255


class WallPanelAdapter(MqttAdapter):
    """`wallpanel/<base>`: JSON commands on `command`, a retained `connection`."""

    def __init__(self, hub: KioskMqtt, root: str) -> None:
        super().__init__(APPS["wallpanel"], hub, root)

    async def status(self) -> KioskStatus:
        connection = self._heard("connection")
        state_heard = self._heard("state")
        if connection is None and state_heard is None:
            return self._not_heard()
        said = connection.payload.strip().lower() if connection else None
        if said == "offline":
            return self._offline()
        age = self._hub.age(state_heard)
        if said != "online" and (age is None or age > FRESH_STATE_SECONDS):
            return self._not_heard()
        state = _json(state_heard)
        battery = _json(self._heard("sensor/battery"))
        raw = state.get("brightness")
        brightness = (
            None
            if raw is None or clamp_percent(raw) is None
            else max(0, min(100, round(float(raw) * 100 / WALLPANEL_MAX_BRIGHTNESS)))
        )
        return KioskStatus(
            online=True,
            battery_level=clamp_percent(battery.get("value")),
            charging=_bool(battery.get("charging")),
            screen_on=_bool(state.get("screenOn")),
            brightness=brightness,
            # `currentUrl` in WallPanel's state is its launch URL, not the page
            # on the glass, so it says nothing about where the browser is.
            current_url=None,
            device_name=self.root.split("/")[-1],
        )

    def _command(self, payload: dict[str, Any]) -> None:
        self._send("command", json.dumps(payload))

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        self._command({"url": url})

    async def screen(self, on: bool) -> None:
        if not on:
            raise self._unsupported("screen_off")
        self._command({"wake": True})

    async def brightness(self, percent: int) -> None:
        percent = max(1, min(100, int(percent)))
        self._command({"brightness": max(1, round(percent * WALLPANEL_MAX_BRIGHTNESS / 100))})

    async def reload(self) -> None:
        self._command({"reload": True})


ADAPTERS: dict[str, type[MqttAdapter]] = {
    "freekiosk": FreeKioskAdapter,
    "touchkio": TouchKioAdapter,
    "wallpanel": WallPanelAdapter,
}


def adapter_for(app_id: str, hub: KioskMqtt, root: str) -> MqttAdapter | None:
    cls = ADAPTERS.get(app_id)
    return None if cls is None else cls(hub, root)  # type: ignore[call-arg]
