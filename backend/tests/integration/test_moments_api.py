"""Signature moments end to end (#142, moments/, docs/MOMENTS.md).

The doorbell: the demo house's Home Assistant (demo/house.py) on the mock,
connected for real; nobody writes an automation. The server finds the doorbell
and the camera beside it, and a press rings the kitchen's screen as a call from
the door with the camera (#135) and reaches a phone of somebody out, while the
bedroom asleep stays quiet and keeps the missed ring.

Dinner's ready: tapped on the kitchen's screen, each person at home is told in
the room they are in, nobody in the kitchen itself, and Got it clears it.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from homeframe.intercom.calls import intercom_of
from homeframe.messages import world
from homeframe.messages.service import MessageService, messages_of
from homeframe.models.panel import Room
from homeframe.moments.doorbell import doorbell_of
from homeframe.tv import pubsub
from homeframe.where.model import Placement
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.doubles.mock_ha import VALID_TOKEN, threaded_mock_ha

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from demo import house as demo_house  # noqa: E402


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.fixture(autouse=True)
def quiet_tvs(monkeypatch):
    async def broadcast(message, rooms=None):
        return []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)


def _wall(admin: AdminClient, app, panel_id: str, room: str) -> tuple[list[dict], str]:
    if not admin.get("/api/dashboards").json()["dashboards"]:
        admin.put("/api/dashboards/kitchen-window", json=window_board("kitchen-window"))
        admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    created = admin.post("/api/panels", json={
        "id": panel_id, "name": panel_id.replace("-", " ").title(), "room_id": room,
        "dashboard_id": "kitchen-window",
    })
    assert created.status_code == 201, created.text
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    seen: list[dict] = []
    app.state.ctx.directives.subscribe(panel_id, seen.append, kind="browser")
    return seen, token


def _until(check, seconds: float = 8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("it did not happen in time")


def _door_call(seen: list[dict]) -> dict | None:
    """The doorbell's ring as this screen was last told of it (an intercom call)."""
    for directive in reversed(seen):
        if directive.get("type") == "intercom" and directive["call"].get("mode") == "doorbell":
            return directive["call"]
    return None


# --- the doorbell, on the demo house -------------------------------------------------


def test_the_demo_houses_doorbell_rings_where_people_are_awake(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    ctx = app.state.ctx
    # The bedroom is asleep (sleep/: its bed sensors); the kitchen is not.
    monkeypatch.setattr(world, "room_asleep", lambda _ctx, room: room == "bedroom")
    intercom = intercom_of(ctx)
    monkeypatch.setattr(intercom, "_room_asleep", lambda room: room == "bedroom")
    with threaded_mock_ha(state=demo_house.build_demo_state()) as runner:
        mock = runner.mock
        mock.on_service_call = demo_house.react(mock)
        connected = admin_client.post(
            "/api/setup/ha", json={"base_url": mock.http_url, "token": VALID_TOKEN})
        assert connected.status_code == 200, connected.text
        moment = doorbell_of(ctx)
        moment.house_says_within = 0
        moment.house_late_within = 0

        # Found on its own: the doorbell, and the camera in the hall beside it.
        bells = _until(lambda: moment.bells)
        assert [(b.entity_id, b.camera) for b in bells.values()] == [
            ("event.front_door_doorbell", "front_door")]
        status = admin_client.get("/api/moments").json()
        assert status["doorbells"][0]["says"] == "Someone is at the front door"
        assert status["settings"]["doorbell"] is True
        assert status["doorbell_left_to_house"] is False

        kitchen, _ = _wall(admin_client, app, "kitchen-wall", "kitchen")
        bedroom, _ = _wall(admin_client, app, "bedroom-tab", "bedroom")
        # Sam is out (the demo house says so) with a phone signed in as Sam.
        created = admin_client.post("/api/users", json={
            "id": "sam", "name": "Sam", "password": "a-viewer-password-that-is-long",
            "person_entity_id": "person.sam"})
        assert created.status_code == 201, created.text
        _until(lambda: ctx.states.get("person.sam"))

        # Somebody presses the doorbell.
        runner.call(demo_house.ring_doorbell(mock))

        call = _until(lambda: _door_call(kitchen))
        assert (call["state"], call["role"]) == ("ringing", "callee")
        assert call["door"] == {"place": "the front door", "camera": "front_door", "who": None,
                                "by": None, "test": False, "silent": False, "rings": 1}
        assert call["peer"]["kind"] == "doorbell"
        # Not the bedroom: it is asleep, and keeps the ring for the morning.
        assert _door_call(bedroom) is None
        [missed] = intercom.missed(intercom.screen_end(ctx.panels.get("bedroom-tab")))
        assert (missed["why"], missed["from"]["kind"]) == ("quiet", "doorbell")
        # The phones are sent after the screens: waited for.
        phone = _until(lambda: [m for m in messages_of(ctx).history() if m["to"] == "person.sam"])
        assert phone[0]["deliver"] == "phone"
        assert phone[0]["text"] == "Someone is at the front door."

        # Taken on the kitchen's screen: it has the door, and nobody missed it.
        kitchen_end = intercom.screen_end(ctx.panels.get("kitchen-wall"))
        took = intercom.answer(call["id"], kitchen_end)
        assert (took["state"], took["reason"]) == ("ended", "answered")
        assert _door_call(kitchen)["reason"] == "answered"
        assert intercom.missed(kitchen_end) == []


# --- dinner's ready -------------------------------------------------------------------


@pytest.fixture
def house(admin_client: AdminClient, app, monkeypatch):
    ctx = app.state.ctx
    for room_id, name in (("kitchen", "Kitchen"), ("office", "Office"), ("den", "Den")):
        ctx.panels.save_room(Room(id=room_id, name=name))
    family = [("person.alex", "Alex"), ("person.jamie", "Jamie"), ("person.sam", "Sam"),
              ("person.robin", "Robin")]
    monkeypatch.setattr(MessageService, "people", lambda self: family)
    where = {"person.alex": "kitchen", "person.sam": "office", "person.jamie": "den",
             "person.robin": "away"}
    monkeypatch.setattr(ctx.where, "placement", lambda entity: Placement(room=where[entity]))
    home = {"person.robin": False}
    monkeypatch.setattr(world, "_home", lambda _ctx, entity: home.get(entity, True))
    kitchen, kitchen_token = _wall(admin_client, app, "kitchen-wall", "kitchen")
    office, _ = _wall(admin_client, app, "office-tab", "office")
    den, _ = _wall(admin_client, app, "den-tab", "den")
    return {"ctx": ctx, "kitchen": kitchen, "office": office, "den": den,
            "kitchen_token": kitchen_token}


def _pushed(seen: list[dict]) -> list[dict]:
    lists = [d["messages"] for d in seen if d.get("type") == "messages"]
    return lists[-1] if lists else []


def test_dinners_ready_reaches_each_person_where_they_are(admin_client, house) -> None:
    called = admin_client.post("/api/moments/dinner",
                               headers={"X-Panel-Token": house["kitchen_token"]})
    assert called.status_code == 200, called.text
    body = called.json()
    # Alex is in the kitchen already; Robin is out.
    assert body["ok"] is True and body["said"] == "Told Jamie and Sam."
    [to_sam] = _pushed(house["office"])
    [to_jamie] = _pushed(house["den"])
    assert to_sam["text"] == "Dinner's ready." and to_sam["from"] == "Kitchen"
    assert to_jamie["for"] == "Jamie"
    assert _pushed(house["kitchen"]) == []
    # Seen by Sam: gone from Sam's room, still on Jamie's.
    messages_of(house["ctx"]).tick()
    office_token = admin_client.post("/api/panels/office-tab/token").json()["token"]
    seen = admin_client.post(f"/api/messages/{to_sam['id']}/seen",
                             headers={"X-Panel-Token": office_token})
    assert seen.status_code == 200, seen.text
    assert _pushed(house["office"]) == []
    assert [m["id"] for m in _pushed(house["den"])] == [to_jamie["id"]]
    # It does not wait for breakfast: an hour, then it goes.
    message = next(m for m in messages_of(house["ctx"]).history() if m["id"] == to_jamie["id"])
    assert message["expires_at"] - message["sent_at"] == pytest.approx(3600)


def test_dinners_ready_can_be_switched_off_and_needs_someone_to_tell(admin_client, house):
    settings = admin_client.get("/api/moments").json()["settings"]
    assert settings["dinner"] is True
    off = admin_client.put("/api/moments/settings", json={**settings, "dinner": False})
    assert off.status_code == 200, off.text
    called = admin_client.post("/api/moments/dinner",
                               headers={"X-Panel-Token": house["kitchen_token"]}).json()
    assert called == {"ok": False, "said": "Dinner's ready is switched off.", "to": [],
                      "ids": [], "why": "off"}
    with without_session(admin_client) as raw:
        assert raw.post("/api/moments/dinner").status_code in (401, 403)
    on = admin_client.put("/api/moments/settings",
                          json={**settings, "dinner_text": "  Dinner   is on the table "})
    assert on.json()["settings"]["dinner_text"] == "Dinner is on the table"


# --- a Guest screen, the guests' Wi-Fi, taking things back ------------------------------


def _assign(client: AdminClient, **body) -> None:
    current = client.get("/api/permissions").json()["config"]
    response = client.put("/api/permissions", json={**current, **body})
    assert response.status_code == 200, response.text


def test_a_guest_screen_gets_the_doorbells_words_without_the_camera(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    from homeframe.moments.doorbell import Doorbell

    ctx = app.state.ctx
    for room_id, name in (("kitchen", "Kitchen"), ("guest_room", "Guest room")):
        ctx.panels.save_room(Room(id=room_id, name=name))
    monkeypatch.setattr(world, "household", lambda _ctx: [])
    kitchen, _ = _wall(admin_client, app, "kitchen-wall", "kitchen")
    guest, _ = _wall(admin_client, app, "guest-tab", "guest_room")
    _assign(admin_client, screens={"panel:guest-tab": {"profile": "guest"}})
    doorbell_of(ctx).ring(
        Doorbell("event.front_door_doorbell", "Front Door Doorbell", "hall", "front_door"))
    assert _until(lambda: _door_call(kitchen))["door"]["camera"] == "front_door"
    words = _until(lambda: _door_call(guest))
    assert words["state"] == "ringing" and words["door"]["camera"] == ""
    # A Guest may take the door; the kitchen stops ringing and says who has it.
    intercom = intercom_of(ctx)
    took = intercom.answer(words["id"], intercom.screen_end(ctx.panels.get("guest-tab")))
    assert took["reason"] == "answered"
    ended = _door_call(kitchen)
    assert (ended["state"], ended["reason"]) == ("ended", "answered_elsewhere")
    assert ended["door"]["by"] == "Guest room"


def test_try_it_rings_one_screen_silently_as_a_test_with_no_doorbell(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    ctx = app.state.ctx
    for room_id, name in (("kitchen", "Kitchen"), ("office", "Office")):
        ctx.panels.save_room(Room(id=room_id, name=name))
    monkeypatch.setattr(world, "household", lambda _ctx: [])
    kitchen, _ = _wall(admin_client, app, "kitchen-wall", "kitchen")
    office, _ = _wall(admin_client, app, "office-tab", "office")
    assert {s["id"] for s in admin_client.get("/api/moments").json()["screens"]} == {
        "kitchen-wall", "office-tab"}
    assert admin_client.post("/api/moments/doorbell/test",
                             json={"screen": "nowhere"}).status_code == 404
    done = admin_client.post("/api/moments/doorbell/test",
                             json={"silent": True, "screen": "kitchen-wall"})
    assert done.status_code == 200, done.text
    # No doorbell and no camera in this house: the words alone.
    assert done.json()["rang"] == 1 and done.json()["camera"] is None
    call = _until(lambda: _door_call(kitchen))
    assert (call["door"]["test"], call["door"]["silent"], call["door"]["camera"]) == (
        True, True, "")
    assert _door_call(office) is None
    # Nobody answers: a test is never a missed call.
    intercom = intercom_of(ctx)
    intercom._end(intercom._calls[call["id"]], "no_answer")  # noqa: SLF001
    assert intercom.missed(intercom.screen_end(ctx.panels.get("kitchen-wall"))) == []
    # Admin only.
    with without_session(admin_client) as anonymous:
        assert anonymous.post("/api/moments/doorbell/test").status_code in (401, 403)


def test_a_guest_screen_may_not_call_the_household_to_dinner(admin_client, house) -> None:
    _assign(admin_client, screens={"panel:kitchen-wall": {"profile": "guest"}})
    called = admin_client.post("/api/moments/dinner",
                               headers={"X-Panel-Token": house["kitchen_token"]}).json()
    assert called["ok"] is False and called["why"] == "profile"
    assert _pushed(house["office"]) == []


def test_the_guests_wifi_card_reaches_guest_screens_only(admin_client, app) -> None:
    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="guest_room", name="Guest room"))
    ctx.panels.save_room(Room(id="kitchen", name="Kitchen"))
    _, guest_token = _wall(admin_client, app, "guest-tab", "guest_room")
    _, kitchen_token = _wall(admin_client, app, "kitchen-wall", "kitchen")
    short = admin_client.put("/api/moments/wifi", json={"ssid": "Guest", "password": "short"})
    assert short.status_code == 422
    saved = admin_client.put("/api/moments/wifi",
                             json={"ssid": "Guest", "password": "welcome-in", "security": "WPA"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["wifi"] == {"ssid": "Guest", "security": "WPA", "has_password": True}
    assert "welcome-in" not in saved.text
    assert ctx.secrets.get("wifi_password") == "welcome-in"
    # Not a Guest screen yet: no card.
    assert admin_client.get("/api/moments/wifi",
                            headers={"X-Panel-Token": guest_token}).status_code == 404
    _assign(admin_client, screens={"panel:guest-tab": {"profile": "guest"}})
    card = admin_client.get("/api/moments/wifi", headers={"X-Panel-Token": guest_token})
    assert card.status_code == 200, card.text
    assert card.json()["wifi"] == {"ssid": "Guest", "password": "welcome-in", "security": "WPA",
                                   "qr": "WIFI:T:WPA;S:Guest;P:welcome-in;;"}
    assert admin_client.get("/api/moments/wifi",
                            headers={"X-Panel-Token": kitchen_token}).status_code == 404
    # Switched off, or forgotten: no card.
    settings = admin_client.get("/api/moments").json()["settings"]
    admin_client.put("/api/moments/settings", json={**settings, "guest_wifi": False})
    assert admin_client.get("/api/moments/wifi",
                            headers={"X-Panel-Token": guest_token}).status_code == 404
    forgot = admin_client.put("/api/moments/wifi", json={"ssid": ""})
    assert forgot.json()["wifi"] is None and ctx.secrets.get("wifi_password") is None


def test_what_was_left_to_the_house_is_taken_back(admin_client, app) -> None:
    from homeframe.moments import settings as moment_settings

    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="hall", name="Hall"))
    moment_settings.note_house_rings_doorbell(ctx, 1000.0)
    moment_settings.note_lights_left_to_house(ctx, "hall", 1000.0)
    status = admin_client.get("/api/moments").json()
    assert status["doorbell_left_to_house"] is True
    assert status["lights_left_to_house"] == [{"room": "hall", "name": "Hall"}]
    back = admin_client.post("/api/moments/doorbell/take-back").json()
    assert back["doorbell_left_to_house"] is False
    assert back["lights_left_to_house"] == [{"room": "hall", "name": "Hall"}]
    back = admin_client.post("/api/moments/lights/hall/take-back").json()
    assert back["lights_left_to_house"] == []


def test_try_the_speaker_says_one_line_through_a_fake_and_is_the_admins_alone(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    """#261. Nothing real is spoken to: the moment's own way out is replaced."""
    from homeframe.moments.doorbell import SPEAKER_TEST_WORDS, doorbell_of

    tried: list[tuple] = []
    answers = [None, "no_tts", "failed"]

    async def try_speaker(speaker, tts="", words=SPEAKER_TEST_WORDS):
        tried.append((speaker, tts, words))
        return answers.pop(0)

    monkeypatch.setattr(doorbell_of(app.state.ctx), "try_speaker", try_speaker)
    said = admin_client.post("/api/moments/doorbell/speaker-test",
                             json={"speaker": " assist_satellite.porch "})
    assert said.status_code == 200
    assert said.json() == {"ok": True, "code": None, "said": SPEAKER_TEST_WORDS}
    no_tts = admin_client.post(
        "/api/moments/doorbell/speaker-test",
        json={"speaker": "media_player.porch", "tts": "tts.piper", "words": "  Testing   here "})
    assert no_tts.json() == {"ok": False, "code": "no_tts", "said": "Testing here"}
    assert admin_client.post("/api/moments/doorbell/speaker-test",
                             json={"speaker": "media_player.porch"}).json()["code"] == "failed"
    assert tried == [("assist_satellite.porch", "", SPEAKER_TEST_WORDS),
                     ("media_player.porch", "tts.piper", "Testing here"),
                     ("media_player.porch", "", SPEAKER_TEST_WORDS)]
    # Only a speaker, only a text-to-speech entity, only a short line.
    for wrong in ({"speaker": "light.porch"}, {"speaker": "not an entity"}, {},
                  {"speaker": "media_player.porch", "tts": "media_player.den"},
                  {"speaker": "media_player.porch", "words": "x" * 81}):
        assert admin_client.post(
            "/api/moments/doorbell/speaker-test", json=wrong).status_code == 422, wrong
    assert len(tried) == 3
    with without_session(admin_client) as anonymous:
        assert anonymous.post("/api/moments/doorbell/speaker-test",
                              json={"speaker": "media_player.porch"}).status_code in (401, 403)
