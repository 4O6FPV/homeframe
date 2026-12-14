"""The camera rule — someone at an outdoor camera, shown where people are.

A household's most-asked reaction, and the one that used to need a page of
Home Assistant YAML: when a person (or a parcel) turns up at the door, put the
camera on the screens of the rooms somebody is in, and nowhere else. The hard
part is not the showing; it is not showing the dog, the patio chair, the
neighbor on the pavement or the people who live here. So the rule is a row of
gates, cheapest first, each a setting on the rule (`models/rules.py`
`CameraWatch`) and none naming a house:

1. **Frigate says so.** A `new` or `update` on `<frigate>/events` for one of
   the rule's cameras and labels, that Frigate has confirmed (not
   `false_positive`), that is moving (not `stationary`), inside a zone when the
   rule asks, and with `top_score` at least `min_score`. Frigate publishes many
   of these a second; failing here is silent.
2. **Not paused** (the rule's `pause_while` entity — a guest mode), not inside
   its quiet hours, **once per Frigate object**, and not within the rule's
   cooldown of its last run. A run starts here: the object is remembered
   before it is checked, so Frigate's stream of updates for the same object
   cannot start a second check.
3. **Somebody to show it to.** Nobody, while every household person is
   known to be out (a pet sets off a room's radar). Else the rooms whose
   occupancy sensors say someone is there (the room's `occupancy_sources`, as
   the rule engine reads them)
   *and* that have a screen on: a TV whose set is on (tv/screen_watch.py,
   else its app's own "awake"), or a wall connected to this server. No such
   room and no extra to run: stop.
4. **Checked** (`verify`): `off` trusts the gates above; `frigate` wants a
   stricter score, or — for a person — a paired camera seeing a person too;
   `ai` asks a vision model through Home Assistant (LLM Vision's
   `image_analyzer`, the provider the rule names) for a YES or NO over every
   paired camera's frame, and falls back to `frigate` when it does not answer.
5. **Not somebody who lives here.** A person whose face Frigate put a
   household member's name to (`Person.frigate_face`, matched as rules/
   looking.py matches it) on this object, or on a paired camera within
   `face_window_seconds`: no popup and no announcement.
6. **Shown.** One house alert of kind `camera` (alerts/house.py
   `raise_alert`: the walls' alert list and the TVs' chip, for `seconds`),
   keyed `camera-<shown camera>`, for the rooms from 3 — the alert Home
   Assistant's `script.house_alert` used to raise. The camera itself opens on
   the walls of those rooms with `popup_on_walls`, or only on the walls of the
   rooms listed in `popup_walls` (the kitchen's, not the bedroom's at night).
   Then the extras the rule turned on: a spoken announcement through a script,
   and a phone push.

**Paired cameras.** Two cameras can watch one place (the door from the side,
the door from the front). `show_instead` maps a camera to the one the screens
show; every camera showing the same one is a group, checked together.

Every decision from gate 2 on is kept with its reason in the engine's history
(rules/history.py) — the admin's way of answering "why didn't it show?".

Frigate's messages arrive on the server's one broker connection (the bridge's
listener, beside who's-looking's), never a second client.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeframe.core.logging import get_logger
from homeframe.frigate.config import camera_label
from homeframe.frigate.faces import FaceSighting
from homeframe.frigate.faces import parse as parse_face
from homeframe.models.rules import ContextRule
from homeframe.tv.screen_watch import screen_on as tv_screen_on

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

LISTENER_KEY = "frigate-camera-rules"
# A paired camera "sees a person" for this long after Frigate last said so.
PAIRED_SECONDS = 30.0
# Frigate publishes a face update after every attempt, matched or not; only a
# score at Frigate's own default recognition threshold counts as a name here.
# (An event's `sub_label` is set only past that threshold already.)
FACE_UPDATE_MIN_SCORE = 0.9
# How long the vision model has to answer before the fallback decides.
AI_TIMEOUT_SECONDS = 20.0
# Objects remembered per rule, for "once per object".
REMEMBERED = 500


def household_entities(ctx: AppContext) -> list[str]:
    """The household's `person.*` entities: the people the admin keeps."""
    people = getattr(ctx, "people", None)
    return [p.entity_id for p in people.list() if p.entity_id] if people else []


def house_empty(ctx: AppContext) -> bool | None:
    """Whether the house is empty, three-valued: True when every household
    person is known to be out, False when one is known to be home, None
    when that cannot be said (no people kept, or one is unknown and nobody
    is known home). Gate 3 here, and the tablet camera's "only when nobody
    is home" (panels/tablet_presence.py), read it; None is never "empty"."""
    entities = household_entities(ctx)
    if not entities:
        return None
    unknown = False
    for entity_id in entities:
        state = ctx.states.get(entity_id)
        value = state.get("state") if state else None
        if value == "home":
            return False
        if value in (None, "", "unknown", "unavailable"):
            unknown = True
    return None if unknown else True


@dataclass(frozen=True)
class Sighting:
    """One object, as Frigate's `events` message describes it (`after`)."""

    kind: str
    event_id: str
    camera: str
    label: str
    score: float
    zones: tuple[str, ...] = ()
    false_positive: bool = False
    stationary: bool = False
    # A recognized face's name, when Frigate has one (the sub label).
    face: str | None = None


@dataclass
class Target:
    """A room to show it in, and the screens there that are on."""

    room_id: str
    name: str
    tvs: list[str] = field(default_factory=list)
    walls: list[str] = field(default_factory=list)


def parse_event(payload: str | bytes) -> Sighting | None:
    """A Frigate `events` message, any label; None when it is not one."""
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    after = data.get("after")
    if not isinstance(after, dict):
        return None
    event_id, camera, label = after.get("id"), after.get("camera"), after.get("label")
    if not all(isinstance(v, str) and v for v in (event_id, camera, label)):
        return None
    try:
        score = float(after.get("top_score") or after.get("score") or 0)
    except (TypeError, ValueError):
        score = 0.0
    zones = after.get("current_zones") or []
    sub_label = after.get("sub_label")
    if isinstance(sub_label, (list, tuple)):
        sub_label = sub_label[0] if sub_label else None
    face = sub_label.strip() if isinstance(sub_label, str) and sub_label.strip() else None
    return Sighting(
        kind=str(data.get("type") or ""),
        event_id=event_id,
        camera=camera,
        label=label,
        score=score,
        zones=tuple(z for z in zones if isinstance(z, str)) if isinstance(zones, list) else (),
        false_positive=bool(after.get("false_positive")),
        stationary=bool(after.get("stationary")),
        face=face,
    )


def frigate_gate(rule: ContextRule, sighting: Sighting) -> str | None:
    """Gate 1: why Frigate's message is not one for this rule; None when it is."""
    watch = rule.camera
    if watch is None:
        return "not a camera rule"
    if sighting.kind not in ("new", "update"):
        return "the object is gone"
    if sighting.camera not in watch.cameras:
        return "not one of its cameras"
    if sighting.label not in watch.labels:
        return f"a {sighting.label}, not what it watches for"
    if sighting.false_positive:
        return "Frigate has not confirmed it"
    if sighting.stationary:
        return "it is not moving"
    if watch.require_zone and not sighting.zones:
        return "outside every zone"
    if sighting.score < watch.min_score:
        return f"Frigate is only {sighting.score:.2f} sure"
    return None


def _tv_rows() -> list[dict[str, Any]]:
    """Every TV as (id, room, on?), from the TV store and its watchers."""
    from homeframe.tv import screen_watch
    from homeframe.tv import store as db
    from homeframe.tv.pubsub import hub

    rows = []
    for row in db.q("select id, room, state from tvs"):
        try:
            state = json.loads(row.get("state") or "{}")
        except ValueError:
            state = {}
        on = tv_screen_on(row["id"], state if isinstance(state, dict) else {},
                          watched=screen_watch.current, online=hub.online(row["id"]))
        rows.append({"id": row["id"], "room": row["room"], "on": on})
    return rows


def clock_text(moment: datetime) -> str:
    """"4:05 PM" — what the alert's line says."""
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def headline(label: str, place: str) -> str:
    if label == "person":
        return f"Someone at the {place}"
    if label == "package":
        return f"A package at the {place}"
    return f"A {label.replace('_', ' ')} at the {place}"


def ai_question(label: str) -> str:
    if label == "person":
        return ("Is there a real human person visible in any of these images? Dogs and other "
                "animals, chairs, statues, shadows and reflections are not people. "
                "Answer ONLY YES or NO.")
    if label == "package":
        return ("Is there a package or parcel on the ground in any of these images? "
                "Answer ONLY YES or NO.")
    return (f"Is there a {label.replace('_', ' ')} visible in any of these images? "
            "Answer ONLY YES or NO.")


class CameraRules:
    def __init__(
        self,
        ctx: AppContext,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
        tvs: Callable[[], list[dict[str, Any]]] = _tv_rows,
    ) -> None:
        self._ctx = ctx
        self._clock = clock
        self._now = now or (lambda: datetime.now().astimezone())
        self._tvs = tvs
        self._prefix = "frigate"
        self._rules: list[ContextRule] = []
        # rule id -> the objects it has started a run for (once per object).
        self._handled: dict[str, OrderedDict[str, None]] = {}
        # (rule id, object, reason) already written to the history, so a
        # held-back object's stream of updates is one line, not hundreds.
        self._noted: OrderedDict[tuple[str, str, str], None] = OrderedDict()
        # rule id -> when its last run started (the cooldown).
        self._last_run: dict[str, float] = {}
        # Rules with a run in flight: one at a time, the rest dropped.
        self._running: set[str] = set()
        # camera -> {object id: last seen} for people Frigate is tracking now.
        self._people: dict[str, dict[str, float]] = {}
        # camera -> (household member's name, when) of its last known face.
        self._faces: dict[str, tuple[str, float]] = {}
        self._tasks: set[asyncio.Task] = set()
        # Whether Frigate's events reach the rules at all: only once the broker
        # connection exists (core/context.py start_mqtt). Without one the rules
        # were silently never wired while their Test still passed.
        self._attached = False

    # --- wiring -----------------------------------------------------------

    def set_rules(self, rules: list[ContextRule]) -> None:
        self._rules = [
            rule for rule in rules
            if rule.enabled and rule.trigger.type == "frigate" and rule.camera is not None
        ]
        kept = {rule.id for rule in self._rules}
        for rule_id in [r for r in self._handled if r not in kept]:
            self._handled.pop(rule_id, None)

    def attach(self, bridge: Any, prefix: str = "frigate") -> None:
        """Hear Frigate on the bridge's broker connection, beside who's-looking."""
        self._prefix = prefix or "frigate"
        self._attached = True
        bridge.listen(
            LISTENER_KEY,
            [f"{self._prefix}/events", f"{self._prefix}/tracked_object_update"],
            self.on_message,
        )

    @property
    def history(self):
        return self._ctx.engine.history

    def on_message(self, topic: str, payload: str) -> None:
        """The bridge's callback, on the event loop: note, gate, run in a task."""
        face = parse_face(topic, payload, self._prefix)
        if face is not None:
            self._note_face(face)
        if topic != f"{self._prefix}/events" or not self._rules:
            return
        sighting = parse_event(payload)
        if sighting is None:
            return
        self._note_person(sighting)
        for rule in self._rules:
            if frigate_gate(rule, sighting) is None and self.claim(rule, sighting):
                self._spawn(self.run(rule, sighting), rule.id)

    def _spawn(self, coro: Any, rule_id: str) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            self._running.discard(rule_id)
            return

        async def guarded() -> None:
            try:
                await coro
            except Exception:  # noqa: BLE001 - a fire-and-forget task's raise is otherwise lost
                log.exception("camera_rule_failed", rule_id=rule_id)
            finally:
                self._running.discard(rule_id)

        task = loop.create_task(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- what Frigate is seeing, remembered -------------------------------

    def _note_face(self, face: FaceSighting) -> None:
        if face.source == "tracked_object_update" and face.score < FACE_UPDATE_MIN_SCORE:
            return
        known = self.household_name(face.name)
        if known:
            self._faces[face.camera] = (known, self._clock())

    def _note_person(self, sighting: Sighting) -> None:
        if sighting.label != "person":
            return
        live = self._people.setdefault(sighting.camera, {})
        now = self._clock()
        if sighting.kind == "end" or sighting.false_positive:
            live.pop(sighting.event_id, None)
        else:
            live[sighting.event_id] = now
        # An `end` that never arrived (a broker restart) must not hold an
        # object forever; long past `PAIRED_SECONDS` it means nothing anyway.
        for event_id in [e for e, seen in live.items() if now - seen > 10 * PAIRED_SECONDS]:
            live.pop(event_id, None)
        if sighting.face:
            known = self.household_name(sighting.face)
            if known:
                self._faces[sighting.camera] = (known, self._clock())

    def household_name(self, face: str) -> str | None:
        """The household member a Frigate face name is, by name; else None."""
        looking = getattr(self._ctx, "looking", None)
        if looking is None:
            return None
        match = looking.person_for(face)
        return match[2] if match else None

    def paired_sees_person(self, rule: ContextRule, camera: str) -> bool:
        """A camera paired with `camera` is tracking a person right now."""
        now = self._clock()
        for other in rule.camera.group(camera):
            if other == camera:
                continue
            if any(now - seen <= PAIRED_SECONDS for seen in self._people.get(other, {}).values()):
                return True
        return False

    def known_face(self, rule: ContextRule, sighting: Sighting) -> str | None:
        """Gate 5: the household member this person is, if Frigate knows."""
        if sighting.face:
            known = self.household_name(sighting.face)
            if known:
                return known
        now = self._clock()
        window = rule.camera.face_window_seconds
        for camera in rule.camera.group(sighting.camera):
            seen = self._faces.get(camera)
            if seen is not None and now - seen[1] <= window:
                return seen[0]
        return None

    # --- gate 2 -------------------------------------------------------------

    def claim(self, rule: ContextRule, sighting: Sighting) -> bool:
        """Gate 2, synchronously: whether this object starts a run of `rule`."""
        handled = self._handled.setdefault(rule.id, OrderedDict())
        if sighting.event_id in handled or rule.id in self._running:
            return False
        watch = rule.camera
        if watch.pause_while:
            state = self._ctx.states.get(watch.pause_while)
            if state is not None and str(state.get("state")) == watch.pause_state:
                self._skip_once(rule, sighting, f"paused while {watch.pause_while} is "
                                                f"{watch.pause_state}")
                return False
        if rule.quiet_hours is not None and not rule.quiet_hours.override and (
            rule.quiet_hours.contains(self._now().time())
        ):
            self._skip_once(rule, sighting, "quiet hours")
            return False
        now = self._clock()
        last = self._last_run.get(rule.id)
        if last is not None and rule.cooldown and now - last < rule.cooldown:
            self._skip_once(rule, sighting, "it ran moments ago (cooldown)")
            return False
        handled[sighting.event_id] = None
        while len(handled) > REMEMBERED:
            handled.popitem(last=False)
        self._last_run[rule.id] = now
        self._running.add(rule.id)
        return True

    def _skip_once(self, rule: ContextRule, sighting: Sighting, reason: str) -> None:
        key = (rule.id, sighting.event_id, reason)
        if key in self._noted:
            return
        self._noted[key] = None
        while len(self._noted) > REMEMBERED:
            self._noted.popitem(last=False)
        self._skip(rule, sighting, reason)

    def _skip(self, rule: ContextRule, sighting: Sighting, reason: str) -> None:
        self._ctx.engine.suppressed_count += 1
        self.history.record(rule.id, "skipped", reason, **self._detail(sighting))
        log.info("camera_rule_skipped", rule_id=rule.id, camera=sighting.camera,
                 label=sighting.label, event_id=sighting.event_id, reason=reason)

    @staticmethod
    def _detail(sighting: Sighting) -> dict[str, Any]:
        return {"camera": sighting.camera, "label": sighting.label,
                "score": round(sighting.score, 2), "event_id": sighting.event_id}

    # --- gate 3 -------------------------------------------------------------

    def nobody_home(self) -> bool:
        """Every household person is known to be out (`house_empty`). One
        unknown, or no people kept, is not "nobody": the rooms' sensors
        decide as before."""
        return house_empty(self._ctx) is True

    def nobody_reason(self) -> str:
        return "nobody is home" if self.nobody_home() else "nobody is in a room with a screen on"

    def targets(self) -> list[Target]:
        """Rooms someone is in that have a screen on."""
        ctx = self._ctx
        try:
            tvs = self._tvs()
        except Exception as exc:  # noqa: BLE001 - no TV store is no TVs
            log.debug("camera_rule_no_tvs", error=str(exc))
            tvs = []
        if self.nobody_home():
            return []  # a room's radar while everyone is out is the dogs
        connected = set(getattr(ctx.directives, "connected_panels", ()) or ())
        out = []
        for room in ctx.panels.list_rooms():
            if not ctx.engine.room_is_occupied(room.id):
                continue
            on = [tv["id"] for tv in tvs if tv.get("room") == room.id and tv.get("on")]
            walls = [p.id for p in ctx.panels.panels_in_room(room.id) if p.id in connected]
            if on or walls:
                out.append(Target(room.id, room.name, on, walls))
        return out

    # --- gate 4 -------------------------------------------------------------

    async def verify(self, rule: ContextRule, sighting: Sighting) -> tuple[bool, str]:
        """(confirmed?, by what) — the rule's `verify`, with its fallback."""
        watch = rule.camera
        if watch.verify == "off":
            return True, "Frigate"
        suffix = ""
        if watch.verify == "ai":
            answer, why = await self.ask_ai(rule, sighting)
            if answer is not None:
                yes = "YES" in answer.upper()
                return yes, "the AI check" if yes else "the AI check (it said no)"
            suffix = f" ({why})"
        if sighting.score >= watch.strict_score:
            return True, f"Frigate's score{suffix}"
        if sighting.label == "person" and self.paired_sees_person(rule, sighting.camera):
            return True, f"the paired camera{suffix}"
        under = f"Frigate's score {sighting.score:.2f} is under {watch.strict_score:.2f}"
        return False, under + suffix

    async def ask_ai(self, rule: ContextRule, sighting: Sighting) -> tuple[str | None, str]:
        """LLM Vision's answer through Home Assistant, or (None, why not)."""
        watch = rule.camera
        if not watch.ai_provider:
            return None, "no AI provider set"
        ha = getattr(self._ctx, "ha", None)
        if ha is None:
            return None, "Home Assistant is not connected"
        service_data = {
            "provider": watch.ai_provider,
            "store_in_timeline": False,
            "use_memory": False,
            "max_tokens": 5,
            "target_width": 1280,
            "message": ai_question(sighting.label),
            # Home Assistant's Frigate integration names each camera `camera.<name>`.
            "image_entity": [f"camera.{camera}" for camera in watch.group(sighting.camera)],
        }
        try:
            result = await asyncio.wait_for(
                ha.send_command(
                    "call_service", domain="llmvision", service="image_analyzer",
                    service_data=service_data, return_response=True,
                ),
                AI_TIMEOUT_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001 - unavailable is a fallback, not a failure
            log.info("camera_rule_ai_unavailable", rule_id=rule.id, error=str(exc))
            return None, "AI unavailable"
        response = result.get("response") if isinstance(result, dict) else None
        text = response.get("response_text") if isinstance(response, dict) else None
        if not isinstance(text, str) or not text.strip():
            return None, "AI gave no answer"
        return text.strip(), ""

    # --- the run --------------------------------------------------------------

    async def run(self, rule: ContextRule, sighting: Sighting) -> str:
        """Gates 3 to 6 for a claimed object; the outcome, for the tests."""
        try:
            return await self._run(rule, sighting)
        finally:
            self._running.discard(rule.id)

    async def _run(self, rule: ContextRule, sighting: Sighting) -> str:
        watch = rule.camera
        person = sighting.label == "person"
        extras = bool(watch.notify_service or (person and watch.announce_script))
        targets = self.targets()
        if not targets and not extras:
            self._skip(rule, sighting, self.nobody_reason())
            return "no-target"
        confirmed, how = await self.verify(rule, sighting)
        if not confirmed:
            self._skip(rule, sighting, f"not confirmed: {how}")
            return "not-confirmed"
        if person and watch.skip_known_faces:
            known = self.known_face(rule, sighting)
            if known:
                self._skip(rule, sighting, f"{known} lives here (face recognized)")
                return "known"
        outcome = self.show(rule, sighting, targets, how)
        if outcome == "shown" and targets:
            from homeframe.system import household_report

            household_report.happened("camera_popups")
        return outcome

    def show(
        self, rule: ContextRule, sighting: Sighting, targets: list[Target], how: str,
        *, extras_too: bool = True,
    ) -> str:
        """Gate 6: the alert in those rooms, and the extras."""
        ctx = self._ctx
        watch = rule.camera
        shown = watch.shown(sighting.camera)
        place = self.place(shown)
        title = headline(sighting.label, place)
        message = clock_text(self._now())
        rooms = [target.room_id for target in targets]
        if rooms:
            ctx.house.raise_alert(
                key=f"camera-{shown}", title=title, message=message, kind="camera",
                camera=shown, rooms=rooms, seconds=watch.seconds,
            )
            wall_rooms = rooms if watch.popup_on_walls else [
                room for room in rooms if room in set(watch.popup_walls)]
            if wall_rooms:
                ctx.house.display({"what": "camera", "camera": shown, "rooms": wall_rooms,
                                   "seconds": watch.seconds})
        extras = []
        if extras_too and watch.announce_script and sighting.label == "person":
            spoken = watch.announce_message.replace("{place}", place)
            self._call(rule, "script", watch.announce_script.split(".", 1)[1],
                       {"message": spoken})
            extras.append("announced")
        if extras_too and watch.notify_service:
            self._call(rule, "notify", watch.notify_service.split(".", 1)[1], {
                "title": title, "message": message,
                "data": {"image": f"/api/camera_proxy/camera.{shown}",
                         "tag": f"camera-{shown}", "group": f"camera-{shown}"},
            })
            extras.append("pushed to the phone")
        where = ", ".join(target.name for target in targets) or "no screen"
        reason = f"shown in {where}, confirmed by {how}" + (
            f"; {' and '.join(extras)}" if extras else "")
        ctx.engine.fired_count += 1
        self.history.record(rule.id, "fired", reason, rooms=rooms, shown=shown,
                            **self._detail(sighting))
        log.info("camera_rule_fired", rule_id=rule.id, camera=sighting.camera, shown=shown,
                 label=sighting.label, rooms=rooms, how=how, extras=extras)
        return "shown"

    def place(self, camera: str) -> str:
        """The household's name for the camera, as a sentence carries it."""
        try:
            names = self._ctx.frigate_config.camera_names()
        except Exception:  # noqa: BLE001 - no Frigate config is Frigate's names
            names = {}
        label = camera_label(camera, names)
        return label[:1].lower() + label[1:]

    def _call(self, rule: ContextRule, domain: str, service: str, data: dict[str, Any]) -> None:
        services = getattr(self._ctx, "services", None)
        if services is None:
            return

        async def call() -> None:
            result = await services.call(domain, service, service_data=data,
                                         caller=f"rule:{rule.id}")
            if not getattr(result, "ok", True):
                log.warning("camera_rule_extra_failed", rule_id=rule.id,
                            service=f"{domain}.{service}", error=getattr(result, "error", None))

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def guarded() -> None:
            try:
                await call()
            except Exception as exc:  # noqa: BLE001 - an extra failing is not the popup failing
                log.warning("camera_rule_extra_failed", rule_id=rule.id,
                            service=f"{domain}.{service}", error=str(exc))

        task = loop.create_task(guarded())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- the admin's Test -------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """Whether a camera rule can hear Frigate now: what is missing, in words.

        Every camera rule needs the same path: a Frigate connection, the broker
        connection, and Frigate publishing its events on that broker under the
        prefix Homeframe listens to."""
        ctx = self._ctx
        frigate = getattr(ctx, "frigate_config", None)
        if frigate is not None and not getattr(frigate, "is_configured", True):
            return {"state": "needs", "missing": "frigate", "help": "frigate",
                    "message": "Needs Frigate: connect it in Connections."}
        mqtt_config = getattr(ctx, "mqtt_config", None)
        if not self._attached or (
            mqtt_config is not None and not getattr(mqtt_config, "is_configured", True)
        ):
            return {"state": "needs", "missing": "mqtt", "help": "mqtt",
                    "message": "Needs MQTT (Frigate events): camera rules hear Frigate on "
                    "your MQTT broker. Connect the broker Frigate publishes to in "
                    "Connections."}
        if not getattr(getattr(ctx, "mqtt", None), "connected", False):
            return {"state": "degraded", "missing": "mqtt", "help": "mqtt",
                    "message": "The MQTT broker is not connected, so Frigate's events are "
                    "not arriving. Check the broker in Connections."}
        return {"state": "ok", "missing": "", "help": "",
                "message": f"Listening for Frigate's events on {self._prefix}/events."}

    def test(self, rule: ContextRule) -> dict[str, Any]:
        """Show it now, as a person on the rule's first camera would be shown —
        skipping Frigate and the check, keeping the targeting, so the author
        sees where it lands. Screens reached: TVs on plus walls connected.

        Not "ok" while the rule could not fire for real: a Test that put the
        popup up while no Frigate event could ever reach the rule told the
        author it worked. The popup is still shown, so the targeting can be
        checked; `ok` is false and `missing` and `message` say why."""
        watch = rule.camera
        if watch is None or not watch.cameras:
            return {"ok": False, "panels_reached": 0,
                    "message": "Choose at least one camera for this rule."}
        wired = self.status()
        unknown = self._unknown_cameras(watch.cameras)
        if wired["state"] == "ok" and unknown:
            wired = {"state": "needs", "missing": "camera",
                     "message": f"Frigate has no camera named {', '.join(unknown)}."}
        if wired["state"] != "ok":
            result = self._show_test(rule, watch)
            return {**result, "ok": False, "missing": wired["missing"],
                    "message": wired["message"]}
        return self._show_test(rule, watch)

    def _unknown_cameras(self, cameras: list[str]) -> list[str]:
        """The rule's cameras Frigate's last answer did not list (none known: none)."""
        cached = getattr(getattr(self._ctx, "frigate", None), "cached_cameras", None)
        listed = cached() if callable(cached) else None
        if not listed:
            return []
        names = {camera.name for camera in listed}
        return [camera for camera in cameras if camera not in names]

    def _show_test(self, rule: ContextRule, watch: Any) -> dict[str, Any]:
        sighting = Sighting(kind="new", event_id=f"test-{int(self._clock() * 1000)}",
                            camera=watch.cameras[0], label=watch.labels[0], score=1.0)
        targets = self.targets()
        if not targets:
            self.history.record(rule.id, "skipped", f"test: {self.nobody_reason()}")
            return {"ok": True, "panels_reached": 0}
        # Not the extras: a Test should not speak through the house or buzz a phone.
        self.show(rule, sighting, targets, "a test", extras_too=False)
        reached = sum(len(target.tvs) + len(target.walls) for target in targets)
        return {"ok": True, "panels_reached": reached}
