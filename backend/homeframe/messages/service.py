"""Messages for people and rooms, live: kept, routed, pushed, seen.

The decision of where a message shows is `route.py`'s; this is the wiring
around it (docs/MESSAGES.md):

- **Kept** in the store (`messages` collection, one record): every message
  still waiting or showing, the last few finished ones for the history, and
  the house's privacy setting. A restart routes the live ones again.
- **Routed** on every tick (every few seconds) and at once after a send or a
  Got it, from a `World` gathered here: the walls and tablets with their page
  open (and whether each is in its night or its room asleep), the TVs online,
  Where is everyone's answer for each person, their `person.*` state, and the
  phones of the accounts linked to them.
- **Pushed** to each screen as a `messages` directive holding the whole list
  for that screen, only when it changed; a screen that (re)connects reads
  `GET /api/messages/here`. TVs get a chip (`show_alert`, key `msg:<id>`),
  taken down with `clear_alert`.
- **Seen**: Got it on any screen it shows on (or Back on a TV's chip) ends it
  everywhere, and Home Assistant hears `homeframe_message_seen`.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable
from typing import Any

from homeframe.core.errors import Invalid, NotFound
from homeframe.core.logging import get_logger
from homeframe.messages import route as router
from homeframe.messages import world
from homeframe.messages.model import (
    DEFAULT_HOURS,
    HISTORY,
    MAX_HOURS,
    SCREENS_MAX,
    SHOWN_ON_MAX,
    Message,
    MessageSettings,
)
from homeframe.storage.json_store import JsonCollection, RecordNotFound, StorageError

log = get_logger(__name__)

COLLECTION = "messages"
RECORD_ID = "messages"
SCHEMA_VERSION = 1
TICK_SECONDS = 5.0
SEEN_EVENT = "homeframe_message_seen"
TV_KEY_PREFIX = "msg:"


class MessageService:
    def __init__(
        self,
        ctx: Any,
        collection: JsonCollection | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._ctx = ctx
        self._col = (
            collection
            if collection is not None
            else ctx.store.collection(COLLECTION, current_version=SCHEMA_VERSION)
        )
        self._clock = clock
        self._messages: dict[str, Message] = {}
        self.settings = MessageSettings()
        self._load()
        self._routes: dict[str, router.Route] = {}
        # directive key -> the list it was last pushed.
        self._pushed: dict[str, list[dict[str, Any]]] = {}
        # message id -> the TVs holding its chip.
        self._tv_chips: dict[str, set[str]] = {}
        # Person entities held in the state store for the messages to them.
        self._held: frozenset[str] = frozenset()
        self._task: asyncio.Task | None = None
        # Tests swap the world in; None gathers it from the context.
        self.world: Callable[[], router.World] | None = None
        # Called after every tick with every message (live and finished) and the
        # live ones' routes: the chime on a room's screens (chime.py) and the
        # push to a phone (push.py) follow arrivals and endings from here.
        self.observers: list[Callable[[dict[str, Message], dict[str, router.Route]], None]] = []
        from homeframe.messages.push import PushService

        self.push = PushService(ctx, self)
        self.observers.append(self.push.observe)
        # The same for the Homeframe app on an iPhone or iPad, through Apple's
        # push service; off unless the server has an APNs key (apns.py).
        from homeframe.messages.apns import ApnsService

        self.apns = ApnsService(ctx, self)
        self.observers.append(self.apns.observe)
        from homeframe.messages.chime import MessageChime

        self.chime = MessageChime(ctx, self, clock=clock)
        self.observers.append(self.chime)

    # --- storage ---------------------------------------------------------------

    def _load(self) -> None:
        try:
            record = self._col.get(RECORD_ID)
        except RecordNotFound:
            return
        except StorageError as exc:
            log.error("messages_record_unreadable", error=str(exc))
            return
        try:
            self.settings = MessageSettings.model_validate(record.get("settings") or {})
        except ValueError as exc:
            log.error("messages_settings_invalid", error=str(exc)[:200])
        for raw in record.get("messages") or []:
            try:
                message = Message.model_validate(raw)
            except ValueError as exc:
                log.error("message_invalid", error=str(exc)[:200])
                continue
            self._messages[message.id] = message

    def _save(self) -> None:
        live = [m for m in self._messages.values() if m.live]
        done = sorted(
            (m for m in self._messages.values() if not m.live),
            key=lambda m: m.finished_at or m.sent_at,
            reverse=True,
        )[:HISTORY]
        self._messages = {m.id: m for m in [*live, *done]}
        self._col.put(
            RECORD_ID,
            {
                "settings": self.settings.model_dump(mode="json"),
                "messages": [m.model_dump(mode="json") for m in self._messages.values()],
            },
        )

    # --- lifecycle ---------------------------------------------------------------

    async def start(self) -> None:
        await self.push.start()
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._ticking())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
        states = getattr(self._ctx, "states", None)
        if self._held and states is not None:
            try:
                await states.release(self._held)
            except Exception as exc:  # noqa: BLE001 - shutting down
                log.debug("messages_release_failed", error=str(exc))
        self._held = frozenset()

    async def _ticking(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self._hold_people()
                self.tick()
            except Exception:  # noqa: BLE001 - the next tick tries again
                log.exception("messages_tick_failed")

    async def _hold_people(self) -> None:
        """Keep the `person.*` of every live message to a person in the state
        store: where Where is everyone does not place them, home or out is what
        decides between every screen and waiting."""
        states = getattr(self._ctx, "states", None)
        if states is None:
            return
        wanted = frozenset(
            m.to for m in self._messages.values() if m.live and m.to_kind == "person"
        )
        try:
            if wanted - self._held:
                await states.acquire(wanted - self._held, wait_timeout=1.0)
            if self._held - wanted:
                await states.release(self._held - wanted)
        except Exception as exc:  # noqa: BLE001 - no Home Assistant yet: unknown is fine
            log.debug("messages_acquire_failed", error=str(exc))
        self._held = wanted

    # --- sending -----------------------------------------------------------------

    def people(self) -> list[tuple[str, str]]:
        """The household: (`person.*` entity id, name), by name."""
        return world.household(self._ctx)

    def rooms(self) -> dict[str, str]:
        return world.rooms(self._ctx)

    def find_person(self, wanted: str) -> tuple[str, str]:
        """A person by `person.*` id, object id or name; Invalid when nobody is."""
        key = wanted.strip().casefold()
        for entity_id, name in self.people():
            if key in (
                entity_id.casefold(),
                entity_id.split(".", 1)[-1].casefold(),
                name.casefold(),
            ):
                return entity_id, name
        # Said as a name: `person.robin_doe` reads "robin doe", not an entity id.
        said = wanted.strip().removeprefix("person.").replace("_", " ") or "(nobody)"
        raise Invalid(
            f"There is nobody called {said} here. "
            "Pick a person from Rooms & people."
        )

    def find_room(self, wanted: str) -> tuple[str, str]:
        key = wanted.strip().casefold()
        for room_id, name in self.rooms().items():
            if key in (room_id.casefold(), name.casefold()):
                return room_id, name
        raise Invalid(f"There is no room called {wanted.strip() or '(no room)'} here.")

    def send(
        self,
        *,
        text: str,
        person: str | None = None,
        room: str | None = None,
        urgent: bool = False,
        hours: float | None = None,
        sender: str = "",
        deliver: str | None = None,
        silent: bool = False,
        screens: list[str] | None = None,
        dry_run: bool = False,
    ) -> Message:
        """Keep a new message and route it at once. Invalid: nobody or no room
        by that name, a room with no screens at all, or both or neither; a
        `deliver` that is not one of route.py's, or not for a person, or "phone"
        for a person with no phone.

        `deliver` None is the person's own default (People → the person).
        `screens` (#127): the screens it appears on, panel ids and TV ids, each a
        room's screen of this house (a room's message: of that room); none with
        "phone", which has no screens.
        `dry_run` checks all of that and answers the message it would send,
        without keeping or routing it (a voice test, #70)."""
        words = (text or "").strip()
        if not words:
            raise Invalid("Write a message first.")
        if bool(person) == bool(room):
            raise Invalid("Send a message to one person or one room.")
        if deliver is not None and deliver not in router.DELIVER_CHOICES:
            raise Invalid("Choose where it goes: auto, phone or both.")
        if person:
            to_kind, (to, to_name) = "person", self.find_person(person)
            if deliver == "phone" and not self._has_phone(to):
                raise Invalid(
                    f"{to_name} has no phone with Homeframe. Pair the Homeframe app as "
                    f"{to_name}'s own, sign in on their phone, or set their phone "
                    "notifications under People; or send it where they are."
                )
        else:
            if deliver in ("phone", "both"):
                raise Invalid(
                    "A message to a room shows on its screens: send it to a person for their phone."
                )
            to_kind, (to, to_name) = "room", self.find_room(room or "")
            if not self._room_has_screens(to):
                raise Invalid(f"{to_name} has no screens to show a message on.")
        chosen = self.check_screens(screens or [], room=to if to_kind == "room" else None)
        if chosen and deliver == "phone":
            raise Invalid("A message for their phone only shows on no screens: choose both, "
                          "or no screens.")
        now = self._clock()
        span = DEFAULT_HOURS if hours is None or hours <= 0 else min(float(hours), MAX_HOURS)
        message = Message(
            id=uuid.uuid4().hex[:12],
            to_kind=to_kind,
            to=to,
            to_name=to_name,
            text=words[:300],
            urgent=bool(urgent),
            deliver=deliver,  # type: ignore[arg-type]
            silent=bool(silent),
            screens=chosen,
            sender=sender[:128],
            sent_at=now,
            expires_at=now + span * 3600,
        )
        if dry_run:
            return message
        self._messages[message.id] = message
        log.info("message_sent", id=message.id, to_kind=to_kind, urgent=message.urgent,
                 deliver=deliver or "default", screens=len(chosen))
        self.tick(force_save=True)
        return self._messages[message.id]

    def screens(self) -> list[dict[str, Any]]:
        """The screens a message can be sent to by choice (#127): every room's
        wall, tablet and Frame, and every TV, open or not, by room."""
        rooms = self.rooms()
        out = [
            {"id": p.id, "name": p.name, "room": p.room_id,
             "room_name": rooms.get(p.room_id or "", ""), "kind": "screen",
             "online": bool(self._ctx.directives.has_browser(p.id))}
            for p in self._ctx.panels.list()
            if getattr(p, "use", "room") != "personal"
        ]
        hub = world._hub()  # noqa: SLF001
        for row in world.tv_rows():
            out.append({"id": row["id"], "name": row.get("name") or row["id"],
                        "room": row.get("room"), "room_name": rooms.get(row.get("room") or "", ""),
                        "kind": "tv", "online": bool(hub is not None and hub.online(row["id"]))})
        out.sort(key=lambda s: (s["room_name"].casefold() or "~", s["name"].casefold()))
        return out

    def check_screens(self, wanted: list[str], *, room: str | None = None) -> list[str]:
        """The chosen screens, each once, in the order chosen. Invalid: one this
        house does not have, someone's own app, or not in the message's room."""
        ids = list(dict.fromkeys(str(w).strip() for w in wanted if str(w).strip()))
        if not ids:
            return []
        if len(ids) > SCREENS_MAX:
            raise Invalid(f"Choose at most {SCREENS_MAX} screens.")
        known = {s["id"]: s for s in self.screens()}
        for screen_id in ids:
            found = known.get(screen_id)
            if found is None:
                raise Invalid("One of the chosen screens is not in the house any more.")
            if room is not None and found["room"] != room:
                raise Invalid(f"{found['name']} is not in that room.")
        return ids

    def has_phone(self, entity_id: str) -> bool:
        """Whether a message for this person's phone can reach one."""
        return self._has_phone(entity_id)

    def _has_phone(self, entity_id: str) -> bool:
        house = self.world() if self.world is not None else self.gather()
        person = house.people.get(entity_id)
        return bool(person is not None and person.has_phone)

    def _room_has_screens(self, room_id: str) -> bool:
        if any(p.room_id == room_id for p in self._ctx.panels.list()):
            return True
        return any(row.get("room") == room_id for row in world.tv_rows())

    # --- the screens' side ----------------------------------------------------------

    def for_key(self, key: str) -> list[dict[str, Any]]:
        """What the screen (or phone) under this directive key shows now, newest first."""
        out = []
        for message in sorted(self._messages.values(), key=lambda m: m.sent_at, reverse=True):
            delivery = self._routes.get(message.id, router.Route()).delivery(key)
            if message.live and delivery is not None:
                out.append(message.for_screen(masked=delivery.masked))
        return out

    def reveal(self, message_id: str, key: str) -> str:
        """The words of a message shown here without them (Show)."""
        message = self._messages.get(message_id)
        if (
            message is None
            or not message.live
            or self._routes.get(message_id, router.Route()).delivery(key) is None
        ):
            raise NotFound("That message is not on this screen any more.")
        log.info("message_shown", id=message_id, screen=key)
        return message.text

    async def acknowledge(self, message_id: str, key: str) -> Message:
        """Got it on the screen under `key`: gone from every screen, and Home
        Assistant hears it."""
        message = self._messages.get(message_id)
        delivery = self._routes.get(message_id, router.Route()).delivery(key)
        if message is None or not message.live or delivery is None:
            raise NotFound("That message is not on this screen any more.")
        return await self._seen(message, delivery.name, by=key)

    async def seen_on_tv(self, key: str, tv_id: str) -> bool:
        """A TV's chip put away (Back): seen, if that TV was showing it."""
        message_id = key.removeprefix(TV_KEY_PREFIX)
        message = self._messages.get(message_id)
        held = self._tv_chips.get(message_id, set())
        if not key.startswith(TV_KEY_PREFIX) or message is None or not message.live:
            return False
        if tv_id not in held:
            return False
        held.discard(tv_id)
        name = next(
            (
                d.name
                for d in self._routes.get(message_id, router.Route()).deliveries
                if d.key == tv_id
            ),
            tv_id,
        )
        await self._seen(message, name, by=f"tv:{tv_id}")
        return True

    async def seen_on_phone(self, message_id: str, via: str) -> bool:
        """A notification on their phone tapped or answered (push.py): seen,
        if it went (or goes) to their phone."""
        message = self._messages.get(message_id)
        found = self._routes.get(message_id, router.Route())
        # Sent while they were away, it is still on their phone after they
        # come home and the route no longer pushes (`message.pushed`).
        if message is None or not message.live or not (found.pushed or message.pushed):
            return False
        name = next((d.name for d in found.deliveries if d.kind == "push"), "their phone")
        await self._seen(message, name, by=via)
        return True

    def message(self, message_id: str) -> Message | None:
        return self._messages.get(message_id)

    def mark_pushed(self, message_id: str, channels: list[str]) -> None:
        """push.py sent it to these notification services: kept, so a restart
        never notifies twice."""
        message = self._messages.get(message_id)
        if message is None or not channels:
            return
        merged = sorted(set(message.pushed) | set(channels))[:4]
        self._messages[message_id] = message.model_copy(update={"pushed": merged})
        try:
            self._save()
        except StorageError as exc:
            log.error("messages_not_saved", error=str(exc))

    async def _seen(self, message: Message, screen: str, *, by: str) -> Message:
        self._finish(message, "seen", seen_on=screen)
        log.info("message_seen", id=message.id, by=by)
        self.tick(force_save=True)
        ha = getattr(self._ctx, "ha", None)
        if ha is not None and getattr(ha, "is_connected", False):
            try:
                await ha.send_command(
                    "fire_event",
                    event_type=SEEN_EVENT,
                    event_data={"id": message.id, "to": message.to, "screen": screen},
                )
            except Exception as exc:  # noqa: BLE001 - the screens have cleared it already
                log.info("message_seen_event_not_sent", id=message.id, error=str(exc))
        return self._messages[message.id]

    def cancel(self, message_id: str) -> Message:
        message = self._messages.get(message_id)
        if message is None or not message.live:
            raise NotFound("That message has already gone.")
        self._finish(message, "canceled")
        self.tick(force_save=True)
        return self._messages[message_id]

    def _finish(self, message: Message, status: str, *, seen_on: str = "") -> None:
        self._messages[message.id] = message.model_copy(
            update={
                "status": status,
                "finished_at": self._clock(),
                "seen_on": seen_on[:128],
                "reason": "",
            }
        )

    def for_person(self, entity_id: str, *, limit: int = 5, days: float = 7.0) -> list[Message]:
        """The latest messages sent to this person (live or not), newest first,
        from the last `days`: their own phone's messages widget (#241)."""
        since = self._clock() - days * 86400
        mine = [m for m in self._messages.values()
                if m.to_kind == "person" and m.to == entity_id and m.sent_at >= since]
        mine.sort(key=lambda m: m.sent_at, reverse=True)
        return mine[:limit]

    def history(self) -> list[dict[str, Any]]:
        ordered = sorted(self._messages.values(), key=lambda m: m.sent_at, reverse=True)
        return [m.for_admin() for m in ordered]

    def set_privacy(self, privacy: str) -> MessageSettings:
        if privacy not in router.PRIVACY_CHOICES:
            raise Invalid("Choose when, always or never.")
        self.settings = self.settings.model_copy(update={"privacy": privacy})
        self.tick(force_save=True)
        return self.settings

    def set_chime(self, chime: bool) -> MessageSettings:
        self.settings = self.settings.model_copy(update={"chime": bool(chime)})
        self.tick(force_save=True)
        return self.settings

    # --- the tick ------------------------------------------------------------------

    def tick(self, *, force_save: bool = False) -> None:
        """Expire, route every live message again, and push what changed."""
        now = self._clock()
        changed = force_save
        for message in list(self._messages.values()):
            if message.live and message.expires_at <= now:
                self._finish(message, "expired")
                changed = True
        house = self.world() if self.world is not None else self.gather()
        routes: dict[str, router.Route] = {}
        for message in self._messages.values():
            if not message.live:
                continue
            found = router.route(
                router.Addressed(
                    message.to_kind, message.to, message.to_name, message.urgent, message.deliver,
                    tuple(message.screens),
                ),
                house,
            )
            routes[message.id] = found
            status = "showing" if found.showing else "waiting"
            shown = list(message.shown_on)
            for delivery in found.deliveries:
                if delivery.name not in shown and len(shown) < SHOWN_ON_MAX:
                    shown.append(delivery.name)
            if (status, found.reason, shown) != (message.status, message.reason, message.shown_on):
                self._messages[message.id] = message.model_copy(
                    update={"status": status, "reason": found.reason[:300], "shown_on": shown}
                )
                changed = True
        self._routes = routes
        self._push()
        self._sync_tvs()
        for observer in list(self.observers):
            try:
                observer(dict(self._messages), dict(routes))
            except Exception:  # noqa: BLE001 - a chime or a push never stops the screens
                log.exception("messages_observer_failed")
        if changed:
            try:
                self._save()
            except StorageError as exc:
                log.error("messages_not_saved", error=str(exc))

    def _push(self) -> None:
        keys = set(self._pushed)
        for found in self._routes.values():
            keys |= found.keys()
        directives = self._ctx.directives
        for key in keys:
            now = self.for_key(key)
            if self._pushed.get(key) == now:
                continue
            if now:
                self._pushed[key] = now
            else:
                self._pushed.pop(key, None)
            directives.send(key, {"type": "messages", "messages": now})

    def _sync_tvs(self) -> None:
        house = getattr(self._ctx, "house", None)
        send = getattr(house, "send_tvs", None)
        wanted: dict[str, set[str]] = {}
        for message_id, found in self._routes.items():
            tvs = {d.key for d in found.deliveries if d.kind == "tv"}
            if tvs:
                wanted[message_id] = tvs
        for message_id in set(self._tv_chips) | set(wanted):
            had = self._tv_chips.get(message_id, set())
            now = wanted.get(message_id, set())
            key = f"{TV_KEY_PREFIX}{message_id}"
            message = self._messages.get(message_id)
            if send is not None and message is not None:
                for tv_id in sorted(now - had):
                    send(
                        {
                            "action": "show_alert",
                            "data": {
                                "key": key,
                                "kind": "message",
                                "title": _for(message),
                                "message": message.text,
                                "camera": "",
                                "seconds": 0,
                                "severity": "warn" if message.urgent else "info",
                                "actions": [],
                            },
                        },
                        [tv_id],
                    )
            if send is not None:
                for tv_id in sorted(had - now):
                    send({"action": "clear_alert", "data": {"key": key}}, [tv_id])
            if now:
                self._tv_chips[message_id] = set(now)
            else:
                self._tv_chips.pop(message_id, None)

    def gather(self) -> router.World:
        return world.gather(
            self._ctx, people=self.people(), rooms=self.rooms(), privacy=self.settings.privacy
        )


def _for(message: Message) -> str:
    return message.to_name if message.to_kind == "room" else f"For {message.to_name}"


def messages_of(ctx: Any) -> MessageService:
    """The one service per context, made on first use (as sleep_of)."""
    service = getattr(ctx, "_messages", None)
    if service is None:
        service = MessageService(ctx)
        ctx._messages = service  # noqa: SLF001
    return service
