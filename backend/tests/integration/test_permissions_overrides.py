"""One person's overrides, on every road (#150, docs/PERMISSIONS.md "One
person's overrides").

An admin allows or denies one person one kind of thing, over that person's
profile. The point is security, so each rule is asked the way a call arrives
(the person's own socket, the service funnel, the screens' routes), and the
negative ones first: nobody but an admin sets one, an override is never a
lock, the alarm, a garage door, a scene or a script, an allow never reaches a
door, and a deny wins over the profile, an allow and a live temporary grant.

No real lock, garage or alarm is touched: the house is the mock Home
Assistant (tests/doubles/mock_ha.py).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.conftest import AdminClient, without_session
from tests.integration import test_permissions_enforcement as enforcement
from tests.integration.test_permissions_enforcement import (
    _panel_headers,
    assign,
    ctx_of,
)
from tests.integration.test_permissions_grants import funnel, give, phone_calls

ha = enforcement.ha
house = enforcement.house

SAM = "person_sam"


def _put(admin: AdminClient, **body):
    current = admin.get("/api/permissions").json()["config"]
    return admin.put("/api/permissions", json={**current, **body})


# --- nothing changes until an admin adds one ------------------------------------


def test_an_install_with_no_overrides_is_as_it_was(house, ha) -> None:
    admin, _ = house
    page = admin.get("/api/permissions").json()
    assert page["config"]["overrides"] == {}
    assert page["override_capabilities"] == [
        "lights", "switches", "fans", "covers", "climate", "media", "lists", "calendars",
        "vacuums", "cameras", "music"]
    permissions = ctx_of(admin).permissions
    # Nobody is restricted, so no caller is even resolved (the free path).
    assert permissions.get().restricts_anything is False
    assert permissions.policies_for("user:sam") == []
    rows = {row["key"]: row for row in page["matrix"]["rows"]}
    assert rows["person:person_sam"]["overrides"] == {}
    assert all("override" not in cell for cell in rows["person:person_sam"]["cells"].values())
    # A record saved before overrides existed reads as having none.
    stored = {k: v for k, v in page["config"].items() if k != "overrides"}
    assert admin.put("/api/permissions", json=stored).status_code == 200
    assert admin.get("/api/permissions").json()["config"]["overrides"] == {}
    # Allow overrides alone restrict nobody either: an Adult has nothing to add to.
    assign(admin, overrides={SAM: {"lights": "allow", "cameras": "allow"}})
    assert permissions.get().restricts_anything is False
    assert permissions.policies_for("user:sam") == []
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "ok"


# --- who may set one, and what one may be ----------------------------------------


@pytest.mark.adversarial
def test_a_child_cannot_give_themselves_an_override(house, ha) -> None:
    admin, token = house
    assign(admin, people={SAM: {"profile": "kid"}}, options={"kid": {"kinds": ["lights"]}})
    wanted = {"overrides": {SAM: {"climate": "allow", "cameras": "allow"}}}
    with without_session(admin) as phone:
        assert phone.post("/api/auth/login", json={
            "username": "sam", "password": "a-long-enough-password"}).status_code == 200
        assert phone.put("/api/permissions", json=wanted).status_code in (401, 403)
        assert phone.post("/api/permissions/matrix", json=wanted).status_code in (401, 403)
        assert phone.get("/api/permissions").status_code in (401, 403)
    with without_session(admin) as anon:
        assert anon.put("/api/permissions", headers=_panel_headers(token),
                        json=wanted).status_code in (401, 403)
    assert admin.get("/api/permissions").json()["config"]["overrides"] == {}
    assert funnel(admin, "user:sam", "climate", "set_temperature",
                  "climate.hallway") == "ask_adult"


@pytest.mark.adversarial
@pytest.mark.parametrize("capability", [
    "locks", "alarm", "things", "scenes", "admin", "lock", "garage", "settings",
    "destructive", "sensitive", "lock.front_door",
])
def test_an_override_is_never_more_than_an_admin_could_grant(house, capability) -> None:
    """Refused when saved, not dropped: nobody believes Sam was given the door."""
    admin, _ = house
    refused = _put(admin, overrides={SAM: {capability: "allow"}})
    assert refused.status_code == 422, refused.text
    assert "never an override" in refused.json()["detail"]
    assert _put(admin, overrides={SAM: {"lights": "sometimes"}}).status_code == 422
    assert _put(admin, overrides={"Not A Person": {"lights": "allow"}}).status_code == 422
    assert admin.post("/api/permissions/matrix", json={
        "overrides": {SAM: {capability: "allow"}}}).status_code == 422
    assert admin.get("/api/permissions").json()["config"]["overrides"] == {}


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest", "simple"])
def test_every_allow_at_once_still_opens_no_door(house, ha, profile) -> None:
    admin, _ = house
    everything = {capability: "allow" for capability in
                  admin.get("/api/permissions").json()["override_capabilities"]}
    assign(admin, people={SAM: {"profile": profile}}, overrides={SAM: everything})
    for domain, service, entity in [
        ("lock", "unlock", "lock.front_door"),
        ("alarm_control_panel", "alarm_disarm", "alarm_control_panel.home"),
        ("cover", "open_cover", "cover.garage_door"),
        ("switch", "turn_on", "switch.garage_opener"),
        ("switch", "toggle", "switch.side_door_relay"),
        ("homeassistant", "toggle", "lock.front_door"),
        ("script", "turn_on", "script.open_garage"),
    ]:
        assert funnel(admin, "user:sam", domain, service, entity) != "ok", (domain, entity)
    if profile != "simple":
        assert funnel(admin, "user:sam", "scene", "turn_on", "scene.movie_night") != "ok"
    assert ha.service_calls == []
    row = next(r for r in admin.get("/api/permissions").json()["matrix"]["rows"]
               if r["key"] == "person:person_sam")
    assert row["cells"]["locks"]["level"] == "none"
    assert row["cells"]["alarm"]["level"] == "none"
    assert row["cells"]["admin"]["level"] == "none"


@pytest.mark.adversarial
def test_an_allow_stored_by_hand_for_a_door_is_not_read(house, ha) -> None:
    """The record edited on disk: it no longer validates, so it is salvaged.
    Every allow is dropped, every deny that still reads is kept."""
    admin, _ = house
    assign(admin, people={SAM: {"profile": "kid"}},
           overrides={SAM: {"fans": "deny"}})
    ctx = ctx_of(admin)
    permissions = ctx.permissions
    raw = permissions.get().model_dump(mode="json")
    raw["overrides"] = {SAM: {"locks": "allow", "things": "allow", "climate": "allow",
                              "fans": "deny"}}
    permissions._col.put("permissions", raw)  # noqa: SLF001 - the record, by hand
    permissions._cached = None  # noqa: SLF001
    assert permissions.get().overrides == {SAM: {"fans": "deny"}}
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "ask_adult"
    assert funnel(admin, "user:sam", "climate", "set_temperature",
                  "climate.hallway") == "ask_adult"
    assert funnel(admin, "user:sam", "fan", "turn_on", "fan.bedroom") == "ask_adult"
    assert ha.service_calls == []


# --- what one does ----------------------------------------------------------------


def test_an_allow_adds_one_kind_for_one_person_only(house, ha) -> None:
    admin, token = house
    assign(admin, people={SAM: {"profile": "kid"}}, options={"kid": {"kinds": ["lights"]}},
           screens={"panel:kitchen": {"profile": "kid"}})
    assert funnel(admin, "user:sam", "climate", "set_temperature",
                  "climate.hallway") == "ask_adult"
    page = assign(admin, overrides={SAM: {"climate": "allow"}})
    assert funnel(admin, "user:sam", "climate", "set_temperature", "climate.hallway") == "ok"
    # Only that kind, and only Sam: the Kid wall is not given it.
    assert funnel(admin, "user:sam", "fan", "turn_on", "fan.bedroom") == "ask_adult"
    assert funnel(admin, "panel:kitchen", "climate", "set_temperature",
                  "climate.hallway") == "ask_adult"
    row = next(r for r in page["matrix"]["rows"] if r["key"] == "person:person_sam")
    assert row["overrides"] == {"climate": "allow"}
    assert row["cells"]["climate"]["level"] == "all"
    assert row["cells"]["climate"]["override"] == "allow"
    assert "override" not in row["cells"]["lights"]
    wall = next(r for r in page["matrix"]["rows"] if r["key"] == "panel:kitchen")
    assert wall["cells"]["climate"]["level"] == "none"
    # Cleared: back to the profile from that moment.
    assign(admin, overrides={})
    assert funnel(admin, "user:sam", "climate", "set_temperature",
                  "climate.hallway") == "ask_adult"


def test_an_allow_of_the_cameras_reaches_the_route(house) -> None:
    admin, _ = house
    assign(admin, people={SAM: {"profile": "guest"}})

    def cameras() -> int:
        with without_session(admin) as phone:
            assert phone.post("/api/auth/login", json={
                "username": "sam", "password": "a-long-enough-password"}).status_code == 200
            return phone.get("/api/frigate/cameras").status_code

    assert cameras() == 403
    assign(admin, overrides={SAM: {"cameras": "allow"}})
    assert cameras() == 200
    assign(admin, overrides={SAM: {"cameras": "deny"}})
    assert cameras() == 403


@pytest.mark.adversarial
def test_a_deny_holds_an_adult_to_less_and_nothing_else(house, ha) -> None:
    admin, _ = house
    page = assign(admin, overrides={SAM: {"climate": "deny", "cameras": "deny"}})
    assert ctx_of(admin).permissions.get().restricts_anything is True
    assert funnel(admin, "user:sam", "climate", "set_temperature",
                  "climate.hallway") == "not_here"
    assert funnel(admin, "user:sam", "homeassistant", "turn_off",
                  "climate.hallway") == "not_here"
    # The rest of an Adult's house is as it was, the front door too.
    assert funnel(admin, "user:sam", "light", "turn_on", "light.kitchen_main") == "ok"
    assert funnel(admin, "user:sam", "lock", "unlock", "lock.front_door") == "ok"
    # Nobody else is touched: the wall and the admin have no policy at all.
    assert ctx_of(admin).permissions.policies_for("panel:kitchen") == []
    row = next(r for r in page["matrix"]["rows"] if r["key"] == "person:person_sam")
    assert row["profile"] == "adult"
    assert row["cells"]["climate"] == {"level": "none", "rooms": [], "things": [],
                                       "grants": [], "override": "deny"}
    assert row["cells"]["cameras"]["level"] == "none"
    assert row["cells"]["cameras"]["override"] == "deny"
    assert row["cells"]["lights"]["level"] == "all"
    assert row["cells"]["locks"]["level"] == "all"
    # A room or a device as the target could reach the heating: refused too.
    results = phone_calls(admin, [
        ("climate", "set_temperature", {"area_id": "hallway"}, {}),
        ("light", "turn_on", {"entity_id": "light.kitchen_main"}, {}),
    ])
    assert results[0]["code"] == "not_permitted"
    assert results[1]["success"] is True, results[1]
    refusals = [e for e in ctx_of(admin).audit.tail(200)
                if e["action"] == "permissions.refused"]
    assert refusals and refusals[0]["detail"]["why"] == "override"


@pytest.mark.adversarial
def test_deny_wins_over_the_profile_an_allow_and_a_live_grant(house, ha) -> None:
    admin, _ = house
    # The profile has lights; Sam is denied them.
    assign(admin, people={SAM: {"profile": "kid"}}, overrides={SAM: {"lights": "deny"}})
    assert funnel(admin, "user:sam", "light", "turn_on", "light.kitchen_main") == "ask_adult"
    # A temporary grant of the lights, and of that very lamp by name: still denied.
    assert give(admin, to="person:person_sam", capability="lights").status_code == 201
    assert give(admin, to="person:person_sam", capability="things",
                entities=["light.kitchen_main"]).status_code == 201
    assert funnel(admin, "user:sam", "light", "turn_on", "light.kitchen_main") == "ask_adult"
    assert funnel(admin, "user:sam", "homeassistant", "toggle",
                  "light.kitchen_main") == "ask_adult"
    row = next(r for r in admin.get("/api/permissions").json()["matrix"]["rows"]
               if r["key"] == "person:person_sam")
    assert row["cells"]["lights"]["level"] == "none"
    assert row["cells"]["lights"]["override"] == "deny"
    # Music allowed, TV and music denied: where the two meet, deny wins.
    assign(admin, overrides={SAM: {"music": "allow", "media": "deny"}})
    assert funnel(admin, "user:sam", "media_player", "media_play",
                  "media_player.living_room") == "ask_adult"
    assert ctx_of(admin).permissions.music_access("user:sam")["level"] == "none"
    with without_session(admin) as phone:
        assert phone.post("/api/auth/login", json={
            "username": "sam", "password": "a-long-enough-password"}).status_code == 200
        assert phone.post("/api/music/mode/transport",
                          json={"action": "play"}).status_code == 403
    row = next(r for r in admin.get("/api/permissions").json()["matrix"]["rows"]
               if r["key"] == "person:person_sam")
    assert row["cells"]["music"]["level"] == "none"
    assert row["cells"]["music"]["override"] == "deny"
    # The grant is live again the moment the deny is cleared.
    assign(admin, overrides={})
    assert funnel(admin, "user:sam", "light", "turn_on", "light.kitchen_main") == "ok"
    assert ha.service_calls and all(c.domain == "light" for c in ha.service_calls)


@pytest.mark.adversarial
def test_an_allow_never_loosens_a_restricted_screen_or_an_ended_stay(house, ha) -> None:
    admin, token = house
    yesterday = (datetime.now().astimezone() - timedelta(days=1)).date().isoformat()
    assign(admin, people={SAM: {"profile": "guest", "expires": yesterday}},
           screens={"panel:kitchen": {"profile": "guest"}},
           overrides={SAM: {"fans": "allow", "cameras": "allow", "music": "allow"}})
    # The stay has ended: an override gives an ended guest nothing.
    assert funnel(admin, "user:sam", "fan", "turn_on", "fan.bedroom") == "ended"
    # Sam's override is Sam's: whoever stands at the Guest wall has the wall's profile.
    assert funnel(admin, "panel:kitchen", "fan", "turn_on", "fan.bedroom") == "not_here"
    with without_session(admin) as anon:
        assert anon.get("/api/frigate/cameras",
                        headers=_panel_headers(token)).status_code == 403


def test_a_denied_person_known_by_voice_loses_it_there_too(house) -> None:
    admin, _ = house
    assign(admin, people={SAM: {"profile": "kid"}})
    permissions = ctx_of(admin).permissions
    assert "lights" in permissions.person_voice_policy(SAM, "kitchen").allow
    assign(admin, overrides={SAM: {"lights": "deny", "media": "deny", "climate": "allow"}})
    voice = permissions.person_voice_policy(SAM, "kitchen")
    assert "lights" not in voice.allow and "music" not in voice.allow
    # An allow adds nothing by voice, as a temporary grant adds nothing.
    assert "climate" not in voice.allow


def test_each_override_is_written_down_in_words(house) -> None:
    admin, _ = house
    assign(admin, overrides={SAM: {"climate": "deny", "lights": "allow"}})
    assign(admin, overrides={SAM: {"lights": "allow"}})
    trail = [e for e in ctx_of(admin).audit.tail(200) if e["action"] == "permissions.override"]
    assert [(e["detail"]["capability"], e["detail"]["effect"]) for e in reversed(trail)] == [
        ("climate", "deny"), ("lights", "allow"), ("climate", None)]
    sentences = [i["sentence"] for i in admin.get("/api/activity").json()["items"]]
    assert any("set an override: Sam may never change the heating and cooling" in s
               for s in sentences), sentences
    assert any("set an override: Sam may always switch the lights" in s for s in sentences)
    assert any("cleared an override: Sam goes by their profile" in s for s in sentences)


# --- a "Never" inside a scene or a script (#150) -----------------------------------


@pytest.mark.adversarial
def test_a_never_reaches_inside_a_scene_and_says_which_thing(house, ha, monkeypatch) -> None:
    from homeframe.permissions.scenes import SceneReach

    admin, _ = house
    permissions = ctx_of(admin).permissions
    guard = permissions.scenes
    # The mock Home Assistant has no script editor to read: what was read is set here.
    monkeypatch.setattr(guard, "schedule", lambda *a: None)
    assign(admin, overrides={SAM: {"media": "deny"}})
    # What Home Assistant's definitions say each one does (scenes.py `reach`).
    guard._reach = {  # noqa: SLF001
        "scene.movie_night": SceneReach("scene.movie_night", ok=True,
                                        entities=("light.kitchen_main",
                                                  "media_player.living_room")),
        "script.goodnight": SceneReach("script.goodnight", ok=True,
                                       entities=("light.kitchen_main", "lock.front_door")),
    }
    assert funnel(admin, "user:sam", "scene", "turn_on", "scene.movie_night") == "not_here"
    # One that stays clear of the TV runs; an Adult's lock inside it too.
    assert funnel(admin, "user:sam", "script", "turn_on", "script.goodnight") == "ok"
    # Nobody else is held: a wall runs the scene.
    assert funnel(admin, "panel:kitchen", "scene", "turn_on", "scene.movie_night") == "ok"
    # Said, and written down with the thing it reached.
    results = phone_calls(admin, [
        ("scene", "turn_on", {"entity_id": "scene.movie_night"}, {}),
    ])
    assert results[0]["code"] == "not_permitted"
    assert "Living Room" in str(results[0]), results[0]
    refused = next(e for e in permissions.refusals(50) if e["detail"].get("via"))
    assert refused["detail"]["touches"] == "media_player.living_room"
    assert "it uses “Living Room”, which they may never use" in refused["sentence"]


@pytest.mark.adversarial
def test_a_scene_homeframe_cant_read_is_refused_for_a_person_with_a_never(
        house, ha, monkeypatch) -> None:
    admin, _ = house
    guard = ctx_of(admin).permissions.scenes
    monkeypatch.setattr(guard, "schedule", lambda *a: None)
    assign(admin, overrides={SAM: {"lights": "deny"}})
    guard._reach = {}  # noqa: SLF001 - not read (or not readable)
    assert funnel(admin, "user:sam", "scene", "turn_on", "scene.movie_night") == "not_here"
    # Cleared, the scene runs again, and nothing is read for anybody.
    assign(admin, overrides={})
    assert funnel(admin, "user:sam", "scene", "turn_on", "scene.movie_night") == "ok"
