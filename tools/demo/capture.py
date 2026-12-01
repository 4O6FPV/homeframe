"""Capture the demo house for the in-browser demo (frontend/demo, docs/DEMO.md).

    python3 capture.py OUT_JSON TOKENS_JSON

Run against the real demo (`python -m demo.run`: the server, the mock Home
Assistant and the seeder) at http://127.0.0.1:8080, by scripts/demo-capture.sh.
A headless browser opens every demo screen, a family member's phone and every
admin page, the way a visitor would, and writes down what the server answered:

- every JSON GET under /api/ (path and query -> status and body);
- every frame each screen's socket received (hello, states, directives), per
  board, and the admin's own sockets;
- the compiled themes (/api/themes/<id>), the device profiles.

The in-browser demo (frontend/demo/shim) replays it: no server, no Home
Assistant, nothing leaves the visitor's browser. Re-run it when the server's
answers change shape (a release does it: docs/DEMO.md, "In-browser demo").

The house is made up (demo/house.py), but the server mints secrets of its own
as it runs (screens' tokens, CSRF tokens, pairing codes, key ids): those are
replaced with fixed stand-ins here, so the file holds nothing that opens
anything, and the same house makes the same file apart from the timestamps.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

for extra in ("/pylib",):  # scripts/demo-capture.sh mounts playwright here
    if os.path.isdir(extra):
        sys.path.insert(0, extra)

from playwright.sync_api import Page, sync_playwright  # noqa: E402

BASE = os.environ.get("DEMO_BASE", "http://127.0.0.1:8080")
ADMIN = ("demo", "homeframe-demo")
PHONE = ("sam", "homeframe-demo")

#: The admin's pages a visitor is likely to open (the rail's sections and their
#: tabs, and a drill-down into each kind of thing the demo house has).
ADMIN_ROUTES = [
    "/home", "/screens", "/screens/add", "/screens/add/pi", "/screens/add/tablet", "/screens/add/tv",
    "/screens/add/browser", "/screens/add/adopt", "/screens/eink", "/screens/health",
    "/screens/panel/kitchen", "/screens/panel/kitchen/device", "/screens/panel/hall",
    "/screens/panel/living-room", "/screens/panel/office", "/screens/panel/bedroom",
    "/rooms", "/people", "/people/where", "/people/accounts",
    "/design", "/design/themes", "/design/templates", "/design/look", "/design/pictures",
    "/design/screensavers",
    "/household", "/household/brief", "/household/brief/alex-s-mornings", "/household/music",
    "/household/alarms", "/household/chores", "/household/seasons",
    "/features", "/automations", "/automations/rules",
    "/settings", "/settings/network", "/settings/backup", "/settings/system", "/settings/activity",
    "/settings/advanced", "/settings/guide", "/account",
]

#: What a screen asks for as people use it (opening its sheets), asked for
#: directly so the demo has the server's own answer for each.
RUNTIME_GETS = [
    "/api/alerts/live", "/api/notes/here", "/api/brief/here", "/api/trips/next",
    "/api/music/status", "/api/music/players", "/api/music/library?limit=24", "/api/music/playlists",
    "/api/music/mode", "/api/media/status", "/api/mealie/status", "/api/cook", "/api/alarms",
    "/api/alarms/sounds", "/api/intercom", "/api/voice", "/api/photos/manifest",
    "/api/photos/send/targets", "/api/ha/energy/summary", "/api/cover-limits", "/api/ignored",
    "/api/media/watch/targets", "/api/chores/board", "/api/chores", "/api/where",
]

#: Keys whose values are the server's own secrets: replaced, whatever they hold.
SECRET_KEYS = re.compile(
    r"^(token|csrf_token|csrf|secret|password|api_key|pairing_code|code|key_id|fingerprint|"
    r"session|cookie|private_key|public_key|signature|webhook_id|webhook_url|ha_token|"
    r"access_token|refresh_token)$",
    re.I,
)
#: Long random-looking runs (url-safe base64, hex) inside any string.
RANDOM_RUN = re.compile(r"[A-Za-z0-9_\-]{32,}")


def scrub(value, key: str = ""):
    """The value with the server's secrets replaced by fixed stand-ins."""
    if isinstance(value, dict):
        return {k: scrub(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v, key) for v in value]
    if isinstance(value, str):
        if SECRET_KEYS.match(key) and value:
            return "demo"
        # The capture's own address, as a house would name its server.
        value = value.replace("127.0.0.1:8080", "homeframe.local:8080")
        return RANDOM_RUN.sub(lambda m: "demo" if _random(m.group(0)) else m.group(0), value)
    return value


def _random(run: str) -> bool:
    """A long run that is a minted token (mixed case and digits, or hex), not
    words (an entity id, a slug, a file name)."""
    if re.fullmatch(r"[0-9a-f]{32,}", run):
        return True
    return (any(c.isupper() for c in run) and any(c.islower() for c in run)
            and any(c.isdigit() for c in run))


def request_key(url: str) -> str:
    """`/api/x?b=2&a=1` as the shim looks it up: the path, then the query sorted."""
    parts = urlsplit(url)
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if k not in ("_", "nonce", "t"))
    return parts.path + (f"?{urlencode(query)}" if query else "")


class Recorder:
    def __init__(self) -> None:
        self.http: dict[str, dict] = {}
        self.sockets: dict[str, list] = {}
        self.images: set[str] = set()

    def attach(self, page: Page, label: str) -> None:
        page.on("response", self._response)
        page.on("websocket", lambda ws: self._socket(ws, label))

    def _response(self, response) -> None:
        request = response.request
        path = urlsplit(response.url).path
        if not path.startswith("/api/"):
            return
        kind = response.headers.get("content-type", "")
        if request.method != "GET":
            return
        if not kind.startswith("application/json"):
            self.images.add(request_key(response.url))
            return
        try:
            body = response.json()
        except Exception:  # noqa: BLE001 - a body the page itself dropped
            return
        self.store(response.url, response.status, body)

    def store(self, url: str, status: int, body) -> None:
        key = request_key(url)
        # The first answer wins: later ones are the page polling the same thing.
        self.http.setdefault(key, {"status": status, "body": scrub(body)})

    def _socket(self, ws, label: str) -> None:
        parts = urlsplit(ws.url)
        query = dict(parse_qsl(parts.query))
        name = query.get("dashboard_id") or parts.path.rsplit("/", 1)[-1]
        key = f"{parts.path}:{name}" if parts.path != "/ws/panel" else name
        frames = self.sockets.setdefault(key, [])
        seen = {f.get("type") for f in frames}

        def received(payload) -> None:
            try:
                message = json.loads(payload)
            except (TypeError, ValueError):
                return
            if not isinstance(message, dict) or message.get("type") in ("pong", "result"):
                return
            # One of each kind per socket is the opening the demo replays.
            if message.get("type") in seen and message.get("type") not in ("state_changed",):
                return
            if message.get("type") == "state_changed":
                return
            seen.add(message.get("type"))
            frames.append(scrub(message))

        ws.on("framereceived", received)


def sign_in(page: Page, who: tuple[str, str]) -> None:
    r = page.request.post(f"{BASE}/api/auth/login", data={"username": who[0], "password": who[1]})
    if r.status != 200:
        raise SystemExit(f"capture: signing in as {who[0]} failed: {r.status}")


def settle(page: Page, seconds: float = 2.5) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=int(seconds * 4000))
    except Exception:  # noqa: BLE001 - a page that polls is never idle
        pass
    time.sleep(seconds)


def main(out: Path, tokens: dict[str, str]) -> int:
    rec = Recorder()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # The screens, each as its own device opens it (its token).
        for panel_id, token in tokens.items():
            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            page = ctx.new_page()
            rec.attach(page, panel_id)
            page.goto(f"{BASE}/panel?token={token}")
            settle(page, 4)
            ctx.close()

        # A family member's phone, signed in.
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        rec.attach(page, "phone")
        sign_in(page, PHONE)
        page.goto(f"{BASE}/panel")
        settle(page, 4)
        for path in RUNTIME_GETS:
            r = page.request.get(f"{BASE}{path}")
            if r.headers.get("content-type", "").startswith("application/json"):
                rec.store(f"{BASE}{path}", r.status, r.json())
        ctx.close()

        # The admin, signed in as the demo's admin, page by page.
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        rec.attach(page, "admin")
        sign_in(page, ADMIN)
        for route in ADMIN_ROUTES:
            page.goto(f"{BASE}/admin#{route}")
            settle(page, 1.5)
        # Every board as the admin's previews open it (a session, no token).
        boards = page.request.get(f"{BASE}/api/dashboards").json().get("dashboards", [])
        for board in boards:
            preview = ctx.new_page()
            rec.attach(preview, f"preview-{board['id']}")
            preview.goto(f"{BASE}/dashboards/{board['id']}")
            settle(preview, 2)
            preview.close()
        # Every theme compiled, and each board's own record.
        catalog = page.request.get(f"{BASE}/api/themes").json()
        for theme in catalog.get("themes", []):
            r = page.request.get(f"{BASE}/api/themes/{theme['id']}")
            rec.store(f"{BASE}/api/themes/{theme['id']}", r.status, r.json())
        for board in boards:
            r = page.request.get(f"{BASE}/api/dashboards/{board['id']}")
            rec.store(f"{BASE}/api/dashboards/{board['id']}", r.status, r.json())
        ctx.close()
        browser.close()

    panels = {}
    for key, entry in rec.http.items():
        if key == "/api/panels":
            body = entry["body"]
            for p in body.get("panels", body) if isinstance(body, dict) else body:
                panels[p["id"]] = (p.get("board") or {}).get("board_id")
    capture = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "about": "The demo house (demo/house.py) as the real server answered it; "
                 "made by tools/demo/capture.py. Made up: no real house, no secrets.",
        "panels": panels,
        "http": dict(sorted(rec.http.items())),
        "sockets": dict(sorted(rec.sockets.items())),
        "pictures": sorted(rec.images),
    }
    out.write_text(json.dumps(capture, indent=1, sort_keys=False, ensure_ascii=False) + "\n")
    print(f"capture: {len(rec.http)} answers, {len(rec.sockets)} sockets, "
          f"{len(rec.images)} pictures -> {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())))
