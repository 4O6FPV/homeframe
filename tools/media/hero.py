"""Five screens, one morning: the README's top picture and the social card.

    take_screens(tour, page)             each screen's own picture, off the demo's stage
    composite(page, shots, out, card)    laid out on one wall, as a PNG

The kitchen's wall screen with the morning brief, the living room TV (the
Android TV app's own screenshot, as the demo shows it), the bedside's
clock, a phone and the hall's e-ink board. Every screen is the demo house's, in
US English, at the tour's fixed clock; nothing is drawn by hand but the frames
around them (plain bezels, nobody's product). tools/media/stills.py writes
`hero.png`; tools/media/record.py puts the same five on `social-card.png`.
"""

from __future__ import annotations

import base64
from pathlib import Path

#: (name, the stage it is taken on, what to photograph). `tv` is the TV app's
#: store screenshot the demo ships (frontend/demo/media), not a board.
SCREENS = [
    ("wall", {"device": "wall", "room": "kitchen", "theme": "artifact", "phase": "day"}, "#frame"),
    ("phone", {"device": "phone", "room": "living_room", "theme": "artifact", "phase": "day"}, "#frame"),
    ("bedside", {"device": "bedside", "room": "bedroom", "theme": "artifact", "phase": "day"}, "#frame"),
    ("eink", {"device": "eink", "room": "hall", "theme": "artifact", "phase": "day"}, ".eink-picture"),
]
TV_SHOT = "media/tv-music-mode.webp"

#: Where each stands on the 1760 x 800 wall: left, top, the glass's width and
#: height, the bezel, the corner, and whether its frame is light (e-ink's mat).
PLACES = {
    "tv": (56, 64, 720, 405, 9, 6, False),
    "wall": (500, 318, 660, 371, 22, 14, False),
    "bedside": (1236, 116, 430, 269, 15, 18, False),
    "eink": (1330, 488, 340, 204, 30, 5, True),
    "phone": (1160, 392, 150, 325, 7, 24, False),
}
LABELS = {"tv": "Living room TV", "wall": "Kitchen wall", "bedside": "Bedside",
          "eink": "Hall, e-ink", "phone": "Phone"}


def take_screens(tour, page) -> dict[str, str]:
    """Each screen as a data URL, photographed large (the stage's tight mode)."""
    was = tour.tight
    tour.tight = True
    page.set_viewport_size({"width": 1280, "height": 860})
    shots: dict[str, str] = {}
    try:
        for name, stage, target in SCREENS:
            tour.run({"stage": stage})
            page.wait_for_timeout(1200)
            png = page.locator(target).first.screenshot()
            shots[name] = "data:image/png;base64," + base64.b64encode(png).decode()
        answer = page.request.get(f"{tour.base}/demo/{TV_SHOT}")
        if not answer.ok:
            raise SystemExit(f"hero: the demo has no {TV_SHOT}")
        shots["tv"] = "data:image/webp;base64," + base64.b64encode(answer.body()).decode()
    finally:
        tour.tight = was
    return shots


def _device(name: str, src: str, scale: float = 1.0, dx: float = 0, dy: float = 0, label: bool = True) -> str:
    left, top, w, h, bezel, radius, light = PLACES[name]
    frame = "linear-gradient(160deg,#f4f4f1,#dcdcd6)" if light else "linear-gradient(160deg,#1a1d21,#08090b 60%)"
    words = (f'<div style="position:absolute;left:0;top:100%;width:100%;margin-top:{10 * scale:.0f}px;text-align:center;'
             f'font-size:{17 * scale:.1f}px;font-weight:600;color:#3d4640;white-space:nowrap">{LABELS[name]}</div>'
             if label else "")
    return (f'<div style="position:absolute;left:{left * scale + dx:.0f}px;top:{top * scale + dy:.0f}px;'
            f'padding:{bezel * scale:.1f}px;border-radius:{(radius + bezel / 2) * scale:.1f}px;background:{frame};'
            f'box-shadow:0 {26 * scale:.0f}px {60 * scale:.0f}px rgba(25,30,28,.42),0 2px 6px rgba(25,30,28,.4)">'
            f'<img src="{src}" style="display:block;width:{w * scale:.0f}px;height:{h * scale:.0f}px;'
            f'border-radius:{radius * scale:.1f}px;object-fit:cover">{words}</div>')


def composite(page, shots: dict[str, str], out: Path, card: bool = False) -> None:
    """The five on one wall. `card`: the social card (1280 x 640, the lockup and the line beside them)."""
    order = ["tv", "bedside", "eink", "wall", "phone"]
    wall = "radial-gradient(900px 520px at 40% 0%,#fff6e266,transparent 70%),linear-gradient(180deg,#c6ccc4,#b3bab2)"
    if card:
        width, height, scale = 1280, 640, 0.5
        devices = "".join(_device(n, shots[n], scale, dx=400, dy=120, label=False) for n in order)
        body = (f'<div style="position:fixed;inset:0;background:#0b0e13"></div>'
                f'<div style="position:fixed;left:400px;top:0;right:0;bottom:0;background:{wall}"></div>'
                f'<div style="position:fixed;left:0;top:0;width:400px;height:100%;display:grid;align-content:center;'
                f'padding:0 28px 0 48px;box-sizing:border-box;color:#eceef1">'
                f'<img src="./brand/lockup-dark.svg" style="width:260px;height:auto;display:block;margin-bottom:30px">'
                f'<div style="font-size:33px;font-weight:650;letter-spacing:-.02em;line-height:1.14">'
                f'The family\'s screens for your home.</div>'
                f'<div style="margin-top:16px;font-size:18px;color:#9aa4b1;line-height:1.4">Wall panels, tablets, TVs, '
                f'phones and e-ink, run from Home Assistant or on their own. Open source.</div></div>{devices}')
    else:
        width, height = 1760, 800
        devices = "".join(_device(n, shots[n]) for n in order)
        body = f'<div style="position:fixed;inset:0;background:{wall}"></div>{devices}'
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("""(body) => {
      document.body.innerHTML = `<div style="position:fixed;inset:0;overflow:hidden;
        font-family:'Plus Jakarta Sans',system-ui,sans-serif">${body}</div>`;
    }""", body)
    page.wait_for_timeout(900)
    page.screenshot(path=str(out), scale="css")
