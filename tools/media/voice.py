"""Speak the promo's voiceover (tools/media/promo.json), one WAV per line.

    python3 voice.py promo.json OUT_DIR [--tts kokoro|elevenlabs|silent] [--voice NAME]

Runs where the speech engine is reachable (scripts/media-record.sh --promo runs
it on the machine you start it on, before the filming container, which has no
network). Standard library only.

  kokoro      (default) a local Kokoro-FastAPI server, its OpenAI-style
              /v1/audio/speech. KOKORO_URL, default http://127.0.0.1:8880.
              Nothing leaves the house's network. Voice default af_heart.
  elevenlabs  ElevenLabs' API, with the key read from ~/.config/elevenlabs-key
              (only if that file exists; the key is never printed or written
              anywhere). ELEVENLABS_VOICE or --voice names the voice id.
  silent      no voice: silence the length each line would take, to preview
              the cut's timing and shots without an engine or credits.

Writes OUT_DIR/<beat>.wav (24 kHz mono 16-bit PCM, whatever the engine) and
OUT_DIR/voice.json: each beat's file and length in seconds, and which engine and
voice spoke it. A line already spoken with the same words, engine and voice is
kept, so editing one line re-speaks only that line.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

KEY_FILE = Path.home() / ".config" / "elevenlabs-key"


def kokoro(text: str, voice: str, speed: float) -> bytes:
    base = os.environ.get("KOKORO_URL", "http://127.0.0.1:8880").rstrip("/")
    body = json.dumps({"model": "kokoro", "input": text, "voice": voice, "response_format": "wav",
                       "speed": speed, "stream": False}).encode()
    request = urllib.request.Request(f"{base}/v1/audio/speech", data=body,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310 - a configured local URL
        return answer.read()


def elevenlabs(text: str, voice: str, speed: float) -> bytes:
    if not KEY_FILE.is_file():
        raise SystemExit(f"voice: --tts elevenlabs needs a key in {KEY_FILE}")
    key = KEY_FILE.read_text().strip()
    body = json.dumps({"text": text, "model_id": os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
                       "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "speed": speed}}).encode()
    request = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=pcm_24000", data=body,
        headers={"Content-Type": "application/json", "xi-api-key": key})
    with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310 - the API's fixed URL
        pcm = answer.read()
    return wav_from_pcm(pcm, 24000)


def wav_from_pcm(pcm: bytes, rate: int) -> bytes:
    import io
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


def tidy_wav(data: bytes) -> bytes:
    """A WAV with true sizes: a streaming server writes 0xFFFFFFFF for them."""
    import struct
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    at, fmt, pcm = 12, None, None
    while at + 8 <= len(data):
        tag, size = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        body = data[at + 8:at + 8 + size] if tag != b"data" else data[at + 8:]
        if tag == b"fmt ":
            fmt = body
        if tag == b"data":
            pcm = body
            break
        at += 8 + size + (size & 1)
    if fmt is None or pcm is None:
        return data
    channels, rate, bits = struct.unpack("<H", fmt[2:4])[0], struct.unpack("<I", fmt[4:8])[0], \
        struct.unpack("<H", fmt[14:16])[0]
    frame = channels * bits // 8
    pcm = pcm[: len(pcm) - len(pcm) % frame]
    import io
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(bits // 8)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


def seconds(path: Path) -> float:
    try:
        with wave.open(str(path)) as w:
            return w.getnframes() / float(w.getframerate())
    except wave.Error:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                              "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True)
        return float(out.stdout.strip())


def silent(text: str, voice: str, speed: float) -> bytes:
    """Silence as long as the line would take at a calm pace (2.5 words a
    second): a preview of the cut's timing that speaks to no engine and spends
    no credits."""
    rate = 24000
    words = len(text.split())
    return wav_from_pcm(b"\0\0" * int(rate * max(1.0, words / 2.5 / speed)), rate)


ENGINES = {"kokoro": (kokoro, "af_heart"), "elevenlabs": (elevenlabs, None), "silent": (silent, "none")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("promo", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--tts", choices=sorted(ENGINES), default="kokoro")
    parser.add_argument("--voice", default="")
    args = parser.parse_args()
    speak, default_voice = ENGINES[args.tts]
    spec = json.loads(args.promo.read_text())
    voice = args.voice or (os.environ.get("ELEVENLABS_VOICE", "") if args.tts == "elevenlabs" else "") \
        or spec.get("voice", {}).get(args.tts) or default_voice
    if not voice:
        raise SystemExit("voice: name a voice (--voice, ELEVENLABS_VOICE, or promo.json voice.elevenlabs)")
    speed = float(spec.get("voice", {}).get("speed", 1.0))
    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "voice.json"
    old = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    manifest = {"engine": args.tts, "voice": voice, "lines": {}}
    for beat in spec["beats"]:
        text = beat.get("vo", "").strip()
        if not text:
            continue
        name = beat["name"]
        stamp = hashlib.sha256(f"{args.tts}|{voice}|{speed}|{text}".encode()).hexdigest()[:16]
        path = args.out / f"{name}.wav"
        if old.get("lines", {}).get(name, {}).get("stamp") == stamp and path.is_file():
            manifest["lines"][name] = old["lines"][name]
            continue
        path.write_bytes(tidy_wav(speak(text, voice, speed)))
        manifest["lines"][name] = {"file": path.name, "seconds": round(seconds(path), 3), "stamp": stamp}
        print(f"voice: {name}: {manifest['lines'][name]['seconds']:.2f} s  {text}")
    manifest_path.write_text(json.dumps(manifest, indent=1) + "\n")
    total = sum(line["seconds"] for line in manifest["lines"].values())
    print(f"voice: {len(manifest['lines'])} lines, {total:.1f} s spoken ({args.tts}, {voice})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
