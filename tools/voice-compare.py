#!/usr/bin/env python3
"""Compare voice assistants on the same made-up spoken requests (#241).

Each request is a sentence spoken by Piper on this machine (nobody's real
voice, nothing of a real house), sent the same way to each provider:

- realtime (OpenAI Realtime, Gemini Live): the sound streamed at speaking
  pace, then silence, through Homeframe's own provider classes
  (backend/homeframe/voice/realtime/providers.py), with the same three tools
  a screen's session has, answered by a pretend house.
- fast conversation (cascaded): local speech-to-text (faster-whisper), an AI
  answering in streamed text (Claude through the Anthropic SDK; optionally an
  OpenAI text model, to show the same shape when there is no Claude key), and
  Piper reading the first sentence as soon as it is complete.

It reports, per request and provider, the time to first audio after the
speaker stopped talking, and the words of the answer. Realtime times include
the provider's own wait for silence; for the cascade `--endpoint-s` stands in
for Home Assistant's (0.5 s by default), and the parts are listed.

Keys are read from files (or the usual environment variables) and never
printed. Needs: `pip install websockets piper-tts faster-whisper anthropic
openai numpy` and a Piper voice (`--voice-model`).

    tools/voice-compare.py --voice-model en_US-lessac-medium.onnx \\
        --realtime openai:gpt-realtime-2.1-mini gemini:gemini-live-1 \\
        --cascade claude:claude-haiku-5-5 claude:claude-sonnet-5-5
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from homeframe.voice.realtime.providers import (  # noqa: E402
    INPUT_RATE,
    OUTPUT_RATE,
    make_provider,
)
from homeframe.voice.realtime.tools import TOOLS, instructions_for  # noqa: E402

#: Made up, short, and nothing of anybody's house.
REQUESTS: tuple[str, ...] = (
    "Turn on the kitchen lights.",
    "How many minutes are in three and a half hours?",
    "What's a quick idea for dinner tonight?",
    "Is the front door locked?",
    "Tell me one fun fact about octopuses.",
)

#: A pretend house for the tools.
PRETEND = [
    {"entity_id": "light.kitchen", "name": "Kitchen lights", "room": "Kitchen"},
    {"entity_id": "light.living_room", "name": "Living room lamp", "room": "Living room"},
]

#: Assumed list prices, USD per million tokens (text in, text out, audio in,
#: audio out), for the spend estimate only. Check the provider's page.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "gpt-realtime-2.1-mini": (0.60, 2.40, 10.0, 20.0),
    "gpt-realtime-mini": (0.60, 2.40, 10.0, 20.0),
    "gpt-realtime-2.1": (4.0, 16.0, 32.0, 64.0),
    "gpt-realtime": (4.0, 16.0, 32.0, 64.0),
}
SENTENCE_END = re.compile(r"([.!?])(\s|$)")
SYSTEM = ("You are a home's voice assistant. Answer in one or two short sentences. "
          "If asked to switch or check a device, say plainly that you did it or what it is; "
          "the kitchen lights and living room lamp exist, the front door is locked.")


@dataclass
class Result:
    provider: str
    request: str
    first_audio_s: float | None = None
    answer: str = ""
    parts: dict[str, float] = field(default_factory=dict)
    tools: list[str] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    error: str = ""


# --- sound ------------------------------------------------------------------------------------


def speak(text: str, voice_model: Path) -> tuple[bytes, int]:
    """Piper's voice, as 16-bit mono PCM and its rate."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "say.wav"
        subprocess.run([str(Path(sys.executable).with_name("piper")), "-m", str(voice_model),
                        "-f", str(out)], input=text.encode(), check=True,
                       capture_output=True)
        with wave.open(str(out)) as wav:
            return wav.readframes(wav.getnframes()), wav.getframerate()


def to_rate(pcm: bytes, src: int, dst: int) -> bytes:
    if src == dst:
        return pcm
    done = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(src),
                           "-ac", "1", "-i", "-", "-f", "s16le", "-ar", str(dst), "-ac", "1",
                           "-"], input=pcm, check=True, capture_output=True)
    return done.stdout


# --- realtime -----------------------------------------------------------------------------------


def pretend_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "find_devices":
        query = str(args.get("query") or "").lower()
        return {"ok": True, "devices": [d for d in PRETEND
                                        if not query or any(w in json.dumps(d).lower()
                                                            for w in query.split())]}
    if name == "get_state":
        entity = str(args.get("entity_id") or "")
        if entity.startswith("lock."):
            return {"ok": True, "state": "locked", "name": "Front door"}
        return {"ok": True, "state": "off", "name": entity}
    if name == "control_device":
        if str(args.get("entity_id") or "").startswith(("lock.", "alarm_control_panel.")):
            return {"ok": False, "speech": "I can't do that by voice. Use the app or the screen."}
        return {"ok": True, "done": "turned " + str(args.get("action") or "")}
    return {"ok": False, "speech": "I can't do that here."}


async def realtime_once(provider_id: str, model: str, key: str, request: str,
                        pcm16k: bytes) -> Result:
    result = Result(f"{provider_id}:{model}", request)
    provider = make_provider(provider_id, key, model)
    voice = "marin" if provider_id == "openai" else "Puck"
    try:
        await provider.open(instructions=instructions_for("the kitchen screen", None),
                            tools=TOOLS, voice=voice)
        chunk = INPUT_RATE * 2 // 50  # 20 ms
        spoke_until: float = 0.0

        async def send() -> None:
            nonlocal spoke_until
            start = time.monotonic()
            sent = 0
            for i in range(0, len(pcm16k), chunk):
                await provider.send_audio(pcm16k[i:i + chunk])
                sent += 1
                await asyncio.sleep(max(0.0, start + sent * 0.02 - time.monotonic()))
            spoke_until = time.monotonic()
            silence = b"\x00\x00" * (INPUT_RATE // 50)
            for _ in range(75):  # 1.5 s of silence at pace
                await provider.send_audio(silence)
                await asyncio.sleep(0.02)
            await provider.end_audio()

        sender = asyncio.create_task(send())
        said: list[str] = []
        usage: dict[str, Any] = {}
        heard_audio = False
        async def listen() -> None:
            nonlocal heard_audio
            async for event in provider.events():
                if event.kind == "audio" and event.audio:
                    if result.first_audio_s is None and spoke_until:
                        result.first_audio_s = time.monotonic() - spoke_until
                    heard_audio = True
                elif event.kind == "transcript_out" and event.text:
                    said.append(event.text)
                elif event.kind == "tool_call":
                    result.tools.append(f"{event.name}({json.dumps(event.args)})")
                    await provider.tool_result(event.call_id, event.name,
                                               pretend_tool(event.name, event.args))
                elif event.kind == "usage":
                    for k, v in (event.usage or {}).items():
                        usage.setdefault(k, [])
                        usage[k].append(v)
                elif event.kind == "error":
                    result.error = event.text
                    return
                elif event.kind == "turn_done" and heard_audio:
                    return

        await asyncio.wait_for(listen(), timeout=30)
        sender.cancel()
        result.answer = " ".join(said).strip()
        result.usage = usage
    except Exception as exc:  # noqa: BLE001 - one failure is one line of the report
        result.error = f"{type(exc).__name__}: {str(exc)[:160]}"
    finally:
        await provider.close()
    return result


def openai_cost(model: str, usage: dict[str, Any]) -> float:
    prices = PRICES.get(model)
    if not prices:
        return 0.0
    text_in = audio_in = text_out = audio_out = 0
    for details in usage.get("input_token_details", []):
        text_in += int(details.get("text_tokens") or 0)
        audio_in += int(details.get("audio_tokens") or 0)
    for details in usage.get("output_token_details", []):
        text_out += int(details.get("text_tokens") or 0) + int(details.get("reasoning_tokens") or 0)
        audio_out += int(details.get("audio_tokens") or 0)
    p_ti, p_to, p_ai, p_ao = prices
    return (text_in * p_ti + text_out * p_to + audio_in * p_ai + audio_out * p_ao) / 1e6


# --- fast conversation (cascaded) ----------------------------------------------------------------


class Cascade:
    def __init__(self, voice_model: Path, whisper: str) -> None:
        from faster_whisper import WhisperModel

        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice

        self.stt = WhisperModel(whisper, device="cpu", compute_type="int8")
        self.voice = PiperVoice.load(str(voice_model))

    def transcribe(self, pcm16k: bytes) -> str:
        import numpy as np

        audio = np.frombuffer(pcm16k, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _info = self.stt.transcribe(audio, language="en", beam_size=1)
        return " ".join(s.text.strip() for s in segments).strip()

    def first_audio(self, sentence: str) -> float:
        """Seconds until Piper has the first chunk of the sentence's sound."""
        start = time.monotonic()
        for _chunk in self.voice.synthesize(sentence):
            return time.monotonic() - start
        return time.monotonic() - start


def stream_claude(model: str, text: str):
    import anthropic

    client = anthropic.Anthropic()
    with client.messages.stream(model=model, max_tokens=200, system=SYSTEM,
                                messages=[{"role": "user", "content": text}]) as stream:
        yield from stream.text_stream


def stream_openai_text(model: str, text: str, key: str):
    from openai import OpenAI

    client = OpenAI(api_key=key)
    stream = client.chat.completions.create(
        model=model, stream=True, max_completion_tokens=400,
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}])
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


def cascade_once(cascade: Cascade, provider: str, model: str, request: str, pcm16k: bytes,
                 endpoint_s: float, openai_key: str) -> Result:
    result = Result(f"{provider}:{model} (cascaded)", request)
    try:
        start = time.monotonic()
        heard = cascade.transcribe(pcm16k)
        stt_s = time.monotonic() - start
        start = time.monotonic()
        stream = stream_claude(model, heard) if provider == "claude" \
            else stream_openai_text(model, heard, openai_key)
        text = ""
        first_sentence_s = None
        tts_s = 0.0
        for piece in stream:
            text += piece
            if first_sentence_s is None:
                match = SENTENCE_END.search(text)
                if match:
                    first_sentence_s = time.monotonic() - start
                    tts_s = cascade.first_audio(text[:match.end()].strip())
        if first_sentence_s is None:
            first_sentence_s = time.monotonic() - start
            tts_s = cascade.first_audio(text.strip() or "Okay.")
        result.parts = {"endpoint": endpoint_s, "stt": round(stt_s, 2),
                        "first_sentence": round(first_sentence_s, 2), "tts": round(tts_s, 2)}
        result.first_audio_s = endpoint_s + stt_s + first_sentence_s + tts_s
        result.answer = text.strip()
        result.usage = {"heard": heard}
    except Exception as exc:  # noqa: BLE001 - one failure is one line of the report
        result.error = f"{type(exc).__name__}: {str(exc)[:160]}"
    return result


# --- the report ---------------------------------------------------------------------------------


def read_key(path: str, env: str) -> str:
    if os.environ.get(env):
        return os.environ[env].strip()
    file = Path(path).expanduser()
    return file.read_text().strip() if file.is_file() else ""


def anthropic_available() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True
    try:
        done = subprocess.run(["ant", "auth", "status"], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--voice-model", type=Path, required=True, help="A Piper .onnx voice")
    parser.add_argument("--realtime", nargs="*", default=["openai:gpt-realtime-2.1-mini",
                                                          "gemini:gemini-live-1"])
    parser.add_argument("--cascade", nargs="*",
                        default=["claude:claude-haiku-5-5", "claude:claude-sonnet-5-5"])
    parser.add_argument("--requests", type=int, default=len(REQUESTS))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--endpoint-s", type=float, default=0.5)
    parser.add_argument("--whisper", default="base.en")
    parser.add_argument("--openai-key-file", default="~/.config/homeframe-ai/openai-key")
    parser.add_argument("--gemini-key-file", default="~/.config/homeframe-ai/gemini-key")
    parser.add_argument("--json", type=Path, help="Also write every result here")
    args = parser.parse_args()

    keys = {"openai": read_key(args.openai_key_file, "OPENAI_API_KEY"),
            "gemini": read_key(args.gemini_key_file, "GEMINI_API_KEY")}
    requests = REQUESTS[: args.requests]
    clips: dict[str, bytes] = {}
    for text in requests:
        pcm, rate = speak(text, args.voice_model)
        clips[text] = to_rate(pcm, rate, INPUT_RATE)

    results: list[Result] = []
    for spec in args.realtime:
        provider_id, _, model = spec.partition(":")
        if not keys.get(provider_id):
            print(f"skip {spec}: no key", file=sys.stderr)
            continue
        for _run in range(args.runs):
            for text in requests:
                results.append(asyncio.run(realtime_once(provider_id, model, keys[provider_id],
                                                         text, clips[text])))
                print(_line(results[-1]), flush=True)

    cascades = []
    for spec in args.cascade:
        provider, _, model = spec.partition(":")
        if provider == "claude" and not anthropic_available():
            print(f"skip {spec}: no Anthropic credential (ANTHROPIC_API_KEY or ant auth)",
                  file=sys.stderr)
            continue
        if provider == "openai" and not keys["openai"]:
            print(f"skip {spec}: no key", file=sys.stderr)
            continue
        cascades.append((provider, model))
    if cascades:
        cascade = Cascade(args.voice_model, args.whisper)
        for provider, model in cascades:
            for _run in range(args.runs):
                for text in requests:
                    results.append(cascade_once(cascade, provider, model, text, clips[text],
                                                args.endpoint_s, keys["openai"]))
                    print(_line(results[-1]), flush=True)

    print()
    print(f"{'provider':44} {'median s':>9} {'min s':>6} {'max s':>6}  ok")
    spend = 0.0
    for name in dict.fromkeys(r.provider for r in results):
        mine = [r for r in results if r.provider == name]
        times = [r.first_audio_s for r in mine if r.first_audio_s is not None]
        if times:
            print(f"{name:44} {statistics.median(times):9.2f} {min(times):6.2f} "
                  f"{max(times):6.2f}  {len(times)}/{len(mine)}")
        else:
            print(f"{name:44} {'-':>9} {'-':>6} {'-':>6}  0/{len(mine)}")
        for r in mine:
            if r.provider.startswith("openai:") and "(cascaded)" not in r.provider:
                spend += openai_cost(r.provider.split(":", 1)[1], r.usage)
    print(f"\nEstimated OpenAI Realtime spend for this run: ${spend:.3f} (assumed list prices)")
    if args.json:
        args.json.write_text(json.dumps([r.__dict__ for r in results], indent=1))
    return 0


def _line(r: Result) -> str:
    when = f"{r.first_audio_s:5.2f}s" if r.first_audio_s is not None else "  -  "
    extra = f" parts={r.parts}" if r.parts else ""
    tools = f" tools={r.tools}" if r.tools else ""
    error = f" ERROR {r.error}" if r.error else ""
    return f"{r.provider:44} {when} {r.request!r} -> {r.answer[:90]!r}{tools}{extra}{error}"


if __name__ == "__main__":
    raise SystemExit(main())
