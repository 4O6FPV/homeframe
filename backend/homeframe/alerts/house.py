"""Home Assistant's two screen contracts, as the panels receive them.

Phase 2 of the screens plan gave Home Assistant exactly three ways to tell
anyone anything (packages/screens_contracts.yaml): `script.house_alert`,
`script.display` and `script.notify_house`. The first two fire events; this
module is the panel half of both.

- `house_alert` — something needs attention, raised and cleared by `key`. Held
  here and merged into the same alert list the panels already show (the
  rule-engine alerts), so a washer that is done reads on the kitchen panel the
  way it reads on the TV, and clears from both when HA clears the key. A
  `seconds` limit expires it on its own.
- `display_request` — put a camera on the screens in some rooms (or all), or
  take it down. A popup, not an alert: nothing to dismiss, nothing to count.
  A photo sent from a phone comes through `display` too, as `what: "photo"`
  (pictures/send.py).

Rooms are matched against each panel's `room_id`; `all` is every panel.

An alert can also be raised *here* (`raise_alert`), by a rule this server runs
(rules/camera.py, rules/outputs.py): the same alert, held and routed the same
way, and its TV chip sent straight to the TVs instead of through Home
Assistant. Such an alert is this server's own, so dismissing it does not ask
Home Assistant to clear a key it never raised.

A `house_alert` may carry one **action button** (`action_label`,
`action_script`, `action_data`, `action_confirm`): a Home Assistant script the
screens offer under the alert ("Warm up the car"). Tapped on a wall (`POST
/api/alerts/house/{key}/action`) or chosen on a TV (tv/alert_actions.py), it
runs here (`run_action`), not on the screen — the screen only names the alert —
and then the alert is cleared exactly as Dismiss clears it, and Home Assistant
hears `homeframe_alert_action` {key, script, by}.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.service import NotPermitted

log = get_logger(__name__)

# What Home Assistant hears when an alert is dismissed on a screen.
DISMISSED_EVENT = "homeframe_alert_dismissed"
# ...and when an alert's action button was used.
ACTION_EVENT = "homeframe_alert_action"

# An alert's action is a script and nothing else: no other service, no template.
_SCRIPT_RE = re.compile(r"^script\.[a-z0-9_]+$")
_ACTION_LABEL_MAX = 40
_ACTION_DATA_MAX = 2048
# A second tap this soon after an action ran is the same tap, not a second run.
ACTION_REPEAT_SECONDS = 30.0
# The alerts a page rings for by itself (frontend core/chime.js): a kitchen
# timer's chime and the doorbell's ding-dong.
CHIME_KINDS = frozenset({"timer", "doorbell"})


class HouseActionError(Exception):
    """An alert's action could not be run: `status` is the HTTP answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message

# house_alert speaks four levels; the panels' alert area knows three.
_SEVERITY = {"info": "info", "warn": "warning", "alert": "critical", "critical": "critical"}


@dataclass
class HouseAlert:
    key: str
    title: str
    message: str
    severity: str
    kind: str
    camera: str
    rooms: str
    since: float
    expires: float | None
    # Raised by this server rather than by Home Assistant (`raise_alert`).
    local: bool = False
    # Its action button (empty script: none). See `_action`.
    action_label: str = ""
    action_script: str = ""
    action_data: dict[str, Any] | None = None
    action_confirm: bool = True
    # Alerts raised together for one thing (a doorbell's camera card and its
    # words-only card for a Guest screen): dismissed on one screen, all go.
    group: str = ""

    @property
    def has_action(self) -> bool:
        return bool(self.action_script)

    def tv_action(self) -> dict[str, Any] | None:
        """The action as a TV chip's button (the `show_alert` `actions` shape).

        `house_action` makes the server run it as the walls' button does
        (tv/alert_actions.py → `run_action`); the service and data are what a
        TV with no server to ask calls Home Assistant with directly."""
        if not self.has_action:
            return None
        return {
            "label": self.action_label,
            "service": self.action_script,
            "data": dict(self.action_data or {}),
            # The chip says "<label>…" until the server clears the alert (it
            # does once the script ran), or says it didn't work.
            "resolves": True,
            "house_action": True,
        }

    def to_wire(self, now: float) -> dict[str, Any]:
        return {
            "rule_id": f"house:{self.key}",
            "entity_id": "",
            "text": self.title + (f" — {self.message}" if self.message else ""),
            "name": self.title,
            "severity": _SEVERITY.get(self.severity, "info"),
            "seconds": max(0, int(now - self.since)),
            "kind": self.kind,
            "camera": self.camera or None,
            "key": self.key,
            # Which rooms' screens it is for (empty: every screen). HA's
            # `rooms:` was stored and never routed on, so a kitchen alert
            # reached the bedroom wall; the panel now holds it to its room.
            "rooms": [r for r in self.rooms.split(",") if r and r != "all"],
            # Its action button, if HA gave it one (tapped: POST .../action).
            "action": {
                "label": self.action_label,
                "script": self.action_script,
                "confirm": self.action_confirm,
            } if self.has_action else None,
        }


def _action(data: dict[str, Any]) -> dict[str, Any]:
    """The event's action fields, or none at all: a script id that is not
    `script.<name>`, or data that is not a small object, is no button."""
    script = str(data.get("action_script") or "").strip()
    if not _SCRIPT_RE.match(script):
        if script:
            log.warning("house_alert_action_ignored", script=script[:80], why="not a script id")
        return {}
    variables = data.get("action_data")
    if variables is None:
        variables = {}
    if not isinstance(variables, dict):
        log.warning("house_alert_action_ignored", script=script, why="action_data not an object")
        return {}
    try:
        size = len(json.dumps(variables))
    except (TypeError, ValueError):
        size = _ACTION_DATA_MAX + 1
    if size > _ACTION_DATA_MAX:
        log.warning("house_alert_action_ignored", script=script, why="action_data too large")
        return {}
    label = str(data.get("action_label") or "").strip()[:_ACTION_LABEL_MAX] or "Do it"
    confirm = data.get("action_confirm")
    return {
        "action_label": label,
        "action_script": script,
        "action_data": variables,
        "action_confirm": True if confirm is None else _truthy(confirm),
    }


def _rooms(value: Any) -> set[str]:
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value]
    else:
        items = [part.strip() for part in str(value or "all").split(",")]
    return {item.lower() for item in items if item} or {"all"}


class HouseContracts:
    def __init__(self, ctx, *, clock: Callable[[], float] = time.time) -> None:
        self._ctx = ctx
        self._clock = clock
        self.alerts: dict[str, HouseAlert] = {}
        self._keys: list[int] = []
        self._expiry: asyncio.Task | None = None
        # How a TV chip leaves this server: the TV hub's broadcast, by room.
        # Swappable for the tests; None sends nothing.
        self.tv_send: Callable[[dict[str, Any], list[str] | None], Any] | None = _hub_broadcast
        self._tv_tasks: set[asyncio.Task] = set()
        # Keys whose action ran (or is running), and when: a repeat tap is not a
        # second run (`ACTION_REPEAT_SECONDS`).
        self._actioned: dict[str, float] = {}
        # When a camera was last put on the screens (`display`): the doorbell
        # moment leaves a press to the house's own automation that did so.
        self.camera_shown_at = 0.0
        #: Which camera that was (moments/doorbell.py reads both).
        self.camera_shown = ""
        # What the show said with it (its title and message), for the doorbell
        # moment: a doorbell with no camera knows its own show by its words.
        self.camera_shown_words = ""

    # --- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        # `homeframe_alert` and `homeframe_display` are the names to use; the old
        # `house_alert` and `display_request` keep working for the automations that
        # fire them.
        for event_type, handler in (
            ("homeframe_alert", self.on_house_alert),
            ("homeframe_display", self.on_display_request),
            ("house_alert", self.on_house_alert),
            ("display_request", self.on_display_request),
        ):
            self._keys.append(await self._ctx.ha.subscribe(handler, event_type=event_type))
        self._expiry = asyncio.get_running_loop().create_task(self._expire_loop())

    async def stop(self) -> None:
        for key in self._keys:
            try:
                await self._ctx.ha.unsubscribe(key)
            except Exception as exc:  # noqa: BLE001 - shutting down; say so and go on
                log.debug("house_contracts_unsubscribe_failed", error=str(exc))
        self._keys.clear()
        if self._expiry is not None:
            self._expiry.cancel()

    # --- house_alert ----------------------------------------------------------

    def on_house_alert(self, event: dict[str, Any]) -> None:
        data = event.get("data") or {}
        key = str(data.get("key") or "").strip()[:120]
        if not key:
            return
        if _truthy(data.get("clear")):
            if self.alerts.pop(key, None) is not None:
                log.info("house_alert_cleared", key=key)
                self._push()
            return
        fresh = key not in self.alerts
        alert = self._hold(key, data, local=False)
        if fresh:
            self._duck_speakers(alert)
        # Raised again: a new alert, whose button may be pressed again.
        self._actioned.pop(key, None)
        log.info("house_alert_raised", key=key, severity=data.get("severity"),
                 action=alert.action_script or None)
        self._push()
        if alert.has_action:
            self._offer_action_to_tvs(alert)

    def raise_alert(
        self,
        *,
        key: str,
        title: str,
        message: str = "",
        kind: str = "info",
        camera: str = "",
        rooms: list[str] | tuple[str, ...] = ("all",),
        seconds: int = 0,
        severity: str = "info",
        tvs: bool = True,
        group: str = "",
    ) -> HouseAlert:
        """An alert from this server: the walls through the alert list, as a
        Home Assistant one would be, and the TVs of those rooms as a chip —
        what `script.house_alert` does, minus the phones (an `info` alert
        never reaches them there either)."""
        data = {"title": title, "message": message, "kind": kind, "camera": camera,
                "rooms": list(rooms) or ["all"], "seconds": seconds, "severity": severity}
        fresh = key.strip()[:120] not in self.alerts
        alert = self._hold(key.strip()[:120], data, local=True)
        alert.group = group[:120]
        if fresh:
            self._duck_speakers(alert)
        log.info("house_alert_raised_here", key=alert.key, rooms=alert.rooms, kind=alert.kind)
        self._push()
        if not tvs:
            return alert
        self.send_tvs(
            {"action": "show_alert", "data": {
                "key": alert.key, "kind": alert.kind, "title": alert.title,
                "message": alert.message, "camera": alert.camera, "seconds": seconds,
                "actions": [],
            }},
            None if alert.rooms == "all" else alert.rooms.split(","),
        )
        return alert

    def _duck_speakers(self, alert: HouseAlert) -> None:
        """A kitchen timer or the doorbell is about to chime on the pages that
        show this alert (frontend core/chime.js): a tablet used as a speaker
        (#85) dips its music for it. The page cannot tell the app, so the
        server does, as it does for a message's chime (messages/chime.py).
        Once per alert: a re-raise does not chime, so it does not dip."""
        if alert.kind not in CHIME_KINDS:
            return
        from homeframe.messages.chime import SPEAKER_DUCK_SECONDS

        rooms = {r for r in alert.rooms.split(",") if r}
        try:
            panels = list(self._ctx.panels.list())
        except Exception:  # noqa: BLE001 - no dip, never a lost alert
            return
        for panel in panels:
            speaker = getattr(panel, "tablet_speaker", None)
            if not (getattr(speaker, "enabled", False) and getattr(speaker, "duck", True)):
                continue
            if "all" not in rooms and (getattr(panel, "room_id", None) or "").lower() not in rooms:
                continue
            self._ctx.directives.send(
                panel.id, {"type": "speaker_duck", "seconds": SPEAKER_DUCK_SECONDS}
            )

    def _hold(self, key: str, data: dict[str, Any], *, local: bool) -> HouseAlert:
        now = self._clock()
        seconds = _int(data.get("seconds"))
        previous = self.alerts.get(key)
        self.alerts[key] = HouseAlert(
            key=key,
            title=str(data.get("title") or key)[:200],
            message=str(data.get("message") or "")[:500],
            severity=str(data.get("severity") or "info"),
            kind=str(data.get("kind") or "info")[:32],
            camera=str(data.get("camera") or "")[:64],
            rooms=",".join(sorted(_rooms(data.get("rooms")))),
            # A re-raise keeps its age: "open for 20 minutes" survives a repeat.
            since=previous.since if previous else now,
            expires=now + seconds if seconds > 0 else None,
            local=local,
            **_action(data),
        )
        return self.alerts[key]

    def tv_actions_for(self, key: str, actions: Any) -> list[Any]:
        """A `show_alert`'s buttons, with alert `key`'s action added when it has
        one (Home Assistant's chip, tv/server.py, does not know it)."""
        listed = list(actions) if isinstance(actions, list) else []
        alert = self.alerts.get(key)
        button = alert.tv_action() if alert is not None else None
        if button is None or any(isinstance(a, dict) and a.get("house_action") for a in listed):
            return listed
        return [button, *listed]

    def _offer_action_to_tvs(self, alert: HouseAlert) -> None:
        """Home Assistant's chip reached a TV before its alert reached here: send
        those TVs the chip again, now with its button."""
        try:
            from homeframe.tv.pubsub import hub
        except Exception:  # noqa: BLE001 - no TV runtime on this server
            return
        for tv_id, held in list(hub.chips.items()):
            chip = held.get(alert.key)
            if chip is None:
                continue
            actions = self.tv_actions_for(alert.key, chip.get("actions"))
            if actions != (chip.get("actions") or []):
                message = {"action": "show_alert", "data": {**chip, "actions": actions}}
                self.send_tvs(message, [tv_id])

    async def run_action(self, key: str, *, caller: str) -> dict[str, Any]:
        """Run alert `key`'s action button, then clear it as Dismiss does.

        Raises HouseActionError: 404 no such alert, 409 no action, 502 Home
        Assistant did not run it (the alert stays up). A repeat within
        ACTION_REPEAT_SECONDS of a run answers `already` and runs nothing."""
        now = self._clock()
        self._actioned = {
            k: t for k, t in self._actioned.items() if now - t < ACTION_REPEAT_SECONDS
        }
        if key in self._actioned:
            log.info("house_alert_action_repeat", key=key, caller=caller)
            return {"ok": True, "already": True}
        alert = self.alerts.get(key)
        if alert is None:
            raise HouseActionError(404, "No such alert")
        if not alert.has_action:
            raise HouseActionError(409, "That alert has no action")
        services = getattr(self._ctx, "services", None)
        if services is None:
            raise HouseActionError(502, "Home Assistant is not connected")
        # Held before the call, so a second tap while HA answers is a repeat too.
        self._actioned[key] = now
        try:
            result = await services.call(
                "script", "turn_on",
                service_data={"entity_id": alert.action_script,
                              "variables": dict(alert.action_data or {})},
                caller=caller,
            )
            error = None if result.ok else (result.error or "Home Assistant said no")
        except NotPermitted as exc:
            # The screen's profile said no (docs/PERMISSIONS.md): its own calm words.
            self._actioned.pop(key, None)
            raise HouseActionError(403, exc.message) from None
        except Exception as exc:  # noqa: BLE001 - refused before HA (limiter, validation)
            error = str(exc) or "Refused"
        if error is not None:
            self._actioned.pop(key, None)
            log.warning("house_alert_action_failed", key=key, script=alert.action_script,
                        caller=caller, error=error)
            raise HouseActionError(502, f"Home Assistant did not run {alert.action_label}: {error}")
        log.info("house_alert_action", key=key, script=alert.action_script, caller=caller)
        await self.dismiss(key, caller=caller)
        ha = getattr(self._ctx, "ha", None)
        if ha is not None and getattr(ha, "is_connected", False):
            try:
                await ha.send_command("fire_event", event_type=ACTION_EVENT, event_data={
                    "key": key, "script": alert.action_script, "by": caller})
            except Exception as exc:  # noqa: BLE001 - the script ran; the event is a courtesy
                log.info("house_alert_action_event_not_sent", key=key, error=str(exc))
        return {"ok": True, "already": False}

    async def dismiss(self, key: str, *, caller: str) -> bool:
        """Somebody dismissed it on a screen: clear it everywhere.

        Dropped here first, so the glass does not wait on Home Assistant, and
        dropped even when HA cannot be reached: the person in front of the
        panel has seen it. Then the TVs are told, and Home Assistant hears
        `homeframe_alert_dismissed` {key, by} — the Homeframe integration
        takes the phone notification its `homeframe.alert` sent for the key off
        the phones, and a house's automation can do more. A house that raises
        alerts with its own script can have that script called with `clear`
        too (the `alert_dismissed` hook, ha/hooks.py).
        """
        alert = self.alerts.pop(key, None)
        if alert is None:
            return False
        log.info("house_alert_dismissed", key=key, caller=caller)
        siblings = [k for k, a in self.alerts.items() if alert.group and a.group == alert.group]
        for sibling in siblings:
            self.alerts.pop(sibling, None)
        self._push()
        for gone in (key, *siblings):
            self.send_tvs({"action": "clear_alert", "data": {"key": gone}}, None)
        if alert.local:
            # Ours: Home Assistant never heard of it.
            return True
        ha = getattr(self._ctx, "ha", None)
        if ha is not None and getattr(ha, "is_connected", False):
            try:
                await ha.send_command(
                    "fire_event", event_type=DISMISSED_EVENT, event_data={"key": key, "by": caller}
                )
            except Exception as exc:  # noqa: BLE001 - the screens have cleared it already
                log.info("house_alert_dismiss_event_not_sent", key=key, error=str(exc))
        hooks = getattr(self._ctx, "ha_hooks", None)
        script = hooks.script("alert_dismissed") if hooks is not None else ""
        services = getattr(self._ctx, "services", None)
        if script and services is not None:
            result = await services.call(
                "script", script.removeprefix("script."),
                service_data={"key": key, "clear": True}, caller=caller,
            )
            if not result.ok:
                log.warning("house_alert_dismiss_not_sent", key=key, error=result.error)
        return True

    def send_tvs(self, message: dict[str, Any], rooms: list[str] | None) -> None:
        """A bridge command to the TVs in `rooms` (None: every TV), in a task."""
        send = self.tv_send
        if send is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a synchronous test): nothing could be sent anyway
        task = loop.create_task(_guarded_tv_send(send, message, rooms))
        self._tv_tasks.add(task)
        task.add_done_callback(self._tv_tasks.discard)

    def wire(self) -> list[dict[str, Any]]:
        now = self._clock()
        return [alert.to_wire(now) for alert in self.alerts.values()]

    def _push(self) -> None:
        watcher = getattr(self._ctx, "alert_watcher", None)
        if watcher is not None:
            watcher.push()

    async def _expire_loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            self.expire()

    def expire(self) -> None:
        now = self._clock()
        gone = [k for k, a in self.alerts.items() if a.expires is not None and a.expires <= now]
        for key in gone:
            del self.alerts[key]
        if gone:
            log.info("house_alert_expired", keys=gone)
            self._push()

    # --- display_request ------------------------------------------------------

    def on_display_request(self, event: dict[str, Any]) -> None:
        self.display(event.get("data") or {})

    def display(self, data: dict[str, Any]) -> list[str]:
        """Put a camera or a message on the panels in some rooms, or take it
        down — `display_request` from Home Assistant, and the voice brain's
        bridge commands (homeframe/tv), share it. Returns the panels reached."""
        what = str(data.get("what") or "")
        # `screens` names panels by id (the Home Assistant integration's
        # screen picker); with screens and no rooms, only those screens.
        screens = {s.lower() for s in _ids(data.get("screens"))}
        rooms = _rooms(data.get("rooms")) if data.get("rooms") or not screens else set()
        panels = [
            panel for panel in self._ctx.panels.list()
            if "all" in rooms or (panel.room_id or "").lower() in rooms
            or panel.id.lower() in screens
        ]
        seconds = _int(data.get("seconds")) or 60
        camera = str(data.get("camera") or "")[:64]
        text = " — ".join(
            p for p in (str(data.get("title") or ""), str(data.get("message") or "")) if p
        )[:300]
        if what == "camera" and camera:
            self.camera_shown_at = self._clock()
            self.camera_shown = camera
            self.camera_shown_words = text
        for panel in panels:
            if what == "camera" and camera:
                self._ctx.directives.popup(
                    panel.id,
                    {"type": "camera", "config": {"camera": camera, "live": True}},
                    duration=float(seconds),
                    dismiss_on="tap",
                    label=text or None,
                )
            elif what == "message":
                # With `seconds` a wall holds it as a card for that long (an
                # announcement); a bare toast is a passing line (pages/window.js).
                self._ctx.directives.send(panel.id, {
                    "type": "toast",
                    "title": str(data.get("title") or "")[:60],
                    "message": str(data.get("message") or "")[:300] or text,
                    "seconds": seconds,
                    "tone": "info",
                })
            elif what == "photo" and data.get("image"):
                # A photo sent from a phone (pictures/send.py): the attention
                # card with the picture, for `seconds`, dismissible there.
                self._ctx.directives.send(panel.id, {
                    "type": "photo",
                    "image": str(data.get("image"))[:300],
                    "title": str(data.get("title") or "")[:60],
                    "message": str(data.get("message") or "")[:300],
                    "seconds": seconds,
                })
            elif what == "page" and data.get("page"):
                # A page of the screen's own board, the way a rule's
                # `switch_page` action sends it (rules/engine.py).
                self._ctx.directives.send(panel.id, {
                    "type": "switch_page", "page_id": str(data.get("page"))[:64],
                })
            elif what == "clear":
                self._ctx.directives.send(panel.id, {"type": "dismiss_overlay"})
        log.info("display_request", what=what, rooms=sorted(rooms), panels=[p.id for p in panels])
        return [p.id for p in panels]


async def _hub_broadcast(message: dict[str, Any], rooms: list[str] | None) -> Any:
    import uuid

    from homeframe.tv.pubsub import hub

    return await hub.broadcast({"type": "command", "id": uuid.uuid4().hex[:12], **message}, rooms)


async def _guarded_tv_send(
    send: Callable[..., Any], message: dict[str, Any], rooms: list[str] | None
) -> None:
    try:
        await send(message, rooms)
    except Exception:  # noqa: BLE001 - a TV that cannot be told is a TV, not the walls
        log.exception("house_alert_tv_send_failed", action=message.get("action"))


def _ids(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v]
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "yes", "on")


def _int(value: Any) -> int:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0
