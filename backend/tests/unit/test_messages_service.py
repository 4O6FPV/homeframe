"""Messages for people and rooms, kept, pushed and seen (messages/service.py).

The router's own cases are test_messages_route.py; here the house is a
`World` swapped in, and what is checked is what the service does with it:
the `messages` directive each screen gets, the TVs' chips, Got it ending it
everywhere, privacy on the wire, expiry, and a restart keeping it.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.core.errors import Invalid, NotFound
from homeframe.messages.route import AWAY, PersonView, Screen, Tv, World
from homeframe.messages.service import SEEN_EVENT, MessageService
from homeframe.storage.json_store import JsonStore

ROOMS = {"kitchen": "Kitchen", "office": "Office"}
KITCHEN = Screen("kitchen-wall", "Kitchen wall", "kitchen")
OFFICE = Screen("office-tab", "Office tablet", "office")


class Bus:
    def __init__(self) -> None:
        self.sent: dict[str, list[list[dict]]] = {}

    def send(self, key: str, directive: dict) -> int:
        assert directive["type"] == "messages"
        self.sent.setdefault(key, []).append(directive["messages"])
        return 1

    def last(self, key: str) -> list[dict] | None:
        return self.sent.get(key, [None])[-1]


class Ha:
    is_connected = True

    def __init__(self) -> None:
        self.fired: list[tuple[str, dict]] = []

    async def send_command(self, command: str, **kwargs) -> None:
        assert command == "fire_event"
        self.fired.append((kwargs["event_type"], kwargs["event_data"]))


class House:
    def __init__(self) -> None:
        self.tv: list[tuple[dict, list[str]]] = []

    def send_tvs(self, message: dict, rooms: list[str]) -> None:
        self.tv.append((message, rooms))


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def make_ctx(panels=(), users=()) -> SimpleNamespace:
    accounts = {u.id: u for u in users}
    entity = SimpleNamespace(domain="person", disabled=False, name="Sam")
    return SimpleNamespace(
        directives=Bus(),
        ha=Ha(),
        house=House(),
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities={"person.sam": entity})),
        people=SimpleNamespace(get=lambda _id: None, list=lambda: []),
        panels=SimpleNamespace(
            list_rooms=lambda: [SimpleNamespace(id=k, name=v) for k, v in ROOMS.items()],
            list=lambda: list(panels),
        ),
        users=SimpleNamespace(list_ids=lambda: list(accounts), get=accounts.get),
    )


@pytest.fixture
def house(tmp_path):
    ctx = make_ctx(panels=[SimpleNamespace(id="kitchen-wall", room_id="kitchen")])
    clock = Clock()
    collection = JsonStore(tmp_path).collection("messages")
    service = MessageService(ctx, collection, clock=clock)
    state = {"sam": PersonView("person.sam", "Sam", "kitchen", True), "tvs": (), "privacy": "away"}

    def world() -> World:
        return World(
            (KITCHEN, OFFICE),
            tuple(state["tvs"]),
            ROOMS,
            {"person.sam": state["sam"]},
            state["privacy"],
        )

    service.world = world
    return SimpleNamespace(
        ctx=ctx, service=service, state=state, clock=clock, collection=collection
    )


def test_a_message_reaches_the_screen_in_their_room_with_its_words(house) -> None:
    message = house.service.send(person="Sam", text="The package is here", sender="Alex")
    assert message.status == "showing" and message.to == "person.sam"
    assert message.shown_on == ["Kitchen wall"]
    [shown] = house.ctx.directives.last("kitchen-wall")
    assert shown["text"] == "The package is here" and shown["for"] == "Sam"
    assert shown["from"] == "Alex" and shown["masked"] is False
    assert house.ctx.directives.last("office-tab") is None


def test_it_moves_with_the_person(house) -> None:
    house.service.send(person="person.sam", text="Hi")
    house.state["sam"] = PersonView("person.sam", "Sam", "office", True)
    house.service.tick()
    assert house.ctx.directives.last("kitchen-wall") == []
    assert [m["text"] for m in house.ctx.directives.last("office-tab")] == ["Hi"]


def test_got_it_clears_it_everywhere_and_home_assistant_hears(house) -> None:
    message = house.service.send(person="sam", text="Hi")
    with pytest.raises(NotFound):
        asyncio.run(house.service.acknowledge(message.id, "office-tab"))
    seen = asyncio.run(house.service.acknowledge(message.id, "kitchen-wall"))
    assert seen.status == "seen" and seen.seen_on == "Kitchen wall"
    assert house.ctx.directives.last("kitchen-wall") == []
    assert house.ctx.ha.fired == [
        (SEEN_EVENT, {"id": message.id, "to": "person.sam", "screen": "Kitchen wall"})
    ]
    with pytest.raises(NotFound):
        asyncio.run(house.service.acknowledge(message.id, "kitchen-wall"))


def test_a_private_message_carries_no_words_until_show(house) -> None:
    house.state["sam"] = PersonView("person.sam", "Sam", None, True)
    message = house.service.send(person="Sam", text="Your test results came")
    for key in ("kitchen-wall", "office-tab"):
        [shown] = house.ctx.directives.last(key)
        assert shown["masked"] is True and shown["text"] is None
        assert "Your test results came" not in str(house.ctx.directives.sent[key])
    assert house.service.reveal(message.id, "office-tab") == "Your test results came"
    with pytest.raises(NotFound):
        house.service.reveal(message.id, "somebody-else")


def test_waiting_until_home_then_shown(house) -> None:
    house.state["sam"] = PersonView("person.sam", "Sam", AWAY, False)
    message = house.service.send(person="Sam", text="Hi")
    assert message.status == "waiting" and message.reason == "Waiting until Sam is home"
    house.state["sam"] = PersonView("person.sam", "Sam", "kitchen", True)
    house.service.tick()
    assert [m["id"] for m in house.ctx.directives.last("kitchen-wall")] == [message.id]


def test_it_expires_off_every_screen(house) -> None:
    message = house.service.send(person="Sam", text="Hi", hours=1)
    house.clock.now += 3601
    house.service.tick()
    assert house.ctx.directives.last("kitchen-wall") == []
    assert house.service.history()[0]["status"] == "expired"
    assert message.expires_at == message.sent_at + 3600


def test_who_and_where_are_checked_when_sent(house) -> None:
    with pytest.raises(Invalid, match="nobody called Robin"):
        house.service.send(person="Robin", text="Hi")
    with pytest.raises(Invalid, match="Office has no screens"):
        house.service.send(room="office", text="Hi")
    with pytest.raises(Invalid):
        house.service.send(person="Sam", room="kitchen", text="Hi")
    with pytest.raises(Invalid):
        house.service.send(person="Sam", text="   ")
    with pytest.raises(Invalid, match="no room called Garage"):
        house.service.send(room="Garage", text="Hi")


def test_a_room_message_by_name(house) -> None:
    message = house.service.send(room="Kitchen", text="Dinner")
    assert message.to_kind == "room" and message.to == "kitchen"
    assert house.ctx.directives.last("kitchen-wall")[0]["for"] == "Kitchen"


def test_a_restart_keeps_what_is_live_and_routes_it_again(house) -> None:
    message = house.service.send(person="Sam", text="Hi")
    again = MessageService(house.ctx, house.collection, clock=house.clock)
    again.world = house.service.world
    again.tick()
    assert [m["id"] for m in again.for_key("kitchen-wall")] == [message.id]


def test_a_tv_in_their_room_gets_a_chip_and_back_on_it_is_got_it(house) -> None:
    house.state["tvs"] = (Tv("kitchen-tv", "Kitchen TV", "kitchen"),)
    message = house.service.send(person="Sam", text="Hi")
    # The chip, and beside it the TV's own chime (chime.py).
    [(chip, to)] = [sent for sent in house.ctx.house.tv if sent[0]["action"] == "show_alert"]
    assert to == ["kitchen-tv"]
    assert chip["data"]["key"] == f"msg:{message.id}" and chip["data"]["message"] == "Hi"
    assert asyncio.run(house.service.seen_on_tv(f"msg:{message.id}", "kitchen-tv"))
    assert house.service.history()[0]["seen_on"] == "Kitchen TV"
    assert house.ctx.directives.last("kitchen-wall") == []
    assert not asyncio.run(house.service.seen_on_tv(f"msg:{message.id}", "kitchen-tv"))


def test_a_chip_is_taken_down_when_it_is_seen_elsewhere(house) -> None:
    house.state["tvs"] = (Tv("kitchen-tv", "Kitchen TV", "kitchen"),)
    message = house.service.send(person="Sam", text="Hi")
    asyncio.run(house.service.acknowledge(message.id, "kitchen-wall"))
    assert house.ctx.house.tv[-1] == (
        {"action": "clear_alert", "data": {"key": f"msg:{message.id}"}},
        ["kitchen-tv"],
    )


def test_taking_one_back_and_the_privacy_setting(house) -> None:
    message = house.service.send(person="Sam", text="Hi")
    assert house.service.cancel(message.id).status == "canceled"
    assert house.ctx.directives.last("kitchen-wall") == []
    with pytest.raises(NotFound):
        house.service.cancel(message.id)
    with pytest.raises(Invalid):
        house.service.set_privacy("sometimes")
    assert house.service.set_privacy("always").privacy == "always"
    house.state["privacy"] = "always"
    house.service.send(person="Sam", text="Hi again")
    assert house.ctx.directives.last("kitchen-wall")[0]["masked"] is True


# --- deliver: only their phone, or both -----------------------------------------------


def test_a_phone_message_reaches_only_the_phone_and_got_it_there_ends_it(house) -> None:
    # Sam's personal app, paired as panel sams-phone: a phone, never a room screen.
    house.state["sam"] = PersonView("person.sam", "Sam", "kitchen", True, ("sams-phone",))
    message = house.service.send(person="Sam", text="Call me", deliver="phone")
    assert message.deliver == "phone" and message.status == "showing"
    assert [m["text"] for m in house.ctx.directives.last("sams-phone")] == ["Call me"]
    assert house.ctx.directives.last("kitchen-wall") is None
    asyncio.run(house.service.acknowledge(message.id, "sams-phone"))
    assert house.ctx.directives.last("sams-phone") == []
    assert house.service.history()[0]["seen_on"] == "Sam's phone"


def test_both_shows_in_the_room_and_on_the_phone_and_is_seen_once(house) -> None:
    house.state["sam"] = PersonView("person.sam", "Sam", "kitchen", True, ("sams-phone",))
    message = house.service.send(person="Sam", text="Dinner", deliver="both")
    assert house.ctx.directives.last("kitchen-wall")[0]["text"] == "Dinner"
    assert house.ctx.directives.last("sams-phone")[0]["text"] == "Dinner"
    asyncio.run(house.service.acknowledge(message.id, "kitchen-wall"))
    assert house.ctx.directives.last("kitchen-wall") == []
    assert house.ctx.directives.last("sams-phone") == []


def test_phone_is_refused_for_somebody_with_no_phone_and_for_a_room(house) -> None:
    with pytest.raises(Invalid, match="Sam has no phone"):
        house.service.send(person="Sam", text="Hi", deliver="phone")
    with pytest.raises(Invalid, match="send it to a person"):
        house.service.send(room="kitchen", text="Hi", deliver="both")
    with pytest.raises(Invalid, match="Choose where"):
        house.service.send(person="Sam", text="Hi", deliver="pager")


def test_phone_is_allowed_for_somebody_whose_app_is_paired(tmp_path) -> None:
    app = SimpleNamespace(id="sams-phone", room_id=None, use="personal", user_id="sam")
    ctx = make_ctx(
        panels=[app], users=[SimpleNamespace(id="sam", person_entity_id="person.sam")]
    )
    service = MessageService(ctx, JsonStore(tmp_path).collection("messages"), clock=Clock())
    service.world = lambda: World(
        (KITCHEN,), (), ROOMS,
        {"person.sam": PersonView("person.sam", "Sam", "kitchen", True, ("sams-phone",))},
    )
    message = service.send(person="Sam", text="Hi", deliver="phone")
    assert message.status == "showing" and "Sam's phone" in message.reason
