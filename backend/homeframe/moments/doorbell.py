"""The doorbell rings (#142, docs/MOMENTS.md "The doorbell").

With no automation to write: Home Assistant's doorbell is found on its own,
its camera beside it, and a press goes where people are:

- **The screens** of every room somebody is awake in: the door's camera on the
  attention card (a house alert, `kind: doorbell`, alerts/house.py), with a
  doorbell chime where the screen can sound (frontend core/chime.js). A screen
  whose profile may not see cameras (Guest) gets the words without the picture.
- **The TVs** in those rooms: the chip with the camera, opened picture-in-picture
  over what is playing (`pip`: the TV app's own camera window).
- **The phones** of whoever is out, as a message to their phone (messages/),
  which "Got it" anywhere clears.
- **Quiet:** a room asleep, or a screen in its night, gets nothing; nor do its TVs.

Found here, from Home Assistant's registry (`discover`, pure):

- a doorbell is an `event` entity of the `doorbell` device class (or named for
  one), or a `binary_sensor` named for one ("doorbell", "ding", "visitor") that
  is not its motion, battery or connection; one per device, the event first;
- its camera is the camera on the same device, else the one in the same area,
  else the one named like it (`event.front_door_doorbell` → `front_door`),
  else Frigate's camera of that name. None found: the words alone.

A house that already rings its own screens (an automation raising a doorbell
alert or showing a camera within a moment of the press) is left to it, as the
timers' ringer does (alerts/ha_timers.py): one card per press, never two.

`plan` is pure: who is where and what each screen may show in, what to do out.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.moments import settings as moment_settings

log = get_logger(__name__)

KIND = "doorbell"
ALERT_PREFIX = "doorbell-"
CALLER = "moments:doorbell"
#: How long the card and the chip stay up unless somebody dismisses them.
SHOW_SECONDS = 120
#: A second press this soon after one is the same visitor.
COOLDOWN_SECONDS = 20.0
#: How long the house's own automation has to ring its screens first.
HOUSE_SAYS_WITHIN = 1.5
#: A phone's line lasts this long unseen (a visitor does not wait for hours).
PHONE_HOURS = 0.25
#: After ringing, how long to watch for the house's own automation ringing too
#: (a slower one: a snapshot, an AI check first). Seen: ours comes down, and the
#: doorbell is left to the house from then on.
HOUSE_LATE_WITHIN = 20.0

_WORDS = ("doorbell", "door_bell", "ding", "visitor")
# Parts of a doorbell device that are not its button.
_NOT_A_BUTTON = frozenset({
    "battery", "battery_charging", "connectivity", "problem", "tamper", "update", "motion",
    "door", "opening", "window", "lock", "power", "plug", "running", "safety", "smoke",
    "moisture", "light", "vibration", "heat", "cold", "gas", "presence",
})
_UNKNOWN = frozenset({"", "unknown", "unavailable", "none"})
# Words of an id that make it something else a doorbell reports.
_NOT_A_PRESS = frozenset({"motion", "person", "package", "vehicle", "animal", "battery",
                          "connectivity", "status", "last", "snapshot", "volume", "chime"})
# Words of a doorbell's id that say what it is, not where.
_BELL_WORDS = frozenset({"doorbell", "bell", "ding", "visitor", "button", "press", "pressed",
                         "ring"})


@dataclass(frozen=True)
class Doorbell:
    entity_id: str
    name: str
    area: str | None
    #: The camera as the screens and the TVs name it (Frigate's name); "" none.
    camera: str = ""

    @property
    def key(self) -> str:
        return ALERT_PREFIX + self.entity_id.split(".", 1)[-1]

    @property
    def place(self) -> str:
        """"the front door", from the doorbell's name ("Front Door Doorbell")."""
        words = re.sub(r"(?i)\b(door\s*bell|doorbell|ding|visitor|button|press(ed)?)\b", " ",
                       self.name or "")
        words = " ".join(words.split()).strip(" -_")
        return f"the {words.lower()}" if words else "the door"


# --- finding it -------------------------------------------------------------------


def _tokens(entity_id: str) -> list[str]:
    return entity_id.split(".", 1)[-1].lower().split("_")


def _named_for_one(info: Any) -> bool:
    if any(word in _NOT_A_PRESS for word in _tokens(info.entity_id)):
        return False  # the doorbell's own motion or package detection: not its button
    object_id = info.entity_id.split(".", 1)[-1].lower()
    if "doorbell" in object_id or "door_bell" in object_id:
        return True
    if "doorbell" in str(info.name or "").lower().replace(" ", ""):
        return True
    return any(word in _tokens(info.entity_id) for word in ("ding", "visitor"))


def is_doorbell(info: Any) -> bool:
    if getattr(info, "disabled", False):
        return False
    if info.domain == "event":
        if info.device_class:
            return info.device_class == "doorbell"
        return _named_for_one(info)
    if info.domain == "binary_sensor":
        return (info.device_class or "") not in _NOT_A_BUTTON and _named_for_one(info)
    return False


def _base(entity_id: str) -> str:
    """`event.front_door_doorbell` → `front_door`: the doorbell's place in its id."""
    return "_".join(p for p in _tokens(entity_id) if p not in _BELL_WORDS)


def _camera_named(base: str, names: Iterable[str]) -> str:
    names = list(names)
    if not base:
        return ""
    for name in names:
        if name.lower() == base:
            return name
    for name in names:
        low = name.lower()
        if low.startswith(base + "_") or base.startswith(low + "_"):
            return name
    return ""


def camera_for(
    bell: Any, cameras: list[Any], frigate: list[str] | None = None
) -> str:
    """The camera at this doorbell, as the screens name it (Frigate's name)."""
    frigate = list(frigate or [])
    live = [c for c in cameras if not getattr(c, "disabled", False)]
    chosen = ""
    same_device = [c for c in live if bell.device_id and c.device_id == bell.device_id]
    same_area = [c for c in live if bell.area_id and c.area_id == bell.area_id]
    base = _base(bell.entity_id)

    def ids(found: list[Any]) -> list[str]:
        return [c.entity_id.split(".", 1)[-1] for c in found]

    if same_device:
        chosen = _camera_named(base, ids(same_device)) or ids(same_device)[0]
    elif same_area:
        chosen = _camera_named(base, ids(same_area)) or (ids(same_area)[0] if len(same_area) == 1
                                                         else "")
    if not chosen:
        chosen = _camera_named(base, ids(live))
    if frigate:
        # The screens and the TVs play Frigate's streams: its name for it.
        if chosen and chosen in frigate:
            return chosen
        return _camera_named(chosen.lower(), frigate) or _camera_named(base, frigate) or chosen
    return chosen


def discover(
    entities: Iterable[Any],
    *,
    only: list[str] | None = None,
    cameras_set: dict[str, str] | None = None,
    frigate: list[str] | None = None,
) -> list[Doorbell]:
    """The house's doorbells, each with its camera. `only`: just these entities
    (the admin named them); `cameras_set`: a camera the admin picked for one."""
    entities = list(entities)
    cameras = [e for e in entities if e.domain == "camera"]
    named = set(only or [])
    if named:
        found = [e for e in entities if e.entity_id in named and e.domain in ("event",
                                                                              "binary_sensor")]
    else:
        found = [e for e in entities if is_doorbell(e)]
        # One per device: its event before a sensor beside it.
        found.sort(key=lambda e: (e.domain != "event", e.entity_id))
        seen_devices: set[str] = set()
        kept = []
        for info in found:
            if info.device_id and info.device_id in seen_devices:
                continue
            if info.device_id:
                seen_devices.add(info.device_id)
            kept.append(info)
        found = kept
    out = []
    for info in sorted(found, key=lambda e: e.entity_id):
        camera = (cameras_set or {}).get(info.entity_id)
        if camera is None:
            camera = camera_for(info, cameras, frigate)
        out.append(Doorbell(info.entity_id, info.name or info.entity_id, info.area_id, camera))
    return out


def pressed(info: Doorbell | str, before: dict[str, Any] | None, after: dict[str, Any] | None
            ) -> bool:
    """Was this change a press? An event entity's state is the time of its last
    event, so a new time is a new press; a sensor's off → on is one."""
    entity_id = info if isinstance(info, str) else info.entity_id
    if before is None or after is None:
        return False
    old = str(before.get("state") or "").lower()
    new = str(after.get("state") or "").lower()
    if new in _UNKNOWN:
        return False
    if entity_id.startswith("event."):
        # Back from "unavailable" (Home Assistant restarted) is the old press restored.
        return new != old and old != "unavailable"
    return old == "off" and new == "on"


# --- deciding where it goes -----------------------------------------------------------


@dataclass(frozen=True)
class ScreenView:
    key: str
    room: str | None
    quiet: bool = False
    cameras: bool = True


@dataclass(frozen=True)
class TvView:
    id: str
    room: str | None
    quiet: bool = False
    cameras: bool = True


@dataclass(frozen=True)
class PersonView:
    entity_id: str
    name: str
    #: Their `person.*`: True home, False out, None not known.
    home: bool | None = None
    has_phone: bool = False


@dataclass(frozen=True)
class Plan:
    #: Rooms whose screens show the camera.
    camera_rooms: tuple[str, ...] = ()
    #: Rooms whose screens get the words only (no camera, or a screen that may not see it).
    plain_rooms: tuple[str, ...] = ()
    #: Rooms left quiet (asleep, or every screen in its night).
    quiet_rooms: tuple[str, ...] = ()
    tvs_camera: tuple[str, ...] = ()
    tvs_plain: tuple[str, ...] = ()
    #: `person.*` of those out, whose phones get it.
    phones: tuple[str, ...] = ()

    @property
    def anywhere(self) -> bool:
        return bool(self.camera_rooms or self.plain_rooms or self.tvs_camera or self.tvs_plain
                    or self.phones)


def plan(
    screens: Iterable[ScreenView],
    tvs: Iterable[TvView],
    people: Iterable[PersonView],
    *,
    camera: str,
    phones: bool = True,
) -> Plan:
    rooms: dict[str, list[ScreenView]] = {}
    for screen in screens:
        if screen.room:
            rooms.setdefault(screen.room, []).append(screen)
    camera_rooms, plain_rooms, quiet_rooms = [], [], []
    for room, here in sorted(rooms.items()):
        awake = [s for s in here if not s.quiet]
        if not awake:
            quiet_rooms.append(room)
        elif camera and all(s.cameras for s in awake):
            camera_rooms.append(room)
        else:
            plain_rooms.append(room)
    awake_tvs = [t for t in tvs if not t.quiet]
    tvs_camera = tuple(sorted(t.id for t in awake_tvs if camera and t.cameras))
    tvs_plain = tuple(sorted(t.id for t in awake_tvs if not (camera and t.cameras)))
    out = tuple(sorted(p.entity_id for p in people if p.home is False and p.has_phone)) \
        if phones else ()
    return Plan(tuple(camera_rooms), tuple(plain_rooms), tuple(quiet_rooms), tvs_camera,
                tvs_plain, out)


# --- the house, as the plan reads it --------------------------------------------------


def _cameras_allowed(ctx: Any, key: str) -> bool:
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return True
    try:
        return all(policy.cameras for policy in permissions.screen_policies(key))
    except Exception:  # noqa: BLE001 - an unreadable profile shows no camera
        return False


def gather(ctx: Any) -> tuple[list[ScreenView], list[TvView], list[PersonView]]:
    from homeframe.messages import world

    screens = [
        ScreenView(panel.id, panel.room_id, world._panel_quiet(ctx, panel),  # noqa: SLF001
                   _cameras_allowed(ctx, f"panel:{panel.id}"))
        for panel in ctx.panels.list()
        if ctx.directives.has_browser(panel.id) and getattr(panel, "use", "room") != "personal"
    ]
    hub = world._hub()  # noqa: SLF001
    tvs = [
        TvView(row["id"], row.get("room"), world.room_asleep(ctx, row.get("room")),
               _cameras_allowed(ctx, f"tv:{row['id']}"))
        for row in world.tv_rows()
        if hub is not None and hub.online(row["id"])
    ]
    phones = world.phones_of(ctx)
    people = [
        PersonView(entity_id, name, world._home(ctx, entity_id),  # noqa: SLF001
                   bool(phones.get(entity_id)) or world.has_push(ctx, entity_id))
        for entity_id, name in world.household(ctx)
    ]
    return screens, tvs, people


# --- the moment ---------------------------------------------------------------------


class DoorbellMoment:
    """Listens to the house's doorbells and rings the house for each press."""

    def __init__(self, ctx: Any, *, clock: Callable[[], float] = time.time) -> None:
        self._ctx = ctx
        self._clock = clock
        self.bells: dict[str, Doorbell] = {}
        self._held: set[str] = set()
        self._last: dict[str, dict[str, Any] | None] = {}
        self._rang: dict[str, float] = {}
        self._unlisten: Callable[[], None] | None = None
        self._tasks: set[asyncio.Task] = set()
        # Tests read what each press did.
        self.rings: list[tuple[Doorbell, Plan]] = []
        # How long the house has to say it first, and to say it late (tests: 0).
        self.house_says_within = HOUSE_SAYS_WITHIN
        self.house_late_within = HOUSE_LATE_WITHIN

    # --- lifecycle --------------------------------------------------------------

    async def start(self) -> None:
        states = getattr(self._ctx, "states", None)
        if states is not None:
            self._unlisten = states.listen(self._on_change)
        # Found again after each connect (the registry arrives after start-up)
        # and each registry change (a doorbell added this afternoon).
        ha = getattr(self._ctx, "ha", None)
        if ha is not None and hasattr(ha, "on_connect"):
            ha.on_connect(self.refresh)
        registry = getattr(self._ctx, "registry", None)
        if registry is not None and hasattr(registry, "on_change"):
            registry.on_change(self.refresh)
        await self.refresh()

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        for task in list(self._tasks):
            task.cancel()
        states = getattr(self._ctx, "states", None)
        if states is not None and self._held:
            with contextlib.suppress(Exception):
                await states.release(self._held)
        self._held = set()

    def _frigate_names(self) -> list[str]:
        frigate = getattr(self._ctx, "frigate", None)
        try:
            cached = frigate.cached_cameras() if frigate is not None else None
        except Exception:  # noqa: BLE001 - no Frigate is no names
            cached = None
        return [c.name for c in cached or [] if getattr(c, "enabled", True)]

    def found(self) -> list[Doorbell]:
        """The doorbells as the settings and Home Assistant's registry say now."""
        settings = moment_settings.load(self._ctx)
        snapshot = getattr(getattr(self._ctx, "registry", None), "snapshot", None)
        entities = list((getattr(snapshot, "entities", None) or {}).values())
        return discover(entities, only=settings.doorbell_entities,
                        cameras_set=settings.doorbell_cameras, frigate=self._frigate_names())

    async def refresh(self) -> None:
        """Find the doorbells again and hold their states (a registry change)."""
        try:
            bells = {bell.entity_id: bell for bell in self.found()}
        except Exception:  # noqa: BLE001 - keep the doorbells we had
            log.exception("doorbell_discover_failed")
            return
        self.bells = bells
        wanted = set(bells)
        if bells:
            # Who is out (their phones get it) is read from their `person.*`.
            from homeframe.messages import world

            wanted |= {entity_id for entity_id, _name in world.household(self._ctx)}
        states = getattr(self._ctx, "states", None)
        if states is None:
            return
        try:
            if wanted - self._held:
                await states.acquire(wanted - self._held)
            if self._held - wanted:
                await states.release(self._held - wanted)
        except Exception as exc:  # noqa: BLE001 - no Home Assistant yet: again on its next change
            log.debug("doorbell_acquire_failed", error=str(exc))
            return
        for entity_id in wanted - self._held:
            self._last[entity_id] = states.get(entity_id)
        self._held = wanted
        if bells:
            log.info("doorbells_found", doorbells=[
                {"entity": b.entity_id, "camera": b.camera or None} for b in bells.values()])

    # --- a press ------------------------------------------------------------------

    def _on_change(self, changes: dict[str, Any]) -> None:
        """From Home Assistant's read loop: must not block."""
        for entity_id, state in changes.items():
            bell = self.bells.get(entity_id)
            if bell is None:
                continue
            before = self._last.get(entity_id)
            self._last[entity_id] = state
            if pressed(bell, before, state):
                self.press(bell)

    def press(self, bell: Doorbell) -> bool:
        """Somebody pressed `bell`: ring the house, unless it just did."""
        if not moment_settings.load(self._ctx).doorbell:
            log.info("doorbell_off", entity=bell.entity_id)
            return False
        if moment_settings.house_rings_doorbell(self._ctx) is not None:
            log.info("doorbell_left_to_house", entity=bell.entity_id)
            return False
        now = self._clock()
        if now - self._rang.get(bell.entity_id, -1e9) < COOLDOWN_SECONDS:
            return False
        self._rang[bell.entity_id] = now
        self._spawn(self._ring_unless_said(bell, now))
        return True

    def _house_said(self, since: float) -> str | None:
        """The house's own automation rang its screens for this press already:
        a doorbell alert, or a camera shown, since `since` (less a moment)."""
        house = getattr(self._ctx, "house", None)
        if house is None:
            return None
        for key, alert in list(getattr(house, "alerts", {}).items()):
            if getattr(alert, "local", False) or alert.since < since - 2:
                continue
            if "doorbell" in key.lower() or alert.kind in (KIND, "door") and alert.camera:
                return key
        shown = getattr(house, "camera_shown_at", 0.0) or 0.0
        if shown >= since - 2:
            return "a camera shown"
        return None

    async def _ring_unless_said(self, bell: Doorbell, since: float) -> None:
        if self.house_says_within:
            await asyncio.sleep(self.house_says_within)
        said = self._house_said(since)
        if said:
            log.info("doorbell_house_said_it", entity=bell.entity_id, by=said)
            moment_settings.note_house_rings_doorbell(self._ctx, self._clock())
            return
        try:
            self.ring(bell)
        except Exception:  # noqa: BLE001 - a press must not take the loop down
            log.exception("doorbell_ring_failed", entity=bell.entity_id)
            return
        await self._watch_for_house(bell, since)

    async def _watch_for_house(self, bell: Doorbell, since: float) -> None:
        """A slower automation of the house's own rang too: take ours down and
        leave the doorbell to it from now on (one card per press)."""
        step = 0.5
        waited = 0.0
        while waited < self.house_late_within:
            await asyncio.sleep(step)
            waited += step
            said = self._house_said(since)
            if not said:
                continue
            log.info("doorbell_left_to_house_from_now", entity=bell.entity_id, by=said)
            moment_settings.note_house_rings_doorbell(self._ctx, self._clock())
            house = getattr(self._ctx, "house", None)
            for key in (bell.key, f"{bell.key}-words"):
                if house is not None and key in getattr(house, "alerts", {}):
                    await house.dismiss(key, caller=CALLER)
            return

    def ring(self, bell: Doorbell) -> Plan:
        settings = moment_settings.load(self._ctx)
        screens, tvs, people = gather(self._ctx)
        decided = plan(screens, tvs, people, camera=bell.camera, phones=settings.doorbell_phones)
        self.rings.append((bell, decided))
        title = f"Someone is at {bell.place}"
        house = getattr(self._ctx, "house", None)
        if house is not None:
            common = {"title": title, "message": "Doorbell", "kind": KIND, "severity": "warn",
                      "seconds": SHOW_SECONDS, "group": bell.key, "tvs": False}
            if decided.camera_rooms:
                house.raise_alert(key=bell.key, camera=bell.camera,
                                  rooms=list(decided.camera_rooms), **common)
            if decided.plain_rooms:
                house.raise_alert(key=f"{bell.key}-words", rooms=list(decided.plain_rooms),
                                  **common)
            chip = {"kind": KIND, "title": title, "message": "Doorbell",
                    "seconds": SHOW_SECONDS, "actions": []}
            if decided.tvs_camera:
                # Picture-in-picture over a film; on the TV's home, the chip.
                house.send_tvs({"action": "show_alert", "data": {
                    **chip, "key": bell.key, "camera": bell.camera, "pip": True}},
                    list(decided.tvs_camera))
            if decided.tvs_plain:
                house.send_tvs({"action": "show_alert", "data": {
                    **chip, "key": f"{bell.key}-words", "camera": ""}}, list(decided.tvs_plain))
        sent = self._phones(bell, decided, title)
        log.info("doorbell_rang", entity=bell.entity_id, camera=bell.camera or None,
                 rooms=list(decided.camera_rooms + decided.plain_rooms),
                 quiet=list(decided.quiet_rooms),
                 tvs=len(decided.tvs_camera) + len(decided.tvs_plain), phones=sent)
        return decided

    def _phones(self, bell: Doorbell, decided: Plan, title: str) -> int:
        if not decided.phones:
            return 0
        from homeframe.messages.service import messages_of

        service = messages_of(self._ctx)
        sent = 0
        for entity_id in decided.phones:
            try:
                service.send(text=f"{title}.", person=entity_id, deliver="phone",
                             hours=PHONE_HOURS, sender=bell.name or "Doorbell")
                sent += 1
            except Exception as exc:  # noqa: BLE001 - one phone is not the others
                log.info("doorbell_phone_not_sent", person=entity_id, error=str(exc)[:200])
        return sent

    def _spawn(self, coro: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()  # no loop (a synchronous test): nothing could be sent anyway
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def status(self) -> list[dict[str, Any]]:
        """For the admin: each doorbell found and its camera."""
        return [{"entity_id": b.entity_id, "name": b.name, "area": b.area,
                 "camera": b.camera or None, "says": f"Someone is at {b.place}"}
                for b in (self.bells.values() if self.bells else self.found())]


def doorbell_of(ctx: Any) -> DoorbellMoment:
    moment = getattr(ctx, "_doorbell_moment", None)
    if moment is None:
        moment = DoorbellMoment(ctx)
        ctx._doorbell_moment = moment  # noqa: SLF001
    return moment
