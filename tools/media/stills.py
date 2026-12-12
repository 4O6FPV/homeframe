"""The docs' still pictures, taken from the demo house on the in-browser demo.

    python3 stills.py SITE_DIR OUT_DIR [--only NAME,...]

SITE_DIR is the built demo, as for record.py; scripts/media-record.sh --stills
builds it and runs this in the recorder's image. Same stage, same fixed clock,
same seeded Math.random as the tour, so a retake of the same house looks the same.

  OUT_DIR/chores-kid.png         Jamie's chore chart on the living room wall (help/chores.md)
  OUT_DIR/device-health.png      Screens -> Device health (help/device-health.md)
  OUT_DIR/add-screen-pairing.png a new screen's code typed in the admin (help/getting-started.md)
  OUT_DIR/hero.png               five screens, one morning: the README's top picture (tools/media/hero.py)

Nothing here comes from a real house: the demo's people, screens and addresses
are made up (demo/house.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from record import Tour, pin_clock, serve, sync_playwright  # noqa: E402

WALL = {"stage": {"device": "wall", "room": "living_room", "theme": "artifact", "phase": "day"}}


def chores_kid(tour: Tour, page, out: Path) -> None:
    tour.run(WALL)
    tour.run({"tap": ".hd-win__more"})
    page.wait_for_timeout(800)
    tour.frame().get_by_text("Chores", exact=True).first.click()
    page.wait_for_timeout(1500)
    tour.frame().get_by_text("Jamie", exact=True).first.click()  # the child with a chart: chores, bedtime routine
    page.wait_for_timeout(1500)
    page.locator("#frame").screenshot(path=str(out))


def device_health(tour: Tour, page, out: Path) -> None:
    tour.run({"stage": {"device": "admin"}})
    tour.run({"admin": "#/screens/health"})
    page.wait_for_timeout(2500)
    page.locator("#frame").screenshot(path=str(out))


def add_screen_pairing(tour: Tour, page, out: Path) -> None:
    tour.run({"stage": {"device": "setup", "setup": "pair", "theme": "artifact", "phase": "day"}})
    tour.run({"pair": True})
    page.wait_for_timeout(2500)
    page.screenshot(path=str(out))


def hero(tour: Tour, page, out: Path) -> None:
    from hero import composite, take_screens

    shots = take_screens(tour, page)
    page.goto(f"{tour.base}/demo/?stage=1")
    composite(page, shots, out)
    page.set_viewport_size({"width": 1280, "height": 720})


STILLS = {
    "hero": hero,
    "chores-kid": chores_kid,
    "device-health": device_health,
    "add-screen-pairing": add_screen_pairing,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("site", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--only", default="", help="take these stills only (a comma list)")
    args = parser.parse_args()
    spec = json.loads((HERE / "tour.json").read_text())
    pin_clock(spec, args.site)
    names = [n for n in STILLS if not args.only or n in args.only.split(",")]
    args.out.mkdir(parents=True, exist_ok=True)
    server, base = serve(args.site)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--force-color-profile=srgb", "--hide-scrollbars"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5,
                                  reduced_motion="no-preference", locale="en-US",
                                  timezone_id=spec["timezone"])
        page = ctx.new_page()
        page.on("pageerror", lambda e: print(f"stills: page error: {e}"))
        ctx.add_init_script("""(() => { let a = 0x9e3779b9; Math.random = () => {
          a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
          t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; })();""")
        page.clock.install(time=datetime.fromisoformat(spec["clock"]))
        tour = Tour(page, base, spec)
        for name in names:
            STILLS[name](tour, page, args.out / f"{name}.png")
            print(f"stills: {name}.png")
        browser.close()
    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
