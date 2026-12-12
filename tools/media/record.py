"""Film the product tour on the in-browser demo: the README's video, its loops
and the social card, made by a script, regenerated at each release.

    python3 record.py SITE_DIR OUT_DIR [--tour tour.json] [--music FILE]
                      [--only SCENE,...] [--tight] [--keep]

SITE_DIR is the built demo (`npm run build:demo`, its demo/ folder inside),
served here as GitHub Pages serves it (tools/demo/smoke.py). A headless
Chromium plays tour.json on the demo's landing page in its filming mode
(`?stage=1`: the screen alone, captions as a lower third in the product's own
type, title cards from the brand lockup), and Chrome's own screencast records
every frame the page paints, with its time. ffmpeg then makes:

  OUT_DIR/homeframe-tour.mp4      the tour, H.264, 1280x720, no sound (GitHub
                                  plays README video muted anyway), < 10 MB
  OUT_DIR/homeframe-tour.png      its poster frame
  OUT_DIR/<gif>.webp              each scene that names a `gif`: a short loop,
                                  animated WebP, < 3 MB
  OUT_DIR/social-card.png         1280x640, for the repository's social preview

`--tight` films the loops alone, for the README: the stage's tight mode
(`?stage=1&tight=1`: the screen fills the frame, its caption in a band of its
own under it), each scene at its own shape (tour.json `tight.viewport`, or a
scene's own `tight.viewport`: a phone is filmed upright), the caption up for the
whole loop. No tour video and no social card in that run. Everything is filmed
in US English (the browser's language), so the demo house reads Fahrenheit.

`--music FILE` lays a soft track under the tour (faded in and out); off by
default, and the repository ships none: use one you may share (CC0).

The clock is fixed (tour.json `clock`) and Math.random is seeded, so every run
films the same house at the same moment; frame timing still follows the
machine's load, so two runs are alike, not byte-identical. Needs ffmpeg with libx264 and libwebp, and Playwright
(tools/media/Dockerfile has both; scripts/media-record.sh runs it).
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "demo"))
for extra in ("/pylib",):
    if Path(extra).is_dir():
        sys.path.insert(0, extra)

from playwright.sync_api import Page, sync_playwright  # noqa: E402
from smoke import serve  # noqa: E402 - tools/demo/smoke.py: Pages' rules

FPS = 60
HERO_MAX_BYTES = 10 * 1024 * 1024
LOOP_MAX_BYTES = 3 * 1024 * 1024


class Recorder:
    """Chrome's screencast: every painted frame, as a JPEG with its time."""

    def __init__(self, page: Page, folder: Path, size: tuple[int, int]) -> None:
        self.folder = folder
        self.frames: list[tuple[float, Path]] = []
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._frame)
        self.size = size

    def _frame(self, event: dict) -> None:
        stamp = float(event["metadata"].get("timestamp") or time.time())
        path = self.folder / f"f{len(self.frames):06d}.jpg"
        path.write_bytes(base64.b64decode(event["data"]))
        self.frames.append((stamp, path))
        try:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
        except Exception:  # noqa: BLE001 - the session closed under us at the end
            pass

    def start(self, size: tuple[int, int] | None = None) -> None:
        if size:
            self.size = size
        w, h = self.size
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92,
                                               "maxWidth": w, "maxHeight": h, "everyNthFrame": 1})

    def stop(self) -> None:
        self.cdp.send("Page.stopScreencast")

    def clip(self, start: float, end: float, out: Path) -> None:
        """The frames between two instants, as a constant-rate video."""
        frames = [f for f in self.frames if start <= f[0] <= end]
        before = [f for f in self.frames if f[0] < start]
        if before:
            frames.insert(0, (start, before[-1][1]))
        if not frames:
            raise SystemExit(f"record: no frames between {start} and {end}")
        lines = ["ffconcat version 1.0"]
        for i, (stamp, path) in enumerate(frames):
            nxt = frames[i + 1][0] if i + 1 < len(frames) else end
            lines += [f"file '{path}'", f"duration {max(nxt - stamp, 1 / FPS):.4f}"]
        lines.append(f"file '{frames[-1][1]}'")
        listing = out.with_suffix(".txt")
        listing.write_text("\n".join(lines) + "\n")
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing),
               "-vf", f"fps={FPS},scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", str(out))
        stamps = [f[0] for f in frames]
        peak = max((sum(1 for t in stamps if s0 <= t < s0 + 1) for s0 in stamps), default=0)
        print(f"record: {out.stem}: {end - start:.1f} s, {len(frames)} frames painted (busiest second: {peak})")


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


#: The demo house's time zone (the mock Home Assistant's, backend/tests/doubles/mock_ha.py).
ZONE = "America/New_York"


def pin_clock(spec: dict, site: Path) -> datetime:
    """The one moment everything is filmed at, written back to `spec["clock"]`.

    `clock: "capture"` (the default) is the moment the demo house was captured
    (frontend/demo/fixtures/capture.json `captured_at`, which the built site
    carries in themes.json): the boards then show the house exactly as
    captured, the same day, events and hours as the e-ink pictures the server
    drew then. Anything else is an ISO time (UTC unless it carries an offset).
    The browser reads it in the house's time zone (`timezone`)."""
    clock = spec.get("clock", "capture")
    if clock == "capture":
        at = json.loads((site / "demo" / "themes.json").read_text()).get("captured_at")
        if not at:
            raise SystemExit("film: the built demo does not say when it was captured (themes.json)")
        now = datetime.fromisoformat(at)
    else:
        now = datetime.fromisoformat(clock)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    spec["clock"] = now.isoformat()
    spec.setdefault("timezone", ZONE)
    return now


class Tour:
    def __init__(self, page: Page, base: str, spec: dict, tight: bool = False) -> None:
        self.page = page
        self.base = base
        self.spec = spec
        self.loaded: dict | None = None
        #: Filmed tight (the README's loops): the stage's `tight=1`.
        self.tight = tight

    def frame(self):
        return self.page.frame_locator("#frame")

    def wait_ready(self, settle: bool = True) -> None:
        # Polled with evaluate (the demo's CSP forbids the eval wait_for_function needs).
        for _ in range(200):
            if self.page.evaluate("() => Boolean(window.demoStage && window.demoStage.ready)"):
                break
            self.page.wait_for_timeout(100)
        else:
            raise SystemExit("record: the demo stage never said it was ready")
        if not settle:
            return
        device = (self.loaded or {}).get("device")
        if device == "admin":
            self.frame().get_by_text("Screens").first.wait_for(timeout=20000)
        elif device in ("eink", "setup", "build") or (device == "tv" and (self.loaded or {}).get("tv") != "web"):
            # No board of its own on the stage (the TV app's screens, e-ink's
            # picture, the setup and build panes): ready is enough, then a beat.
            self.page.wait_for_timeout(1500)
        else:
            self.frame().locator(".hd-canvas > *").first.wait_for(timeout=20000)
        self.page.wait_for_timeout(1200)

    def run(self, step: dict) -> None:
        page = self.page
        if "stage" in step:
            # Always a fresh load (off camera, in a scene's setup): a screen that
            # carried the last scene's sheets, pins or music over is not this scene.
            want = {"device": "wall", **step["stage"]}
            # Each scene starts at the tour's own hour (a scene before may have moved it).
            page.clock.set_system_time(datetime.fromisoformat(self.spec["clock"]))
            page.goto(f"{self.base}/demo/?stage=1&{'tight=1&' if self.tight else ''}{urlencode(want)}")
            self.loaded = want
            self.wait_ready()
        elif "wait" in step:
            page.wait_for_timeout(int(step["wait"] * 1000))
        elif "caption" in step:
            page.evaluate("([t, s]) => window.demoStage.caption(t, s)", [step["caption"], step.get("sub", "")])
        elif "card" in step:
            card = step["card"]
            if card:
                card = {k: v.replace("{outro_url}", self.spec.get("outro_url", "")) if isinstance(v, str) else v
                        for k, v in card.items()}
            page.evaluate("(c) => window.demoStage.card(c)", card)
        elif "theme" in step:
            page.evaluate("(t) => window.demoStage.theme(t)", step["theme"])
        elif "clock" in step:
            # The house's hour, for the scenes about the time of day (the screen
            # asks the clock, the demo's sun follows it).
            # In the browser's own zone (the house's): the film's day, at this hour.
            hour, minute = (int(part) for part in step["clock"].split(":"))
            at = page.evaluate("""([day, h, m]) => { const d = new Date(day); d.setHours(h, m, 0, 0); return d.getTime(); }""",
                               [self.spec["clock"], hour, minute])
            page.clock.set_system_time(datetime.fromtimestamp(at / 1000, timezone.utc))
        elif "phase" in step:
            page.evaluate("(p) => window.demoStage.phase(p)", step["phase"])
            self.wait_ready(settle=False)
            inner = page.locator("#frame").element_handle().content_frame()
            for _ in range(30):
                if inner.evaluate("() => document.documentElement.dataset.phase") == step["phase"]:
                    break
                page.wait_for_timeout(100)
            else:
                print(f"record: WARNING the screen did not reach {step['phase']}: "
                      f"{inner.evaluate('() => document.documentElement.dataset.phase')}")
        elif "tap" in step:
            target = self.frame().locator(step["tap"])
            if "nth=" not in step["tap"]:
                target = target.first
            target.wait_for(timeout=10000)
            box = target.bounding_box()
            if box:
                page.evaluate("([x, y]) => window.demoStage.tap(x, y)",
                              [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
                page.wait_for_timeout(140)
            target.click()
        elif "happen" in step:
            # The living house (frontend/demo/shim/events.js): the doorbell, a timer, a note…
            page.evaluate("([n, o]) => window.demoStage.happen(n, o)", [step["happen"], step.get("options", {})])
            self.wait_ready(settle=False)
        elif "pair" in step:
            # Setup: adopt the new screen in the admin, the way a person would.
            page.evaluate("() => window.demoStage.typeCode({ all: true })")
        elif "key" in step:
            self.frame().locator("body").press(step["key"])
        elif "admin" in step:
            inner = page.locator("#frame").element_handle().content_frame()
            inner.evaluate("(h) => { window.location.hash = h; }", step["admin"])
            inner.wait_for_timeout(200)
        elif "scroll" in step:
            inner = page.locator("#frame").element_handle().content_frame()
            inner.evaluate("""(dy) => {
                const all = [document.scrollingElement, ...document.querySelectorAll('main, [data-scroll], .overflow-auto, .overflow-y-auto')];
                const box = all.find((el) => el && el.scrollHeight > el.clientHeight + 10) ?? document.scrollingElement;
                box.scrollBy({ top: dy, behavior: 'smooth' });
            }""", step["scroll"])
        else:
            raise SystemExit(f"record: a step I do not know: {step}")


def encode_hero(clips: list[Path], out: Path, work: Path, music: Path | None, size: tuple[int, int]) -> None:
    """The scenes, each faded in and out, one after another, at 1280x720."""
    faded = []
    for clip in clips:
        length = duration(clip)
        dest = work / f"fade-{clip.name}"
        ffmpeg("-i", str(clip), "-vf",
               f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(length - 0.3, 0):.2f}:d=0.3,"
               f"scale={size[0]}:{size[1]}:flags=lanczos,format=yuv420p",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-an", str(dest))
        faded.append(dest)
    listing = work / "hero.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in faded))
    joined = work / "hero-joined.mp4"
    ffmpeg("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined))
    total = duration(joined)
    for crf in (24, 26, 28, 30, 32, 34):
        args = ["-i", str(joined)]
        if music:
            args += ["-i", str(music), "-filter_complex",
                     f"[1:a]volume=0.35,afade=t=in:st=0:d=2,afade=t=out:st={max(total - 3, 0):.2f}:d=3[a]",
                     "-map", "0:v", "-map", "[a]", "-shortest", "-c:a", "aac", "-b:a", "96k"]
        else:
            args += ["-an"]
        ffmpeg(*args, "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "animation",
               "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.2", "-r", str(FPS),
               "-movflags", "+faststart", str(out))
        if out.stat().st_size <= HERO_MAX_BYTES:
            break
    else:
        print(f"record: WARNING {out.name} is over {HERO_MAX_BYTES / 1e6:.0f} MB even at CRF 34")
    print(f"record: {out.name}: {total:.1f} s, {out.stat().st_size / 1e6:.1f} MB")


def encode_loop(clip: Path, out: Path, widest: int = 1280) -> None:
    """A scene as a looping animated WebP, as small as it must be; never wider than it was filmed."""
    for width, fps, quality in ((1280, 25, 80), (1120, 24, 74), (960, 20, 70), (800, 15, 62), (640, 12, 55)):
        width = min(width, widest)
        ffmpeg("-i", str(clip), "-vf", f"fps={fps},scale={width}:-2:flags=lanczos",
               "-c:v", "libwebp_anim", "-lossless", "0", "-q:v", str(quality),
               "-compression_level", "6", "-loop", "0", "-an", str(out))
        if out.stat().st_size <= LOOP_MAX_BYTES:
            break
    else:
        print(f"record: WARNING {out.name} is over {LOOP_MAX_BYTES / 1e6:.0f} MB even at its smallest")
    print(f"record: {out.name}: {out.stat().st_size / 1e6:.2f} MB")


def social_card(page: Page, base: str, out: Path, tour: Tour) -> None:
    """1280x640: the lockup, the line, and five screens on one morning (hero.py)."""
    from hero import composite, take_screens

    shots = take_screens(tour, page)
    page.set_viewport_size({"width": 1280, "height": 640})
    page.goto(f"{base}/demo/?stage=1")
    composite(page, shots, out, card=True)
    print(f"record: {out.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("site", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--tour", type=Path, default=HERE / "tour.json")
    parser.add_argument("--music", type=Path, default=None)
    parser.add_argument("--only", default="", help="film these scenes only (a comma list): no hero")
    parser.add_argument("--tight", action="store_true",
                        help="the README's loops only, filmed tight: the screen fills the frame")
    parser.add_argument("--keep", action="store_true", help="keep the frames and clips (in OUT/work)")
    parser.add_argument("--outro-url", default="",
                        help="the live demo's address on the closing card (default: tour.json's)")
    args = parser.parse_args()
    if shutil.which("ffmpeg") is None:
        raise SystemExit("record: needs ffmpeg (tools/media/Dockerfile)")

    spec = json.loads(args.tour.read_text())
    pin_clock(spec, args.site)
    if args.outro_url:
        spec["outro_url"] = args.outro_url
    if "REPLACE" in spec.get("outro_url", "").upper():
        raise SystemExit("record: tour.json's outro_url still has the owner placeholders: "
                         "pass --outro-url owner.github.io/repo/demo (it is filmed into the video)")
    only = {s for s in args.only.split(",") if s}
    scenes = [s for s in spec["scenes"] if not only or s["name"] in only]
    if args.tight:
        scenes = [s for s in scenes if s.get("gif") and s.get("tight") is not False]
    vw, vh = spec.get("viewport", [1280, 720])
    if args.tight:
        vw, vh = spec.get("tight", {}).get("viewport", [1280, 860])
    scale = float(spec.get("scale", 1.5))
    physical = (round(vw * scale), round(vh * scale))
    args.out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="homeframe-media-", dir=args.out if args.keep else None))
    (work / "frames").mkdir()
    server, base = serve(args.site)

    clips: list[tuple[dict, Path]] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--force-color-profile=srgb", "--hide-scrollbars"])
        # US English whatever the machine: the demo house reads Fahrenheit and 12-hour
        # times where the browser's language says so (frontend/demo/shim/units.js).
        ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=scale,
                                  reduced_motion="no-preference", locale="en-US",
                                  timezone_id=spec["timezone"])
        page = ctx.new_page()
        page.on("pageerror", lambda e: print(f"record: page error: {e}"))
        # The same tour, the same frames: a seeded Math.random (the wallpaper's
        # pick, the jitter of retries) beside the fixed clock.
        ctx.add_init_script("""(() => { let a = 0x9e3779b9; Math.random = () => {
          a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
          t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; })();""")
        page.clock.install(time=datetime.fromisoformat(spec["clock"]))
        tour = Tour(page, base, spec, tight=args.tight)
        recorder = Recorder(page, work / "frames", physical)
        recorder.start()
        widths: dict[str, int] = {}
        for scene in scenes:
            steps = list(scene["steps"])
            if args.tight:
                # Its own shape (a phone upright), and the screencast at that size.
                w, h = (scene.get("tight") or {}).get("viewport", [vw, vh])
                recorder.stop()
                page.set_viewport_size({"width": w, "height": h})
                recorder.start((round(w * scale), round(h * scale)))
                widths[scene["name"]] = w
            for step in scene.get("setup", []):
                tour.run(step)
            if args.tight:
                # The caption is up before the loop starts and stays to its end: a loop
                # whose caption fades in and out blinks at the seam.
                first = next((i for i, st in enumerate(steps) if st.get("caption")), None)
                if first is not None:
                    tour.run(steps[first])
                    page.wait_for_timeout(700)
                    steps = [st for i, st in enumerate(steps) if i != first]
                steps = [st for st in steps if not ("caption" in st and not st["caption"])]
            start = time.time()
            for step in steps:
                tour.run(step)
            end = time.time()
            clip = work / f"{len(clips):02d}-{scene['name']}.mp4"
            page.wait_for_timeout(150)
            recorder.clip(start, end, clip)
            clips.append((scene, clip))
        recorder.stop()
        if not args.tight:
            # The five screens, one morning, for the social card (tools/media/hero.py).
            page.set_viewport_size({"width": vw, "height": vh})
            social_card(page, base, args.out / "social-card.png", tour)
        browser.close()
    server.shutdown()

    for scene, clip in clips:
        if scene.get("gif") and (args.tight or scene.get("tight") is False or not spec.get("tight")):
            # A scene the tight run films keeps that loop: the wide run does not write over it.
            encode_loop(clip, args.out / f"{scene['gif']}.webp", widths.get(scene["name"], 1280))
    if not only and not args.tight:
        hero = args.out / "homeframe-tour.mp4"
        # A scene with `tour: false` is its loop alone (a moment, docs/MOMENTS.md).
        encode_hero([c for scene, c in clips if scene.get("tour", True)], hero, work, args.music,
                    (1280, 720))
        ffmpeg("-ss", "6", "-i", str(hero), "-frames:v", "1", str(args.out / "homeframe-tour.png"))
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
