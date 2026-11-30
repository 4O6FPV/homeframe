"""Sleep sounds in Home Assistant: a select and a volume per tablet, over MQTT.

`select.<panel>_sleep_sound` (Off, or a sound's name) and
`number.<panel>_sleep_sound_volume` (1-100), on the screen's own device. Choosing
a sound plays it all night (until the next alarm there); Off stops it. So a
voice command, a bedtime automation or a dashboard can start the rain. The
state follows the screen's sleep sound whoever changed it (alarms/sleep_sounds.py).
"""

from __future__ import annotations

import json
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.mqtt.bridge import AGENT_VERSION
from homeframe.mqtt.discovery import DISCOVERY_PREFIX, device_block, slugify

log = get_logger(__name__)

LISTENER_KEY = "sleep-sounds"
OFF = "Off"


def _topics(prefix: str, panel_id: str) -> dict[str, str]:
    base = f"{slugify(prefix)}/{slugify(panel_id)}"
    return {
        "sound_state": f"{base}/sleep_sound/state",
        "sound_set": f"{base}/sleep_sound/set",
        "volume_state": f"{base}/sleep_volume/state",
        "volume_set": f"{base}/sleep_volume/set",
    }


def messages(prefix: str, panel_id: str, name: str, options: list[str],
             state: str, volume: int) -> list[tuple[str, str]]:
    """The two discovery configs and their states, all retained."""
    t = _topics(prefix, panel_id)
    slug = slugify(panel_id)
    device = device_block(panel_id, name=name, version=AGENT_VERSION)
    availability = f"{slugify(prefix)}/{slug}/availability"
    select = {
        "name": "Sleep sound", "unique_id": f"hadash_{slug}_sleep_sound",
        "object_id": f"{slug}_sleep_sound", "icon": "mdi:weather-night",
        "state_topic": t["sound_state"], "command_topic": t["sound_set"],
        "options": [OFF, *options], "availability_topic": availability, "device": device,
    }
    number = {
        "name": "Sleep sound volume", "unique_id": f"hadash_{slug}_sleep_volume",
        "object_id": f"{slug}_sleep_sound_volume", "icon": "mdi:volume-medium",
        "state_topic": t["volume_state"], "command_topic": t["volume_set"],
        "min": 1, "max": 100, "step": 5, "unit_of_measurement": "%", "mode": "slider",
        "availability_topic": availability, "device": device,
    }
    return [
        (f"{DISCOVERY_PREFIX}/select/{slug}/sleep_sound/config", json.dumps(select)),
        (f"{DISCOVERY_PREFIX}/number/{slug}/sleep_volume/config", json.dumps(number)),
        (t["sound_state"], state),
        (t["volume_state"], str(volume)),
    ]


class SleepSoundEntities:
    """Keeps the entities of every tablet in step; hears Home Assistant's choices."""

    def __init__(self, ctx, service) -> None:
        self._ctx = ctx
        self._service = service
        #: Volume last chosen per screen, for the next play (and the number's state).
        self._volume: dict[str, int] = {}

    def _mqtt(self):
        mqtt = getattr(self._ctx, "mqtt", None)
        return mqtt if mqtt is not None and hasattr(mqtt, "publish_retained") else None

    def _sleep_sounds(self) -> list[dict[str, Any]]:
        return [s for s in self._service.sounds.list() if s["kind"] == "sleep"]

    def _tablets(self) -> list:
        panels = getattr(self._ctx, "panels", None)
        return [p for p in (panels.list() if panels is not None else []) if p.platform == "android"]

    def attach(self) -> None:
        mqtt = self._mqtt()
        if mqtt is None:
            return
        prefix = getattr(mqtt, "_prefix", "hadash")
        mqtt.listen(LISTENER_KEY, [f"{slugify(prefix)}/+/sleep_sound/set",
                                   f"{slugify(prefix)}/+/sleep_volume/set"], self.on_message)
        for panel in self._tablets():
            self.publish(panel.id)

    def publish(self, panel_id: str) -> None:
        mqtt = self._mqtt()
        panels = getattr(self._ctx, "panels", None)
        panel = panels.get(panel_id) if panels is not None else None
        if mqtt is None or panel is None or panel.platform != "android":
            return
        sounds = self._sleep_sounds()
        names = {s["id"]: s["name"] for s in sounds}
        block = self._service.sleep.block(panel_id)
        state = names.get(block.get("sound"), OFF) if block.get("playing") else OFF
        volume = int(block.get("volume") or self._volume.get(panel_id, 40))
        options = list(names.values())
        mqtt.publish_retained(
            f"sleep-sound:{panel_id}",
            lambda prefix, p=panel_id, n=panel.name, o=options, s=state, v=volume: (
                messages(prefix, p, n, o, s, v)
            ),
        )

    def on_message(self, topic: str, payload: str) -> None:
        parts = topic.split("/")
        if len(parts) < 4:
            return
        slug, what = parts[-3], parts[-2]
        panel = next((p for p in self._tablets() if slugify(p.id) == slug), None)
        if panel is None:
            return
        text = payload.strip()
        try:
            if what == "sleep_volume":
                volume = max(1, min(100, round(float(text))))
                self._volume[panel.id] = volume
                if self._service.sleep.block(panel.id).get("playing"):
                    self._service.sleep.set_volume(panel.id, volume)
                else:
                    self.publish(panel.id)
            elif text == OFF:
                self._service.sleep.stop(panel.id, why="home_assistant")
            else:
                sound = next((s["id"] for s in self._sleep_sounds() if s["name"] == text), None)
                if sound is None:
                    log.warning("sleep_sound_unknown_option", panel=panel.id, option=text[:60])
                    return
                self._service.sleep.play(panel.id, sound, volume=self._volume.get(panel.id, 40))
        except Exception as exc:  # noqa: BLE001 - a bad message must not kill the bridge
            log.warning("sleep_sound_command_failed", panel=panel.id, error=str(exc)[:200])
