"""Cut the promo: voiceover, music and the demo, edited to the beat.

    python3 promo.py SITE_DIR VOICE_DIR MUSIC OUT_DIR [--promo promo.json]
                     [--outro-url owner.github.io/repo/demo] [--keep]

The words and shots are tools/media/promo.json (written from
tools/media/promo-script.md); the voice is VOICE_DIR, spoken beforehand by
tools/media/voice.py (it needs the speech engine's network, this needs none);
MUSIC is the track under it (licensing/inventory.toml says which, and that it
is CC0). It:

1. finds the music's tempo and first downbeat (an onset envelope, numpy);
2. gives every beat of the script a slot: its line of voice with a breath
   before and after, rounded up to whole half-bars, so every cut lands on the
   music's beat;
3. films each slot on the in-browser demo's filming mode (record.py's
   recorder): the shot's steps, a slow push-in, and kinetic captions arriving
   with the phrase of the voice they belong to, so the promo works muted;
4. lays the voice at each slot's start and the music under it, ducked beneath
   the voice (a sidechain compressor), faded in and out, loudness-normalised;
5. writes OUT_DIR/homeframe-promo.mp4 (1920x1080, H.264 + AAC, < 15 MB),
   homeframe-promo-30s.mp4 (the beats in promo.json `cut`) and
   homeframe-promo-30s-square.mp4 (the same, filmed again at 1:1 for feeds),
   and their poster frames.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from record import FPS, Recorder, Tour, pin_clock, ffmpeg, serve, sync_playwright, duration  # noqa: E402

PROMO_MAX_BYTES = 15 * 1024 * 1024


# --- the music's beat ---------------------------------------------------------
def beat_grid(music: Path) -> tuple[float, float]:
    """(seconds per beat, the first downbeat) from an onset envelope."""
    import numpy as np

    rate, hop = 11025, 256
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(music), "-t", "90", "-ac", "1", "-ar", str(rate),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    frames = len(x) // hop
    energy = np.sqrt((x[: frames * hop].reshape(frames, hop) ** 2).mean(axis=1) + 1e-12)
    onset = np.maximum(np.diff(np.log(energy)), 0)
    onset = onset - onset.mean()
    fps = rate / hop
    lags = np.arange(int(fps * 60 / 170), int(fps * 60 / 70))
    ac = np.array([np.dot(onset[:-lag], onset[lag:]) for lag in lags])
    lag = lags[int(np.argmax(ac))]
    period = lag / fps
    # The phase: where a comb of that period collects the most onset.
    phases = np.arange(lag)
    score = [onset[p::lag].sum() for p in phases]
    first = phases[int(np.argmax(score))] / fps
    print(f"promo: music at {60 / period:.1f} bpm, first beat at {first:.2f} s")
    return period, first


# --- the plan -------------------------------------------------------------------
def plan(spec: dict, voice: dict, period: float, names: list[str] | None = None,
         floor: str = "min") -> list[dict]:
    """Each beat's slot: start, length and when its captions and steps arrive.
    `names` picks beats (the cutdown), `floor` the key of each one's least length."""
    grid = period * 2  # half a bar
    t = 0.0
    slots = []
    for beat in spec["beats"]:
        if names is not None and beat["name"] not in names:
            continue
        line = voice["lines"].get(beat["name"], {"seconds": 0.0, "file": None})
        spoken = line["seconds"]
        need = spec.get("lead_in", 0.35) + spoken + beat.get("tail", spec.get("tail", 0.55))
        need = max(need, beat.get(floor, 0))
        length = max(1, -(-need // grid)) * grid

        def at(phrase: str | None, beat=beat, spoken=spoken) -> float:
            vo = beat.get("vo", "")
            where = vo.lower().find(phrase.lower()) if phrase else 0
            share = (max(where, 0) / len(vo)) if vo else 0
            return spec.get("lead_in", 0.35) + spoken * share

        slots.append({"beat": beat, "start": t, "length": length, "voice": line.get("file"), "at": at})
        t += length
    return slots


# --- filming --------------------------------------------------------------------
def film(site: Path, spec: dict, slots: list[dict], work: Path, viewport: list[int], tag: str) -> list[Path]:
    vw, vh = viewport
    scale = float(spec.get("scale", 1.5))
    physical = (round(vw * scale), round(vh * scale))
    frames = work / f"frames-{tag}"
    frames.mkdir(parents=True, exist_ok=True)
    server, base = serve(site)
    clips = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--force-color-profile=srgb", "--hide-scrollbars"])
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=scale,
                                  locale="en-US", timezone_id=spec["timezone"])
        ctx.add_init_script("""(() => { let a = 0x9e3779b9; Math.random = () => {
          a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
          t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; })();""")
        page = ctx.new_page()
        page.on("pageerror", lambda e: print(f"promo: page error: {e}"))
        page.clock.install(time=datetime.fromisoformat(spec["clock"]))
        tour = Tour(page, base, spec)
        recorder = Recorder(page, frames, physical)
        recorder.start()
        for slot in slots:
            beat = slot["beat"]
            for step in beat.get("setup", []):
                tour.run(step)
            page.evaluate("() => { window.demoStage.kinetic([]); window.demoStage.push(1, 0); }")
            page.wait_for_timeout(450)
            start = time.time()
            if beat.get("card"):
                tour.run({"card": beat["card"]})
            if beat.get("push"):
                page.evaluate("([s, ms]) => window.demoStage.push(s, ms)", [beat["push"], int(slot["length"] * 1000)])
            parts = [{"text": c["text"], "at": int(slot["at"](c.get("at")) * 1000), "strong": bool(c.get("strong"))}
                     for c in beat.get("captions", [])]
            if parts:
                page.evaluate("(p) => window.demoStage.kinetic(p)", parts)
            for step in beat.get(f"{tag}_steps") or beat.get("cut_steps" if tag != "wide" else "", None) \
                    or beat.get("steps", []):
                if "at" in step:
                    wait = start + slot["at"](step["at"]) - time.time()
                    if wait > 0:
                        page.wait_for_timeout(int(wait * 1000))
                    step = {k: v for k, v in step.items() if k != "at"}
                if "stage" in step:
                    # A cut inside the slot: the new screen is loaded behind and
                    # crossfaded, and the push starts again on it.
                    page.evaluate("(s) => window.demoStage.go(s)", step["stage"])
                    tour.wait_ready(settle=False)
                    continue
                tour.run(step)
            left = start + slot["length"] - time.time()
            if left > 0:
                page.wait_for_timeout(int(left * 1000))
            else:
                print(f"promo: WARNING {beat['name']} ran {-left:.1f} s over its slot")
            end = start + slot["length"]
            clip = work / f"{tag}-{len(clips):02d}-{beat['name']}.mp4"
            page.wait_for_timeout(120)
            recorder.clip(start, end, clip)
            clips.append(clip)
            if beat.get("card"):
                tour.run({"card": None})
        recorder.stop()
        browser.close()
    server.shutdown()
    return clips


# --- sound and picture ------------------------------------------------------------
def mix(slots: list[dict], voice_dir: Path, music: Path, spec: dict, first_beat: float, out: Path) -> None:
    total = sum(s["length"] for s in slots)
    inputs, chains, labels = [], [], []
    for s in slots:
        if not s["voice"]:
            continue
        inputs += ["-i", str(voice_dir / s["voice"])]
        ms = int((s["start"] + spec.get("lead_in", 0.35)) * 1000)
        n = len(labels)
        chains.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms}[v{n}]")
        labels.append(f"[v{n}]")
    m = len(labels)
    inputs += ["-ss", f"{first_beat:.3f}", "-i", str(music)]
    vol = float(spec.get("music", {}).get("volume", 0.55))
    fade_out = max(total - 2.5, 0)
    graph = ";".join(chains + [
        f"{''.join(labels)}amix=inputs={m}:normalize=0:duration=longest,apad=whole_dur={total:.3f},"
        f"atrim=0:{total:.3f},asplit=2[vo][sc]",
        f"[{m}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},volume={vol},"
        f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out:.2f}:d=2.5[mus]",
        "[mus][sc]sidechaincompress=threshold=0.015:ratio=9:attack=25:release=420:makeup=1[duck]",
        "[vo][duck]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[out]",
    ])
    ffmpeg(*inputs, "-filter_complex", graph, "-map", "[out]", "-c:a", "pcm_s16le", str(out))


def assemble(clips: list[Path], audio: Path, out: Path, size: tuple[int, int], work: Path) -> None:
    listing = work / f"{out.stem}.txt"
    listing.write_text("".join(f"file '{c}'\n" for c in clips))
    joined = work / f"{out.stem}-joined.mp4"
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
    total = duration(joined)
    for crf in (21, 23, 25, 27, 29, 31):
        ffmpeg("-i", str(joined), "-i", str(audio), "-map", "0:v", "-map", "1:a",
               "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos,format=yuv420p,"
                      f"fade=t=in:st=0:d=0.4,fade=t=out:st={max(total - 0.6, 0):.2f}:d=0.6",
               "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "animation",
               "-profile:v", "high", "-level", "4.2", "-r", str(FPS),
               "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out))
        if out.stat().st_size <= PROMO_MAX_BYTES:
            break
    else:
        print(f"promo: WARNING {out.name} is over 15 MB even at CRF 31")
    ffmpeg("-ss", "1.5", "-i", str(out), "-frames:v", "1", str(out.with_suffix(".png")))
    print(f"promo: {out.name}: {total:.1f} s, {out.stat().st_size / 1e6:.1f} MB")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("site", type=Path)
    parser.add_argument("voice", type=Path)
    parser.add_argument("music", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--promo", type=Path, default=HERE / "promo.json")
    parser.add_argument("--outro-url", default="")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    spec = json.loads(args.promo.read_text())
    pin_clock(spec, args.site)
    if args.outro_url:
        spec["outro_url"] = args.outro_url
    if "REPLACE" in spec.get("outro_url", "").upper():
        raise SystemExit("promo: pass --outro-url owner.github.io/repo/demo (it is filmed into the video)")
    voice = json.loads((args.voice / "voice.json").read_text())
    missing = [b["name"] for b in spec["beats"] if b.get("vo") and b["name"] not in voice["lines"]]
    if missing:
        raise SystemExit(f"promo: no voice for {missing}: run tools/media/voice.py first")
    period, first = beat_grid(args.music)
    slots = plan(spec, voice, period)
    print("promo: " + ", ".join(f"{s['beat']['name']} {s['length']:.1f}s" for s in slots)
          + f" = {sum(s['length'] for s in slots):.1f} s")
    # The cutdown: the same words on tighter slots (each beat's `cut_min`).
    cut = plan(spec, voice, period, spec.get("cut", []), "cut_min")
    print("promo: cutdown " + ", ".join(f"{s['beat']['name']} {s['length']:.1f}s" for s in cut)
          + f" = {sum(s['length'] for s in cut):.1f} s")

    args.out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="homeframe-promo-", dir=args.out if args.keep else None))
    wide = film(args.site, spec, slots, work, spec.get("viewport", [1280, 720]), "wide")
    short = film(args.site, spec, cut, work, spec.get("viewport", [1280, 720]), "cut")
    square = film(args.site, spec, cut, work, spec.get("square", [720, 720]), "square")

    mix(slots, args.voice, args.music, spec, first, work / "promo.wav")
    mix(cut, args.voice, args.music, spec, first, work / "cut.wav")
    assemble(wide, work / "promo.wav", args.out / "homeframe-promo.mp4", (1920, 1080), work)
    assemble(short, work / "cut.wav", args.out / "homeframe-promo-30s.mp4", (1920, 1080), work)
    assemble(square, work / "cut.wav", args.out / "homeframe-promo-30s-square.mp4", (1080, 1080), work)
    (args.out / "homeframe-promo.json").write_text(json.dumps({
        "voice": {"engine": voice["engine"], "voice": voice["voice"]},
        "music": {"file": args.music.name, "seconds_per_beat": round(period, 4), "first_beat": round(first, 3)},
        "beats": [{"name": s["beat"]["name"], "start": round(s["start"], 2), "length": round(s["length"], 2)}
                  for s in slots],
    }, indent=1) + "\n")
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
