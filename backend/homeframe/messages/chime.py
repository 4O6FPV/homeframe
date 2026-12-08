"""A chime when a message arrives on a room's screen (docs/MESSAGES.md, "A chime").

A message waits politely on the glass, and glass nobody is looking at says
nothing: so where a message first shows on a room's screen or TV, that room
hears one soft chime. It is decided here, from what the service routed on each
tick (`MessageService.observers`), and nothing else:

- **Once per screen.** A message chimes on a screen the first time it shows
  there. A screen that reconnects, a push of the same list, or a restart does
  not chime again; a message that follows its person into another room chimes
  there once.
- **Not on a phone.** A phone gets its own notification sound (push.py); a
  `phone` delivery never chimes here.
- **Only what is for the room.** A private message on every screen in the house
  ("Message for Sam", masked) does not chime anywhere unless it is urgent: the
  same line as waking a resting screen (frontend core/messages.js).
- **Off switches.** A `silent` message, the house's setting (Send a message →
  Chime on screens) and the screen's own (its console → Message chime).
- **Quiet hours** come from the route: a screen in its night or a room asleep
  gets no message unless it is urgent, so it gets no chime either; an urgent
  one chimes even at night, as an urgent alert does. The room's speaker is
  never chimed in a room that is asleep unless the message is urgent.
- **Urgent repeats once.** An urgent message still showing and not seen
  `REPEAT_AFTER` seconds after its first chime chimes once more there.

How it sounds, by what the screen is:

- **A Pi or the Homeframe tablet app** (`kind == "agent"`): the page plays a
  soft two-note chime itself (`message_chime` directive to its browser,
  frontend core/message-chime.js). Both are launched to allow sound without a
  touch (the Pi's `--autoplay-policy`, the app's WebView setting).
- **A TV** with the Homeframe app: its own soft chime (the bridge's `chime`
  command), at the TV's volume, beside the message chip.
- **Anything else** (Fully Kiosk, another kiosk app, a plain browser): the page
  cannot be trusted to sound, so the room's voice speaker (an
  `assist_satellite` in that area) plays a short chime clip as an announcement,
  which dips any music rather than speaking over it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

#: An urgent message not seen by then chimes once more.
REPEAT_AFTER = 30.0
#: The page's chime, at this share of full scale: soft, because a bedside
#: tablet's media stream sits at 100%.
SCREEN_LEVEL = 0.15
#: How long a tablet used as a speaker dips its music for a chime (`speaker_duck`).
SPEAKER_DUCK_SECONDS = 3
CALLER = "messages:chime"


@dataclass(frozen=True)
class Ring:
    """One chime for one message: where, and how."""

    message_id: str
    screens: tuple[str, ...] = ()  # panel ids whose page plays it
    tvs: tuple[str, ...] = ()  # TV ids that play their own
    speakers: tuple[str, ...] = ()  # assist_satellite entity ids
    urgent: bool = False
    repeat: bool = False


class MessageChime:
    """The service's observer that chimes arrivals (`__call__`), with the
    sound itself behind `ring` (swapped in tests)."""

    def __init__(self, ctx: Any, service: Any, *, clock: Callable[[], float]) -> None:
        self._ctx = ctx
        self._service = service
        self._clock = clock
        # Messages sent before this existed (kept over a restart) never chime.
        self._since = clock()
        # message id -> the delivery keys (screens and TVs) it has chimed on.
        self._heard: dict[str, set[str]] = {}
        # message id -> when it first chimed, until it repeats (urgent only).
        self._first: dict[str, float] = {}
        self._repeated: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        # Tests read what rang.
        self.rung: list[Ring] = []

    # --- the decision -------------------------------------------------------------

    def __call__(self, messages: dict[str, Any], routes: dict[str, Any]) -> None:
        now = self._clock()
        house_on = bool(getattr(self._service.settings, "chime", True))
        for message_id in [m for m in self._heard if m not in routes]:
            self._forget(message_id)
        for message_id, found in routes.items():
            message = messages.get(message_id)
            if message is None or not message.live:
                continue
            targets = self._targets(message, found)
            heard = self._heard.setdefault(message_id, set())
            fresh = [key for key in targets if key not in heard]
            heard.update(targets)
            quiet = (
                message.silent
                or not house_on
                or message.sent_at < self._since
            )
            if quiet:
                continue
            if fresh:
                self._ring(message, fresh, targets, repeat=False)
                self._first.setdefault(message_id, now)
            elif (
                message.urgent
                and message_id in self._first
                and message_id not in self._repeated
                and now - self._first[message_id] >= REPEAT_AFTER
                and message.status == "showing"
                and targets
            ):
                self._repeated.add(message_id)
                self._ring(message, list(targets), targets, repeat=True)

    def _forget(self, message_id: str) -> None:
        self._heard.pop(message_id, None)
        self._first.pop(message_id, None)
        self._repeated.discard(message_id)

    def _targets(self, message: Any, found: Any) -> dict[str, Any]:
        """The screens and TVs this message may chime on now, by delivery key."""
        out: dict[str, Any] = {}
        for delivery in getattr(found, "deliveries", ()):
            if delivery.kind not in ("screen", "tv"):
                continue  # a phone makes its own sound
            if delivery.masked and not message.urgent:
                continue  # "Message for Sam" on every screen: no chime
            if delivery.kind == "screen" and not self._screen_on(delivery.key):
                continue
            out[delivery.key] = delivery
        return out

    def _panel(self, key: str) -> Any:
        panels = getattr(self._ctx, "panels", None)
        try:
            return panels.get(key) if panels is not None else None
        except Exception:  # noqa: BLE001 - an unreadable panel is not a chime
            return None

    def _screen_on(self, key: str) -> bool:
        panel = self._panel(key)
        return panel is None or bool(getattr(panel, "message_chime", True))

    def _is_speaker(self, key: str) -> bool:
        """A Homeframe tablet used as a speaker (models/panel.py `TabletSpeaker`)."""
        speaker = getattr(self._panel(key), "tablet_speaker", None)
        return bool(getattr(speaker, "enabled", False))

    def _ducks(self, key: str) -> bool:
        """A speaker tablet whose household has not turned ducking off."""
        speaker = getattr(self._panel(key), "tablet_speaker", None)
        return self._is_speaker(key) and bool(getattr(speaker, "duck", True))

    def _sounds_itself(self, key: str) -> bool:
        """A Pi or the Homeframe tablet app: launched to play without a touch."""
        panel = self._panel(key)
        return panel is not None and getattr(panel, "kind", "agent") == "agent"

    def _ring(
        self, message: Any, fresh: list[str], targets: dict[str, Any], *, repeat: bool
    ) -> None:
        screens: list[str] = []
        tvs: list[str] = []
        need_speaker: set[str] = set()
        for key in fresh:
            delivery = targets[key]
            if delivery.kind == "tv":
                tvs.append(key)
            elif self._sounds_itself(key):
                screens.append(key)
            else:
                room = getattr(self._panel(key), "room_id", None)
                if room:
                    need_speaker.add(room)
        # A room that already hears the chime from a screen or a TV there does
        # not need its speaker too.
        sounding_rooms = {getattr(self._panel(k), "room_id", None) for k in screens}
        sounding_rooms |= {self._tv_room(t) for t in tvs}
        speakers: list[str] = []
        for room in sorted(need_speaker - sounding_rooms):
            if not message.urgent and self._asleep(room):
                continue
            speakers.extend(self._speakers_in(room))
        ring = Ring(
            message.id, tuple(sorted(screens)), tuple(sorted(tvs)), tuple(sorted(set(speakers))),
            bool(message.urgent), repeat,
        )
        if not (ring.screens or ring.tvs or ring.speakers):
            return
        self.rung.append(ring)
        log.info("message_chime", id=message.id, screens=len(ring.screens), tvs=len(ring.tvs),
                 speakers=len(ring.speakers), repeat=repeat)
        self.play(ring)

    # --- the sound ----------------------------------------------------------------

    def play(self, ring: Ring) -> None:
        directives = getattr(self._ctx, "directives", None)
        for key in ring.screens:
            if directives is not None:
                directives.send(key, {
                    "type": "message_chime",
                    "id": ring.message_id,
                    "urgent": ring.urgent,
                    "repeat": ring.repeat,
                    "level": SCREEN_LEVEL,
                })
                # A tablet that is a speaker (#85) dips its music while its page
                # chimes: the page cannot tell the app, so the server does.
                if self._ducks(key):
                    directives.send(key, {"type": "speaker_duck", "seconds": SPEAKER_DUCK_SECONDS})
        house = getattr(self._ctx, "house", None)
        send = getattr(house, "send_tvs", None)
        if send is not None:
            for tv_id in ring.tvs:
                send({"action": "chime", "data": {"key": f"msg:{ring.message_id}"}}, [tv_id])
        if ring.speakers:
            self._spawn(self._announce(list(ring.speakers)))

    async def _announce(self, entity_ids: list[str]) -> None:
        from homeframe.alarms.effects import speaker_base
        from homeframe.voice.listen import CHIME_PATH, CHIME_URL

        base = speaker_base(getattr(self._ctx, "settings", None))
        media_id = f"{base}{CHIME_PATH}" if base else CHIME_URL
        services = getattr(self._ctx, "services", None)
        if services is None:
            return
        try:
            result = await services.call(
                "assist_satellite",
                "announce",
                service_data={"media_id": media_id, "preannounce": False},
                target={"entity_id": entity_ids},
                caller=CALLER,
            )
            if not getattr(result, "ok", False):
                log.info("message_chime_speaker_failed", error=getattr(result, "error", ""))
        except Exception as exc:  # noqa: BLE001 - the message still shows
            log.info("message_chime_speaker_failed", error=str(exc))

    def _spawn(self, coro: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()  # no loop (a synchronous test): nothing could be called anyway
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- the house ----------------------------------------------------------------

    def _tv_room(self, tv_id: str) -> str | None:
        from homeframe.messages.world import tv_rows

        return next((row.get("room") for row in tv_rows() if row.get("id") == tv_id), None)

    def _asleep(self, room_id: str) -> bool:
        from homeframe.messages.world import room_asleep

        return room_asleep(self._ctx, room_id)

    def _speakers_in(self, room_id: str) -> list[str]:
        """The room's voice speakers (as the intercom's): `assist_satellite`s in
        its area, the Homeframe tablet app's own left out (it is a screen)."""
        snapshot = getattr(getattr(self._ctx, "registry", None), "snapshot", None)
        out = []
        for entity in (getattr(snapshot, "entities", None) or {}).values():
            if entity.domain != "assist_satellite" or entity.disabled:
                continue
            if getattr(entity, "area_id", None) != room_id:
                continue
            if str(getattr(entity, "device_name", None) or entity.name or "").lower().startswith(
                "homeframe"
            ):
                continue
            out.append(entity.entity_id)
        return sorted(out)
