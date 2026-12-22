"""One screen's realtime conversation (#241): the screen's microphone to the
provider, the provider's voice back to the screen, and every tool call
decided by gate.py and run through the screen's own service gateway.

The screen talks to Homeframe, never to OpenAI or Google: the household's key
stays on the server, and so does the decision about what may be done.

What crosses the screen's socket (api/voice_realtime.py):

- screen -> server: binary frames of 16 kHz mono PCM16; text `{"type": "end"}`
  (the microphone closed), `{"type": "stop"}` (a tap on the pill: stop talking),
  `{"type": "bye"}` (the conversation is over), `{"type": "handback"}` (the page
  has no microphone: Home Assistant's pipeline takes the request).
- server -> screen: binary frames of 24 kHz mono PCM16 (the answer);
  `{"type": "interrupt"}` (the person talked over it: stop playing now),
  `{"type": "said", "text"}` (the answer's words, for the pill only),
  `{"type": "done"}` (the answer ended), `{"type": "error", "text"}`.

Nothing of the sound or the words is kept or logged: the log has the tool
calls' names and verdicts, the audit trail the refusals and what was switched.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.permissions.voice import VoiceVerdict
from homeframe.voice.realtime.gate import Decision, Speaker, decide
from homeframe.voice.realtime.providers import Event, RealtimeProvider
from homeframe.voice.realtime.settings import RealtimeSettings
from homeframe.voice.realtime.tools import (
    TOOL_NAMES,
    TOOLS,
    find,
    instructions_for,
    intent_of,
    service_for,
)

log = get_logger(__name__)

#: A conversation ends after this long, whatever is going on.
MAX_SESSION_S = 300.0

Send = Callable[[bytes | dict[str, Any]], Awaitable[None]]


def setup_for(panel: Any, settings: RealtimeSettings) -> dict[str, Any]:
    """What a provider is opened with for this screen: the same for a
    connection opened at the wake word and one opened ahead (warm.py)."""
    room = getattr(panel, "room_id", None)
    return {"instructions": instructions_for(
                str(getattr(panel, "name", "") or "the screen"), room),
            "tools": TOOLS, "voice": settings.chosen_voice()}


class RealtimeSession:
    def __init__(self, ctx: Any, panel: Any, provider: RealtimeProvider,
                 settings: RealtimeSettings, *, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] | None = None) -> None:
        self._ctx = ctx
        self._panel = panel
        self.provider = provider
        self._settings = settings
        self._clock = clock
        self._now = now or (lambda: datetime.now().astimezone())
        self.caller = f"panel:{panel.id}"
        #: Whether any of the answer's sound reached the screen, and the
        #: provider's error when it broke off (api/voice_realtime.py falls
        #: back to Home Assistant's pipeline on it, screens.py).
        self.answered = False
        self.failed: str | None = None
        #: The page could not open its microphone: Home Assistant's
        #: pipeline takes the request (the satellite has its own).
        self.handed_back = False

    # --- who is speaking -------------------------------------------------------------

    def speaker(self) -> Speaker:
        """Asked again at every tool call: the house's voice ID counts only
        for a short while (scoped.py SPEAKER_FRESH_S)."""
        from homeframe.voice.scoped import scoped_voice_of

        scoped = scoped_voice_of(self._ctx)
        body = {"panel": self._panel.id}
        policy = scoped.policy(self._panel.id)
        if policy is not None:
            policy, _speaker = scoped.resolve(policy, body)
        try:
            adult = scoped.known_adult(body) is not None
        except Exception:  # noqa: BLE001 - nobody recognized is nobody
            adult = False
        return Speaker(policy=policy, adult=adult)

    def _facts(self) -> Callable[[str], Any]:
        permissions = getattr(self._ctx, "permissions", None)
        return permissions.facts if permissions is not None else (lambda _ref: None)

    def _decide(self, intent: str, targets: list[str]) -> Decision:
        return decide(self.speaker(), intent, targets, facts=self._facts(), now=self._now(),
                      sensitive_allowed=self._settings.sensitive is not None)

    # --- tool calls ------------------------------------------------------------------

    async def on_tool_call(self, event: Event) -> dict[str, Any]:
        name, args = event.name, event.args
        if name not in TOOL_NAMES:
            return {"ok": False, "speech": "I can't do that here."}
        if name == "find_devices":
            return {"ok": True, "devices": self._find(str(args.get("query") or ""))}
        intent, targets = intent_of(name, args)
        decision = self._decide(intent, targets)
        log.info("realtime_voice_tool", caller=self.caller, tool=name, intent=intent,
                 allow=decision.allow, why=decision.why)
        if not decision.allow:
            self._write_down(decision, intent)
            return {"ok": False, "speech": decision.speech}
        entity = targets[0]
        if name == "get_state":
            return self._state(entity)
        return await self._control(entity, str(args.get("action") or ""),
                                   args.get("brightness_pct"))

    def _find(self, query: str) -> list[dict[str, Any]]:
        registry = getattr(self._ctx, "registry", None)
        entities = getattr(getattr(registry, "snapshot", None), "entities", None) or {}
        speaker = self.speaker()
        facts = self._facts()
        sensitive = self._settings.sensitive is not None
        now = self._now()

        def allowed(entity_id: str) -> bool:
            return decide(speaker, "HassTurnOn", [entity_id], facts=facts, now=now,
                          sensitive_allowed=sensitive).allow

        return find(entities, query[:80], allowed)

    def _state(self, entity_id: str) -> dict[str, Any]:
        states = getattr(self._ctx, "states", None)
        state = states.get(entity_id) if states is not None else None
        if not state:
            return {"ok": False, "speech": "I can't find that."}
        attributes = state.get("attributes") or {}
        return {"ok": True, "state": state.get("state"),
                "name": attributes.get("friendly_name") or entity_id,
                "unit": attributes.get("unit_of_measurement")}

    async def _control(self, entity_id: str, action: str, brightness: Any) -> dict[str, Any]:
        found = service_for(entity_id, action)
        if found is None:
            return {"ok": False, "speech": "That can't be done to it."}
        domain, service = found
        data: dict[str, Any] = {}
        if domain == "light" and service == "turn_on" and isinstance(brightness, int):
            data["brightness_pct"] = max(0, min(100, brightness))
        try:
            await self._ctx.services.call(domain, service, service_data=data,
                                          target={"entity_id": [entity_id]},
                                          caller=self.caller)
        except Exception as exc:  # noqa: BLE001 - said, not raised: the model tells the person
            words = getattr(exc, "words", None) or "That didn't work."
            return {"ok": False, "speech": str(words)[:200]}
        return {"ok": True, "done": f"{domain}.{service}"}

    def _write_down(self, decision: Decision, intent: str) -> None:
        from homeframe.voice.scoped import scoped_voice_of

        verdict = VoiceVerdict(allow=False, profile=decision.profile or "adult",
                               why=decision.why, target=decision.target,
                               speech=decision.speech, targets=decision.targets)
        try:
            scoped_voice_of(self._ctx).write_down(self.caller, verdict, intent, "(realtime)")
        except Exception:  # noqa: BLE001 - the trail never stops a refusal
            log.warning("realtime_voice_trail_failed", caller=self.caller)

    # --- the conversation ------------------------------------------------------------------

    async def open(self) -> None:
        await self.provider.open(**setup_for(self._panel, self._settings))

    async def pump(self, send: Send) -> None:
        """The provider's events to the screen, until the provider stops or
        the session is too old."""
        started = self._clock()
        async for event in self.provider.events():
            if self._clock() - started > MAX_SESSION_S:
                break
            if event.kind == "audio":
                self.answered = True
                await send(event.audio)
            elif event.kind == "speech_started":
                # Barge-in: the screen stops playing at once; the provider
                # stops talking (OpenAI's own VAD cancels too; this is cheap).
                await send({"type": "interrupt"})
                await self.provider.interrupt()
            elif event.kind == "transcript_out":
                await send({"type": "said", "text": event.text[:500]})
            elif event.kind == "turn_done":
                await send({"type": "done"})
            elif event.kind == "tool_call":
                result = await self.on_tool_call(event)
                await self.provider.tool_result(event.call_id, event.name, result)
            elif event.kind == "error":
                self.failed = event.text[:160] or "The provider broke off."
                await send({"type": "error", "text": event.text[:200]})

    async def take(self, message: bytes | str | None) -> bool:
        """One frame from the screen; False when the screen is done."""
        if message is None:
            return False
        if isinstance(message, bytes):
            if message:
                await self.provider.send_audio(message)
            return True
        import json

        try:
            control = json.loads(message)
        except ValueError:
            return True
        kind = control.get("type") if isinstance(control, dict) else None
        if kind == "end":
            await self.provider.end_audio()
        elif kind == "stop":
            await self.provider.interrupt()
        elif kind == "bye":
            return False
        elif kind == "handback":
            self.handed_back = True
            return False
        return True

    async def close(self) -> None:
        await asyncio.shield(self.provider.close())
