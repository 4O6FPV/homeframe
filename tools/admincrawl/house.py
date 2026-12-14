"""The admin crawl's demo house, set up through the API like a person would.

`fresh`: an admin account only (Alex), nothing else: the first-run state.
`seeded`: Home Assistant (the mock), a Kitchen board, a morning brief for
Alex (shadow mode), and three screens:
  - Hall screen: a browser paired by code, drawing its board, no agent
    (the P0-1 case: it must read Working everywhere);
  - Kitchen screen: a Pi whose agent reports;
  - Office screen: added, never opened (Setting up), with the Kid profile.
A board template installed from a shared file ("Calm evenings") sits beside
the built-in ones under Design → Templates.
`standalone`: the fresh house answering "No" to Home Assistant
(docs/STANDALONE.md): a countdown, a household member and a list of its own.
Run between fresh and seeded (seeded's Home Assistant makes the house full).
`firstrun`: on its own server, an admin and Home Assistant only, connected to
the realistic house (mock_ha `build_house_state`, seven areas): the state a
newcomer is in on the guide's "What do you have?", their first screen and the
Rooms page with its starter boards (core/starter.py).
`rtl`: the seeded house switched to Arabic (Design → Look's language), so
the admin reads right to left; run after the seeded crawl, for `seeded-rtl`.
`heartbeat` keeps the two live ones checking in until killed.
Demo data only (ADMIN-UX-PLAN: no PII).
"""

from __future__ import annotations

import datetime

import json
import sys
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8080"
USER, PASSWORD = "alex", "demo-password-long-enough"
TOKENS = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/admincrawl-tokens.json")

KITCHEN_BOARD = {
    "id": "kitchen", "name": "Kitchen board", "profile_id": "pi-15in-1080p",
    "pages": [{
        "id": "home", "name": "Home", "layout": "grid", "grid_columns": 1, "grid_rows": 1,
        "widgets": [{"id": "window", "type": "window", "x": 0, "y": 0, "w": 1, "h": 1,
                     "config": {"job": "kitchen", "rest": "photo", "tiles": [
                         {"kind": "light", "label": "Kitchen lights", "entity": "light.kitchen_main",
                          "entities": ["light.kitchen_main", "light.kitchen_under_cabinet"]}]}}],
    }],
}


def session() -> httpx.Client:
    c = httpx.Client(base_url=BASE, timeout=20)
    for _ in range(120):
        try:
            if c.get("/healthz").status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    r = c.post("/api/setup/admin", json={"username": USER, "display_name": "Alex", "password": PASSWORD})
    if r.status_code != 200:
        r = c.post("/api/auth/login", json={"username": USER, "password": PASSWORD})
    r.raise_for_status()
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


def standalone() -> None:
    c = session()
    c.put("/api/standalone/mode", json={"mode": "standalone"}).raise_for_status()
    c.post("/api/standalone/countdowns", json={"title": "Sam's birthday", "date": "2019-06-14",
                                               "yearly": True, "show_days": 30}).raise_for_status()
    c.post("/api/standalone/lists", json={"name": "Camping trip", "kind": "todo"}).raise_for_status()
    c.post("/api/people", json={"name": "Robin"}).raise_for_status()


def seed() -> None:
    c = session()
    c.post("/api/setup/ha", json={"base_url": "http://127.0.0.1:8123", "token": "valid-long-lived-token"}).raise_for_status()
    c.put("/api/dashboards/kitchen", json=KITCHEN_BOARD).raise_for_status()
    c.post("/api/dashboards/kitchen/publish").raise_for_status()
    _install_shared_template(c)
    tokens = {}
    for pid, name in (("hall", "Hall screen"), ("kitchen", "Kitchen screen"), ("office", "Office screen")):
        made = c.post("/api/panels", json={"id": pid, "name": name, "dashboard_id": "kitchen"})
        made.raise_for_status()
        tokens[pid] = made.json()["token"]
    TOKENS.write_text(json.dumps(tokens))
    beat(tokens)
    # The fresh crawl ran on this server first, so its switches are a fresh
    # install's (only the core). An existing house is migrated with every
    # feature on (features/gates.py): the seeded crawl looks like one.
    for feature in c.get("/api/features").json()["features"]:
        if feature["tier"] != "core" and not feature["enabled"]:
            c.put(f"/api/features/{feature['id']}", json={"enabled": True}).raise_for_status()
    # A custom theme (Linen, customized), worn by the hall screen (§16.4).
    if c.get("/api/themes/linen-custom").status_code == 404:
        c.post("/api/themes/linen/fork", json={}).raise_for_status()
        c.put("/api/themes/assignments", json={"scope": "screen", "target": "hall", "theme": "linen-custom"}).raise_for_status()
    # A morning brief in shadow mode, with one start and a speaker (§16.1).
    if c.get("/api/briefs/alex-s-mornings").status_code == 404:
        brief = c.post("/api/briefs", json={"name": "Alex's mornings", "people": ["person.alex"]}).json()["brief"]
        brief["when"]["triggers"] = [{"kind": "first_motion", "entity": "binary_sensor.bedroom_motion", "to_states": ["on"]}]
        brief["when"]["never_when"] = [{"kind": "away"}]
        brief["speaks"]["on"] = True
        brief["where"].update({"speakers": True, "speaker_rooms": ["kitchen"], "default_room": "kitchen",
                               "speak_for": {"living_room": "kitchen"}})
        c.put(f"/api/briefs/{brief['id']}", json=brief).raise_for_status()
    _inbox(c)
    # Household records (#136): an appliance with a manual link, and one whose
    # warranty ends soon, so the page shows both kinds of row.
    if not c.get("/api/house-records").json()["appliances"]:
        soon = (datetime.date.today() + datetime.timedelta(days=20)).isoformat()
        for appliance in (
            {"name": "Dishwasher", "brand": "Acme", "model": "DW-100", "serial": "SN-0001",
             "purchased": "2025-01-10", "warranty_ends": "2030-01-10",
             "manual_url": "https://example.com/dw-100-manual.pdf"},
            {"name": "Furnace", "brand": "Acme", "model": "F-80", "warranty_ends": soon},
        ):
            c.post("/api/house-records", json=appliance).raise_for_status()
    # Who may do what (docs/PERMISSIONS.md): the office screen is a kid's, with
    # TV time after school, so the Permissions page has choices to show.
    permissions = c.get("/api/permissions").json()["config"]
    if not permissions["screens"]:
        permissions["screens"] = {"panel:office": {"profile": "kid"}}
        permissions["options"] = {"kid": {"media_hours": [{"start": "16:00", "end": "19:30"}]}}
        c.put("/api/permissions", json=permissions).raise_for_status()


def _flyer() -> bytes:
    """A made-up school flyer, as a phone's photo of one (JPEG)."""
    import io

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (900, 1200), "#fdf6e3")
    draw = ImageDraw.Draw(image)
    lines = ["MAPLE ELEMENTARY", "", "Spring Concert", "Thursday 6:30-7:45 PM, school gym", "",
             "Soccer practice every Tuesday at 5", "", "Return the signed field trip slip by Friday"]
    for i, text in enumerate(lines):
        draw.text((60, 80 + i * 90), text, fill="#222222", font_size=44 if i == 0 else 34)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def _inbox(c: httpx.Client) -> None:
    """The household inbox (#52): a school flyer read by a made-up AI server into
    proposals, then Home Assistant's AI Task (the mock's) set as the reader and a
    pasted email read by it. Each is read in the background: wait for both."""
    if c.get("/api/inbox").json()["items"]:
        return
    settings = {"provider": "openai", "openai_url": "http://127.0.0.1:8125/v1", "openai_model": "made-up"}
    c.put("/api/inbox-settings", json=settings).raise_for_status()
    c.post("/api/inbox/upload", data={"note": "From Jamie's backpack"},
           files={"file": ("flyer.jpg", _flyer(), "image/jpeg")}).raise_for_status()
    _read_all(c)
    c.put("/api/inbox-settings", json={"provider": "ha"}).raise_for_status()
    c.post("/api/inbox/text", json={"text": "Potluck on Friday. Everyone brings a dish, "
                                            "and someone please bring plates or cups."}).raise_for_status()
    _read_all(c)


def _read_all(c: httpx.Client) -> None:
    for _ in range(60):
        items = c.get("/api/inbox").json()["items"]
        if all(item["reading"]["state"] in ("read", "failed", "none") for item in items):
            return
        time.sleep(0.5)


#: A board somebody shared (homeframe-board/v1, backend packages/schema.py).
SHARED_BOARD = {
    "kind": "homeframe-board", "version": 1, "id": "calm-evenings", "name": "Calm evenings",
    "description": "Lights and music first; dark at rest, warm from when the house gets ready for bed.",
    "author": "A neighbour", "license": "CC0-1.0", "release": "1.2.0", "min_homeframe": "0.1.0",
    "device_classes": ["wall", "tablet"],
    "roles": {"lights": {"describe": "The room's lights", "optional": False},
              "speaker": {"describe": "The room's speaker", "optional": True}},
    "layout": {"tiles": [{"widget": "lights", "bind": "lights"}, {"widget": "speaker", "bind": "speaker"}],
               "scenes": ["relax", "read"], "settings": {"rest": "dark"}, "night_states": ["drowsy", "asleep"]},
    "previews": [],
}


def _install_shared_template(c: httpx.Client) -> None:
    if any(t["id"] == "calm-evenings" for t in c.get("/api/packages/templates").json()["templates"]):
        return
    staged = c.post("/api/packages/inspect", params={"name": "calm-evenings.homeframe"},
                    content=json.dumps(SHARED_BOARD).encode(),
                    headers={"Content-Type": "application/octet-stream"})
    staged.raise_for_status()
    c.post(f"/api/packages/staged/{staged.json()['token']}/install", json={}).raise_for_status()


#: What the Pis say they are (§16.3): the Updates table and the support
#: sentences have rows, one of them a Pi from before updates (reinstall).
KITCHEN_PI = {"agent_version": "0.3.9", "ota": True, "os_updates": 6, "hardware": {
    "model": "Raspberry Pi 5 Model B Rev 1.0", "memory_mb": 8048, "os_codename": "bookworm", "arch": "aarch64"}}
OFFICE_PI = {"agent_version": "0.3.2", "hardware": {
    "model": "Raspberry Pi 3 Model B Rev 1.2", "memory_mb": 906, "os_codename": "bookworm", "arch": "aarch64"}}


def rtl() -> None:
    """The house's language to Arabic, as Design → Look saves it: the whole
    appearance record back with only `locale` changed."""
    c = session()
    appearance = c.get("/api/appearance").json()
    appearance["locale"] = "ar"
    c.put("/api/appearance", json=appearance).raise_for_status()


def waiting() -> None:
    """A Pi showing its pairing code, for "Waiting to be set up" (lives 10 minutes)."""
    with httpx.Client(base_url=BASE, timeout=20) as dev:
        dev.post("/api/pair/start", json={"kind": "agent", "label": "Raspberry Pi 5 · hall-pi"})


def beat(tokens: dict[str, str]) -> None:
    with httpx.Client(base_url=BASE, timeout=20) as dev:
        dev.post("/api/panels/hall/heartbeat", json={"screen_state": "on"}, headers={"X-Panel-Token": tokens["hall"]})
        dev.post("/api/agent/report", json={"fps": 58, **KITCHEN_PI}, headers={"X-Panel-Token": tokens["kitchen"]})
        dev.post("/api/agent/report", json=OFFICE_PI, headers={"X-Panel-Token": tokens["office"]})
        dev.post("/api/panels/kitchen/heartbeat", json={"screen_state": "on"}, headers={"X-Panel-Token": tokens["kitchen"]})


def firstrun() -> None:
    c = session()
    c.post("/api/setup/ha", json={"base_url": "http://127.0.0.1:8124", "token": "valid-long-lived-token"}).raise_for_status()
    # The guide's place: past Home Assistant, rooms and people.
    c.put("/api/setup/progress", json={"current_step": "have", "steps": {"ha": "done", "rooms": "done", "people": "done"}}).raise_for_status()
    for _ in range(60):
        if len(c.get("/api/rooms").json()["rooms"]) >= 7:
            break
        time.sleep(0.5)


def firstrun_solo() -> None:
    """A newcomer with no Home Assistant (docs/STANDALONE.md): an admin, the
    guide at Home Assistant, nothing answered yet (the gates answer No)."""
    c = session()
    c.put("/api/setup/progress", json={"current_step": "ha", "steps": {"welcome": "done"}}).raise_for_status()


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "fresh":
        session()
    elif what == "standalone":
        standalone()
    elif what == "firstrun":
        firstrun()
    elif what == "firstrun-solo":
        firstrun_solo()
    elif what == "seeded":
        seed()
    elif what == "rtl":
        rtl()
    elif what == "heartbeat":
        beats = 0
        while True:
            try:
                if TOKENS.exists():
                    beat(json.loads(TOKENS.read_text()))
                    if beats % 30 == 0:  # every 7.5 minutes: a code lives 10
                        waiting()
                    beats += 1
            except httpx.HTTPError as error:  # a missed beat must not end the house
                print(f"house: heartbeat failed: {error}", file=sys.stderr, flush=True)
            time.sleep(15)
