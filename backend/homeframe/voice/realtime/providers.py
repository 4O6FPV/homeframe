"""OpenAI Realtime and Gemini Live behind one interface (#241).

Both are speech to speech over one WebSocket: sound in, sound out, with the
model's own voice activity detection deciding when the person stopped talking,
and a signal when they start talking over the answer (barge-in), so the screen
can stop playing it at once.

`RealtimeProvider` is what the session (session.py) and the comparison script
(tools/voice-compare.py) use:

- `open(instructions, tools, voice)`: connect and set up; returns when the
  provider says it is ready.
- `send_audio(pcm)`: 16-bit mono PCM at `INPUT_RATE` (16 kHz), as a screen's
  microphone gives it; resampled here when the provider wants another rate.
- `send_text(text)`: a typed turn (the admin's Test button).
- `tool_result(call_id, name, result)`, `interrupt()`, `close()`.
- `events()`: what comes back, as `Event`s; audio is 16-bit mono PCM at
  `OUTPUT_RATE` (24 kHz) for both.

The key goes in a header, never in the address, so no proxy or log line ever
holds it; error text from the provider is cut and never includes it.
"""

from __future__ import annotations

import array
import asyncio
import base64
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

INPUT_RATE = 16000
OUTPUT_RATE = 24000

EventKind = Literal["audio", "transcript_out", "transcript_in", "tool_call",
                    "speech_started", "turn_done", "usage", "error"]


@dataclass
class Event:
    kind: EventKind
    audio: bytes = b""
    text: str = ""
    call_id: str = ""
    name: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)


class ProviderError(RuntimeError):
    """The provider refused or broke off; the message never holds the key."""

    def __init__(self, message: str = "") -> None:
        super().__init__(message)
        #: What the provider said, for the admin: its own words, never a traceback.
        self.said = " ".join(str(message).split())[:200]


Connect = Callable[..., Awaitable[Any]]


async def _default_connect(url: str, headers: dict[str, str]) -> Any:
    from websockets.asyncio.client import connect

    return await connect(url, additional_headers=headers, max_size=8 * 1024 * 1024,
                         open_timeout=10)


def resample(pcm: bytes, src: int, dst: int) -> bytes:
    """16-bit mono PCM from `src` Hz to `dst` Hz, linear. Good enough for
    speech; no numpy on the server."""
    if src == dst or not pcm:
        return pcm
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    n = len(samples)
    if n == 0:
        return b""
    out_n = max(1, n * dst // src)
    out = array.array("h", bytes(2 * out_n))
    step = (n - 1) / max(1, out_n - 1) if out_n > 1 else 0.0
    for i in range(out_n):
        pos = i * step
        left = int(pos)
        right = min(left + 1, n - 1)
        frac = pos - left
        out[i] = int(samples[left] * (1.0 - frac) + samples[right] * frac)
    return out.tobytes()


def _cut(text: Any, limit: int = 200) -> str:
    return str(text or "")[:limit]


class RealtimeProvider:
    id = ""
    #: The rate the provider takes and gives.
    provider_in = INPUT_RATE
    provider_out = OUTPUT_RATE

    def __init__(self, key: str, model: str, *, connect: Connect | None = None) -> None:
        if not key:
            raise ProviderError("No key is stored for this provider")
        self._key = key
        self.model = model
        self._connect = connect or _default_connect
        self._ws: Any = None
        self._queue: asyncio.Queue[Event | None] = asyncio.Queue()
        self._reader: asyncio.Task | None = None

    # --- the wire -------------------------------------------------------------------

    async def _send(self, message: dict[str, Any]) -> None:
        if self._ws is None:
            raise ProviderError("Not connected")
        await self._ws.send(json.dumps(message))

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    message = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                for event in self._handle(message):
                    await self._queue.put(event)
        except Exception as exc:  # noqa: BLE001 - a closed socket ends the events
            await self._queue.put(Event("error", text=_cut(type(exc).__name__)))
        finally:
            await self._queue.put(None)

    async def events(self) -> AsyncIterator[Event]:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event

    @property
    def alive(self) -> bool:
        """Open, and still reading: a warm connection (warm.py) that the
        provider closed meanwhile is not handed to a screen."""
        return self._ws is not None and self._reader is not None and not self._reader.done()

    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001, S110 - closing a broken socket
                pass
        self._ws = None

    # --- what each provider fills in ---------------------------------------------------

    async def open(self, *, instructions: str, tools: tuple[dict[str, Any], ...],
                   voice: str) -> None:
        raise NotImplementedError

    async def send_audio(self, pcm: bytes) -> None:
        raise NotImplementedError

    async def end_audio(self) -> None:
        """The microphone stopped (a clip ended): let the provider answer now."""

    async def send_text(self, text: str) -> None:
        raise NotImplementedError

    async def tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> None:
        raise NotImplementedError

    async def interrupt(self) -> None:
        """Stop the answer being spoken (the person talked over it)."""

    def _handle(self, message: dict[str, Any]) -> list[Event]:
        raise NotImplementedError


class OpenAIRealtime(RealtimeProvider):
    """OpenAI's Realtime API over a server-side WebSocket, PCM at 24 kHz both ways."""

    id = "openai"
    provider_in = 24000
    provider_out = 24000
    URL = "wss://api.openai.com/v1/realtime?model={model}"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._active = False
        self._pending = False

    async def open(self, *, instructions: str, tools: tuple[dict[str, Any], ...],
                   voice: str) -> None:
        self._ws = await self._connect(self.URL.format(model=self.model),
                                       {"Authorization": f"Bearer {self._key}"})
        first = json.loads(await asyncio.wait_for(self._ws.recv(), timeout=10))
        if first.get("type") != "session.created":
            raise ProviderError(_cut((first.get("error") or {}).get("message")
                                     or first.get("type")))
        await self._send({"type": "session.update", "session": {
            "type": "realtime",
            "instructions": instructions,
            "output_modalities": ["audio"],
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": self.provider_in},
                    "turn_detection": {"type": "server_vad", "silence_duration_ms": 500,
                                       "create_response": True, "interrupt_response": True},
                },
                "output": {"format": {"type": "audio/pcm", "rate": self.provider_out},
                           "voice": voice},
            },
            "tools": [{"type": "function", **tool} for tool in tools],
            "tool_choice": "auto",
        }})
        self._reader = asyncio.create_task(self._read())

    async def send_audio(self, pcm: bytes) -> None:
        data = resample(pcm, INPUT_RATE, self.provider_in)
        await self._send({"type": "input_audio_buffer.append",
                          "audio": base64.b64encode(data).decode()})

    async def send_text(self, text: str) -> None:
        await self._send({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": text}]}})
        await self._respond()

    async def tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> None:
        await self._send({"type": "conversation.item.create", "item": {
            "type": "function_call_output", "call_id": call_id,
            "output": json.dumps(result)}})
        if self._active:
            self._pending = True
        else:
            await self._respond()

    async def interrupt(self) -> None:
        if self._active:
            await self._send({"type": "response.cancel"})

    async def _respond(self) -> None:
        self._active = True
        await self._send({"type": "response.create"})

    def _handle(self, message: dict[str, Any]) -> list[Event]:
        kind = message.get("type") or ""
        if kind in ("response.output_audio.delta", "response.audio.delta"):
            pcm = base64.b64decode(message.get("delta") or "")
            return [Event("audio", audio=resample(pcm, self.provider_out, OUTPUT_RATE))]
        if kind in ("response.output_audio_transcript.done", "response.audio_transcript.done"):
            return [Event("transcript_out", text=str(message.get("transcript") or ""))]
        if kind == "conversation.item.input_audio_transcription.completed":
            return [Event("transcript_in", text=str(message.get("transcript") or ""))]
        if kind == "input_audio_buffer.speech_started":
            return [Event("speech_started")]
        if kind == "response.created":
            self._active = True
            return []
        if kind == "response.function_call_arguments.done":
            try:
                args = json.loads(message.get("arguments") or "{}")
            except ValueError:
                args = {}
            return [Event("tool_call", call_id=str(message.get("call_id") or ""),
                          name=str(message.get("name") or ""),
                          args=args if isinstance(args, dict) else {})]
        if kind == "response.done":
            self._active = False
            response = message.get("response") or {}
            out = [Event("usage", usage=response.get("usage") or {})]
            if self._pending:
                self._pending = False
                asyncio.get_running_loop().create_task(self._respond())
            else:
                out.append(Event("turn_done", text=str(response.get("status") or "")))
            return out
        if kind == "error":
            error = message.get("error") or {}
            if error.get("code") == "response_cancel_not_active":
                return []
            return [Event("error", text=_cut(error.get("message") or error.get("code")))]
        return []


class GeminiLive(RealtimeProvider):
    """Google's Gemini Live API (BidiGenerateContent): PCM in at 16 kHz, out at 24 kHz."""

    id = "gemini"
    provider_in = 16000
    provider_out = 24000
    URL = ("wss://generativelanguage.googleapis.com/ws/"
           "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._said: list[str] = []

    async def open(self, *, instructions: str, tools: tuple[dict[str, Any], ...],
                   voice: str) -> None:
        self._ws = await self._connect(self.URL, {"x-goog-api-key": self._key})
        await self._send({"setup": {
            "model": f"models/{self.model}",
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
            },
            "systemInstruction": {"parts": [{"text": instructions}]},
            "tools": [{"functionDeclarations": [dict(tool) for tool in tools]}],
            "outputAudioTranscription": {},
        }})
        first = json.loads(await asyncio.wait_for(self._ws.recv(), timeout=10))
        if "setupComplete" not in first:
            raise ProviderError(_cut((first.get("error") or {}).get("message") or first))
        self._reader = asyncio.create_task(self._read())

    async def send_audio(self, pcm: bytes) -> None:
        data = resample(pcm, INPUT_RATE, self.provider_in)
        await self._send({"realtimeInput": {"audio": {
            "data": base64.b64encode(data).decode(),
            "mimeType": f"audio/pcm;rate={self.provider_in}"}}})

    async def end_audio(self) -> None:
        await self._send({"realtimeInput": {"audioStreamEnd": True}})

    async def send_text(self, text: str) -> None:
        await self._send({"realtimeInput": {"text": text}})

    async def tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> None:
        await self._send({"toolResponse": {"functionResponses": [
            {"id": call_id, "name": name, "response": result}]}})

    def _handle(self, message: dict[str, Any]) -> list[Event]:
        out: list[Event] = []
        content = message.get("serverContent") or {}
        if content:
            for part in (content.get("modelTurn") or {}).get("parts") or []:
                inline = part.get("inlineData") or {}
                if inline.get("data"):
                    pcm = base64.b64decode(inline["data"])
                    out.append(Event("audio", audio=resample(pcm, self.provider_out,
                                                             OUTPUT_RATE)))
            said = (content.get("outputTranscription") or {}).get("text")
            if said:
                self._said.append(str(said))
            heard = (content.get("inputTranscription") or {}).get("text")
            if heard:
                out.append(Event("transcript_in", text=str(heard)))
            if content.get("interrupted"):
                out.append(Event("speech_started"))
            if content.get("turnComplete"):
                if self._said:
                    out.append(Event("transcript_out", text="".join(self._said).strip()))
                    self._said = []
                out.append(Event("turn_done"))
        for call in (message.get("toolCall") or {}).get("functionCalls") or []:
            args = call.get("args")
            out.append(Event("tool_call", call_id=str(call.get("id") or ""),
                             name=str(call.get("name") or ""),
                             args=args if isinstance(args, dict) else {}))
        if message.get("usageMetadata"):
            out.append(Event("usage", usage=message["usageMetadata"]))
        if message.get("error"):
            out.append(Event("error", text=_cut((message["error"] or {}).get("message"))))
        return out


PROVIDER_CLASSES: dict[str, type[RealtimeProvider]] = {
    OpenAIRealtime.id: OpenAIRealtime,
    GeminiLive.id: GeminiLive,
}


def make_provider(provider_id: str, key: str, model: str, *,
                  connect: Connect | None = None) -> RealtimeProvider:
    from homeframe.voice.realtime import stub

    if stub.chosen() in ("1", "fail") and connect is None:
        # A test or demo server (stub.py): nothing leaves this machine.
        return stub.StubRealtime(key, model, fail=stub.chosen() == "fail")  # type: ignore[return-value]
    cls = PROVIDER_CLASSES.get(provider_id)
    if cls is None:
        raise ProviderError(f"Unknown realtime provider {provider_id!r}")
    return cls(key, model, connect=connect)
