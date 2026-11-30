"""Calls between rooms: who can be called, the ring, the call, the end.

Three kinds of end, by what their microphone can do today:

- **screen**: the Homeframe tablet app (`Panel.platform` android, reporting
  `intercom`). Live both ways; the app does the audio, the page draws.
- **phone**: a signed-in household member's browser. Live where the browser
  gives a microphone (the https address); listen-only where it does not.
- **puck**: a Home Assistant `assist_satellite` in an area. Its microphone
  belongs to the assist pipeline, so a call to it is a walkie-talkie: the
  caller's clip is announced there, and "reply …" comes back as text.

A Pi panel has no microphone and is no end at all.

The server only relays audio (api/intercom.py, 16 kHz mono PCM16 frames) and
keeps none of it: a call is logged — who, whom, how long — and never recorded.
Nothing opens a microphone without the callee hearing a chime and seeing the
red bar: auto-answer (`Panel.intercom_auto_answer`, off unless set) skips the
Answer button, never the ring or the bar.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from homeframe.core.logging import get_logger
from homeframe.rules.presence import viewer_key

log = get_logger(__name__)

RING_SECONDS = 30
MAX_CALL_SECONDS = 600
# A live call whose end has no audio socket this long (never came, or went)
# is over: a tablet that lost Wi-Fi must not hold the other end's microphone.
AUDIO_GRACE_SECONDS = 15
# A walkie-talkie call: the caller has this long to send the clip, and the
# puck's room this long to reply.
RECORD_SECONDS = 60
REPLY_WAIT_SECONDS = 120
CLIP_KEEP_SECONDS = 600
#: The call target that is every room's speaker at once.
EVERYONE = "everyone"
# 20 seconds of 16 kHz mono PCM16, plus a header.
MAX_CLIP_BYTES = 20 * 32_000 + 1_024
MAX_FRAME_BYTES = 8_192
# Ended calls stay answerable to "what happened" this long, then go.
ENDED_KEEP_SECONDS = 60

EndKind = Literal["screen", "phone", "puck"]
ACTIVE = ("ringing", "live", "recording", "sending", "waiting")


class IntercomError(Exception):
    def __init__(self, status: int, message: str, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class End:
    key: str  # "panel:<id>", "user:<id>", "puck:<entity_id>"
    kind: EndKind
    name: str
    room_id: str | None = None
    # Where its directives go: a panel id, a phone's viewer key; none for a puck.
    bus: str | None = None

    def public(self) -> dict[str, Any]:
        return {"id": self.key, "kind": self.kind, "name": self.name, "room": self.room_id}


@dataclass
class Call:
    id: str
    caller: End
    callee: End
    mode: Literal["live", "walkie"]
    state: str
    urgent: bool
    created: float
    started_ms: int
    answered: float | None = None
    ended: float | None = None
    reason: str | None = None
    auto: bool = False
    reply: str | None = None
    attached: dict[str, float] = field(default_factory=dict)
    detached: dict[str, float] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.state in ACTIVE

    def has(self, end_key: str) -> bool:
        return end_key in (self.caller.key, self.callee.key)

    def peer_of(self, end_key: str) -> End:
        return self.callee if end_key == self.caller.key else self.caller


def _puck_name(entity: Any) -> str:
    return str(getattr(entity, "area_name", None) or getattr(entity, "name", "") or "Speaker")


class Intercom:
    def __init__(
        self,
        ctx: Any,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._ctx = ctx
        self._clock = clock
        self._wall = wall
        self._calls: dict[str, Call] = {}
        # (call id, end key) -> push(bytes): the audio socket of one end.
        self._audio: dict[tuple[str, str], Callable[[bytes], None]] = {}
        # token -> (wav bytes, expires at): clips a puck fetches once.
        self._clips: dict[str, tuple[bytes, float]] = {}
        self._task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()

    # --- the ends --------------------------------------------------------------

    def screen_end(self, panel: Any) -> End:
        # Called by its room, the way people say it: "On a call with Living Room
        # Tablet · …" ran out of room before its timer (2026-11-03).
        room = None
        if panel.room_id:
            try:
                room = self._ctx.panels.get_room(panel.room_id)
            except Exception:  # noqa: BLE001 - a name is not worth failing a call over
                room = None
        name = getattr(room, "name", None) or panel.name
        return End(f"panel:{panel.id}", "screen", name, panel.room_id, panel.id)

    def phone_end(self, user: Any) -> End:
        return End(f"user:{user.id}", "phone", f"{user.name}'s phone", None, viewer_key(user.id))

    def end_of(self, who: Any) -> End:
        """The end a request comes from: a panel, or a signed-in person."""
        if hasattr(who, "password_hash"):
            return self.phone_end(who)
        return self.screen_end(who)

    def can_talk(self, panel: Any) -> bool:
        """A screen with a microphone the intercom can use, connected now."""
        android = getattr(panel, "android", None)
        said = (
            android.get("intercom")
            if isinstance(android, dict)
            else getattr(android, "intercom", None)
        )
        return (
            getattr(panel, "platform", None) == "android"
            and bool(said)
            and self._ctx.directives.has_agent(panel.id)
        )

    def caller_ok(self, who: Any) -> bool:
        if hasattr(who, "password_hash"):
            return True
        return self.can_talk(who)

    def _screens_in(self, room_id: str) -> list[Any]:
        return [p for p in self._ctx.panels.list() if p.room_id == room_id and self.can_talk(p)]

    def _pucks_in(self, room_id: str) -> list[Any]:
        registry = getattr(self._ctx, "registry", None)
        snapshot = getattr(registry, "snapshot", None)
        entities = getattr(snapshot, "entities", None) or {}
        out = []
        for entity in entities.values():
            if entity.domain != "assist_satellite" or entity.disabled or entity.area_id != room_id:
                continue
            # The tablet app is a satellite too; it is called as a screen.
            if str(entity.device_name or entity.name or "").lower().startswith("homeframe"):
                continue
            out.append(entity)
        return sorted(out, key=lambda e: e.entity_id)

    def _phones(self) -> list[End]:
        """The phones of the household's people, signed in now. An account
        nobody has linked to a person (the operator, an automation checking a
        board from a laptop) is not somebody to call: the bedside offered
        "Claude (automation)'s phone" while a test browser was open
        (2026-11-27)."""
        users = self._ctx.users
        out = []
        for user_id in users.list_ids():
            user = users.get(user_id)
            if user is None or not getattr(user, "person_entity_id", None):
                continue
            if self._ctx.directives.is_connected(viewer_key(user.id)):
                out.append(self.phone_end(user))
        return out

    def _everyone(self, caller: End, *, urgent: bool) -> list[str]:
        """Every room's speaker but the caller's own, rooms asleep left out
        unless urgent: "everyone" is one message, played on each of them."""
        out = []
        for room in self._ctx.panels.list_rooms():
            if caller.room_id and room.id == caller.room_id:
                continue
            for puck in self._pucks_in(room.id):
                end = End(f"puck:{puck.entity_id}", "puck", _puck_name(puck), room.id, None)
                if urgent or not self._asleep(end):
                    out.append(puck.entity_id)
        return sorted(out)

    def resolve(self, target: str, *, besides: str | None = None) -> End | None:
        if target == EVERYONE:
            return End(EVERYONE, "puck", "Everyone", None, None)
        kind, _, ident = target.partition(":")
        if kind == "room":
            for panel in self._screens_in(ident):
                end = self.screen_end(panel)
                if end.key != besides:
                    return end
            for puck in self._pucks_in(ident):
                return End(f"puck:{puck.entity_id}", "puck", _puck_name(puck), ident, None)
            return None
        if kind == "user":
            return next((e for e in self._phones() if e.key == target and e.key != besides), None)
        if kind == "panel":
            panel = self._ctx.panels.get(ident)
            if panel is not None and self.can_talk(panel) and target != besides:
                return self.screen_end(panel)
        return None

    def directory(self, asker: End) -> list[dict[str, Any]]:
        """Who this end can call: everyone (a message to every room's speaker),
        rooms (live or walkie-talkie), then phones."""
        out = []
        if len(self._everyone(asker, urgent=True)) >= 2:
            out.append({"target": EVERYONE, "name": "Everyone", "how": "walkie",
                        "busy": False, "asleep": False})
        for room in sorted(self._ctx.panels.list_rooms(), key=lambda r: r.name.lower()):
            if asker.room_id and room.id == asker.room_id:
                continue
            end = self.resolve(f"room:{room.id}", besides=asker.key)
            if end is None or end.key == asker.key:
                continue
            out.append(
                {
                    "target": f"room:{room.id}",
                    "name": room.name,
                    "how": "walkie" if end.kind == "puck" else "live",
                    "busy": self._busy(end.key),
                    "asleep": self._asleep(end),
                }
            )
        for phone in self._phones():
            if phone.key != asker.key:
                out.append(
                    {
                        "target": phone.key,
                        "name": phone.name,
                        "how": "live",
                        "busy": self._busy(phone.key),
                        "asleep": False,
                    }
                )
        return out

    # --- refusals ----------------------------------------------------------------

    def _active_for(self, end_key: str) -> Call | None:
        return next((c for c in self._calls.values() if c.active and c.has(end_key)), None)

    def _busy(self, end_key: str) -> bool:
        if self._active_for(end_key) is not None:
            return True
        if end_key.startswith("panel:"):
            return self._alarm_ringing(end_key.removeprefix("panel:"))
        return False

    def _alarm_ringing(self, panel_id: str) -> bool:
        try:
            from homeframe.alarms.service import alarms_of

            ringing = alarms_of(self._ctx).state().get("ringing") or []
        except Exception:  # noqa: BLE001 - no alarms is no alarm ringing
            return False
        return any(panel_id in (ring.get("panels") or []) for ring in ringing)

    def _asleep(self, end: End) -> bool:
        """The room is asleep, or its screen is in its night."""
        if end.room_id:
            try:
                from homeframe.sleep.service import sleep_of

                view = sleep_of(self._ctx).room_view(end.room_id)
                if (view.get("sleep") or {}).get("state") == "asleep":
                    return True
            except Exception:  # noqa: BLE001, S110 - no sleep model says nothing
                pass
        if end.kind == "screen" and end.bus:
            panel = self._ctx.panels.get(end.bus)
            screens = getattr(self._ctx, "screens", None)
            if panel is not None and screens is not None:
                try:
                    return bool(screens.is_night(panel))
                except Exception:  # noqa: BLE001
                    return False
        return False

    # --- placing and answering --------------------------------------------------

    def place(self, caller: End, target: str, *, urgent: bool = False) -> dict[str, Any]:
        if self._active_for(caller.key) is not None:
            raise IntercomError(409, "You're already on a call", "caller_busy")
        callee = self.resolve(target, besides=caller.key)
        if callee is None:
            raise IntercomError(404, "There's nobody to call there", "nobody")
        if callee.key == EVERYONE and not self._everyone(caller, urgent=urgent):
            raise IntercomError(409, "Every room is asleep", "asleep")
        if self._busy(callee.key):
            raise IntercomError(409, f"{callee.name} is busy", "busy")
        if not urgent and self._asleep(callee):
            raise IntercomError(409, f"{callee.name} is asleep", "asleep")
        now = self._clock()
        walkie = callee.kind == "puck"
        call = Call(
            id=secrets.token_hex(8),
            caller=caller,
            callee=callee,
            mode="walkie" if walkie else "live",
            state="recording" if walkie else "ringing",
            urgent=urgent,
            created=now,
            started_ms=int(self._wall() * 1000),
        )
        if not walkie and callee.kind == "screen":
            panel = self._ctx.panels.get(callee.bus)
            if panel is not None and getattr(panel, "intercom_auto_answer", False):
                call.state, call.answered, call.auto = "live", now, True
        self._calls[call.id] = call
        log.info(
            "intercom_call_placed",
            call=call.id,
            caller=caller.key,
            callee=callee.key,
            mode=call.mode,
            urgent=urgent,
            auto=call.auto,
        )
        self._record(call, "placed")
        self._push(call)
        return self.view(call, caller.key)

    def _get(self, call_id: str, end_key: str) -> Call:
        call = self._calls.get(call_id)
        if call is None or not call.has(end_key):
            raise IntercomError(404, "No such call", "no_call")
        return call

    def answer(self, call_id: str, end: End) -> dict[str, Any]:
        call = self._get(call_id, end.key)
        if call.callee.key != end.key or call.state != "ringing":
            raise IntercomError(409, "That call isn't ringing here", "not_ringing")
        call.state, call.answered = "live", self._clock()
        log.info("intercom_call_answered", call=call.id)
        self._record(call, "answered")
        self._push(call)
        return self.view(call, end.key)

    def decline(self, call_id: str, end: End) -> dict[str, Any]:
        call = self._get(call_id, end.key)
        if call.callee.key != end.key or call.state != "ringing":
            raise IntercomError(409, "That call isn't ringing here", "not_ringing")
        self._end(call, "declined")
        return self.view(call, end.key)

    def hangup(self, call_id: str, end: End) -> dict[str, Any]:
        call = self._get(call_id, end.key)
        if call.active:
            self._end(call, "hung_up")
        return self.view(call, end.key)

    def _end(self, call: Call, reason: str) -> None:
        if not call.active:
            return
        call.state, call.reason, call.ended = "ended", reason, self._clock()
        seconds = round(call.ended - call.answered) if call.answered else 0
        log.info("intercom_call_ended", call=call.id, reason=reason, seconds=seconds)
        self._record(call, "ended", reason=reason, seconds=seconds)
        self._push(call)
        for key in [k for k in self._audio if k[0] == call.id]:
            self._audio.pop(key, None)

    # --- the walkie-talkie leg ------------------------------------------------------

    def finish_recording(self, call_id: str, end: End) -> dict[str, Any]:
        """The caller pressed Send: the tablet app stops recording and uploads."""
        call = self._get(call_id, end.key)
        if call.mode != "walkie" or call.caller.key != end.key or call.state != "recording":
            raise IntercomError(409, "That call isn't waiting for a message", "not_recording")
        call.state = "sending"
        self._push(call)
        return self.view(call, end.key)

    def is_live(self, call_id: str) -> bool:
        call = self._calls.get(call_id)
        return call is not None and call.state in ("ringing", "live")

    async def send_clip(self, call_id: str, end: End, wav: bytes) -> dict[str, Any]:
        call = self._get(call_id, end.key)
        if (
            call.mode != "walkie"
            or call.caller.key != end.key
            or call.state not in ("recording", "sending")
        ):
            raise IntercomError(409, "That call isn't waiting for a message", "not_recording")
        if not wav or len(wav) > MAX_CLIP_BYTES or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            raise IntercomError(422, "Send a WAV of 20 seconds or less", "bad_clip")
        from homeframe.alarms.effects import speaker_base

        base = speaker_base(self._ctx.settings)
        if base is None:
            raise IntercomError(
                503, "Speakers can't reach Homeframe: add this server's local IP address and "
                "port to Allowed hosts under Settings → Network.", "no_base")
        token = secrets.token_hex(16)
        self._clips[token] = (wav, self._clock() + CLIP_KEEP_SECONDS)
        entity_id: str | list[str] = call.callee.key.removeprefix("puck:")
        if call.callee.key == EVERYONE:
            entity_id = self._everyone(call.caller, urgent=call.urgent)
            if not entity_id:
                self._end(call, "failed")
                raise IntercomError(409, "Every room is asleep", "asleep")
        result = await self._ctx.services.call(
            "assist_satellite",
            "announce",
            service_data={
                "media_id": f"{base}/api/intercom/clips/{token}.wav",
                "preannounce": True,
            },
            target={"entity_id": entity_id},
            caller=f"intercom:{end.key}",
        )
        if not getattr(result, "ok", False):
            self._end(call, "failed")
            raise IntercomError(
                502, f"{call.callee.name} didn't take the message", "announce_failed"
            )
        call.state, call.answered = "waiting", self._clock()
        self._record(call, "sent")
        self._push(call)
        return self.view(call, end.key)

    def clip(self, token: str) -> bytes | None:
        found = self._clips.get(token)
        if found is None or found[1] < self._clock():
            return None
        return found[0]

    def reply(self, area_id: str, text: str) -> bool:
        """ "Okay Nabu, reply …" in a room a message was sent to: back to the caller."""
        text = " ".join(str(text or "").split())[:300]
        waiting = [
            c for c in self._calls.values() if c.state == "waiting" and c.callee.room_id == area_id
        ]
        if not waiting or not text:
            return False
        call = max(waiting, key=lambda c: c.created)
        call.reply = text
        self._end(call, "replied")
        return True

    # --- by voice, from Home Assistant -------------------------------------------

    def _screen_in_area(self, area_id: str) -> End | None:
        screens = self._screens_in(area_id)
        return self.screen_end(screens[0]) if screens else None

    def voice_call(
        self, from_area: str, target_room: str, *, urgent: bool = False
    ) -> dict[str, Any]:
        caller = self._screen_in_area(from_area)
        if caller is None:
            raise IntercomError(404, "There's no screen here to call from", "no_caller")
        rooms = {r.id: r for r in self._ctx.panels.list_rooms()}
        wanted = str(target_room or "").strip().lower().replace(" ", "_")
        room = rooms.get(wanted) or next(
            (
                r
                for r in rooms.values()
                if r.name.strip().lower() == str(target_room).strip().lower()
            ),
            None,
        )
        if room is None:
            raise IntercomError(404, f"I don't know a room called {target_room}", "no_room")
        return self.place(caller, f"room:{room.id}", urgent=urgent)

    def voice_hangup(self, area_id: str) -> bool:
        caller = self._screen_in_area(area_id)
        call = self._active_for(caller.key) if caller else None
        if call is None:
            return False
        self._end(call, "hung_up")
        return True

    # --- audio relay -------------------------------------------------------------

    def attach(self, call_id: str, end: End, push: Callable[[bytes], None]) -> Callable[[], None]:
        call = self._get(call_id, end.key)
        if call.mode != "live" or not call.active:
            raise IntercomError(409, "That call has ended", "ended")
        self._audio[(call.id, end.key)] = push
        call.attached[end.key] = self._clock()
        call.detached.pop(end.key, None)

        def detach() -> None:
            if self._audio.get((call.id, end.key)) is push:
                self._audio.pop((call.id, end.key), None)
                call.detached[end.key] = self._clock()

        return detach

    def frame(self, call_id: str, end: End, data: bytes) -> bool:
        """One frame from `end`, to the other end. Never kept."""
        call = self._calls.get(call_id)
        if call is None or call.state != "live" or not call.has(end.key):
            return False
        if not data or len(data) > MAX_FRAME_BYTES:
            return False
        peer = self._audio.get((call.id, call.peer_of(end.key).key))
        if peer is None:
            return False
        try:
            peer(data)
        except Exception:  # noqa: BLE001 - a full queue drops a frame, not the call
            return False
        return True

    # --- time ----------------------------------------------------------------------

    def tick(self) -> None:
        now = self._clock()
        for call in list(self._calls.values()):
            if call.state == "ringing" and now - call.created > RING_SECONDS:
                self._end(call, "no_answer")
            elif call.state in ("recording", "sending") and now - call.created > RECORD_SECONDS:
                self._end(call, "cancelled")
            elif (
                call.state == "waiting"
                and now - (call.answered or call.created) > REPLY_WAIT_SECONDS
            ):
                self._end(call, "delivered")
            elif call.state == "live":
                if now - (call.answered or call.created) > MAX_CALL_SECONDS:
                    self._end(call, "time_up")
                    continue
                for end in (call.caller, call.callee):
                    if (call.id, end.key) in self._audio:
                        continue
                    since = call.detached.get(end.key) or call.answered or call.created
                    if now - since > AUDIO_GRACE_SECONDS:
                        self._end(call, "dropped")
                        break
            elif call.state == "ended" and now - (call.ended or now) > ENDED_KEEP_SECONDS:
                self._calls.pop(call.id, None)
        for token, (_, expires) in list(self._clips.items()):
            if expires < now:
                self._clips.pop(token, None)

    async def start_ticking(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the clock keeps going
                log.exception("intercom_tick_failed")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # --- what each end sees ---------------------------------------------------------

    def view(self, call: Call, end_key: str) -> dict[str, Any]:
        peer = call.peer_of(end_key)
        return {
            "id": call.id,
            "role": "caller" if end_key == call.caller.key else "callee",
            "peer": peer.public(),
            "mode": call.mode,
            "state": call.state,
            "urgent": call.urgent,
            "auto": call.auto,
            "reason": call.reason,
            "reply": call.reply,
            "started_ms": call.started_ms,
            "answered_ms": (
                call.started_ms + int((call.answered - call.created) * 1000)
                if call.answered
                else None
            ),
            "max_seconds": MAX_CALL_SECONDS,
        }

    def calls_for(self, end: End) -> list[dict[str, Any]]:
        return [
            self.view(c, end.key)
            for c in self._calls.values()
            if c.has(end.key) and (c.active or c.reason == "replied")
        ]

    def _push(self, call: Call) -> None:
        for end in (call.caller, call.callee):
            if end.bus:
                self._ctx.directives.send(
                    end.bus, {"type": "intercom", "call": self.view(call, end.key)}
                )

    def _record(self, call: Call, what: str, **detail: Any) -> None:
        events = getattr(self._ctx, "events", None)
        if events is None:
            return
        for end in (call.caller, call.callee):
            if end.kind == "screen" and end.bus:
                events.record(
                    end.bus,
                    "intercom",
                    call=call.id,
                    what=what,
                    peer=call.peer_of(end.key).name,
                    mode=call.mode,
                    **detail,
                )


MQTT_KEY = "intercom"


def attach_mqtt(ctx: Any, service: Intercom) -> None:
    """Home Assistant's voice commands (ha package voice_intercom.yaml), over MQTT:
    `<prefix>/intercom/call` {"from_area", "room", "urgent"?},
    `<prefix>/intercom/reply` {"area", "text"}, `<prefix>/intercom/hangup` {"area"}."""
    import json

    mqtt = getattr(ctx, "mqtt", None)
    if mqtt is None or not hasattr(mqtt, "listen"):
        return
    # The broker settings' prefix: the bridge only takes it on at connect, which
    # can be after startup.
    try:
        prefix = ctx.mqtt_config.get().prefix
    except Exception:  # noqa: BLE001 - no broker configured: the bridge's default
        prefix = getattr(mqtt, "_prefix", "hadash")  # noqa: SLF001

    def on_message(topic: str, payload: str) -> None:
        try:
            body = json.loads(payload or "{}")
        except ValueError:
            log.warning("intercom_mqtt_bad_payload", topic=topic)
            return
        verb = topic.rsplit("/", 1)[-1]
        try:
            if verb == "call":
                service.voice_call(
                    str(body.get("from_area", "")),
                    str(body.get("room", "")),
                    urgent=bool(body.get("urgent")),
                )
            elif verb == "reply":
                service.reply(str(body.get("area", "")), str(body.get("text", "")))
            elif verb == "hangup":
                service.voice_hangup(str(body.get("area", "")))
        except IntercomError as error:
            log.info("intercom_voice_refused", verb=verb, code=error.code, reason=str(error))

    mqtt.listen(
        MQTT_KEY,
        [f"{prefix}/intercom/call", f"{prefix}/intercom/reply", f"{prefix}/intercom/hangup"],
        on_message,
    )


def intercom_of(ctx: Any) -> Intercom:
    """The one per context, made on first use (as alarms_of)."""
    service = getattr(ctx, "_intercom", None)
    if service is None:
        service = Intercom(ctx)
        ctx._intercom = service  # noqa: SLF001
    return service
