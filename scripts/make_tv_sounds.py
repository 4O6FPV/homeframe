#!/usr/bin/env python3
"""Make the TV app's two interface sounds, from arithmetic alone.

    python3 scripts/make_tv_sounds.py [OUT_DIR]   (default tv-app/app/src/main/res/raw)

- chime.wav: the announcement chime (Announce.kt) — two soft bell notes, G5 then
  C6 a moment later, ringing out over about 1.8 s.
- tick.wav: the 30 ms click a countdown makes each second — a short, quiet
  2.4 kHz blip.

Written here so the app carries no recorded or licensed audio: what this script
makes belongs to the project (licensing/inventory.toml). Pure standard library,
deterministic, mono 16-bit at 22.05 kHz (what SoundPool plays without
resampling surprises on older TVs).
"""

from __future__ import annotations

import math
import sys
import wave
from array import array
from pathlib import Path

SR = 22050
TAU = 2 * math.pi
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    Path(__file__).resolve().parent.parent / "tv-app/app/src/main/res/raw"
)


def bell(freq: float, start: float, length: float, gain: float, out: list[float]) -> None:
    """A soft bell: the fundamental, a quiet octave and an inharmonic shimmer,
    a 4 ms attack and an exponential ring-out."""
    first = int(start * SR)
    for i in range(int(length * SR)):
        t = i / SR
        if first + i >= len(out):
            break
        env = min(1.0, t / 0.004) * math.exp(-t * 2.6)
        s = (math.sin(TAU * freq * t)
             + 0.28 * math.sin(TAU * 2 * freq * t) * math.exp(-t * 3.5)
             + 0.08 * math.sin(TAU * 2.76 * freq * t) * math.exp(-t * 6.0))
        out[first + i] += gain * env * s


def write(name: str, samples: list[float], peak: float) -> None:
    top = max(abs(s) for s in samples) or 1.0
    pcm = array("h", (round(s / top * peak * 32767) for s in samples))
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print("made", OUT / name)


def chime() -> None:
    out = [0.0] * int(1.8 * SR)
    bell(784.0, 0.0, 1.8, 1.0, out)     # G5
    bell(1046.5, 0.12, 1.68, 0.85, out)  # C6
    # The last 60 ms fade to silence, so the file never ends on a click.
    tail = int(0.06 * SR)
    for i in range(tail):
        out[-tail + i] *= 1 - i / tail
    write("chime.wav", out, 0.19)  # as loud as the chime it replaced (peak about -15 dBFS)


def tick() -> None:
    n = int(0.03 * SR)
    out = []
    for i in range(n):
        t = i / SR
        env = min(1.0, t / 0.001) * math.exp(-t * 180)
        out.append(env * math.sin(TAU * 2400 * t))
    write("tick.wav", out, 0.047)  # a whisper next to the chime


if __name__ == "__main__":
    chime()
    tick()
