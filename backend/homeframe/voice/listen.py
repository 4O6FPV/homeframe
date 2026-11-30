"""Voice search: the room's voice satellite listens once, on a button press.

A screen's mic button (music search on the walls, tablets and TVs) asks this to
have the voice satellite in its room chime and listen, and gets back the words
it heard. Home Assistant does the listening: `assist_satellite.ask_question`
with no `answers` plays a sound, runs the satellite's pipeline as far as
speech-to-text only (no intent runs, so "play …" is not acted on by Home
Assistant) and answers `{id: null, sentence: "<what was heard>"}`.

- **Only on a press** (VOX-1): nothing here starts on its own; the routes are
  POSTs from a signed-in screen.
- **The chime, and no spoken question**: a short ding is played as the
  "question" (`question_media_id`), with `preannounce` off, so the room hears
  one ding and nothing is said. The satellite only opens its microphone when
  the sound has finished, and Home Assistant's own preannounce sound is 2.1 s
  long (a 0.5 s ding and a quiet tail): words said right after its ding were
  lost. So the ding is this server's own 0.3 s `chime_wav()`
  (`GET /api/voice/chime.wav`), at the LAN address speakers already use
  (`speaker_base`); without one, Home Assistant's sound.
- **A bounded listen** (VOX-5): Home Assistant has no "stop listening" call,
  and when the house's speech-to-text does its own end-of-speech detection
  Home Assistant's 15 s VAD timeout does not apply (one live listen ran 160 s
  with talk in earshot). So the speech-to-text bounds it: just before
  `ask_question`, a `search-listen` event goes to the Wyoming STT named by the
  `voice_search_stt` setting, and every listen it starts in the next
  `SEARCH_WINDOW` seconds is a search listen: it ends at the first pause, at
  `4 s` with nothing said, `8 s` at most, and nothing of it is kept (no
  recording, no voice-ID sample, no transcript in its log). If that STT is
  configured but can't be told, nothing listens (the search would be recorded
  like a command). Unset, nothing is told; the satellite's own pipeline decides.
- **Watchdog**: a listen still running `WATCHDOG_SECONDS` after the press is
  stopped the crude way, by reloading the satellite's integration entry
  (`homeassistant.reload_config_entry`: it goes unavailable for a second),
  with a warning in the log. With the STT told, that never happens.
- **Cancel** (VOX-6): `cancel(room)` answers the screen at once and drops the
  words if any arrive; the bounded listen ends by itself within seconds. The
  search window is left to expire rather than closed, so a listen that has not
  started yet is still a search listen.
- **One at a time per satellite**: a second press anywhere in the room while one
  is listening is "busy", and so is a satellite that is not idle (in a timer, an
  announcement or a conversation).
- **Ducking** (VOX-9) is the house's own automation on the satellite's
  `listening` state, which this listen goes through like any other.

Which satellite: the `assist_satellite` entities Home Assistant puts in the
room's area, a dedicated speaker before a screen's own (a tablet app is a
satellite too), by entity id after that. Nothing here names a house's rooms or
devices.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import io
import json
import math
import re
import struct
import time
import wave
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.errors import HACommandError, HAConnectionError, HAError, HANotConnected

log = get_logger(__name__)

# Home Assistant's own preannounce sound (assist_satellite PREANNOUNCE_URL):
# the fallback when speakers can't reach this server.
CHIME_URL = "/api/assist_satellite/static/preannounce.mp3"
CHIME_PATH = "/api/voice/chime.wav"
# Listens the STT starts this long after the search-listen event are search
# listens; the chime comes first (a Voice PE took 2.5-3.5 s from the call to
# `listening`, 2026-11-26).
SEARCH_WINDOW = 15.0
# The STT's own limits (voice-brain brain/endpoint.py): 8 s at most, so with
# the chime a listen answers well inside this. Past it: the crude stop.
WATCHDOG_SECONDS = 20.0
# Telling the STT: a local socket, answered in milliseconds.
ARM_TIMEOUT = 1.0
SEARCH_EVENT = "search-listen"

_STATES_IDLE = {"idle"}


class VoiceError(Exception):
    """A listen that did not give words, said for the person at the screen."""

    def __init__(self, status: int, message: str, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Satellite:
    entity_id: str
    name: str
    room_id: str


# What Whisper-family speech-to-text writes for silence or room noise: lines from
# the subtitled video it was trained on. Nobody searches for these, so they mean
# nothing was said.
SILENCE_PHRASES = frozenset({
    "we'll be right back", "we will be right back", "thanks for watching",
    "thank you for watching", "thank you so much for watching", "thank you",
    "thanks", "you", "bye", "bye bye", "okay", "hmm", "uh", "um",
    "please subscribe", "subscribe to my channel", "see you next time",
    "see you in the next video", "i'll see you next time",
    "subtitles by the amara.org community",
    # Heard on a silent TV-room listen, 2026-11-27.
    "true i understand we don't know",
})


# The same lines by their shape, not their words: a web address ("for more
# information, visit www.council.com.au", the office on silence, 2026-11-27) or a
# subtitle credit. A list of exact lines alone is never complete.
SILENCE_PATTERNS = (
    re.compile(r"\bwww\.|https?\b|\b[a-z0-9-]+\.(?:com|org|net|gov|edu|co|au|uk|tv)\b"),
    re.compile(r"\b(?:subtitles?|subtitled|captions?|captioned|transcription|transcribed"
               r"|translation|translated) by\b"),
)


def silence_phrase(text: str) -> bool:
    """True for a recognised text that is only a speech-to-text's silence line."""
    kept = "".join(c for c in text.lower().replace("’", "'") if c.isalnum() or c in " '.-")
    line = " ".join(kept.strip(" .").split())
    if line.replace("-", " ") in SILENCE_PHRASES or line in SILENCE_PHRASES:
        return True
    return any(p.search(line) for p in SILENCE_PATTERNS)


@functools.cache
def chime_wav() -> bytes:
    """A 0.3 s two-tone ding (16-bit mono WAV), made here: no sound file."""
    rate, seconds = 24000, 0.3
    frames = bytearray()
    for n in range(int(rate * seconds)):
        t = n / rate
        envelope = min(1.0, t / 0.005) * math.exp(-t * 14)
        sample = 0.32 * envelope * (math.sin(2 * math.pi * 880 * t)
                                    + 0.5 * math.sin(2 * math.pi * 1320 * t))
        frames += struct.pack("<h", int(max(-1.0, min(1.0, sample)) * 32767))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return out.getvalue()


def _is_screen(entity: Any) -> bool:
    """A Homeframe tablet's own satellite (its device is named for the app)."""
    return str(getattr(entity, "device_name", None) or "").lower().startswith("homeframe")


class VoiceListen:
    def __init__(
        self,
        ctx: Any,
        *,
        stt: str | None = None,
        chime: str | None = None,
        watchdog_seconds: float = WATCHDOG_SECONDS,
        clock: Any = time.monotonic,
    ) -> None:
        self._ctx = ctx
        settings = getattr(ctx, "settings", None)
        self._stt = (stt if stt is not None else getattr(settings, "voice_search_stt", "")) or ""
        if chime is None:
            from homeframe.alarms.effects import speaker_base

            base = speaker_base(settings) if settings is not None else None
            chime = f"{base}{CHIME_PATH}" if base else CHIME_URL
        self._chime = chime
        self._watchdog = watchdog_seconds
        self._clock = clock
        self._stops: set[asyncio.Task] = set()
        # satellite entity id -> the listen running on it
        self._running: dict[str, asyncio.Task] = {}

    # --- which satellite -------------------------------------------------

    def _entities(self) -> list[Any]:
        registry = getattr(self._ctx, "registry", None)
        snapshot = getattr(registry, "snapshot", None)
        entities = getattr(snapshot, "entities", None) or {}
        return [e for e in entities.values() if e.domain == "assist_satellite" and not e.disabled]

    def satellite_for(self, room_id: str | None) -> Satellite | None:
        if not room_id:
            return None
        found = sorted(
            (e for e in self._entities() if e.area_id == room_id),
            key=lambda e: (_is_screen(e), e.entity_id),
        )
        if not found:
            return None
        entity = found[0]
        return Satellite(entity.entity_id, entity.name or entity.entity_id, room_id)

    def room_name(self, room_id: str) -> str:
        registry = getattr(self._ctx, "registry", None)
        area = registry.get_area(room_id) if registry is not None else None
        if area is not None and getattr(area, "name", None):
            return area.name
        panels = getattr(self._ctx, "panels", None)
        room = panels.get_room(room_id) if panels is not None else None
        return room.name if room is not None else room_id

    def rooms(self) -> list[dict[str, str]]:
        """Every room with a satellite, for a phone choosing where to listen."""
        ids = sorted({e.area_id for e in self._entities() if e.area_id})
        return sorted(
            ({"id": room, "name": self.room_name(room)} for room in ids),
            key=lambda r: r["name"].lower(),
        )

    def status(self, room_id: str | None) -> dict[str, Any]:
        satellite = self.satellite_for(room_id)
        return {
            "available": satellite is not None,
            "room": room_id or None,
            "room_name": self.room_name(room_id) if room_id else None,
            "listening": bool(satellite and satellite.entity_id in self._running),
        }

    # --- listening ---------------------------------------------------------

    def _busy(self, entity_id: str) -> bool:
        states = getattr(self._ctx, "states", None)
        state = states.get(entity_id) if states is not None else None
        if not state:
            return False  # not known yet: Home Assistant says busy itself
        return str(state.get("state", "")) not in _STATES_IDLE

    async def _tell_stt(self, data: dict[str, Any]) -> float | None:
        """Send the STT a search-listen event; seconds left in its window, or
        None when no STT is configured. Raises OSError when it can't be told."""
        if not self._stt:
            return None
        host, _, port = self._stt.rpartition(":")
        line = json.dumps({"type": SEARCH_EVENT, "data": data}).encode() + b"\n"

        async def exchange() -> float:
            reader, writer = await asyncio.open_connection(host or "127.0.0.1", int(port))
            try:
                writer.write(line)
                await writer.drain()
                header = json.loads(await reader.readline() or b"{}")
                if header.get("type") != SEARCH_EVENT:
                    raise OSError("the speech-to-text did not take the search-listen event")
                answer = dict(header.get("data") or {})
                if header.get("data_length"):
                    answer.update(json.loads(await reader.readexactly(int(header["data_length"]))))
                return float(answer.get("armed") or 0.0)
            finally:
                writer.close()
                with contextlib.suppress(Exception):
                    await writer.wait_closed()

        try:
            return await asyncio.wait_for(exchange(), ARM_TIMEOUT)
        except (TimeoutError, ValueError) as exc:
            raise OSError(str(exc) or "no answer") from exc

    async def _ask(self, entity_id: str) -> str:
        result = await self._ctx.ha.send_command(
            "call_service",
            domain="assist_satellite",
            service="ask_question",
            service_data={
                "entity_id": entity_id,
                "question_media_id": self._chime,
                "preannounce": False,
            },
            return_response=True,
            reply_timeout=self._watchdog + 30.0,
        )
        response = (result or {}).get("response") if isinstance(result, dict) else None
        sentence = (response or {}).get("sentence") if isinstance(response, dict) else None
        return " ".join(str(sentence or "").split())

    async def _stop(self, entity_id: str) -> None:
        """Last resort: end a satellite's listen by reloading its integration entry."""
        try:
            await self._ctx.ha.send_command(
                "call_service",
                domain="homeassistant",
                service="reload_config_entry",
                service_data={},
                target={"entity_id": entity_id},
            )
            log.warning("voice_listen_watchdog_stopped", satellite=entity_id)
        except HAError as exc:
            log.warning("voice_listen_stop_failed", satellite=entity_id, error=str(exc))

    def _watch(self, task: asyncio.Future, entity_id: str, seconds: float) -> None:
        """Reload the satellite if Home Assistant still hasn't answered by then
        (also after a cancel or a request that went away: the words are
        dropped, but a listen that never ends must still be ended)."""

        async def watch() -> None:
            try:
                done, _ = await asyncio.wait({task}, timeout=max(0.0, seconds))
            except asyncio.CancelledError:  # shutting down
                task.cancel()
                raise
            if not done:
                log.warning("voice_listen_overran", satellite=entity_id,
                            seconds=round(self._watchdog, 1))
                task.cancel()
                await self._stop(entity_id)

        # A listen given up on (Stop, Back) still ends with Home Assistant's answer, often "No
        # answer received": read it here, or asyncio logs "Task exception was never retrieved"
        # with a traceback for every stopped listen (TV crawl, 2026-11-28)
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        watcher = asyncio.ensure_future(watch())
        self._stops.add(watcher)
        watcher.add_done_callback(self._stops.discard)

    async def listen(self, room_id: str | None, *, caller: str = "unknown") -> dict[str, Any]:
        """The words the room's satellite heard, or a VoiceError."""
        if not room_id:
            raise VoiceError(400, "Choose a room to listen in", "no_room")
        satellite = self.satellite_for(room_id)
        if satellite is None:
            raise VoiceError(404, "There's no voice speaker in this room", "no_satellite")
        entity_id = satellite.entity_id
        if entity_id in self._running or self._busy(entity_id):
            raise VoiceError(409, "The speaker is busy. Try again in a moment", "busy")
        started = self._clock()
        # Set by cancel(); also marks the room busy while the STT is being told.
        stopped: asyncio.Future = asyncio.get_running_loop().create_future()
        self._running[entity_id] = stopped
        try:
            try:
                armed = await self._tell_stt({"seconds": SEARCH_WINDOW})
            except OSError as exc:
                log.warning("voice_listen_stt_unreachable", stt=self._stt, error=str(exc))
                raise VoiceError(503, "Voice search isn't available right now",
                                 "stt_unavailable") from exc
            if stopped.done():
                raise VoiceError(409, "Stopped listening", "cancelled")
            # Not cancelled with the request: the watchdog needs to know when
            # Home Assistant answers, whoever is still waiting.
            task = asyncio.ensure_future(self._ask(entity_id))
            self._watch(task, entity_id, self._watchdog - (self._clock() - started))
            log.info("voice_listen_started", caller=caller, room=room_id, satellite=entity_id,
                     bounded=armed is not None)
            await asyncio.wait({task, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if stopped.done() and not task.done():
                raise VoiceError(409, "Stopped listening", "cancelled")
            if task.cancelled():  # the watchdog
                raise VoiceError(422, "Didn't catch that", "nothing_heard")
            text = task.result()
        except HANotConnected as exc:
            raise VoiceError(503, "Home Assistant isn't connected", "not_connected") from exc
        except HACommandError as exc:
            said = (exc.message or "").lower()
            if "busy" in said:
                raise VoiceError(409, "The speaker is busy. Try again in a moment", "busy") from exc
            if "answer" in said or "no text" in said or "recogni" in said:
                raise VoiceError(422, "Didn't catch that", "nothing_heard") from exc
            log.warning("voice_listen_refused", room=room_id, satellite=entity_id,
                        error=exc.message)
            raise VoiceError(502, "The speaker couldn't listen", "failed") from exc
        except (HAConnectionError, HAError) as exc:
            log.warning("voice_listen_failed", room=room_id, satellite=entity_id, error=str(exc))
            raise VoiceError(502, "The speaker couldn't listen", "failed") from exc
        finally:
            if self._running.get(entity_id) is stopped:
                self._running.pop(entity_id, None)
            log.info(
                "voice_listen_ended", room=room_id, satellite=entity_id,
                seconds=round(self._clock() - started, 2),
            )
        if armed is not None:
            # The STT has finished this listen: later ones are commands again.
            # (After a cancel the window is left to expire instead: that listen
            # may not have started yet.)
            with contextlib.suppress(OSError):
                await self._tell_stt({"off": True})
        if not text or silence_phrase(text):
            # VOX-8: a speech-to-text that heard only the room makes up a stock line
            # ("We'll be right back" filled the TV's search box after 18 s of
            # silence, 2026-11-27): said as not heard, never searched
            if text:
                log.info("voice_listen_silence_phrase", room=room_id, text=text[:60])
            raise VoiceError(422, "Didn't catch that", "nothing_heard")
        # the speech-to-text writes a sentence ("Nori Jones." in the TV's search box, 2026-11-28):
        # a search wants the words, not the full stop
        return {"text": text.rstrip(" .!?。")[:200], "room": room_id}

    def cancel(self, room_id: str | None) -> bool:
        """Stop waiting for the room's satellite; what it hears is dropped. The
        listen itself ends by its bounds (or the watchdog)."""
        satellite = self.satellite_for(room_id)
        stopped = self._running.pop(satellite.entity_id, None) if satellite else None
        if stopped is None:
            return False
        if not stopped.done():
            stopped.set_result(None)
        log.info("voice_listen_cancelled", room=room_id, satellite=satellite.entity_id)
        return True

    async def aclose(self) -> None:
        for task in [*self._running.values(), *self._stops]:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        self._running.clear()


def voice_of(ctx: Any) -> VoiceListen:
    """The one per context, made on first use (as intercom_of)."""
    service = getattr(ctx, "_voice_listen", None)
    if service is None:
        service = VoiceListen(ctx)
        ctx._voice_listen = service  # noqa: SLF001
    return service
