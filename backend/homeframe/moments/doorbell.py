"""The doorbell rings (#142, docs/MOMENTS.md "The doorbell").

With no automation to write: Home Assistant's doorbell is found on its own,
its camera beside it, and a press goes where people are:

- **The screens and the phones with Homeframe open** ring, as a call does
  (#135, intercom/calls.py `ring_door`): the door's camera, who Frigate sees
  there, Answer and Dismiss. The first Answer takes it and the others stop
  ringing; a ring nobody took is a missed call. A screen whose profile may not
  see cameras (Guest) gets the words without the picture or the names.
- **The TVs** in rooms that are awake: the chip with the camera, opened
  picture-in-picture over what is playing (`pip`: the TV app's own camera
  window). Answered or taken back, the chip goes; rung out, it stays its two
  minutes, without the quick replies.
- **The phones** of whoever is out and has no phone ringing, as a message to
  their phone (messages/), which "Got it" anywhere clears.
- **Quiet:** a room asleep, or a screen in its night, is not rung (it keeps a
  missed call, as for any call); nor are its TVs.

**Who's there** (`who_is_there`, pure): with Frigate, the people and packages
it has at the door's camera now, and the names of faces it knows. Asked a few
times while it rings (a face is recognized seconds after the person is seen).
No Frigate, no camera or no faces: the ring says "Someone".

Found here, from Home Assistant's registry (`discover`, pure):

- a doorbell is an `event` entity of the `doorbell` device class (or named for
  one), or a `binary_sensor` named for one ("doorbell", "ding", "visitor") that
  is not its motion, battery or connection; one per device, the event first;
- its camera is the camera on the same device, else the one in the same area,
  else the one named like it (`event.front_door_doorbell` → `front_door`),
  else Frigate's camera of that name. None found: the words alone.

A house that already rings its own screens (an automation raising a doorbell
alert or showing a camera after the press) is left to it, as the timers' ringer
does (alerts/ha_timers.py): ours is taken back that once, and from then on the
doorbell is the house's. Watched for as long as ours is up (`HOUSE_LATE_WITHIN`,
#155: a slower automation rang beside ours at every press, and was never
learned). In the first twenty seconds any doorbell alert, door alert with a
camera or camera shown is the house's doorbell; after that only what is plainly
this doorbell (`_house_said`, `late`), since by then a camera shown may be the
driveway's as the visitor leaves. A doorbell with no camera of its own has
none to be plain about: for it, a camera in its area, or one shown with words
that say a doorbell ("Someone at the front door"), is plainly its.

`plan` is pure: which TVs show it, and whose phone is told.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.moments import settings as moment_settings

log = get_logger(__name__)

KIND = "doorbell"
ALERT_PREFIX = "doorbell-"
#: How long a TV's chip stays up unless the ring is answered first.
SHOW_SECONDS = 120
#: What the admin's "Try the speaker" says at the door when it sends no words.
SPEAKER_TEST_WORDS = "This is a test from Homeframe."
#: A chip with less than this left when its ring ends is not sent again
#: without its replies: it is cleared, a moment early.
CHIP_WORTH_SECONDS = 5
#: A second press this soon after one is the same visitor.
COOLDOWN_SECONDS = 20.0
#: How long the house's own automation has to ring its screens first. None:
#: the ring opens at once (#135), and a house that rings its own takes ours
#: back when it does (`_watch_for_house`), that one time.
HOUSE_SAYS_WITHIN = 0.0
#: A phone's line lasts this long unseen (a visitor does not wait for hours).
PHONE_HOURS = 0.25
#: After ringing, how long anything the house shows is taken for its doorbell:
#: any doorbell alert, a door alert with a camera, any camera shown.
HOUSE_SOON_WITHIN = 20.0
#: After ringing, how long to watch for the house's own automation ringing too
#: (a slower one: a snapshot, an AI check first): as long as ours can be up.
#: Seen: ours comes down, and the doorbell is left to the house from then on.
#: Past `HOUSE_SOON_WITHIN` only what is plainly this doorbell counts.
HOUSE_LATE_WITHIN = float(SHOW_SECONDS)
#: When Frigate is asked who is there, in seconds after the ring.
WHO_AFTER = (0.0, 2.0, 5.0, 10.0, 20.0)
#: Somebody Frigate saw leave longer ago than this is not who rang.
WHO_SECONDS = 90.0
#: A package there longer than this was not just delivered.
PACKAGE_SECONDS = 600.0
WHO_NAMES = 3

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
# What a camera shown for a doorbell says with it ("Someone at the front door",
# "Doorbell", "Visitor"): a doorbell with no camera knows its own show by them.
_DOORBELL_WORDS = re.compile(
    r"(?i)\b(door\s*bell|doorbell|visitor|ding\s*dong|at the(\s+\w+){0,2}\s+door)\b")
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
    #: The speaker out there (a media player or a voice satellite); "" none.
    speaker: str = ""
    #: The text-to-speech entity that speaks to a media player there; "" the
    #: first one Home Assistant has.
    tts: str = ""

    @property
    def key(self) -> str:
        return ALERT_PREFIX + self.entity_id.split(".", 1)[-1]

    @property
    def words(self) -> str:
        """"Front Door", from the doorbell's name ("Front Door Doorbell"): the
        door as the household named it, in whatever language they wrote it;
        "" when its name says nothing more than "doorbell"."""
        words = re.sub(r"(?i)\b(door\s*bell|doorbell|ding|visitor|button|press(ed)?)\b", " ",
                       self.name or "")
        return " ".join(words.split()).strip(" -_")

    @property
    def place(self) -> str:
        """"the front door", from the doorbell's name ("Front Door Doorbell")."""
        return f"the {self.words.lower()}" if self.words else "the door"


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


def _camera_key(camera: Any) -> str:
    """A camera's name as two places may write it: `camera.Front_Door` is `front_door`."""
    return str(camera or "").strip().lower().removeprefix("camera.")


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
    speakers_set: dict[str, str] | None = None,
    tts_set: dict[str, str] | None = None,
) -> list[Doorbell]:
    """The house's doorbells, each with its camera. `only`: just these entities
    (the admin named them); `cameras_set`: a camera the admin picked for one;
    `speakers_set`: the speaker at one's door, where the admin set one;
    `tts_set`: the text-to-speech that speaks there, where the admin chose."""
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
        out.append(Doorbell(info.entity_id, info.name or info.entity_id, info.area_id, camera,
                            (speakers_set or {}).get(info.entity_id, ""),
                            (tts_set or {}).get(info.entity_id, "")))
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
    tvs_camera: tuple[str, ...] = ()
    tvs_plain: tuple[str, ...] = ()
    #: `person.*` of those out, whose phones get it.
    phones: tuple[str, ...] = ()


def plan(
    tvs: Iterable[TvView],
    people: Iterable[PersonView],
    *,
    camera: str,
    phones: bool = True,
    ringing: Iterable[str] = (),
) -> Plan:
    """The TVs that are awake, with the camera where they may see it; and the
    people who are out with a phone to tell, less those whose phone is ringing
    with it already (`ringing`: their `person.*`)."""
    awake_tvs = [t for t in tvs if not t.quiet]
    tvs_camera = tuple(sorted(t.id for t in awake_tvs if camera and t.cameras))
    tvs_plain = tuple(sorted(t.id for t in awake_tvs if not (camera and t.cameras)))
    rung = set(ringing)
    out = tuple(sorted(p.entity_id for p in people
                       if p.home is False and p.has_phone and p.entity_id not in rung)) \
        if phones else ()
    return Plan(tvs_camera, tvs_plain, out)


# --- who is there -------------------------------------------------------------------


def _seconds(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _face(sub_label: Any) -> str:
    """A recognized face's name from an event's sub label (a name, or
    [name, score]); "" none. A name kept in lower case is shown as a name."""
    if isinstance(sub_label, (list, tuple)):
        sub_label = sub_label[0] if sub_label else None
    name = " ".join(sub_label.split())[:40] if isinstance(sub_label, str) else ""
    return name.title() if name.islower() else name


def who_is_there(
    events: Iterable[Any], *, now: float, within: float = WHO_SECONDS
) -> dict[str, Any] | None:
    """What Frigate has at the door now, from its events for that camera
    (frigate/client.py `events`): `{names, person, package}`, or None when it
    has nobody and nothing. A person counts while Frigate still tracks them or
    lost them within `within` seconds; a package when it arrived in the last
    ten minutes. `names` are the faces Frigate knows, each once."""
    names: list[str] = []
    person = package = False
    for event in events:
        if not isinstance(event, dict):
            continue
        start, end = _seconds(event.get("start_time")), _seconds(event.get("end_time"))
        if start is None or start > now + 5:
            continue
        label = event.get("label")
        if label == "person":
            # Still tracked (no end) for over an hour is a stuck event, not a visitor.
            if (end is not None and end < now - within) or (end is None and start < now - 3600):
                continue
            person = True
            name = _face(event.get("sub_label"))
            if name and name not in names:
                names.append(name)
        elif label == "package" and start >= now - PACKAGE_SECONDS:
            package = True
    if not (person or package):
        return None
    return {"names": names[:WHO_NAMES], "person": person, "package": package}


# --- the house, as the plan reads it --------------------------------------------------


def _cameras_allowed(ctx: Any, key: str) -> bool:
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return True
    try:
        return all(policy.cameras for policy in permissions.screen_policies(key))
    except Exception:  # noqa: BLE001 - an unreadable profile shows no camera
        return False


def gather(ctx: Any) -> tuple[list[TvView], list[PersonView]]:
    from homeframe.messages import world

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
    return tvs, people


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
        # The call each doorbell's last ring made (intercom/calls.py), by entity.
        self.calls: dict[str, str] = {}
        # The messages sent to the phones of those out, by entity: cleared when
        # somebody takes the door.
        self._phone_messages: dict[str, list[str]] = {}
        # When each ring's TV chips go by themselves, by chip key (`ring`).
        self._chips_until: dict[str, float] = {}
        # How long the house has to say it first, and to say it late (tests: 0).
        self.house_says_within = HOUSE_SAYS_WITHIN
        self.house_soon_within = HOUSE_SOON_WITHIN
        self.house_late_within = HOUSE_LATE_WITHIN
        self.who_after: tuple[float, ...] = WHO_AFTER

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
                        cameras_set=settings.doorbell_cameras, frigate=self._frigate_names(),
                        speakers_set=settings.doorbell_speakers,
                        tts_set=settings.doorbell_tts)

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
            # The same visitor, but the button was pressed again while it still
            # rings: the screens that are ringing chime again.
            call_id = self.calls.get(bell.entity_id)
            if call_id and self._intercom().rechime(call_id):
                log.info("doorbell_pressed_again", entity=bell.entity_id)
            return False
        self._rang[bell.entity_id] = now
        self._spawn(self._ring_unless_said(bell, now))
        return True

    def _house_said(self, since: float, *, bell: Doorbell | None = None,
                    late: bool = False) -> str | None:
        """The house's own automation rang its screens for this press already:
        a doorbell alert, or a camera shown, since `since` (less a moment).
        `late` (some time after the press): only a doorbell alert, or this
        doorbell's own camera in a door alert or shown."""
        house = getattr(self._ctx, "house", None)
        if house is None:
            return None
        own = _camera_key(bell.camera) if bell is not None else ""

        def ours(camera: Any, words: str = "") -> bool:
            if not late:
                return True
            if own:
                return _camera_key(camera) == own
            # No camera of its own (#155): the house's show is the camera at
            # the doorbell's door (in its area), or one whose words say a doorbell.
            return bell is not None and (self._camera_by_door(bell, camera)
                                         or bool(_DOORBELL_WORDS.search(words or "")))

        for key, alert in list(getattr(house, "alerts", {}).items()):
            if getattr(alert, "local", False) or alert.since < since - 2:
                continue
            if "doorbell" in key.lower():
                return key
            if alert.camera and (alert.kind == KIND
                                 or alert.kind == "door" and ours(alert.camera)):
                return key
        shown = getattr(house, "camera_shown_at", 0.0) or 0.0
        if shown >= since - 2 and ours(getattr(house, "camera_shown", ""),
                                       str(getattr(house, "camera_shown_words", "") or "")):
            return "a camera shown"
        return None

    def _camera_by_door(self, bell: Doorbell, camera: Any) -> bool:
        """Is `camera` (as the house showed it) in the doorbell's own area?"""
        if not bell.area:
            return False
        key = _camera_key(camera)
        snapshot = getattr(getattr(self._ctx, "registry", None), "snapshot", None)
        for entity in (getattr(snapshot, "entities", None) or {}).values():
            if (getattr(entity, "domain", "") == "camera"
                    and _camera_key(getattr(entity, "entity_id", "")) == key):
                return getattr(entity, "area_id", None) == bell.area
        return False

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
        self._spawn(self._who(bell))
        await self._watch_for_house(bell, since)

    async def _watch_for_house(self, bell: Doorbell, since: float) -> None:
        """A slower automation of the house's own rang too: take ours down and
        leave the doorbell to it from now on (one card per press)."""
        step = 0.5
        waited = 0.0
        while waited < self.house_late_within:
            await asyncio.sleep(step)
            waited += step
            said = self._house_said(since, bell=bell, late=waited > self.house_soon_within)
            if not said:
                continue
            log.info("doorbell_left_to_house_from_now", entity=bell.entity_id, by=said)
            moment_settings.note_house_rings_doorbell(self._ctx, self._clock())
            call_id = self.calls.get(bell.entity_id)
            cancelled = bool(call_id) and self._intercom().cancel_door(call_id)
            if not cancelled:
                # Nothing was ringing (answered, or no screen rang): the TVs' chips still go.
                self._clear_tvs(bell)
            return

    def _house_language(self) -> str:
        """The house's language ("ar", "en"): the one its names are written in."""
        try:
            from homeframe.core.locale import house_locale

            return house_locale(self._ctx.appearance.get()).split("-")[0].lower()
        except Exception:  # noqa: BLE001 - a ring never fails for want of it
            return ""

    def _intercom(self) -> Any:
        from homeframe.intercom.calls import intercom_of

        return intercom_of(self._ctx)

    def test_ring(self, *, silent: bool = False, screen: str | None = None,
                  tvs: bool = False, anyway: bool = False) -> dict[str, Any]:
        """The admin's "Try it": ring as a press would (the same call, the same
        quiet hours and profiles), marked as a test. Never a missed call, no
        phone message, and the TVs only when asked. With no doorbell or camera
        found it rings the words alone. `screen`: one panel id. `anyway`: rings
        despite quiet hours. `skipped`: why each screen did not ring."""
        found = list(self.bells.values()) or self.found()
        base = found[0] if found else None
        bell = Doorbell("event.test_ring", base.name if base else "Door",
                        base.area if base else None, base.camera if base else "")
        skipped: list[dict[str, str]] = []
        self.ring(bell, test=True, silent=silent, only=screen, tvs=tvs, anyway=anyway,
                  skipped=skipped)
        call_id = self.calls.get(bell.entity_id)
        rung = self._intercom().ringing_names(call_id) if call_id else []
        if call_id:
            self._spawn(self._who(bell))
        return {"rang": len(rung), "screens": rung, "camera": bell.camera or None,
                "place": bell.place, "skipped": skipped}

    def ring(self, bell: Doorbell, *, test: bool = False, silent: bool = False,
             only: str | None = None, tvs: bool = False, anyway: bool = False,
             skipped: list[dict[str, str]] | None = None) -> Plan:
        settings = moment_settings.load(self._ctx)
        title = f"Someone is at {bell.place}"
        # The screens and the phones with Homeframe open: a call, so the first
        # Answer takes it, quiet hours and profiles are a call's own, and a
        # ring nobody took is a missed call.
        intercom = self._intercom()
        # A speaker out there: the card has the quick replies (#211).
        # Never on a test ring: nothing is said at the door for a trial.
        replies = (list(settings.doorbell_replies)
                   if bell.speaker and settings.doorbell_replies and not test else [])
        try:
            call = intercom.ring_door(
                intercom.door_end(bell.entity_id, bell.place), place=bell.place,
                camera=bell.camera, on_end=lambda ended: self._call_ended(bell, ended),
                **({"test": True, "silent": silent, "only": only, "anyway": anyway,
                    "skipped": skipped} if test else {}),
                **({"replies": replies, "say": lambda words, by: self.say(bell, words, by=by)}
                   if replies else {}),
            )
        except Exception:  # noqa: BLE001 - the TVs and the phones still hear of it
            log.exception("doorbell_call_failed", entity=bell.entity_id)
            call = None
        rung = list(call.ringing.values()) if call is not None else []
        # Pressed again while this door still rings (past the cooldown): the
        # same ring, chimed again. Whoever is out has its message already; a
        # second list here would also leave the first never cleared (#135).
        again = call is not None and self.calls.get(bell.entity_id) == call.id
        if call is not None and bell.camera and settings.doorbell_warm:
            self._warm_camera(bell.camera)
        if call is not None:
            self.calls[bell.entity_id] = call.id
        else:
            self.calls.pop(bell.entity_id, None)
        tv_views, people = gather(self._ctx)
        if test and not tvs:
            tv_views = []
        ringing = {person for person in (intercom.person_of(end) for end in rung) if person}
        decided = plan(tv_views, people, camera=bell.camera,
                       phones=settings.doorbell_phones and not test and not again,
                       ringing=ringing)
        self.rings.append((bell, decided))
        house = getattr(self._ctx, "house", None)
        if house is not None:
            chip = {"kind": KIND, "title": f"Test: {title}" if test else title,
                    "message": "Doorbell",
                    "seconds": SHOW_SECONDS, "actions": [],
                    # The door in the household's words: a TV app from #240
                    # on says the title in its own language from it.
                    "door": {"place": bell.place, "test": test,
                             # The door's own name and the house's language
                             # (#240): a TV in that language says the name
                             # as it is; any other isolates the place.
                             "name": bell.words, "lang": self._house_language()}}
            if replies and call is not None:
                # The TVs' chips offer them too (#261); a TV app from before
                # then draws the chip as it always did.
                chip["replies"] = replies
            self._chips_until[bell.key] = self._clock() + SHOW_SECONDS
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
                 call=call.id if call is not None else None, rung=sorted(e.key for e in rung),
                 tvs=len(decided.tvs_camera) + len(decided.tvs_plain), phones=sent)
        return decided

    def _tts(self, chosen: str = "") -> str:
        """Home Assistant's text-to-speech, for a media player (a voice
        satellite speaks with its own): the one chosen for this door (#261)
        while Home Assistant still has it, else the first `tts` entity, by id."""
        snapshot = getattr(getattr(self._ctx, "registry", None), "snapshot", None)
        found = sorted(e.entity_id for e in (getattr(snapshot, "entities", None) or {}).values()
                       if e.domain == "tts" and not getattr(e, "disabled", False))
        if chosen and chosen in found:
            return chosen
        if chosen:
            log.info("doorbell_tts_gone", chosen=chosen, using=found[0] if found else None)
        return found[0] if found else ""

    async def say(self, bell: Doorbell, words: str, *, by: str = "") -> str | None:
        """Say `words` at the door's speaker (a quick reply, #211): a voice
        satellite announces them (`assist_satellite.announce`, the intercom's
        own way to a speaker), a media player is spoken to by Home Assistant's
        text-to-speech (`tts.speak`). None when said, else why not:
        `no_speaker`, `no_tts` (a media player, and Home Assistant has no
        text-to-speech), `failed`."""
        if not bell.speaker:
            return "no_speaker"
        why = await self._speak(bell.speaker, bell.tts, words,
                                caller=f"doorbell:{by}" if by else "doorbell", what=bell.entity_id)
        if why is None:
            log.info("doorbell_reply_said", entity=bell.entity_id, by=by or None)
            await self._tell_tvs_said(bell, words)
        return why

    async def try_speaker(self, speaker: str, tts: str = "",
                          words: str = SPEAKER_TEST_WORDS) -> str | None:
        """The admin's "Try the speaker" (#261): one short line at that
        speaker, said the way a quick reply is. Not a ring: no card, no call,
        and no TV is told. None when said, else `no_tts` or `failed`."""
        return await self._speak(speaker, tts, words, caller="doorbell:speaker-test",
                                 what="speaker-test")

    async def _speak(self, speaker: str, tts_chosen: str, words: str, *, caller: str,
                     what: str) -> str | None:
        try:
            if speaker.startswith("assist_satellite."):
                result = await self._ctx.services.call(
                    "assist_satellite", "announce", service_data={"message": words},
                    target={"entity_id": speaker}, caller=caller)
            else:
                tts = self._tts(tts_chosen)
                if not tts:
                    log.info("doorbell_reply_no_tts", entity=what)
                    return "no_tts"
                result = await self._ctx.services.call(
                    "tts", "speak",
                    service_data={"media_player_entity_id": speaker, "message": words},
                    target={"entity_id": tts}, caller=caller)
        except Exception as exc:  # noqa: BLE001 - the card says it was not said
            log.info("doorbell_reply_failed", entity=what, error=str(exc)[:200])
            return "failed"
        if not getattr(result, "ok", False):
            log.info("doorbell_reply_failed", entity=what,
                     error=str(getattr(result, "error", ""))[:200])
            return "failed"
        return None

    async def _tell_tvs_said(self, bell: Doorbell, words: str) -> None:
        """Each TV still holding this ring's chip with its replies says what
        was just said out there, as the walls' cards do (`door_said`: not a
        command, so a TV app from before #261 lets it pass)."""
        from homeframe.tv.pubsub import hub

        for tv_id, held in list(hub.chips.items()):
            for key in (bell.key, f"{bell.key}-words"):
                if (held.get(key) or {}).get("replies"):
                    try:
                        await hub.send(tv_id, {"type": "door_said", "key": key, "text": words})
                    except Exception:  # noqa: BLE001 - it was said; a TV not told is only that
                        log.debug("doorbell_tv_said_failed", tv=tv_id)

    async def tv_reply(self, tv_id: str, name: str, key: str, index: int) -> dict[str, Any]:
        """A TV's doorbell chip `key`, its `index`th quick reply (#261,
        tv/alert_actions.py): said for the ring that chip is of. Raises the
        intercom's own refusals (`IntercomError`)."""
        from homeframe.intercom.calls import IntercomError

        bell = next((b for b, _plan in reversed(self.rings)
                     if key in (b.key, f"{b.key}-words")), None)
        call_id = self.calls.get(bell.entity_id) if bell is not None else None
        if not call_id:
            raise IntercomError(409, "That call isn't ringing here", "not_ringing")
        return await self._intercom().door_reply_tv(call_id, tv_id, name, index)

    def _warm_camera(self, camera: str) -> None:
        """The door camera's stream is made ready now, before anyone has touched
        the card: the first frame then waits on the screen, not on the camera."""
        frigate = getattr(self._ctx, "frigate", None)
        try:
            found = frigate.cached_cameras() if hasattr(frigate, "warm") else None
            stream = next((c.substream for c in found or [] if c.name == camera), None)
            if stream:
                frigate.warm(stream)
        except Exception:  # noqa: BLE001 - a ring must never fail on this
            log.debug("doorbell_warm_failed", camera=camera)

    def _call_ended(self, bell: Doorbell, call: Any) -> None:
        """Answered, dismissed everywhere or taken back: the TVs' chips go
        too. Rung out, they stay their two minutes (nobody has seen it), but
        without the quick replies: there is no ring left to say one for."""
        if call.reason != "no_answer":
            self._clear_tvs(bell)
        else:
            self._spawn(self._chips_without_replies(bell))
        if call.reason in ("answered", "cancelled"):
            self._clear_phones(bell)

    async def _chips_without_replies(self, bell: Doorbell) -> None:
        """Each TV still holding this ring's chip with its replies is sent it
        again without them, for the time it had left (#261: a reply pressed
        after the ring was over could only fail). The TV app replaces a chip
        quietly only this way: the old one cleared, then the new one marked
        `resend`, which it neither pops over a film nor hands the remote. A
        TV that put the chip away no longer holds it, and is sent nothing."""
        from homeframe.tv.pubsub import hub

        left = int(self._chips_until.get(bell.key, 0.0) - self._clock())
        for tv_id, held in list(hub.chips.items()):
            for key in (bell.key, f"{bell.key}-words"):
                chip = held.get(key)
                if not chip or not chip.get("replies"):
                    continue
                again = {k: v for k, v in chip.items() if k not in ("replies", "pip")}
                again.update(seconds=left, resend=True)
                try:
                    await hub.send(tv_id, {"type": "command", "id": uuid.uuid4().hex[:12],
                                           "action": "clear_alert", "data": {"key": key}})
                    if left >= CHIP_WORTH_SECONDS:
                        await hub.send(tv_id, {"type": "command", "id": uuid.uuid4().hex[:12],
                                               "action": "show_alert", "data": again})
                except Exception:  # noqa: BLE001 - a TV not told keeps the chip as it was
                    log.debug("doorbell_tv_chip_resend_failed", tv=tv_id)

    def _clear_phones(self, bell: Doorbell) -> None:
        """Somebody has the door: the message to the people who are out goes."""
        ids = self._phone_messages.pop(bell.entity_id, [])
        if not ids:
            return
        from homeframe.messages.service import messages_of

        service = messages_of(self._ctx)
        for message_id in ids:
            try:
                service.cancel(message_id)
            except Exception as exc:  # noqa: BLE001 - already seen or gone is cleared enough
                log.debug("doorbell_phone_clear_skipped", id=message_id, error=str(exc)[:200])

    def _clear_tvs(self, bell: Doorbell) -> None:
        house = getattr(self._ctx, "house", None)
        if house is None:
            return
        for key in (bell.key, f"{bell.key}-words"):
            house.send_tvs({"action": "clear_alert", "data": {"key": key}}, None)

    async def _who(self, bell: Doorbell) -> None:
        """Ask Frigate who is at the door, a few times while it rings, and
        tell the screens when it knows more. No Frigate, no camera, or a
        Frigate that does not answer: nothing is said, and the ring stays
        "Someone"."""
        frigate = getattr(self._ctx, "frigate", None)
        call_id = self.calls.get(bell.entity_id)
        if frigate is None or not bell.camera or not call_id:
            return
        intercom = self._intercom()
        waited = 0.0
        for at in self.who_after:
            if at > waited:
                await asyncio.sleep(at - waited)
                waited = at
            if not intercom.door_open(call_id):
                return
            try:
                events = await frigate.events(camera=bell.camera, limit=10)
            except Exception as exc:  # noqa: BLE001 - no Frigate is nobody known
                log.debug("doorbell_who_not_known", entity=bell.entity_id, error=str(exc)[:200])
                return
            who = who_is_there(events, now=self._clock())
            if who is not None:
                intercom.door_who(call_id, who)

    def _phones(self, bell: Doorbell, decided: Plan, title: str) -> int:
        if not decided.phones:
            return 0
        from homeframe.messages.service import messages_of

        service = messages_of(self._ctx)
        sent = 0
        kept: list[str] = []
        self._phone_messages[bell.entity_id] = kept
        for entity_id in decided.phones:
            try:
                message = service.send(text=f"{title}.", person=entity_id, deliver="phone",
                                       hours=PHONE_HOURS, sender=bell.name or "Doorbell")
                kept.append(message.id)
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
                 "camera": b.camera or None, "speaker": b.speaker or None,
                 "tts": b.tts or None,
                 "says": f"Someone is at {b.place}"}
                for b in (self.bells.values() if self.bells else self.found())]


def doorbell_of(ctx: Any) -> DoorbellMoment:
    moment = getattr(ctx, "_doorbell_moment", None)
    if moment is None:
        moment = DoorbellMoment(ctx)
        ctx._doorbell_moment = moment  # noqa: SLF001
    return moment
