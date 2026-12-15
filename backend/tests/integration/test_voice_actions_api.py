"""Household actions by voice over the integration's API (#131, voice/actions.py).

A made-up house: a kitchen wall, a playroom tablet (a Kid or Guest screen when
a test says so), a living room TV and an empty hall. Pinned: a camera, the
calendar, the photos and the brief on the screens the words name (a screen, a
room, "the TV", or the room it was said in), an item on a Homeframe list and
any other list handed back, today's calendar for a room or a person, the
spoken answers, and a Kid or Guest screen's voice held to its own room.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from homeframe.automation import targets
from homeframe.brief.service import BriefService
from homeframe.messages.service import MessageService
from homeframe.models.panel import Room
from homeframe.tv import pubsub
from homeframe.voice.actions import clock, events_speech
from tests.conftest import AdminClient, without_session
from tests.doubles.boards import window_board
from tests.integration.test_messages_api import _wall
from tests.integration.test_scoped_voice_api import ANDROID, assign

PEOPLE = [("person.alex", "Alex"), ("person.sam", "Sam")]
TV = {"id": "lounge-tv", "name": "Living Room", "room": "living_room", "state": "{}"}
KID = {"esphome": "homeframe-playroom"}


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


class House:
    def __init__(self) -> None:
        self.bearer: dict[str, str] = {}
        self.kitchen: list[dict] = []
        self.playroom: list[dict] = []
        self.tv: list[tuple[dict, list[str] | None]] = []


@pytest.fixture
def house(app, admin_client: AdminClient, monkeypatch) -> House:
    ctx = app.state.ctx
    out = House()
    for room_id, name in (("kitchen", "Kitchen"), ("playroom", "Playroom"),
                          ("living_room", "Living Room"), ("hall", "Hall")):
        ctx.panels.save_room(Room(id=room_id, name=name))
    monkeypatch.setattr(MessageService, "people", lambda self: list(PEOPLE))
    monkeypatch.setattr(ctx.where, "room_of", lambda _entity: "kitchen")
    monkeypatch.setattr(targets, "tv_rows", lambda: [dict(TV)])

    async def broadcast(message, rooms=None):
        out.tv.append((message, rooms))
        return [TV["id"]] if not rooms or TV["id"] in rooms or TV["room"] in rooms else []

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    out.kitchen, _token = _wall(admin_client, app, "kitchen-wall", "kitchen")
    # The kitchen's board shows the house's weather and calendar (no Home
    # Assistant here to fall back to its first weather or calendar entity).
    publish_board(admin_client, {"weather": "weather.home", "calendars": ["calendar.house"]})
    assert admin_client.post("/api/panels", json={"id": "playroom", "name": "Playroom"}
                             ).status_code == 201
    token = admin_client.post("/api/panels/playroom/token").json()["token"]
    with without_session(admin_client) as anon:
        assert anon.post("/api/agent/report", json=ANDROID,
                         headers={"X-Panel-Token": token}).status_code == 200
    panel = ctx.panels.get("playroom")
    ctx.panels.save(panel.model_copy(update={"room_id": "playroom"}))
    ctx.directives.subscribe("playroom", out.playroom.append, kind="browser")
    made = admin_client.post("/api/integration/tokens", json={"name": "Home Assistant"})
    out.bearer = {"Authorization": f"Bearer {made.json()['token']}"}
    return out


def publish_board(admin: AdminClient, config: dict) -> None:
    """The kitchen wall's board again, its window face set up with `config`."""
    saved = admin.put("/api/dashboards/kitchen-window",
                      json=window_board("kitchen-window", config=config))
    assert saved.status_code in (200, 201), saved.text
    published = admin.post("/api/dashboards/kitchen-window/publish", params={"force": True})
    assert published.status_code == 200, published.text


def ask(admin: AdminClient, house: House, action: str, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/integration/v1/voice/action", headers=house.bearer,
                             json={"action": action, **body})
    assert response.status_code == 200, response.text
    return response.json()


def cameras(seen: list[dict]) -> list[str]:
    return [d["widget"]["config"]["camera"] for d in seen
            if d.get("type") == "popup_widget" and d["widget"].get("type") == "camera"]


def trail(app, action: str) -> list[dict]:
    return [e for e in app.state.ctx.audit.tail(200) if e["action"] == action]


def test_it_needs_the_integrations_token(admin_client, house) -> None:
    with without_session(admin_client) as anon:
        response = anon.post("/api/integration/v1/voice/action",
                             json={"action": "whats_on"})
    assert response.status_code == 401
    with without_session(admin_client) as anon:
        response = anon.post("/api/integration/v1/voice/action", headers=house.bearer,
                             json={"action": "unlock_the_door"})
    assert response.status_code == 422


# --- a camera -----------------------------------------------------------------


def test_a_camera_on_a_rooms_screen(app, admin_client, house) -> None:
    answer = ask(admin_client, house, "show_camera", camera="front_door",
                 screen="the kitchen screen", area="living_room")
    assert answer["ok"] is True
    assert answer["speech"] == "Okay, the front door camera is on the kitchen screen."
    assert cameras(house.kitchen) == ["front_door"] and house.tv == []
    assert cameras(house.playroom) == []
    # The automation layer's own action, in the trail as every other way in.
    [entry] = trail(app, "automation.show_camera")
    assert entry["target"] == "front_door" and entry["detail"]["via"] == "integration"


def test_a_camera_on_the_tv_and_on_a_screen_by_name(admin_client, house) -> None:
    answer = ask(admin_client, house, "show_camera", camera="front_door", screen="tv",
                 area="kitchen")
    # No TV in the kitchen: the house's only one.
    assert answer["ok"] is True and answer["speech"].endswith("is on the TV.")
    message, sent_to = house.tv[-1]
    assert message["action"] == "show_camera" and message["data"]["camera"] == "front_door"
    assert sent_to == ["lounge-tv"] and cameras(house.kitchen) == []

    answer = ask(admin_client, house, "show_camera", camera="Front Door camera",
                 screen="living room TV")
    assert answer["speech"] == "Okay, the front door camera is on the living room TV."
    assert house.tv[-1][1] == ["lounge-tv"]

    answer = ask(admin_client, house, "show_camera", camera="front_door", screen="Kitchen Wall")
    assert answer["speech"] == "Okay, the front door camera is on Kitchen Wall."
    assert cameras(house.kitchen) == ["front_door"]


def test_no_screen_said_is_the_room_it_was_said_in(admin_client, house) -> None:
    answer = ask(admin_client, house, "show_camera", camera="front_door", area="kitchen")
    assert answer["speech"] == "Okay, the front door camera is on the kitchen screen."
    assert cameras(house.kitchen) == ["front_door"] and house.tv == []
    assert ask(admin_client, house, "show_camera", camera="front_door") == {
        "handled": True, "ok": False, "speech": "Which screen?"}


def test_a_room_means_every_screen_in_it_and_everywhere_means_all(admin_client, house) -> None:
    answer = ask(admin_client, house, "show_camera", camera="front_door", screen="living room")
    assert answer["speech"] == "Okay, the front door camera is on the living room TV."
    answer = ask(admin_client, house, "show_camera", camera="front_door", screen="everywhere")
    assert answer["speech"] == "Okay, the front door camera is on every screen."
    assert cameras(house.kitchen) == ["front_door"] and cameras(house.playroom) == ["front_door"]


def test_what_cannot_be_found_is_said_plainly(app, admin_client, house) -> None:
    assert ask(admin_client, house, "show_camera", camera="front_door", screen="the garage"
               )["speech"] == "I couldn't find a screen called garage."
    assert ask(admin_client, house, "show_camera", camera="front_door", screen="hall"
               )["speech"] == "There's no screen in the hall."
    assert ask(admin_client, house, "show_camera", camera="front_door", screen="kitchen tv"
               )["speech"] == "There's no TV in the kitchen."
    assert ask(admin_client, house, "show_camera", screen="kitchen")["speech"] == "Which camera?"
    assert cameras(house.kitchen) == [] and house.tv == []


def test_a_camera_by_what_the_household_calls_it(app, admin_client, house) -> None:
    app.state.ctx.frigate_config.set_camera_names({"front_porch": "Front door"})
    answer = ask(admin_client, house, "show_camera", camera="the front door", screen="kitchen")
    assert answer["ok"] is True and answer["camera"] == "front_porch"
    assert cameras(house.kitchen) == ["front_porch"]
    answer = ask(admin_client, house, "show_camera", camera="pool", screen="kitchen")
    assert answer == {"handled": True, "ok": False,
                      "speech": "I couldn't find a camera called pool."}


# --- the calendar, the photos, the brief --------------------------------------------


def test_the_calendar_opens_on_a_wall_and_is_audited(app, admin_client, house) -> None:
    answer = ask(admin_client, house, "show", what="calendar", screen="kitchen screen")
    assert answer["ok"] is True
    assert answer["speech"] == "Okay, the calendar is on the kitchen screen."
    assert {"type": "open", "path": "calendar"} in house.kitchen
    [entry] = trail(app, "voice.show")
    assert entry["target"] == "calendar" and entry["detail"]["screens"] == ["kitchen-wall"]


def test_the_brief_and_the_photos_on_a_tv(admin_client, house) -> None:
    # No wall in the living room: its TV is "the living room screen".
    answer = ask(admin_client, house, "show", what="brief", screen="living room screen")
    assert answer["speech"] == "Okay, the morning brief is on the living room TV."
    assert house.tv[-1][0]["action"] == "show_morning"
    answer = ask(admin_client, house, "show", what="photos", screen="the tv", area="living_room")
    assert answer["speech"] == "Okay, the photos are on the living room TV."
    assert house.tv[-1][0]["action"] == "start_screensaver"


def test_what_a_screen_cannot_show_is_said(app, admin_client, house) -> None:
    assert ask(admin_client, house, "show", what="brief", screen="kitchen")["speech"] == (
        "The kitchen screen can't show the morning brief.")
    assert ask(admin_client, house, "show", what="shopping", screen="tv")["speech"] == (
        "The TV can't show the shopping list.")
    assert trail(app, "voice.show") == [] and house.tv == []
    with without_session(admin_client) as anon:
        response = anon.post("/api/integration/v1/voice/action", headers=house.bearer,
                             json={"action": "show", "what": "recipes", "screen": "tv"})
    assert response.status_code == 422


# --- a wall screen's own sheets, and "close that" (#241) ------------------------


@pytest.mark.parametrize(("what", "speech"), [
    ("weather", "Okay, the weather is on the kitchen screen."),
    ("shopping", "Okay, the shopping list is on the kitchen screen."),
])
def test_the_weather_and_the_shopping_list_open_on_the_wall_that_heard(
        app, admin_client, house, what, speech) -> None:
    assert ask(admin_client, house, "add_to_list", item="milk")["ok"] is True
    # Nothing but "show the weather", said in the kitchen.
    answer = ask(admin_client, house, "show", what=what, area="kitchen")
    assert answer["ok"] is True and answer["speech"] == speech
    assert house.kitchen[-1] == {"type": "open", "path": what}
    assert house.tv == [] and house.playroom == []
    [entry] = trail(app, "voice.show")
    assert entry["target"] == what and entry["detail"]["screens"] == ["kitchen-wall"]


def test_a_rooms_wall_takes_the_weather_and_its_tv_is_left_alone(
        app, admin_client, house, monkeypatch) -> None:
    monkeypatch.setattr(targets, "tv_rows", lambda: [{**TV, "room": "kitchen"}])
    answer = ask(admin_client, house, "show", what="weather", screen="kitchen")
    assert answer["speech"] == "Okay, the weather is on the kitchen screen."
    assert {"type": "open", "path": "weather"} in house.kitchen and house.tv == []
    # Named, the TV still shows its own.
    answer = ask(admin_client, house, "show", what="weather", screen="kitchen tv")
    assert answer["ok"] is True and house.tv[-1][0]["action"] == "show_weather"


# --- said to no screen, and nothing to show (#241) --------------------------------


def test_said_to_no_room_is_the_speakers_room_else_the_main_screen(
        app, admin_client, house) -> None:
    # A satellite in no room, but Home Assistant knows who spoke: their room.
    answer = ask(admin_client, house, "show", what="weather", person="person.sam")
    assert answer["ok"] is True
    assert answer["speech"] == "Okay, the weather is on the kitchen screen."
    assert house.kitchen[-1] == {"type": "open", "path": "weather"}
    # Nobody known, two screens: which one is asked.
    assert ask(admin_client, house, "show", what="weather")["speech"] == "Which screen?"
    # The house's only wall screen is its main screen.
    assert admin_client.delete("/api/panels/playroom").status_code in (200, 204)
    answer = ask(admin_client, house, "show", what="calendar")
    assert answer["ok"] is True and answer["speech"] == "Okay, the calendar is on Kitchen Wall."
    answer = ask(admin_client, house, "show_camera", camera="front_door")
    assert answer["ok"] is True and cameras(house.kitchen) == ["front_door"]
    assert house.tv == []


def test_a_camera_said_in_a_room_pops_on_its_wall_and_leaves_its_tv(
        admin_client, house, monkeypatch) -> None:
    monkeypatch.setattr(targets, "tv_rows", lambda: [{**TV, "room": "kitchen"}])
    answer = ask(admin_client, house, "show_camera", camera="front_door", area="kitchen")
    assert answer["speech"] == "Okay, the front door camera is on the kitchen screen."
    assert cameras(house.kitchen) == ["front_door"] and house.tv == []
    # Named, the TV takes it.
    assert ask(admin_client, house, "show_camera", camera="front_door", screen="kitchen tv",
               area="kitchen")["ok"] is True
    assert house.tv[-1][0]["action"] == "show_camera"


# --- a room's main screen (#241) ------------------------------------------------


def main_screen(admin: AdminClient, room: str, screen: str | None):
    return admin.put(f"/api/rooms/{room}", json={
        "id": room, "name": room.title(), "occupancy_sources": [], "main_screen": screen})


def test_a_rooms_main_screen_takes_what_is_said_there(app, admin_client, house) -> None:
    tablet, _token = _wall(admin_client, app, "kitchen-tablet", "kitchen")
    # No main screen: every screen in the room, as before.
    answer = ask(admin_client, house, "show", what="weather", area="kitchen")
    assert sorted(answer["screens"]) == ["kitchen-tablet", "kitchen-wall"]
    # The admin picks from the room's own screens; anything else is refused.
    listed = next(r for r in admin_client.get("/api/rooms").json()["rooms"]
                  if r["id"] == "kitchen")
    assert sorted(s["id"] for s in listed["screens"]) == ["kitchen-tablet", "kitchen-wall"]
    assert main_screen(admin_client, "kitchen", "playroom").status_code == 422
    saved = main_screen(admin_client, "kitchen", "kitchen-tablet")
    assert saved.status_code == 200, saved.text
    assert saved.json()["main_screen"] == "kitchen-tablet" and saved.json()["screens"]
    house.kitchen.clear()
    answer = ask(admin_client, house, "show", what="weather", area="kitchen")
    assert answer["screens"] == ["kitchen-tablet"]
    assert answer["speech"] == "Okay, the weather is on Kitchen Tablet."
    assert {"type": "open", "path": "weather"} in tablet and house.kitchen == []
    # Said to no room by someone in the kitchen: the same.
    assert ask(admin_client, house, "show", what="calendar", person="person.sam"
               )["screens"] == ["kitchen-tablet"]
    # The room named still means every screen in it; a rename keeps the pick.
    assert len(ask(admin_client, house, "show", what="weather", screen="kitchen")["screens"]) == 2
    assert admin_client.put("/api/rooms/kitchen", json={
        "id": "kitchen", "name": "Kitchen", "occupancy_sources": []}).json()[
        "main_screen"] == "kitchen-tablet"
    # Gone from the room, it is every screen again.
    assert admin_client.delete("/api/panels/kitchen-tablet").status_code in (200, 204)
    answer = ask(admin_client, house, "show", what="weather", area="kitchen")
    assert answer["screens"] == ["kitchen-wall"]


def test_a_tv_as_main_screen_takes_views_but_a_camera_still_pops_on_the_wall(
        admin_client, house, monkeypatch) -> None:
    monkeypatch.setattr(targets, "tv_rows", lambda: [{**TV, "room": "kitchen"}])
    assert main_screen(admin_client, "kitchen", "tv:lounge-tv").status_code == 200
    answer = ask(admin_client, house, "show", what="weather", area="kitchen")
    assert answer["ok"] is True and answer["screens"] == ["tv:lounge-tv"]
    assert house.tv[-1][0]["action"] == "show_weather"
    answer = ask(admin_client, house, "show_camera", camera="front_door", area="kitchen")
    assert answer["speech"] == "Okay, the front door camera is on the kitchen screen."
    assert cameras(house.kitchen) == ["front_door"]
    assert all(m["action"] != "show_camera" for m, _rooms in house.tv)
    # Cleared: every screen in the room again.
    assert main_screen(admin_client, "kitchen", None).json()["main_screen"] is None


def test_the_screen_or_the_tv_said_in_a_room_is_its_main_one_of_that_kind(
        app, admin_client, house, monkeypatch) -> None:
    _wall(admin_client, app, "kitchen-tablet", "kitchen")
    other = {**TV, "id": "den-tv", "name": "Kitchen Corner"}
    monkeypatch.setattr(targets, "tv_rows",
                        lambda: [{**TV, "room": "kitchen"}, {**other, "room": "kitchen"}])

    async def broadcast(message, rooms=None):
        house.tv.append((message, rooms))
        return [r for r in rooms or [] if r in ("lounge-tv", "den-tv")]

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    # No main screen: "the screen" is every wall and tablet, "the TV" every TV.
    assert sorted(ask(admin_client, house, "show", what="weather", screen="the screen",
                      area="kitchen")["screens"]) == ["kitchen-tablet", "kitchen-wall"]
    assert sorted(ask(admin_client, house, "show", what="weather", screen="the TV",
                      area="kitchen")["screens"]) == ["tv:den-tv", "tv:lounge-tv"]
    # A tablet as the main screen: "the screen" is it; "the TV" is still every TV.
    assert main_screen(admin_client, "kitchen", "kitchen-tablet").status_code == 200
    assert ask(admin_client, house, "show", what="weather", screen="the screen",
               area="kitchen")["screens"] == ["kitchen-tablet"]
    assert sorted(ask(admin_client, house, "show", what="weather", screen="the TV",
                      area="kitchen")["screens"]) == ["tv:den-tv", "tv:lounge-tv"]
    # A TV as the main screen: "the TV" is it; "the screen" is every wall and tablet again.
    assert main_screen(admin_client, "kitchen", "tv:den-tv").status_code == 200
    assert ask(admin_client, house, "show", what="weather", screen="the TV",
               area="kitchen")["screens"] == ["tv:den-tv"]
    assert sorted(ask(admin_client, house, "show", what="weather", screen="the screen",
                      area="kitchen")["screens"]) == ["kitchen-tablet", "kitchen-wall"]
    # The room named is still every screen in it.
    assert len(ask(admin_client, house, "show", what="weather",
                   screen="the kitchen TV")["screens"]) == 2


def test_an_empty_shopping_list_is_said_and_nothing_opens(admin_client, house) -> None:
    answer = ask(admin_client, house, "show", what="shopping", area="kitchen")
    assert answer == {"handled": True, "ok": False, "speech": "The shopping list is empty."}
    assert {"type": "open", "path": "shopping"} not in house.kitchen


@pytest.mark.parametrize(("config", "what", "speech"), [
    ({"weather": "weather.home", "menu_hide": ["shopping"]}, "shopping",
     "The shopping list is turned off on the kitchen screen."),
    ({"calendars": ["calendar.house"]}, "weather",
     "The weather isn't set up on the kitchen screen."),
    ({"weather": "weather.home"}, "calendar",
     "The calendar isn't set up on the kitchen screen."),
])
def test_a_sheet_the_screen_has_nothing_for_is_said(
        app, admin_client, house, config, what, speech) -> None:
    assert ask(admin_client, house, "add_to_list", item="milk")["ok"] is True
    publish_board(admin_client, config)
    answer = ask(admin_client, house, "show", what=what, area="kitchen")
    assert answer == {"handled": True, "ok": False, "speech": speech}
    assert not [d for d in house.kitchen if d.get("type") == "open"]
    assert trail(app, "voice.show") == []


def test_a_wall_without_the_weather_leaves_it_to_the_rooms_tv(
        admin_client, house, monkeypatch) -> None:
    monkeypatch.setattr(targets, "tv_rows", lambda: [{**TV, "room": "kitchen"}])
    publish_board(admin_client, {})
    answer = ask(admin_client, house, "show", what="weather", area="kitchen")
    assert answer["ok"] is True and house.tv[-1][0]["action"] == "show_weather"
    assert {"type": "open", "path": "weather"} not in house.kitchen


def test_a_tv_that_is_off_is_said_so(admin_client, house, monkeypatch) -> None:
    from homeframe.tv import screen_watch

    monkeypatch.setitem(screen_watch.current, TV["id"], False)
    assert ask(admin_client, house, "show", what="weather", screen="living room tv"
               )["speech"] == "The living room TV is off."
    assert ask(admin_client, house, "show_camera", camera="front_door", screen="living room"
               )["speech"] == "The living room TV is off."
    assert house.tv == []
    # Not known (None) is not off: it is sent.
    monkeypatch.setitem(screen_watch.current, TV["id"], None)
    assert ask(admin_client, house, "show", what="weather", screen="living room tv")["ok"]


def test_a_tv_with_the_pages_opens_its_calendar_and_its_lists(
        app, admin_client, house, monkeypatch) -> None:
    """A TV app that has the calendar and lists pages (#241) opens them; the
    answer is the calendar, not today's."""
    paged = {**TV, "state": '{"pages": ["calendar", "lists"]}'}
    monkeypatch.setattr(targets, "tv_rows", lambda: [dict(paged)])
    answer = ask(admin_client, house, "show", what="calendar", screen="living room tv")
    assert answer["speech"] == "Okay, the calendar is on the living room TV."
    assert house.tv[-1][0]["action"] == "show_calendar"
    # An empty shopping list is said, and nothing is sent.
    count = len(house.tv)
    assert ask(admin_client, house, "show", what="shopping", screen="living room tv"
               )["speech"] == "The shopping list is empty."
    assert len(house.tv) == count
    assert ask(admin_client, house, "add_to_list", item="milk")["ok"] is True
    answer = ask(admin_client, house, "show", what="shopping", screen="living room tv")
    assert answer["speech"] == "Okay, the shopping list is on the living room TV."
    message, sent_to = house.tv[-1]
    assert message["action"] == "show_lists" and message["data"] == {"list": "shopping"}
    assert sent_to == ["lounge-tv"]


def test_close_that_closes_the_sheet_on_the_wall_and_is_calm_with_nothing_open(
        app, admin_client, house) -> None:
    assert ask(admin_client, house, "show", what="calendar", area="kitchen")["ok"]
    answer = ask(admin_client, house, "clear", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Okay, the kitchen screen is clear."
    assert house.kitchen[-1] == {"type": "close"}
    # Again, with nothing open: the same calm answer, the screen only told to
    # close (which is nothing there), never woken, and nothing else touched.
    before = len(house.kitchen)
    answer = ask(admin_client, house, "clear", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Okay, the kitchen screen is clear."
    sent = house.kitchen[before:]
    assert {"type": "close"} in sent
    assert not [d for d in sent if d.get("type") in ("open", "screensaver", "popup_widget")]
    assert house.tv == [] and house.playroom == []


def test_close_that_said_to_a_tablet_closes_its_own_sheet(app, admin_client, house) -> None:
    answer = ask(admin_client, house, "clear", **KID)
    assert answer["ok"] is True
    assert {"type": "close"} in house.playroom
    assert {"type": "close"} not in house.kitchen


def test_a_screen_that_is_away_is_said_so(app, admin_client, house) -> None:
    app.state.ctx.panels.save_room(Room(id="den", name="Den"))
    assert admin_client.post("/api/panels", json={"id": "den-wall", "name": "Den wall"}
                             ).status_code == 201
    panel = app.state.ctx.panels.get("den-wall")
    app.state.ctx.panels.save(panel.model_copy(update={"room_id": "den"}))
    assert ask(admin_client, house, "show", what="weather", screen="den")["speech"] == (
        "The den screen isn't connected right now.")


@pytest.mark.adversarial
def test_a_kid_voice_opens_the_shopping_list_only_with_lists_ticked(
        app, admin_client, house) -> None:
    assign(admin_client, "kid")
    answer = ask(admin_client, house, "show", what="shopping", text="show the shopping list",
                 screen="kitchen", **KID)
    assert answer["ok"] is False and answer["profile"] == "kid"
    assert {"type": "open", "path": "shopping"} not in house.kitchen
    # Its own room's weather is the weather category's, as on a TV.
    answer = ask(admin_client, house, "show", what="weather", text="show the weather", **KID)
    assert answer["ok"] is True and house.playroom[-1] == {"type": "open", "path": "weather"}


# --- on the TV (#241) ---------------------------------------------------------


def test_the_calendar_on_the_tv_is_its_morning_screen(app, admin_client, house) -> None:
    # Said in the kitchen, which has no TV: the house's only one.
    answer = ask(admin_client, house, "show", what="calendar", screen="the TV", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Okay, today's calendar is on the TV."
    message, sent_to = house.tv[-1]
    assert message["action"] == "show_morning" and sent_to == ["lounge-tv"]
    assert {"type": "open", "path": "calendar"} not in house.kitchen
    [entry] = trail(app, "voice.show")
    assert entry["target"] == "calendar" and entry["detail"]["screens"] == ["tv:lounge-tv"]


@pytest.mark.parametrize(("what", "command", "speech"), [
    ("weather", "show_weather", "Okay, the weather is on the living room TV."),
    ("cameras", "show_cameras", "Okay, the cameras are on the living room TV."),
    ("photos", "start_screensaver", "Okay, the photos are on the living room TV."),
    ("brief", "show_morning", "Okay, the morning brief is on the living room TV."),
])
def test_a_view_on_a_tv_by_its_room(admin_client, house, what, command, speech) -> None:
    answer = ask(admin_client, house, "show", what=what, screen="living room tv",
                 area="kitchen")
    assert answer["ok"] is True and answer["speech"] == speech
    [(message, sent_to)] = house.tv
    assert message["action"] == command and sent_to == ["lounge-tv"]


def test_the_tv_is_the_one_in_the_room_else_the_only_one_else_asked(
        admin_client, house, monkeypatch) -> None:
    den = {"id": "den-tv", "name": "Den", "room": "hall", "state": "{}"}
    monkeypatch.setattr(targets, "tv_rows", lambda: [dict(TV), den])
    seen: list[tuple[str, list[str] | None]] = []

    async def broadcast(message, rooms=None):
        seen.append((message["action"], rooms))
        return list(rooms or [])

    monkeypatch.setattr(pubsub.hub, "broadcast", broadcast)
    # Two TVs: the one in the room it was said in.
    answer = ask(admin_client, house, "show", what="weather", screen="tv", area="hall")
    assert answer["speech"] == "Okay, the weather is on the hall TV."
    assert seen[-1] == ("show_weather", ["den-tv"])
    # By its room, from anywhere.
    answer = ask(admin_client, house, "show", what="weather", screen="living room TV",
                 area="hall")
    assert seen[-1] == ("show_weather", ["lounge-tv"])
    # Said where there is none, with two to choose from: which one is asked.
    count = len(seen)
    assert ask(admin_client, house, "show", what="weather", screen="tv", area="kitchen"
               )["speech"] == "There's no TV in the kitchen."
    assert ask(admin_client, house, "show", what="weather", screen="tv")["speech"] == "Which TV?"
    assert len(seen) == count


def test_a_rooms_wall_takes_the_calendar_and_its_tv_is_left_alone(
        admin_client, house, monkeypatch) -> None:
    monkeypatch.setattr(targets, "tv_rows", lambda: [
        {"id": "kitchen-tv", "name": "Kitchen TV", "room": "kitchen", "state": "{}"}])
    answer = ask(admin_client, house, "show", what="calendar", screen="kitchen")
    assert answer["speech"] == "Okay, the calendar is on the kitchen screen."
    assert {"type": "open", "path": "calendar"} in house.kitchen and house.tv == []


def test_take_it_off_the_tv_is_its_home_screen(app, admin_client, house) -> None:
    answer = ask(admin_client, house, "clear", screen="tv", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Okay, the TV is clear."
    [(message, sent_to)] = house.tv
    assert message["action"] == "go_home" and sent_to == ["lounge-tv"]
    [entry] = trail(app, "voice.clear")
    assert entry["detail"]["screens"] == ["tv:lounge-tv"]
    # No screen to clear is said plainly.
    assert ask(admin_client, house, "clear", screen="hall")["speech"] == (
        "There's no screen in the hall.")
    assert ask(admin_client, house, "clear")["speech"] == "Which screen?"


def test_close_that_clears_the_room_it_was_said_in(app, admin_client, house) -> None:
    assert ask(admin_client, house, "show_camera", camera="front_door", area="kitchen")["ok"]
    before = len(house.kitchen)
    answer = ask(admin_client, house, "clear", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Okay, the kitchen screen is clear."
    assert len(house.kitchen) > before and house.tv == []
    assert len(trail(app, "automation.clear_screens")) == 1


@pytest.mark.adversarial
def test_a_kid_voice_shows_and_clears_only_its_own_room_and_no_camera_wall(
        app, admin_client, house) -> None:
    assign(admin_client, "kid")
    for action, body in (("show", {"what": "weather", "screen": "tv"}),
                         ("show", {"what": "calendar", "screen": "living room tv"}),
                         ("clear", {"screen": "tv"}),
                         ("clear", {"screen": "everywhere"})):
        answer = ask(admin_client, house, action, text="said by a kid", **body, **KID)
        assert answer["ok"] is False and answer["profile"] == "kid", (action, body)
        assert answer["why"] == "room"
    # Every camera at once is a camera: off as the profile comes, in its own room too.
    answer = ask(admin_client, house, "show", what="cameras", text="show the cameras", **KID)
    assert answer["ok"] is False and answer["why"] == "kind"
    assert house.tv == [] and trail(app, "voice.clear") == []
    assert ask(admin_client, house, "clear", **KID)["ok"] is True


# --- what the integration may decide without asking (#241) ---------------------------


def _voice_facts(admin_client, house) -> dict:
    with without_session(admin_client) as anon:
        response = anon.get("/api/integration/v1/screens", headers=house.bearer)
    assert response.status_code == 200, response.text
    return response.json()["voice"]


def test_the_poll_names_homeframes_own_lists_and_whether_a_voice_is_held(
        admin_client, house) -> None:
    facts = _voice_facts(admin_client, house)
    assert facts["held"] is False
    assert "shopping" in facts["lists"] and "costco" not in facts["lists"]
    # Each is a word `add_to_list` itself takes for a Homeframe list.
    for name in facts["lists"]:
        assert ask(admin_client, house, "add_to_list", item="x", list=name)["handled"] is True
    assign(admin_client, "kid")
    assert _voice_facts(admin_client, house)["held"] is True


# --- lists ------------------------------------------------------------------------------


def test_an_item_goes_on_a_homeframe_list(app, admin_client, house) -> None:
    answer = ask(admin_client, house, "add_to_list", item="milk", list="the shopping list")
    assert answer["ok"] is True and answer["speech"] == "Added milk to the shopping list."
    answer = ask(admin_client, house, "add_to_list", item="oat milk")
    assert answer["list"] == "todo.shopping" or answer["list"].endswith("shopping")
    shopping = next(item for item in app.state.ctx.local.config().lists if item.id == "shopping")
    assert [i.summary for i in shopping.items] == ["milk", "oat milk"]
    assert len(trail(app, "automation.add_list_item")) == 2
    assert ask(admin_client, house, "add_to_list", item="call the vet", list="to do")["ok"] is True


def test_a_list_that_is_not_homeframes_is_handed_back(app, admin_client, house) -> None:
    assert ask(admin_client, house, "add_to_list", item="milk", list="Costco") == {
        "handled": False, "ok": False, "speech": None, "list": "costco"}
    assert ask(admin_client, house, "add_to_list", list="shopping")["speech"] == (
        "What should I add?")
    assert trail(app, "automation.add_list_item") == []


# --- what's on today ------------------------------------------------------------------


@pytest.fixture
def calendar(monkeypatch) -> list[list[str]]:
    asked: list[list[str]] = []
    today = date.today()

    async def events(self, calendars, start, end):
        asked.append(list(calendars))
        return [{"summary": "Recycling", "start": today.isoformat(),
                 "end": (today + timedelta(days=1)).isoformat(), "calendar": calendars[0]}]

    monkeypatch.setattr(BriefService, "_ha_calendar", events)
    monkeypatch.setattr("homeframe.voice.actions.VoiceActions._calendars",
                        lambda self, room: ["calendar.house"])
    return asked


def test_whats_on_today_for_the_room_it_was_said_in(admin_client, house, calendar) -> None:
    answer = ask(admin_client, house, "whats_on", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Today: Recycling all day."
    assert answer["events"] == [{"title": "Recycling", "start": answer["events"][0]["start"],
                                 "all_day": True}]
    assert ["calendar.house"] in calendar
    assert ask(admin_client, house, "whats_on", who="the playroom")["room"] == "playroom"


def test_a_persons_day_only_where_they_share_it(admin_client, house, calendar) -> None:
    # In the room they are in, or asked by themselves; not from another room.
    answer = ask(admin_client, house, "whats_on", who="Sam", area="kitchen")
    assert answer["ok"] is True and answer["speech"] == "Sam has nothing on today."
    answer = ask(admin_client, house, "whats_on", who="Sam's", area="playroom")
    assert answer["ok"] is False and answer["why"] == "private"
    assert answer["speech"] == "Sam's calendar is private."
    answer = ask(admin_client, house, "whats_on", who="me", area="playroom",
                 person="person.sam")
    assert answer["ok"] is True and answer["who"] == "Sam"
    assert ask(admin_client, house, "whats_on", who="me")["speech"] == "I don't know who's asking."
    assert ask(admin_client, house, "whats_on", who="me", person="person.stranger")[
        "speech"] == "I don't know who's asking."
    assert ask(admin_client, house, "whats_on", who="Bob")["speech"] == (
        "I don't know anyone or any room called bob.")


def test_events_are_said_in_order_with_their_times() -> None:
    events = [{"title": "Sam's birthday", "all_day": True, "start": "2026-12-04T00:00:00+00:00"},
              {"title": "Dentist", "all_day": False, "start": "2026-12-04T15:00:00+00:00"},
              {"title": "Soccer", "all_day": False, "start": "2026-12-04T17:30:00+00:00",
               "who": "Alex"}]
    assert events_speech(events, None) == (
        "Today: Sam's birthday all day, Dentist at 3 PM, and Soccer at 5:30 PM for Alex.")
    assert events_speech(events[1:2], "Sam") == "Sam has Dentist at 3 PM today."
    assert events_speech([], None) == "Nothing is on the calendar today."
    many = [{"title": f"Thing {n}", "all_day": True} for n in range(8)]
    assert events_speech(many, None).endswith("Thing 4 all day, and 3 more.")
    assert clock("2026-12-04T00:05:00") == "12:05 AM" and clock("nonsense") == ""


# --- a Kid or Guest screen's voice ------------------------------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(("profile", "speech"), [
    ("kid", "That needs a grown-up."),
    ("guest", "That's not available on this screen."),
])
@pytest.mark.parametrize("screen", ["kitchen screen", "the tv", "living room", "everywhere",
                                    "Kitchen Wall", "a screen that is not there"])
def test_a_scoped_voice_puts_no_camera_on_another_rooms_screen(
        app, admin_client, house, profile, speech, screen) -> None:
    assign(admin_client, profile)
    answer = ask(admin_client, house, "show_camera", camera="front_door", screen=screen,
                 text="show the front door camera", **KID)
    assert answer["ok"] is False and answer["speech"] == speech
    assert answer["profile"] == profile
    assert cameras(house.kitchen) == [] and cameras(house.playroom) == [] and house.tv == []
    assert trail(app, "automation.show_camera") == []
    refusals = admin_client.get("/api/permissions").json()["refusals"]
    assert refusals and refusals[0]["profile"] == profile


def _tick_cameras(admin_client, profile: str) -> None:
    """An admin ticks "Show a camera on the room's screens" for the profile's voice."""
    current = admin_client.get("/api/permissions").json()["config"]
    defaults = admin_client.get("/api/permissions").json()["voice"]["defaults"][profile]
    assign(admin_client, profile, options={**current["options"], profile: {"voice": {
        "allow": [*defaults, "cameras"]}}})


@pytest.mark.adversarial
def test_a_kid_voice_puts_no_camera_on_its_own_rooms_screen_by_default(
        app, admin_client, house) -> None:
    """Off as the profile comes: not on another room's screen, and not on the
    Kid screen's own either. The refusal is written down; nothing is shown."""
    assign(admin_client, "kid")
    for where in ({}, {"screen": "playroom tablet"}, {"screen": "playroom"}):
        answer = ask(admin_client, house, "show_camera", camera="front_door",
                     text="show the front door camera", **where, **KID)
        assert answer["ok"] is False and answer["why"] == "kind", where
        assert answer["speech"] == "That needs a grown-up." and answer["profile"] == "kid"
    assert cameras(house.playroom) == [] and cameras(house.kitchen) == [] and house.tv == []
    assert trail(app, "automation.show_camera") == []
    refusals = admin_client.get("/api/permissions").json()["refusals"]
    assert refusals and refusals[0]["profile"] == "kid"
    # The calendar on its own screen is still the Kid's to ask for.
    assert ask(admin_client, house, "show", what="photos", **KID)["ok"] is True


def test_a_kid_screen_sees_a_camera_in_its_own_room_and_a_guest_none(
        admin_client, house) -> None:
    assign(admin_client, "kid")
    _tick_cameras(admin_client, "kid")
    answer = ask(admin_client, house, "show_camera", camera="front_door", **KID)
    assert answer["ok"] is True and cameras(house.playroom) == ["front_door"]
    answer = ask(admin_client, house, "show_camera", camera="front_door",
                 screen="playroom tablet", **KID)
    assert answer["ok"] is True
    assign(admin_client, "guest")
    answer = ask(admin_client, house, "show_camera", camera="front_door", panel="playroom")
    assert answer["ok"] is False and answer["why"] == "kind"
    # Ticked for a Guest too: still none, a Guest may not see the cameras at all.
    _tick_cameras(admin_client, "guest")
    answer = ask(admin_client, house, "show_camera", camera="front_door", panel="playroom")
    assert answer["ok"] is False and answer["why"] == "cameras"
    assert cameras(house.playroom) == ["front_door", "front_door"]


@pytest.mark.adversarial
def test_a_scoped_voice_keeps_the_calendar_and_the_day_to_its_room(
        app, admin_client, house, calendar) -> None:
    assign(admin_client, "kid")
    answer = ask(admin_client, house, "show", what="calendar", screen="kitchen", **KID)
    assert answer["ok"] is False and answer["why"] == "room"
    assert {"type": "open", "path": "calendar"} not in house.kitchen
    assert ask(admin_client, house, "show", what="calendar", **KID)["ok"] is True
    assert {"type": "open", "path": "calendar"} in house.playroom
    assert ask(admin_client, house, "whats_on", **KID)["ok"] is True
    assert ask(admin_client, house, "whats_on", who="kitchen", **KID)["why"] == "room"
    # Sam is in the kitchen, and shares nothing everywhere.
    assert ask(admin_client, house, "whats_on", who="Sam", **KID)["why"] == "private"


@pytest.mark.adversarial
def test_lists_follow_the_lists_checkbox(app, admin_client, house) -> None:
    assign(admin_client, "kid")
    answer = ask(admin_client, house, "add_to_list", item="candy", list="shopping", **KID)
    assert answer["ok"] is False and answer["why"] == "kind"
    # Refused before the list is looked for: a Home Assistant list is not handed on.
    assert ask(admin_client, house, "add_to_list", item="candy", list="Costco", **KID
               )["handled"] is True
    current = admin_client.get("/api/permissions").json()["config"]
    assign(admin_client, "kid", options={**current["options"], "kid": {"voice": {
        "allow": ["time", "lists"]}}})
    assert ask(admin_client, house, "add_to_list", item="apples", list="shopping", **KID
               )["ok"] is True


@pytest.mark.adversarial
def test_the_scoped_agents_satellite_homeframe_cannot_place_gets_the_strictest(
        admin_client, house) -> None:
    where = {"satellite": "assist_satellite.somewhere", "scoped": True}
    answer = ask(admin_client, house, "show_camera", camera="front_door", screen="kitchen",
                 **where)
    assert answer["ok"] is False and answer["speech"] == "That's not available on this screen."
    assert cameras(house.kitchen) == []
    assert ask(admin_client, house, "show", what="photos", screen="tv", **where)["ok"] is False
    assert house.tv == []
    # The same words from the house's own assistant are the house's.
    assert ask(admin_client, house, "show_camera", camera="front_door", screen="kitchen",
               satellite="assist_satellite.somewhere")["ok"] is True


def test_the_house_voice_is_not_held_to_a_kid_screen_elsewhere(admin_client, house) -> None:
    assign(admin_client, "kid")
    answer = ask(admin_client, house, "show_camera", camera="front_door", screen="playroom",
                 area="kitchen")
    assert answer["ok"] is True and cameras(house.playroom) == ["front_door"]
