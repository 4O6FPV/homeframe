"""Capture the demo house for the in-browser demo (frontend/demo, docs/DEMO.md).

    python3 capture.py OUT_JSON TOKENS_JSON

Run against the real demo (`python -m demo.run`: the server, the mock Home
Assistant and the seeder) at http://127.0.0.1:8080, by scripts/demo-capture.sh.
A headless browser opens every demo screen, a family member's phone and every
admin page, the way a visitor would, and writes down what the server answered:

- every JSON GET under /api/ (path and query -> status and body): what the
  pages asked for, every GET the admin's sources name (ADMIN_SRC, scanned), and
  each room's board editor, starter boards and templates;
- every frame each screen's socket received (hello, states, directives), per
  board, and the admin's own sockets;
- the compiled themes (/api/themes/<id>), the device profiles;
- the e-ink board as the server's own renderer draws it (`eink`: PNGs beside
  OUT_JSON, in eink/);
- what the kitchen's screen is sent when the house does something (`events`): a
  doorbell pressed, an oven timer running out, a reminder, a note for the kitchen.

The in-browser demo (frontend/demo/shim) replays it: no server, no Home
Assistant, nothing leaves the visitor's browser. Re-run it when the server's
answers change shape (tools/demo/drift.py says when).

The house is made up (demo/house.py), but the server mints secrets of its own
as it runs (screens' tokens, CSRF tokens, pairing codes, key ids): those are
replaced with fixed stand-ins here, so the file holds nothing that opens
anything, and the same house makes the same file apart from the timestamps.

The time of day is the capture's too: scripts/demo-capture.sh sets the demo's
clock (HOMEFRAME_DEMO_NOW, demo/clock.py) for the server, the mock and the
browser here (`new_context`), so the brief, the calendar's now/next, the
countdowns and the greeting are the same whenever it runs.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

for extra in ("/pylib",):  # scripts/demo-capture.sh mounts playwright here
    if os.path.isdir(extra):
        sys.path.insert(0, extra)

if TYPE_CHECKING:
    from playwright.sync_api import Page

BASE = os.environ.get("DEMO_BASE", "http://127.0.0.1:8080")
#: The demo house's Home Assistant (the mock, demo/run.py) and its token: public,
#: the mock accepts only it and listens on the demo container's loopback.
HA_WS = os.environ.get("DEMO_HA_WS", "ws://127.0.0.1:8123/api/websocket")
HA_TOKEN = "demo-house-token"  # noqa: S105 - demo/house.py DEMO_HA_TOKEN
#: The admin's sources (frontend/admin), scanned for the GETs it can make.
ADMIN_SRC = Path(os.environ.get("ADMIN_SRC", "/admin-src"))
ADMIN = ("demo", "homeframe-demo")
PHONE = ("sam", "homeframe-demo")

#: The admin's pages a visitor is likely to open (the rail's sections and their
#: tabs, and a drill-down into each kind of thing the demo house has).
ADMIN_ROUTES = [
    "/home", "/screens", "/screens/add", "/screens/add/code", "/screens/add/pi",
    "/screens/add/tablet", "/screens/add/tv", "/screens/add/browser", "/screens/add/adopt",
    "/screens/eink", "/screens/health",
    "/screens/panel/kitchen", "/screens/panel/kitchen/device", "/screens/panel/hall",
    "/screens/panel/living-room", "/screens/panel/office", "/screens/panel/bedroom",
    "/screens/panel/den-tablet", "/screens/tv/living-room",
    "/rooms", "/rooms/kitchen", "/rooms/bedroom", "/people", "/people/where", "/people/accounts",
    "/people/permissions",
    "/design", "/design/themes", "/design/templates", "/design/look", "/design/pictures",
    "/design/screensavers",
    "/household", "/household/brief", "/household/brief/alex-s-mornings", "/household/music",
    "/household/alarms", "/household/chores", "/household/seasons", "/household/countdowns",
    "/features", "/automations", "/automations/rules",
    "/settings", "/settings/network", "/settings/backup", "/settings/system", "/settings/activity",
    "/settings/sources", "/settings/services", "/settings/integrations", "/settings/advanced",
    "/settings/guide",
    "/account",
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
    "/api/standalone/countdowns/next", "/api/standalone/trash/next",
]

#: The admin's GETs whose paths the source builds from a variable, and those a
#: page only makes after a click: asked for directly. ({room}, {template},
#: {panel}, {board}, {brief}, {rule}, {article} are filled from the house.)
ADMIN_GETS = [
    "/api/updates", "/api/problem-report/settings", "/api/setup/progress", "/api/setup/have",
    "/api/standalone", "/api/standalone/countdowns/next", "/api/pair/waiting", "/api/people/pets",
    "/api/window/templates", "/api/starter/house?choice=starter", "/api/starter/house?choice=blank",
    "/api/starter/rooms/{room}?choice=starter", "/api/starter/rooms/{room}?choice=blank",
    "/api/window/rooms/{room}", "/api/window/rooms/{room}?template={template}",
    "/api/panels/{panel}", "/api/panels/{panel}/live", "/api/panels/{panel}/events?limit=100",
    "/api/dashboards/{board}/versions",
    "/api/briefs/{brief}", "/api/briefs/{brief}/preview?person=person.alex",
    "/api/briefs/{brief}/shadow", "/api/brief/here?person=person.alex",
    "/api/rules/{rule}", "/api/rules/{rule}/history",
    "/api/help", "/api/help/{article}",
    "/api/tv-hub/albums", "/api/tv-hub/health", "/api/tv-hub/icons", "/api/tv-hub/notes",
    "/api/tv-hub/seasons", "/api/tv-hub/tvs", "/api/tv-hub/tvs/living-room", "/api/tv-hub/vehicles", "/api/tv-hub/immich/status",
    "/api/tv-hub/immich/albums", "/api/tv-hub/deploy-when-idle", "/api/tv-hub/ha/entities",
]

#: GETs never asked for directly: they look for things on the network (the
#: capture runs with no LAN), are a file rather than an answer, or are the
#: whole house as a backup (`/api/backup`: an export, not a page's answer).
SKIP_GETS = re.compile(
    r"/discover|/provision/found|/scan|\.(png|jpg|yaml|apk)\b|/screenshot|^/api/backup$")

#: The e-ink board at 800x480, drawn by the server's own renderer
#: (backend eink/admin.py `preview`): (room, levels, dither).
EINK = [("hall", 2, "ordered"), ("hall", 4, "ordered"),
        ("kitchen", 2, "ordered"), ("kitchen", 4, "ordered")]

#: Keys whose values are the server's own secrets: replaced, whatever they hold.
SECRET_KEYS = re.compile(
    r"^(token|csrf_token|csrf|secret|password|api_key|pairing_code|code|key_id|fingerprint|"
    r"session|cookie|private_key|public_key|signature|webhook_id|webhook_url|ha_token|"
    r"access_token|refresh_token)$",
    re.I,
)
#: Long random-looking runs (url-safe base64, hex) inside any string.
RANDOM_RUN = re.compile(r"[A-Za-z0-9_\-]{32,}")
#: A query value that is a moment (a calendar's window, tonight's date): two
#: keys that differ only in one are the same question asked at another time.
MOMENT = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][\d:.]+)?(Z|[+-]\d{2}:?\d{2})?$")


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


def timeless_key(key: str) -> str:
    """The key with its moments left out: what makes two answers the same question."""
    parts = urlsplit(key)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not MOMENT.match(v)]
    return parts.path + (f"?{urlencode(query)}" if query else "")


def drop_repeats(http: dict[str, dict]) -> dict[str, dict]:
    """The answers without the ones asked again at another moment (a calendar
    polled every few seconds): the first of each is kept, the shim computes the
    rest itself."""
    seen: set[str] = set()
    out = {}
    for key, entry in http.items():
        same = timeless_key(key)
        if same in seen:
            continue
        seen.add(same)
        out[key] = entry
    return out


#: `request<T>('GET', '/api/x')` and `request('GET', `${BASE}/y`)`, over lines.
_GET_CALL = re.compile(r"request(?:<[^()]*?>)?\(\s*'GET',\s*([`'])([^`']*)\1", re.S)
_CONST = re.compile(r"const (\w+) = '(/api[^']*)'")


def admin_gets(src: Path) -> list[str]:
    """Every GET path the admin's sources name outright (`request('GET', ...)`),
    a module constant (`${BASE}/x`) filled in; paths built from anything else
    are left to ADMIN_GETS."""
    found: set[str] = set()
    if not src.is_dir():
        return []
    for path in sorted([*src.rglob("*.ts"), *src.rglob("*.tsx")]):
        if ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        consts = dict(_CONST.findall(text))
        for _quote, raw in _GET_CALL.findall(text):
            for name, value in consts.items():
                raw = raw.replace("${" + name + "}", value)
            if raw.startswith("/api/") and "${" not in raw:
                found.add(raw)
    return sorted(found)


class Recorder:
    def __init__(self) -> None:
        self.http: dict[str, dict] = {}
        self.sockets: dict[str, list] = {}
        self.images: set[str] = set()
        #: Where every frame the event page's sockets receive goes, when set.
        self.tap: list | None = None
        #: Each label's sockets (their keys in `sockets`), for `wait_for`.
        self.keys: dict[str, set[str]] = {}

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

    def get(self, page: Page, path: str) -> dict | None:
        """GET `path` as `page`'s session and keep the answer (JSON only)."""
        # Three tries: under a loaded CI runner a connection is sometimes reset
        # (ECONNRESET), and a skipped answer makes the capture differ from run
        # to run (demo-drift flipping on /api/plugins, 2026-12-03).
        for attempt in range(3):
            try:
                r = page.request.get(f"{BASE}{path}", timeout=20_000)
                break
            except Exception as error:  # noqa: BLE001 - one slow answer must not end the capture
                print(f"capture: GET {path}: {error}" + (" (retrying)" if attempt < 2 else ""))
                if attempt == 2:
                    return None
                page.wait_for_timeout(500 * (attempt + 1))
        if not r.headers.get("content-type", "").startswith("application/json"):
            return None
        body = r.json()
        self.store(f"{BASE}{path}", r.status, body)
        return body

    def _socket(self, ws, label: str) -> None:
        parts = urlsplit(ws.url)
        query = dict(parse_qsl(parts.query))
        name = query.get("dashboard_id") or parts.path.rsplit("/", 1)[-1]
        key = f"{parts.path}:{name}" if parts.path != "/ws/panel" else name
        self.keys.setdefault(label, set()).add(key)
        frames = self.sockets.setdefault(key, [])
        seen = {f.get("type") for f in frames}

        def received(payload) -> None:
            try:
                message = json.loads(payload)
            except (TypeError, ValueError):
                return
            if not isinstance(message, dict) or message.get("type") in ("pong", "result"):
                return
            if label == "events":  # the event screen's frames are its own (`events`)
                if self.tap is not None:
                    self.tap.append(scrub(message))
                return
            # One of each kind per socket is the opening the demo replays.
            if message.get("type") in seen or message.get("type") == "state_changed":
                return
            seen.add(message.get("type"))
            frames.append(scrub(message))

        ws.on("framereceived", received)

    def wait_for(self, page: Page, label: str, kind: str, seconds: float) -> bool:
        """Wait (at most `seconds`) until one of `label`'s sockets has had a
        `kind` frame; whether it came."""
        waited = 0.0
        while waited < seconds:
            if any(f.get("type") == kind for key in self.keys.get(label, ())
                   for f in self.sockets.get(key, [])):
                return True
            # In Playwright, not time.sleep: frames are handed over only while
            # one of the page's calls runs (`settle`).
            page.wait_for_timeout(250)
            waited += 0.25
        return False


def sign_in(page: Page, who: tuple[str, str]) -> dict:
    """Signed in as `who`; the CSRF header its changes need."""
    try:
        r = page.request.post(f"{BASE}/api/auth/login", data={"username": who[0], "password": who[1]})
    except Exception as error:  # noqa: BLE001 - Playwright raises its own Error for a dropped connection
        # "socket hang up": the server closed a kept-alive connection as the
        # request went out on it (the demo's idle timeout racing a busy runner's
        # late request, demo-drift 2026-12-02). Signing in again is harmless:
        # once, said, and a second drop is red.
        if "socket hang up" not in str(error) and "ECONNRESET" not in str(error):
            raise
        print(f"capture: WARN signing in as {who[0]}: {str(error).splitlines()[0][:120]}; once more", flush=True)
        r = page.request.post(f"{BASE}/api/auth/login", data={"username": who[0], "password": who[1]})
    if r.status != 200:
        raise SystemExit(f"capture: signing in as {who[0]} failed: {r.status}")
    return {"X-CSRF-Token": r.json().get("csrf_token", "")}


def settle(page: Page, seconds: float = 2.5) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=int(seconds * 4000))
    except Exception:  # noqa: BLE001 - a page that polls is never idle
        pass
    # Waited out in Playwright, not time.sleep: the sync API hands a page's
    # socket frames over only while one of its calls runs, and a frame that
    # comes in during a sleep is lost when the page closes after it.
    page.wait_for_timeout(seconds * 1000)


def _ids(body, key: str, field: str = "id") -> list[str]:
    items = body.get(key, []) if isinstance(body, dict) else body or []
    return [str(item[field]) for item in items if isinstance(item, dict) and item.get(field)]


def fill(template: str, house: dict[str, list[str]]) -> list[str]:
    """`template` once for every combination of the house's ids it names."""
    out = [template]
    for name, values in house.items():
        token = "{" + name + "}"
        if token in template:
            out = [t.replace(token, quote(v, safe="")) for t in out for v in values]
    return out


def the_guide(page: Page, rec: Recorder, csrf: dict) -> None:
    """Every step of the guided setup, as the guide shows it, then back to done."""
    progress = page.request.get(f"{BASE}/api/setup/progress").json()
    for step in progress.get("step_ids", []):
        page.request.put(f"{BASE}/api/setup/progress", headers=csrf,
                         data={"current_step": step, "finished": False})
        page.goto(f"{BASE}/admin#/settings/guide")
        settle(page, 1.5)
    page.request.put(f"{BASE}/api/setup/progress", headers=csrf,
                     data={"current_step": "done", "finished": True})


def eink(page: Page, out_dir: Path, units: str | None = None) -> list[dict]:
    """The e-ink board as the server draws it, one PNG per EINK entry. `units`:
    the house reports US units by now (`eink_us`), and the files say so."""
    out_dir.mkdir(parents=True, exist_ok=True)
    listed = []
    for room, levels, dither in EINK:
        query = urlencode({"width": 800, "height": 480, "levels": levels, "dither": dither,
                           "room_id": room})
        r = page.request.get(f"{BASE}/api/eink/preview.png?{query}", timeout=60_000)
        if r.status != 200 or not r.headers.get("content-type", "").startswith("image/png"):
            print(f"capture: e-ink {room} {levels}: {r.status}")
            continue
        name = f"{room}-{levels}" if dither == "ordered" else f"{room}-{levels}-{dither}"
        name = f"{name}-{units}.png" if units else f"{name}.png"
        (out_dir / name).write_bytes(r.body())
        listed.append({"file": f"eink/{name}", "room_id": room, "width": 800, "height": 480,
                       "levels": levels, "dither": dither, **({"units": units} if units else {})})
    return listed


def eink_us(browser, out_dir: Path) -> list[dict]:
    """The same boards for a visitor who reads Fahrenheit: the demo house turns
    into a US Home Assistant (demo/house.py `us_units`) and the server draws them
    again. Last of all: nothing else in the capture sees the house in US units
    (the screens' own numbers are converted in the browser, shim/units.js)."""
    ctx = new_context(browser, viewport={"width": 1280, "height": 800})
    ha = ctx.new_page()
    admin = ctx.new_page()
    sign_in(admin, ADMIN)
    ha.evaluate(_HA_CALLS, {"url": HA_WS, "token": HA_TOKEN,
                            "calls": [{"domain": "demo", "service": "us_units"}]})
    admin.wait_for_timeout(3000)
    listed = eink(admin, out_dir, units="us")
    ctx.close()
    return listed


#: Calls to the demo house's Home Assistant that make the server push something
#: to the screens: what Home Assistant itself would do (demo/house.py `react`).
_HA_CALLS = """async ({url, token, calls}) => {
  const ws = new WebSocket(url);
  let id = 0;
  await new Promise((ok, bad) => {
    ws.onmessage = (m) => {
      const msg = JSON.parse(m.data);
      if (msg.type === 'auth_required') ws.send(JSON.stringify({type: 'auth', access_token: token}));
      else if (msg.type === 'auth_ok') {
        for (const c of calls) ws.send(JSON.stringify({id: ++id, type: 'call_service', ...c}));
        ok();
      } else if (msg.type === 'auth_invalid') bad(new Error('the mock refused its token'));
    };
    ws.onerror = () => bad(new Error('no mock Home Assistant at ' + url));
  });
  await new Promise((r) => setTimeout(r, 500));
  ws.close();
}"""

ALERT = {"domain": "script", "service": "house_alert"}


def take_the_door(screen) -> None:
    """The doorbell's ring is a call (backend intercom/calls.py `ring_door`):
    taken on the screen, as a person would, it stops ringing everywhere and is
    nobody's missed call; then its camera is closed."""
    screen.locator(".hd-intercom.is-door .hd-intercom__btn.is-answer").click(timeout=5000)
    screen.locator(".hd-intercom.is-door .hd-intercom__btn").first.click(timeout=5000)


#: name -> (the calls that raise it, the calls that clear it or what to do on
#: the screen to clear it, seconds to listen)
EVENTS = {
    "doorbell": (
        # Somebody presses the demo house's doorbell (demo/house.py): the server
        # finds the doorbell and its camera itself and rings the screens that
        # are awake (backend moments/doorbell.py); no automation raises anything.
        [{"domain": "demo", "service": "ring_doorbell"}],
        take_the_door,
        5,
    ),
    "timer": (
        [{"domain": "timer", "service": "start", "target": {"entity_id": "timer.oven"},
          "service_data": {"duration": "0:00:02"}}],
        [{"domain": "timer", "service": "cancel", "target": {"entity_id": "timer.oven"}}],
        8,
    ),
    "reminder": (
        [{**ALERT, "service_data": {
            "key": "reminder-dentist", "title": "Dentist (Sam) in 30 minutes",
            "message": "Main Street Clinic", "kind": "reminder", "severity": "info",
            "rooms": ["all"], "seconds": 1800}}],
        [{**ALERT, "service_data": {"key": "reminder-dentist", "clear": True}}],
        4,
    ),
}
NOTE = {"text": "Oven is preheating for the pizza", "rooms": ["kitchen"], "hours": 1}


def events(browser, rec: Recorder, tokens: dict[str, str]) -> dict[str, list]:
    """What the kitchen's screen is sent after each of EVENTS (and a note for
    the kitchen), each cleared again before the next."""
    token = tokens.get("kitchen")
    if not token:
        return {}
    ctx = new_context(browser, viewport={"width": 1280, "height": 800})
    screen = ctx.new_page()
    rec.attach(screen, "events")
    screen.goto(f"{BASE}/panel?token={token}")
    settle(screen, 4)
    ha = ctx.new_page()  # a blank page: the mock is another origin, no CSP here
    admin = ctx.new_page()
    csrf = sign_in(admin, ADMIN)
    out: dict[str, list] = {}

    def listen(name: str, start, stop, seconds: float) -> None:
        rec.tap = []
        try:
            start()
            # Waited out in Playwright, not time.sleep: the sync API hands the
            # page's socket frames over only while one of its calls runs.
            screen.wait_for_timeout(seconds * 1000)
        except Exception as error:  # noqa: BLE001 - an event missing is a demo still
            print(f"capture: event {name}: {error}")
        frames, rec.tap = rec.tap, None
        # Only what the house said, not the clock's and the states' chatter, nor
        # the screen's own state (a doorbell wakes a resting screen; whether it
        # rested when it rang is the timing of the server's screen tick).
        frames = [f for f in frames if f.get("type") not in ("state_changed", "states")
                  or name == "timer"]
        frames = [f for f in frames if f.get("type") not in ("screensaver", "screen_power")]
        if frames:
            out[name] = frames
        try:
            stop()
        except Exception as error:  # noqa: BLE001
            print(f"capture: clearing event {name}: {error}")
        screen.wait_for_timeout(2000)

    def call(calls):
        return lambda: ha.evaluate(_HA_CALLS, {"url": HA_WS, "token": HA_TOKEN, "calls": calls})

    for name, (raise_it, clear_it, seconds) in EVENTS.items():
        clear = (lambda do=clear_it: do(screen)) if callable(clear_it) else call(clear_it)
        listen(name, call(raise_it), clear, seconds)

    made: dict = {}

    def add_note() -> None:
        r = admin.request.post(f"{BASE}/api/tv-hub/notes", headers=csrf, data=NOTE)
        made.update(r.json() if r.ok else {})

    def drop_note() -> None:
        if made.get("id"):
            admin.request.delete(f"{BASE}/api/tv-hub/notes/{made['id']}", headers=csrf)

    listen("note", add_note, drop_note, 3)
    ctx.close()
    return out


#: How long a screen waits for the server to settle its screen state (three of
#: rules/screen.py's 5 s ticks, and the first heartbeat before them).
SCREEN_TICKS = 16.0


def demo_now() -> datetime:
    """The demo's time (demo/clock.py, which the server and the mock run on):
    HOMEFRAME_DEMO_NOW at HOMEFRAME_DEMO_NOW_SINCE, running on from there; the
    real time when it is not set. demo/clock.py's `moment`, again: this runs in
    the Playwright image, which has tools/demo and nothing else of the repo."""
    real = time.time()
    at = os.environ.get("HOMEFRAME_DEMO_NOW", "").strip()
    if not at:
        return datetime.fromtimestamp(real, timezone.utc)
    since = float(os.environ.get("HOMEFRAME_DEMO_NOW_SINCE") or real)
    return datetime.fromisoformat(at).astimezone(timezone.utc) + timedelta(seconds=real - since)


def new_context(browser, **options):
    """A browser context on the demo's clock, when one is set: its pages ask
    the server about the same day the server is having (a calendar's window)."""
    ctx = browser.new_context(**options)
    if os.environ.get("HOMEFRAME_DEMO_NOW", "").strip():
        ctx.clock.install(time=demo_now())  # starts there and runs on, timers and all
    return ctx


def main(out: Path, tokens: dict[str, str]) -> int:
    from playwright.sync_api import sync_playwright  # the capture's image has it, the tests do not

    rec = Recorder()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # The screens, each as its own device opens it (its token).
        for panel_id, token in tokens.items():
            ctx = new_context(browser, viewport={"width": 1280, "height": 800})
            page = ctx.new_page()
            rec.attach(page, panel_id)
            page.goto(f"{BASE}/panel?token={token}")
            settle(page, 4)
            # Its screen's state: a fresh page reports nobody has touched it
            # (idle_ms, runtime/boot-saver.js), and the server's next screen
            # tick (every 5 s, rules/screen.py) rests it: `screen_power`, then
            # `screensaver`. Whether that tick fell inside the 4 s above was
            # luck, and the drift check saw the two frames come and go
            # (2026-12-01); waited for, up to three ticks.
            if not rec.wait_for(page, panel_id, "screensaver", SCREEN_TICKS):
                print(f"capture: {panel_id}: no screen state from the server in {SCREEN_TICKS:g} s")
            ctx.close()

        # A family member's phone, signed in.
        ctx = new_context(browser, viewport={"width": 390, "height": 844}, is_mobile=True,
                          has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        rec.attach(page, "phone")
        sign_in(page, PHONE)
        page.goto(f"{BASE}/panel")
        settle(page, 4)
        for path in RUNTIME_GETS:
            rec.get(page, path)
        ctx.close()

        # The admin, signed in as the demo's admin, page by page.
        ctx = new_context(browser, viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        rec.attach(page, "admin")
        csrf = sign_in(page, ADMIN)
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
            rec.get(page, f"/api/themes/{theme['id']}")
        for board in boards:
            rec.get(page, f"/api/dashboards/{board['id']}")
        # Every GET the admin can make: the ones its sources name, and the ones
        # built from the house's own rooms, templates, screens and briefs.
        house = {
            "room": _ids(rec.get(page, "/api/rooms") or {}, "rooms"),
            "template": _ids(rec.get(page, "/api/window/templates") or {}, "templates"),
            "panel": list(tokens),
            "board": [str(b["id"]) for b in boards],
            "brief": _ids(rec.get(page, "/api/briefs") or {}, "briefs"),
            "rule": _ids(rec.get(page, "/api/rules") or {}, "rules"),
            "article": _ids(rec.get(page, "/api/help") or {}, "articles", "name"),
        }
        for template in [*admin_gets(ADMIN_SRC), *ADMIN_GETS]:
            for path in fill(template, house):
                if not SKIP_GETS.search(path) and request_key(path) not in rec.http:
                    rec.get(page, path)
        # The guided setup's every step, after the rest saw it finished.
        the_guide(page, rec, csrf)
        listed_eink = eink(page, out.parent / "eink")
        ctx.close()

        # Last: the house doing things, so nothing above sees them.
        happened = events(browser, rec, tokens)
        listed_eink += eink_us(browser, out.parent / "eink")
        browser.close()

    panels = {}
    for key, entry in rec.http.items():
        if key == "/api/panels":
            body = entry["body"]
            for p in body.get("panels", body) if isinstance(body, dict) else body:
                panels[p["id"]] = (p.get("board") or {}).get("board_id")
    http = drop_repeats(dict(sorted(rec.http.items())))
    capture = {
        "captured_at": demo_now().isoformat(),
        "about": "The demo house (demo/house.py) as the real server answered it; "
                 "made by tools/demo/capture.py. Made up: no real house, no secrets.",
        "panels": panels,
        "http": http,
        "sockets": dict(sorted(rec.sockets.items())),
        "pictures": sorted(rec.images),
        "eink": listed_eink,
        "events": happened,
    }
    out.write_text(json.dumps(capture, indent=1, sort_keys=False, ensure_ascii=False) + "\n")
    print(f"capture: {len(http)} answers ({len(rec.http) - len(http)} repeats dropped), "
          f"{len(rec.sockets)} sockets, {len(rec.images)} pictures, {len(listed_eink)} e-ink, "
          f"events: {', '.join(happened) or 'none'} -> {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())))
