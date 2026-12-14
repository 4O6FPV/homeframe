"""Set up the demo house through the server's own API, the way a person would.

The demo's admin account, its Home Assistant (the mock in demo/house.py), a room
and a board for each of Home Assistant's areas, every feature switched on (but
the ones in LEFT_OFF), a
few screens, a morning brief, chores and a note. Then `beat` keeps the screens
checking in, so the admin shows them working.

Every step after the account and Home Assistant is best effort: a demo with one
missing extra is still a demo, so a failed step is logged and skipped.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import httpx

from demo.house import AREAS, DEMO_HA_TOKEN, DISHWASHER

log = logging.getLogger("homeframe.demo")

#: The demo's sign-in, shown on the sign-in page's hint and in docs/DEMO.md.
DEMO_USER = "demo"
DEMO_PASSWORD = "homeframe-demo"  # noqa: S105 - a public demo account, documented

#: (panel id, name, room): the screens the admin lists. `kind` says how each
#: checks in: "pi" reports as a Raspberry Pi agent, "browser" as a plain
#: browser, None never checks in (a screen added and not yet opened).
SCREENS = [
    ("kitchen", "Kitchen wall", "kitchen", "pi"),
    ("hall", "Hall tablet", "hall", "browser"),
    ("living-room", "Living room wall", "living_room", "pi"),
    ("office", "Office desk", "office", "browser"),
    ("bedroom", "Bedside", "bedroom", None),
]

PI_REPORT = {"agent_version": "", "ota": True, "os_updates": 0, "fps": 59, "hardware": {
    "model": "Raspberry Pi 5 Model B Rev 1.0", "memory_mb": 4048, "os_codename": "bookworm",
    "arch": "aarch64"}}


#: Each demo Pi's vitals for the Device health page (#123): one on Wi-Fi, one
#: on a cable with its card filling up, so the page and Diagnose have
#: something to say.
PI_VITALS = {
    "kitchen": {"wifi_rssi_dbm": -54, "network": "wifi", "temp_c": 52.4,
                "uptime_s": 4 * 86400 + 7200, "disk_free_mb": 21_250.0, "page_painting": True},
    "living-room": {"network": "ethernet", "temp_c": 61.8, "uptime_s": 26 * 3600,
                    "disk_free_mb": 760.0, "page_painting": True},
}


def demo_headers() -> dict[str, str]:
    """The seeder's pass through a read-only demo (core/demo.py), when there is one."""
    key = os.environ.get("HOMEFRAME_DEMO_SEED_KEY", "")
    return {"X-Homeframe-Demo-Key": key} if key else {}


def client(base: str) -> httpx.Client:
    """A client for `base`, once the server answers."""
    c = httpx.Client(base_url=base, timeout=30, headers=demo_headers())
    for _ in range(240):
        try:
            if c.get("/healthz").status_code == 200:
                return c
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"the server at {base} did not start")


def sign_in(c: httpx.Client) -> None:
    r = c.post("/api/setup/admin", json={"username": DEMO_USER, "display_name": "Demo",
                                         "password": DEMO_PASSWORD})
    if r.status_code != 200:
        r = c.post("/api/auth/login", json={"username": DEMO_USER, "password": DEMO_PASSWORD})
    r.raise_for_status()
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]


def step(name: str, fn: Callable[[], object]) -> bool:
    try:
        fn()
        return True
    except (httpx.HTTPError, KeyError, ValueError) as error:
        log.warning("demo: %s skipped: %s", name, error)
        return False


def seed(base: str, tokens_file: Path, ha_url: str = "http://127.0.0.1:8123") -> dict[str, str]:
    """Seed the house; returns the screens' tokens (also written to `tokens_file`)."""
    c = client(base)
    sign_in(c)
    c.post("/api/setup/ha", json={"base_url": ha_url, "token": DEMO_HA_TOKEN}).raise_for_status()
    step("rooms", lambda: _rooms(c))
    step("boards", lambda: c.post("/api/setup/starter-boards").raise_for_status())
    step("features", lambda: _features(c))
    step("people", lambda: _people(c))
    tokens: dict[str, str] = {}
    step("screens", lambda: tokens.update(_screens(c)))
    tokens_file.write_text(json.dumps(tokens))
    step("phone account", lambda: _phone(c))
    step("chores", lambda: _chores(c))
    step("morning brief", lambda: _brief(c))
    step("note", lambda: _note(c))
    step("bedside board", lambda: _bedside(c))
    step("commutes", lambda: _commutes(c))
    step("larger text", lambda: _text_size(c))
    step("countdowns", lambda: _countdowns(c))
    step("trash day", lambda: _trash_day(c))
    # Every kind of screen the README names (#pitch): a tablet that keeps its
    # kiosk app, a TV, an e-ink display, a guest's screen, and photos at rest.
    step("kiosk tablet", lambda: tokens.update(_kiosk_tablet(c)))
    step("tv", lambda: _tv(c, tokens_file))
    step("e-ink", lambda: _eink(c, tokens_file, base))
    step("guest", lambda: _guest(c))
    step("photos at rest", lambda: _photos(c))
    tokens_file.write_text(json.dumps(tokens))
    # A made-up month for Settings → System → Household report (the features
    # step switched it on, as it does every feature).
    step("household report", lambda: c.post(
        "/api/household-report/demo-sample").raise_for_status())
    step("setup finished", lambda: c.put("/api/setup/progress", json={
        "current_step": "done", "finished": True}).raise_for_status())
    beat(base, tokens)
    step("e-ink check-in", lambda: beat_extras(base, tokens_file))
    return tokens


def _rooms(c: httpx.Client) -> None:
    for _ in range(120):
        if c.get("/api/setup/rooms").json().get("registry_synced"):
            break
        time.sleep(0.5)
    c.put("/api/setup/rooms", json={"areas": [area for area, _, _ in AREAS]}).raise_for_status()


#: Features the demo leaves as a new house has them: off. Custom tiles (#269)
#: are a beta that runs other people's code and stays off in Safari and in the
#: apps' web views, so a demo with them on would show a house nobody gets by
#: default; Features shows them off with their "switch on" button, as a new
#: house does (docs/CUSTOM-TILES.md, "Testing a tile", switches them on).
LEFT_OFF = frozenset({"custom_tiles"})


def _features(c: httpx.Client) -> None:
    for feature in c.get("/api/features").json()["features"]:
        if not feature["enabled"] and feature["id"] not in LEFT_OFF:
            # A feature whose dependency the demo house lacks (Frigate, Plex…)
            # may refuse; the rest still turn on.
            c.put(f"/api/features/{feature['id']}", json={"enabled": True})


def _people(c: httpx.Client) -> None:
    for person in c.get("/api/people").json()["people"]:
        if person.get("entity_id") == "person.jamie":
            c.patch(f"/api/people/{person['id']}",
                    json={"kid": True, "entity_id": "person.jamie"}).raise_for_status()


def _screens(c: httpx.Client) -> dict[str, str]:
    tokens = {}
    for panel_id, name, room, _kind in SCREENS:
        made = c.post("/api/panels", json={"id": panel_id, "name": name, "room_id": room})
        made.raise_for_status()
        tokens[panel_id] = made.json()["token"]
    return tokens


#: A family member's phone account: signed in on a phone, /panel shows their board.
PHONE_USER = "sam"


def _phone(c: httpx.Client) -> None:
    c.post("/api/users", json={"id": PHONE_USER, "name": "Sam", "password": DEMO_PASSWORD,
                               "person_entity_id": "person.sam",
                               "dashboard_id": "livingroom-window"}).raise_for_status()


def _chores(c: httpx.Client) -> None:
    people = {p.get("name"): p["id"] for p in c.get("/api/people").json()["people"]}
    kid = people.get("Jamie")
    if not kid:
        raise KeyError("Jamie")
    sam, alex = people.get("Sam"), people.get("Alex")
    # The cat is one of the household (#145): feeding her is a chore of hers,
    # and the chart says who fed her and when.
    # She eats twice a day (#157): her fed mark starts again at each meal.
    c.put("/api/chores/setup/pets/mochi", json={
        "id": "mochi", "name": "Mochi", "species": "cat",
        "meals": ["07:00", "18:00"]}).raise_for_status()
    for chore in (
        {"id": "feed-the-cat", "name": "Feed the cat", "assignee": kid, "points": 2,
         "window": {"start": "07:00", "end": "08:00"}, "pet": "mochi", "feeds": True},
        # Made by the dishwasher, not the calendar: whoever's turn it is.
        {"id": "empty-the-dishwasher", "name": "Empty the dishwasher", "assignee": kid,
         "rotation": [p for p in (kid, alex) if p], "points": 2,
         "trigger": {"entity_id": DISHWASHER, "to": ["clean"]}},
        # Sam is out: this one is up for grabs for whoever is at home.
        *([{"id": "water-the-plants", "name": "Water the plants", "assignee": sam, "points": 2,
            "window": {"end": "10:00"}}] if sam else []),
        # Goes round by the day (#136). It would be Sam's turn; Sam is out, so
        # it passes to the next person and Sam keeps their place.
        *([{"id": "set-the-table", "name": "Set the table", "assignee": kid, "points": 1,
            "rotation": [sam, kid, alex], "rotate": "daily", "skip_away": True,
            "window": {"start": "17:00", "end": "18:30"}}] if sam and alex else []),
        {"id": "homework", "name": "Homework", "assignee": kid, "points": 3,
         "window": {"start": "16:00", "end": "18:00"}},
        {"id": "tidy-room", "name": "Tidy your room", "assignee": kid, "points": 2,
         "schedule": {"kind": "weekly", "days": [5]}},
    ):
        c.put(f"/api/chores/setup/chores/{chore['id']}", json=chore).raise_for_status()
    c.put("/api/chores/setup/routines/bedtime", json={
        "id": "bedtime", "name": "Bedtime", "person": kid, "points": 1,
        "steps": ["Brush teeth", "Pajamas on", "Pick a book"],
        "window": {"start": "19:00", "end": "20:00"}}).raise_for_status()
    c.put("/api/chores/setup/rewards/movie-pick", json={
        "id": "movie-pick", "name": "Pick Friday's movie", "cost": 10}).raise_for_status()
    # Jamie is saving for the movie pick (#136): the chart draws how far along.
    c.put(f"/api/chores/goals/{kid}", json={"reward": "movie-pick"}).raise_for_status()
    # Four days in a row so far, with a bonus to look forward to at seven.
    # Streaks are off until a house turns them on; the demo family did.
    c.put("/api/chores/setup/options", json={
        "streaks": True, "streak_bonuses": [{"days": 7, "points": 5}]}).raise_for_status()
    c.put(f"/api/chores/streaks/{kid}", json={"days": 4}).raise_for_status()
    # An allowance wallet (#136): record keeping only. Five dollars on
    # Saturdays when half the chores were done, ten cents a point, and some
    # birthday money already in it. The demo's walls show it.
    c.put(f"/api/chores/setup/wallets/{kid}", json={
        "person": kid, "point_value": 10, "allowance": 500, "every": "weekly", "day": 5,
        "needs_share": 50}).raise_for_status()
    c.post(f"/api/chores/wallets/{kid}/adjust", json={
        "amount": 1250, "note": "Birthday money"}).raise_for_status()
    c.put("/api/chores/setup/options", json={"wallets_on_walls": True}).raise_for_status()
    # Everything done unlocks screen time, until eight.
    c.put("/api/chores/setup/unlocks/screen-time", json={
        "id": "screen-time", "person": kid, "entity_id": "input_boolean.screen_time",
        "off_at": "20:00"}).raise_for_status()


def _brief(c: httpx.Client) -> None:
    if c.get("/api/briefs/alex-s-mornings").status_code != 404:
        return
    made = c.post("/api/briefs", json={"name": "Alex's mornings", "people": ["person.alex"]})
    made.raise_for_status()
    brief = made.json()["brief"]
    brief["when"]["triggers"] = [{"kind": "first_motion", "entity": "binary_sensor.kitchen_motion",
                                  "to_states": ["on"]}]
    c.put(f"/api/briefs/{brief['id']}", json=brief).raise_for_status()


def _note(c: httpx.Client) -> None:
    made = c.post("/api/integration/tokens", json={"name": "Demo notes"})
    made.raise_for_status()
    token = made.json()["token"]
    with httpx.Client(base_url=str(c.base_url), timeout=20, headers=demo_headers()) as ha:
        ha.post("/api/integration/v1/note", headers={"Authorization": f"Bearer {token}"},
                json={"text": "Swimming bag is by the door", "hours": 24 * 30}).raise_for_status()


def _bedside(c: httpx.Client) -> None:
    """The bedroom's board made from the bedside template (core/board_templates.py),
    so the Bedside screen is the night face: the time, the next alarm, the lights."""
    c.put("/api/window/rooms/bedroom", json={"template": "bedside", "assign": True}
          ).raise_for_status()


#: Alex's drive times, read by their morning brief (sensors in demo/house.py).
COMMUTES = [
    {"name": "Office", "sensor": "sensor.alex_travel_time_office", "keywords": ["work"]},
    {"name": "Studio", "sensor": "sensor.alex_travel_time_studio", "keywords": ["pottery"]},
]


def _commutes(c: httpx.Client) -> None:
    for person in c.get("/api/people").json()["people"]:
        if person.get("entity_id") == "person.alex":
            brief = {"travel_time": None, "sleep_duration": None, "everywhere": False,
                     **(person.get("brief") or {}), "commutes": COMMUTES}
            c.patch(f"/api/people/{person['id']}",
                    json={"brief": brief, "entity_id": "person.alex"}).raise_for_status()
            return
    raise KeyError("person.alex")


def _text_size(c: httpx.Client) -> None:
    """The hall tablet on the largest text step (models/text_size.py)."""
    c.patch("/api/panels/hall", json={"text_size": "larger"}).raise_for_status()


def _countdowns(c: httpx.Client, today: date | None = None) -> None:
    """Two dates the family counts down to (standalone/countdowns), relative to
    today so they always show."""
    today = today or date.today()
    have = {item.get("title") for item in c.get("/api/standalone").json().get("countdowns", [])}
    for title, days, emoji, yearly in (
        ("Jamie's birthday", 12, "\N{BIRTHDAY CAKE}", True),
        ("Beach trip", 23, "\N{WATER WAVE}", False),
    ):
        if title in have:
            continue
        c.post("/api/standalone/countdowns", json={
            "title": title, "date": (today + timedelta(days=days)).isoformat(),
            "yearly": yearly, "show_days": 30, "emoji": emoji}).raise_for_status()


def _trash_day(c: httpx.Client, today: date | None = None) -> None:
    """Trash day (standalone/trash, #157) is today, with recycling every other
    week from this one, so the demo's glance always says it."""
    today = today or date.today()
    c.put("/api/standalone/trash", json={
        "weekday": today.weekday(), "recycling": "alternate",
        "recycling_starts": today.isoformat()}).raise_for_status()


#: The tablet that already ran Fully Kiosk (demo/kiosk.py plays its remote admin).
KIOSK = ("den-tablet", "Den tablet", "office")
#: The living room's Android TV, and what its app says when it checks in.
TV = ("living-room", "living_room", "Living room TV")
TV_HELLO = {"type": "hello", "version": "0.16.5", "model": "Android TV", "android": "14",
            "home_visible": True, "awake": True, "ha_connected": True, "wifi_rssi_dbm": -58,
            "network": "wifi", "uptime_s": 3 * 86400}
EINK_NAME = "Hall e-ink"


def extras_file(tokens_file: Path) -> Path:
    """The TV's token and the e-ink display's key, beside the screens' tokens."""
    return tokens_file.with_name("demo-extras.json")


def _extras(tokens_file: Path, **more: str) -> None:
    path = extras_file(tokens_file)
    have = json.loads(path.read_text()) if path.is_file() else {}
    path.write_text(json.dumps({**have, **more}))


def _kiosk_tablet(c: httpx.Client) -> dict[str, str]:
    from demo import kiosk

    panel_id, name, room = KIOSK
    made = c.post("/api/panels/fully", json={
        "id": panel_id, "name": name, "host": f"{kiosk.HOST}:{kiosk.PORT}",
        "password": kiosk.PASSWORD, "room_id": room})
    made.raise_for_status()
    return {panel_id: made.json()["token"]}


def _tv(c: httpx.Client, tokens_file: Path) -> None:
    tv_id, room, name = TV
    made = c.post("/api/tv-hub/tvs", json={"id": tv_id, "room": room, "name": name})
    if made.status_code >= 400:
        log.warning("demo: tv refused: %s", made.text[:300])
    made.raise_for_status()
    _extras(tokens_file, tv_id=tv_id, tv_token=made.json()["token"])


def _eink(c: httpx.Client, tokens_file: Path, base: str) -> None:
    made = c.post("/api/eink/esphome", json={
        "name": EINK_NAME, "model": "waveshare_75_esp32", "server": base, "room_id": "hall"})
    made.raise_for_status()
    body = made.json()
    _extras(tokens_file, eink_id=body["display"]["id"], eink_key=body["key"])


def _guest(c: httpx.Client, today: date | None = None) -> None:
    """Grandma Rose is staying for a week: a Guest, whose stay ends by itself
    (docs/PERMISSIONS.md), and the guest Wi-Fi a Guest screen shows as a code."""
    today = today or date.today()
    made = c.post("/api/people", json={"name": "Grandma Rose"})
    made.raise_for_status()
    person = made.json().get("id") or made.json().get("person", {}).get("id")
    config = c.get("/api/permissions").json()["config"]
    config.setdefault("people", {})[person] = {
        "profile": "guest", "expires": (today + timedelta(days=7)).isoformat()}
    c.put("/api/permissions", json=config).raise_for_status()
    c.put("/api/moments/wifi", json={
        "ssid": "Rivera-Guest", "password": "welcome-home", "security": "WPA"}).raise_for_status()


def _photos(c: httpx.Client) -> None:
    """A resting screen is a photo frame: the pictures the server ships
    (pictures/samples, painted landscapes), and Jamie's drawings among them
    (#240): an album of uploads marked as a child's drawings, so each is shown
    whole, over its own blurred colors, and says it is Jamie's."""
    album = _drawings_album(c)
    c.put("/api/screensavers/default", json={
        "name": "Default", "albums": ["bundled", album], "style": "frame",
        "start_after_minutes": 5, "interval_seconds": 20}).raise_for_status()


def _drawings_album(c: httpx.Client) -> str:
    from demo.drawings import drawings

    made = c.post("/api/tv-hub/albums", json={"name": "Jamie's drawings", "kind": "upload"})
    made.raise_for_status()
    album = str(made.json()["id"])
    c.post(f"/api/tv-hub/albums/{album}/images", files=[
        ("files", (name, data, "image/png")) for name, data in drawings()]).raise_for_status()
    c.put(f"/api/tv-hub/albums/{album}/drawings", json={"by": "Jamie"}).raise_for_status()
    return album


def beat_extras(base: str, tokens_file: Path) -> None:
    """The e-ink display asks for its next picture, as a real one does."""
    path = extras_file(tokens_file)
    if not path.is_file():
        return
    extras = json.loads(path.read_text())
    if extras.get("eink_id"):
        with httpx.Client(base_url=base, timeout=20, headers=demo_headers()) as dev:
            dev.get(f"/api/eink/device/{extras['eink_id']}/next", headers={
                "X-Homeframe-Key": extras["eink_key"], "X-Battery-Voltage": "4.1", "X-Rssi": "-61"})


def _agent_version() -> str:
    """The agent this server ships, so the demo's Pis read as up to date."""
    try:
        from homeframe.api.agent import shipped_agent_version
    except ImportError:
        return "0.0.0"
    return shipped_agent_version() or "0.0.0"


def pi_boards(base: str) -> dict[str, str]:
    """The board each demo Pi shows, for the stand-in kiosk browser (demo/run.py)."""
    c = client(base)
    sign_in(c)
    out = c.get("/api/panels").json()
    panels = out.get("panels", out) if isinstance(out, dict) else out
    pis = {panel_id for panel_id, _n, _r, kind in SCREENS if kind == "pi"}
    return {p["id"]: (p.get("board") or {}).get("board_id") for p in panels
            if p["id"] in pis and (p.get("board") or {}).get("board_id")}


def beat(base: str, tokens: dict[str, str]) -> None:
    """One check-in from every live demo screen."""
    report = {**PI_REPORT, "agent_version": _agent_version()}
    with httpx.Client(base_url=base, timeout=20, headers=demo_headers()) as dev:
        for panel_id, _name, _room, kind in SCREENS:
            token = tokens.get(panel_id)
            if not token or kind is None:
                continue
            headers = {"X-Panel-Token": token, **demo_headers()}
            if kind == "pi":
                dev.post("/api/agent/report", json={**report, **PI_VITALS.get(panel_id, {})},
                         headers=headers)
            dev.post(f"/api/panels/{panel_id}/heartbeat", json={"screen_state": "on"},
                     headers=headers)
