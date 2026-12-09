"""What an alarm does in Home Assistant: hooks, events, lights, covers, sensors.

Every one of these is best effort. Home Assistant being away, a script that
fails or a broker that is down costs the house its automation, never its
alarm: the screens ring from the server's own state whatever happens here.
So each call runs as its own task on the event loop and logs its failure
rather than raising into the tick that started it.

Kept apart from service.py so the alarm state machine reads as one thing, and
so its tests can swap this whole side for a recorder.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Coroutine
from typing import Any

from homeframe.alarms import publish
from homeframe.core.logging import get_logger
from homeframe.mqtt.bridge import AGENT_VERSION

log = get_logger(__name__)

CALLER = "alarms"
#: How often a speaker's rise steps up, and the share of its volume it starts from.
SPEAKER_STEP_SECONDS = 5
SPEAKER_START = 0.08


def speaker_base(settings) -> str | None:
    """How a speaker on the LAN reaches this server: the first plain address in
    its allowed hosts (say 10.0.0.5:8080), else none (no speaker rings)."""
    # A property on Settings (core/settings.py); called as a method it raised
    # TypeError, so no speaker ever rang and no intercom message played.
    hosts = getattr(settings, "allowed_hosts_list", None) or []
    if callable(hosts):
        hosts = hosts()
    for host in hosts:
        name, _, port = host.partition(":")
        if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", name) and not name.startswith("127."):
            return f"http://{name}:{port or getattr(settings, 'port', 8080)}"
    return None


class HouseEffects:
    def __init__(self, ctx) -> None:
        self._ctx = ctx
        self._tasks: set[asyncio.Task] = set()
        #: sensor key -> what was last published, so a tick republishes nothing.
        self._sent: dict[str, tuple] = {}
        #: alarm id -> (speakers ringing, their volume before) while it rings there.
        self._speakers: dict[str, tuple[list[str], dict[str, float]]] = {}

    # --- plumbing ------------------------------------------------------------

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()  # no loop (a synchronous test): nothing could be called anyway
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def settle(self) -> None:
        """Wait for every call in flight (tests, and a clean shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _service(self, domain: str, service: str, *, data: dict | None = None,
                 target: dict | None = None, what: str) -> None:
        services = getattr(self._ctx, "services", None)
        if services is None:
            return

        async def call() -> None:
            try:
                result = await services.call(domain, service, service_data=data or {},
                                             target=target or {}, caller=CALLER)
                if not result.ok:
                    log.warning("alarm_call_failed", what=what, error=result.error)
            except Exception as exc:  # noqa: BLE001 - the screens ring either way
                log.warning("alarm_call_failed", what=what, error=str(exc))

        self._spawn(call())

    # --- hooks and events ------------------------------------------------------

    def hook(self, hook: str, alarm_id: str, label: str, person: str | None) -> None:
        """The house's script for `hook` (ha/hooks.py), if it named one."""
        hooks = getattr(self._ctx, "ha_hooks", None)
        script = hooks.script(hook) if hooks is not None else ""
        if not script:
            return
        self._service("script", script.removeprefix("script."), what=hook, data={
            "alarm_id": alarm_id, "label": label, "person": person or "",
        })

    def event(self, alarm_id: str, label: str, person: str | None, state: str) -> None:
        ha = getattr(self._ctx, "ha", None)
        if ha is None or not getattr(ha, "is_connected", False):
            return
        data = {"alarm_id": alarm_id, "label": label, "person": person, "state": state}

        async def send() -> None:
            try:
                await ha.send_command("fire_event", event_type=publish.EVENT, event_data=data)
            except Exception as exc:  # noqa: BLE001 - advisory
                log.info("alarm_event_not_sent", state=state, error=str(exc))

        self._spawn(send())

    # --- the wake routine ------------------------------------------------------

    def lights_to(self, lights: list[str], percent: int) -> None:
        self._service("light", "turn_on", data={"brightness_pct": percent},
                      target={"entity_id": list(lights)}, what="wake_lights")

    def open_covers(self, covers: list[str]) -> None:
        if covers:
            self._service("cover", "open_cover", target={"entity_id": list(covers)},
                          what="wake_covers")

    # --- the speakers --------------------------------------------------------------

    def ring_speakers(self, alarm_id: str, speakers: list[str], sound: str, *,
                      rise_seconds: int, volume: int) -> None:
        """Play the alarm's sound on Home Assistant speakers, on repeat, rising from
        quiet to `volume` over `rise_seconds` — a room whose screen has no speaker
        is woken by the room's. Their volume is put back when it ends."""
        if not speakers:
            return
        base = speaker_base(getattr(self._ctx, "settings", None))
        if base is None:
            log.warning("alarm_speakers_no_address", alarm_id=alarm_id)
            return
        self.stop_speakers(alarm_id)
        states = getattr(self._ctx, "states", None)
        saved = {}
        for entity_id in speakers:
            level = ((states.get(entity_id) if states is not None else None) or {}).get(
                "attributes", {}).get("volume_level")
            if isinstance(level, (int, float)):
                saved[entity_id] = float(level)
        self._speakers[alarm_id] = (list(speakers), saved)
        url = f"{base}/api/alarms/sounds/{sound}/file"
        top = max(0.1, min(1.0, volume / 100))
        target = {"entity_id": list(speakers)}
        self._service("media_player", "volume_set", data={"volume_level": SPEAKER_START * top},
                      target=target, what="alarm_speaker_volume")
        self._service("media_player", "play_media", target=target, what="alarm_speaker_play",
                      data={"media_content_id": url, "media_content_type": "music"})
        self._service("media_player", "repeat_set", data={"repeat": "one"}, target=target,
                      what="alarm_speaker_repeat")

        async def rise() -> None:
            steps = max(1, rise_seconds // max(1, SPEAKER_STEP_SECONDS))
            for n in range(1, steps + 1):
                await asyncio.sleep(SPEAKER_STEP_SECONDS if rise_seconds else 0)
                if alarm_id not in self._speakers:
                    return
                t = n / steps
                level = round((SPEAKER_START + (1 - SPEAKER_START) * t * t) * top, 3)
                self._service("media_player", "volume_set", data={"volume_level": level},
                              target=target, what="alarm_speaker_volume")

        self._spawn(rise())

    def stop_speakers(self, alarm_id: str) -> None:
        """Silence the speakers an alarm rang on, and put their volume back."""
        held = self._speakers.pop(alarm_id, None)
        if held is None:
            return
        speakers, saved = held
        self._service("media_player", "media_stop", target={"entity_id": speakers},
                      what="alarm_speaker_stop")
        self._service("media_player", "repeat_set", data={"repeat": "off"},
                      target={"entity_id": speakers}, what="alarm_speaker_repeat")
        for entity_id, level in saved.items():
            self._service("media_player", "volume_set", data={"volume_level": level},
                          target={"entity_id": entity_id}, what="alarm_speaker_volume")

    # --- sleep sounds on a speaker ------------------------------------------------

    def sleep_speaker(self, panel_id: str, block: dict) -> None:
        """A screen's sleep sound played on a Home Assistant speaker instead
        (the admin's "Play sleep sounds on", alarms/service.py): on repeat at its
        volume while it plays, stopped when it ends. The tablet stays quiet."""
        held = getattr(self, "_sleeping", None)
        if held is None:
            held = self._sleeping = {}
        speaker = block.get("speaker") if block.get("playing") else None
        was = held.get(panel_id)
        if was and (speaker is None or was[0] != speaker):
            self._service("media_player", "media_stop", target={"entity_id": was[0]},
                          what="sleep_speaker_stop")
            self._service("media_player", "repeat_set", data={"repeat": "off"},
                          target={"entity_id": was[0]}, what="sleep_speaker_repeat")
            held.pop(panel_id, None)
        if speaker is None:
            return
        base = speaker_base(getattr(self._ctx, "settings", None))
        if base is None:
            log.warning("sleep_speaker_no_address", panel=panel_id)
            return
        target = {"entity_id": speaker}
        level = round(max(0.01, min(1.0, int(block.get("volume") or 40) / 100)), 2)
        self._service("media_player", "volume_set", data={"volume_level": level},
                      target=target, what="sleep_speaker_volume")
        if was is None or was[1] != block.get("sound"):
            self._service("media_player", "play_media", target=target, what="sleep_speaker_play",
                          data={"media_content_id": f"{base}{block['url']}",
                                "media_content_type": "music"})
            self._service("media_player", "repeat_set", data={"repeat": "one"}, target=target,
                          what="sleep_speaker_repeat")
        held[panel_id] = (speaker, block.get("sound"))

    # --- the screens ---------------------------------------------------------------

    def wake_screens(self, panels: list[str]) -> None:
        """Light every screen the alarm rings on: the page cannot turn a backlight on.

        Through the screen scheduler first, as the MQTT switch does
        (mqtt/bridge.py): it owns the applied-target cache, and a panel woken
        around it is one the server believes is still asleep. Then power and
        full brightness straight to the agent, in that order, because the
        agent's power-on restores its day level and would overwrite a
        brightness sent before it; a night-dimmed bedroom panel must be
        readable when it is shouting.
        """
        screens = getattr(self._ctx, "screens", None)
        directives = getattr(self._ctx, "directives", None)
        for panel_id in panels:
            if screens is not None and hasattr(screens, "force"):
                try:
                    screens.force(panel_id, "awake", source="alarm")
                except Exception:  # noqa: BLE001 - the directives below still go
                    log.exception("alarm_screen_wake_failed", panel=panel_id)
            if directives is not None:
                directives.screen_power(panel_id, True)
                directives.brightness(panel_id, 100)
                # The tablet reads its config at once: an alarm ringing there puts its
                # media stream to full for the page's ring (the app's MediaVolume).
                directives.send(panel_id, {"type": "agent_config"})

    def rise_screens(self, panels: list[str]) -> list[str]:
        """The screen's own sunrise begins (wake.py ScreenRises): light the
        screens, and say which ones took it.

        A screen that is awake by day is in somebody's hands (an afternoon
        nap's alarm on the kitchen tablet): dropping it to 1 % would be the
        reading lamp again (wake.py), so it is left out of the rise.

        Through the scheduler, then power, as `wake_screens` does and for its
        reasons, but with no level: the rise sets that next (`screens_to`), from
        1 %, and no `agent_config`, since nothing rings yet.
        """
        screens = getattr(self._ctx, "screens", None)
        directives = getattr(self._ctx, "directives", None)
        took: list[str] = []
        for panel_id in panels:
            if self._in_use_by_day(panel_id):
                log.info("alarm_screen_rise_left", panel=panel_id, reason="awake by day")
                continue
            took.append(panel_id)
            if screens is not None and hasattr(screens, "force"):
                try:
                    screens.force(panel_id, "awake", source="alarm")
                except Exception:  # noqa: BLE001 - the power-on below still goes
                    log.exception("alarm_screen_rise_failed", panel=panel_id)
            if directives is not None:
                directives.screen_power(panel_id, True)
        return took

    def _in_use_by_day(self, panel_id: str) -> bool:
        screens = getattr(self._ctx, "screens", None)
        panels = getattr(self._ctx, "panels", None)
        if not (hasattr(screens, "applied") and hasattr(screens, "is_night")) or panels is None:
            return False
        try:
            panel = panels.get(panel_id)
            return (panel is not None and screens.applied(panel_id) == "awake"
                    and not screens.is_night(panel))
        except Exception:  # noqa: BLE001 - not knowing is not "in use"
            log.exception("alarm_screen_rise_check_failed", panel=panel_id)
            return False

    def screens_to(self, panels: list[str], percent: int) -> None:
        """One step of the screens' rise: this brightness, on each."""
        directives = getattr(self._ctx, "directives", None)
        for panel_id in panels if directives is not None else []:
            directives.brightness(panel_id, percent)

    def rise_over(self, panels: list[str]) -> None:
        """A rise that ended before its alarm (skipped, switched off): the
        scheduler says the screen's state again, its level for the hour with it,
        and its idle rule takes the screen back from there."""
        screens = getattr(self._ctx, "screens", None)
        for panel_id in panels:
            if screens is not None and hasattr(screens, "resend"):
                try:
                    screens.resend(panel_id)
                except Exception:  # noqa: BLE001 - the next change of face puts it right
                    log.exception("alarm_screen_rise_over_failed", panel=panel_id)

    def ring_over(self, panels: list[str]) -> None:
        """Snoozed, dismissed or timed out: the tablets give their stream back now,
        not at their next heartbeat."""
        directives = getattr(self._ctx, "directives", None)
        for panel_id in panels if directives is not None else []:
            directives.send(panel_id, {"type": "agent_config"})

    def keep_awake(self, panels: list[str]) -> None:
        """While it rings, a ringing panel counts as in use, so its idle timer
        cannot put it back to sleep under the alarm."""
        screens = getattr(self._ctx, "screens", None)
        if screens is None or not hasattr(screens, "note_activity"):
            return
        for panel_id in panels:
            screens.note_activity(panel_id, source="alarm")

    # --- sensors ---------------------------------------------------------------

    def publish_sensors(self, sensors: dict[tuple[str, str], tuple[str, str | None]]) -> None:
        """`{(kind, owner): (name, iso or None)}`: publish what changed, retire what went."""
        mqtt = getattr(self._ctx, "mqtt", None)
        if mqtt is None or not hasattr(mqtt, "publish_retained"):
            return
        live: set[str] = set()
        for (kind, owner), (name, at_iso) in sensors.items():
            key = f"alarms:{kind}:{owner}"
            live.add(key)
            if self._sent.get(key) == (name, at_iso):
                continue
            self._sent[key] = (name, at_iso)
            mqtt.publish_retained(key, lambda prefix, k=kind, o=owner, n=name, a=at_iso: (
                publish.sensor_messages(prefix, kind=k, owner=o, name=n, at_iso=a,
                                        version=AGENT_VERSION)
            ))
        for gone in set(self._sent) - live:
            del self._sent[gone]
            _, kind, owner = gone.split(":", 2)
            mqtt.retire_retained(gone, lambda prefix, k=kind, o=owner: (
                publish.retire_messages(prefix, kind=k, owner=o)
            ))
