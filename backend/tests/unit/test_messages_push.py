"""A message to a person as a notification on their phone (messages/push.py).

The Home Assistant app's notify service and ntfy, each a fake: what each is
sent, once, with the words; Got it from either ends the message everywhere;
seen elsewhere takes the Home Assistant notification off the phone.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.messages import push
from homeframe.messages.route import AWAY, PersonView, Screen, World
from homeframe.messages.service import MessageService
from homeframe.models.person import Person, PersonPush
from homeframe.storage.json_store import JsonStore

ROOMS = {"kitchen": "Kitchen"}
KITCHEN = Screen("kitchen-wall", "Kitchen wall", "kitchen")


class Bus:
    def send(self, key: str, directive: dict) -> int:
        return 1


class Ha:
    is_connected = True

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.fired: list[tuple[str, dict]] = []
        self.listeners: dict[str, object] = {}

    async def send_command(self, command: str, **kwargs) -> None:
        if command == "fire_event":
            self.fired.append((kwargs["event_type"], kwargs["event_data"]))
            return
        assert command == "call_service"
        self.calls.append(kwargs)

    async def subscribe(self, callback, event_type: str) -> int:
        self.listeners[event_type] = callback
        return 1


class Secrets(dict):
    def set(self, key: str, value: str) -> None:
        self[key] = value

    def delete(self, key: str) -> None:
        self.pop(key, None)


class Ntfy:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.posts: list[tuple[str, dict, dict]] = []

    async def __call__(self, url: str, body: dict, headers: dict) -> int:
        self.posts.append((url, body, headers))
        return self.status


def make(tmp_path, *, push_to: PersonPush, apps=(), hosts=("hadash.example.com",)):
    record = Person(id="person_sam", entity_id="person.sam", push=push_to)
    entity = SimpleNamespace(domain="person", disabled=False, name="Sam")
    secrets = Secrets()
    ctx = SimpleNamespace(
        directives=Bus(),
        ha=Ha(),
        house=SimpleNamespace(send_tvs=lambda *_: None),
        registry=SimpleNamespace(
            snapshot=SimpleNamespace(entities={"person.sam": entity}),
            services={"notify": frozenset({"mobile_app_pixel_8", "mobile_app_tablet", "family"})},
        ),
        people=SimpleNamespace(
            get=lambda pid: record if pid == "person_sam" else None, list=lambda: [record]
        ),
        panels=SimpleNamespace(
            list_rooms=lambda: [SimpleNamespace(id="kitchen", name="Kitchen")],
            list=lambda: list(apps),
        ),
        users=SimpleNamespace(
            list_ids=lambda: ["sam"],
            get=lambda _id: SimpleNamespace(id="sam", person_entity_id="person.sam"),
        ),
        secrets=secrets,
        settings=SimpleNamespace(allowed_hosts_list=["10.0.0.5:8080", *hosts]),
        states=SimpleNamespace(
            get=lambda _e: {"attributes": {"device_trackers": ["device_tracker.pixel_8"]}}
        ),
    )
    service = MessageService(ctx, JsonStore(tmp_path).collection("messages"))
    ntfy = Ntfy()
    service.push._post = ntfy  # noqa: SLF001 - the fake ntfy server
    state = {"sam": PersonView("person.sam", "Sam", AWAY, False, (), "auto", (), True)}
    service.world = lambda: World((KITCHEN,), (), ROOMS, {"person.sam": state["sam"]})
    return SimpleNamespace(ctx=ctx, service=service, ntfy=ntfy, state=state, secrets=secrets)


def run(house, fn):
    async def go():
        await house.service.push.start()
        result = fn()
        await house.service.push.settle()
        return result

    return asyncio.run(go())


def test_away_it_goes_to_the_home_assistant_app_once_with_its_words(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"))
    message = run(house, lambda: house.service.send(person="Sam", text="Call me", sender="Alex"))
    assert message.status == "showing" and message.reason == "On Sam's phone"
    [call] = house.ctx.ha.calls
    assert (call["domain"], call["service"]) == ("notify", "mobile_app_pixel_8")
    data = call["service_data"]
    assert data["title"] == "From Alex" and data["message"] == "Call me"
    assert data["data"]["tag"] == f"homeframe-msg-{message.id}"
    assert data["data"]["actions"] == [
        {"action": f"HOMEFRAME_SEEN_{message.id}", "title": "Got it"}
    ]
    # No app paired: a tap opens the public address through a signed link.
    link = data["data"]["clickAction"]
    assert link.startswith(f"https://hadash.example.com/api/messages/{message.id}/opened?k=")
    assert "priority" not in data["data"]
    run(house, lambda: house.service.tick())
    assert len(house.ctx.ha.calls) == 1, "once, not on every tick"
    assert house.service.message(message.id).pushed == ["ha"]


def test_an_urgent_one_is_sent_at_high_priority(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"))
    run(house, lambda: house.service.send(person="Sam", text="Now", urgent=True))
    data = house.ctx.ha.calls[0]["service_data"]["data"]
    assert data["priority"] == "high" and data["ttl"] == 0
    assert data["push"] == {"interruption-level": "time-sensitive"}


def test_got_it_on_the_phone_ends_it_and_seen_elsewhere_clears_the_phone(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"))
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    listener = house.ctx.ha.listeners[push.ACTION_EVENT]
    run(house, lambda: listener({"data": {"action": "HOMEFRAME_SEEN_ffffffffffff"}}))
    assert house.service.message(message.id).status == "showing"
    run(house, lambda: listener({"data": {"action": f"HOMEFRAME_SEEN_{message.id}"}}))
    seen = house.service.message(message.id)
    assert seen.status == "seen" and seen.seen_on == "Sam's phone"
    assert house.ctx.ha.fired[-1][0] == "homeframe_message_seen"
    clear = house.ctx.ha.calls[-1]
    assert clear["service_data"] == {
        "message": "clear_notification",
        "data": {"tag": f"homeframe-msg-{message.id}"},
    }


def test_ntfy_gets_it_with_the_token_and_a_got_it_action(tmp_path) -> None:
    house = make(
        tmp_path, push_to=PersonPush(ntfy_url="http://ntfy.lan:8090/", ntfy_topic="sam-home")
    )
    house.secrets.set(push.ntfy_token_key("person_sam"), "tk_secret")
    message = run(house, lambda: house.service.send(person="Sam", text="Dinner", urgent=True))
    [(url, body, headers)] = house.ntfy.posts
    assert url == "http://ntfy.lan:8090"
    assert headers == {"Authorization": "Bearer tk_secret"}
    assert body["topic"] == "sam-home" and body["message"] == "Dinner" and body["priority"] == 5
    [action] = body["actions"]
    assert action["method"] == "POST" and action["url"].endswith(
        f"/api/messages/{message.id}/opened?k={push.sign(house.ctx, message.id)}"
    )
    assert house.service.message(message.id).pushed == ["ntfy"]
    assert house.ctx.ha.calls == []


def test_both_services_and_a_refusing_ntfy_is_not_counted(tmp_path) -> None:
    house = make(
        tmp_path,
        push_to=PersonPush(
            ha_notify="notify.mobile_app_pixel_8", ntfy_url="https://ntfy.sh", ntfy_topic="t1"
        ),
    )
    house.ntfy.status = 403
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    assert house.service.message(message.id).pushed == ["ha"]
    assert len(house.ntfy.posts) == 1


def test_in_their_room_it_is_not_pushed_unless_it_says_phone_or_both(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"))
    house.state["sam"] = PersonView("person.sam", "Sam", "kitchen", True, (), "auto", (), True)
    run(house, lambda: house.service.send(person="Sam", text="Here"))
    assert house.ctx.ha.calls == []
    run(house, lambda: house.service.send(person="Sam", text="Both", deliver="both"))
    assert [c["service_data"]["message"] for c in house.ctx.ha.calls] == ["Both"]
    run(house, lambda: house.service.send(person="Sam", text="Phone", deliver="phone"))
    assert [c["service_data"]["message"] for c in house.ctx.ha.calls] == ["Both", "Phone"]


def test_with_their_app_paired_a_tap_opens_the_app(tmp_path) -> None:
    app = SimpleNamespace(id="sams-pixel", room_id=None, use="personal", user_id="sam")
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"), apps=[app])
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    data = house.ctx.ha.calls[0]["service_data"]["data"]
    assert data["clickAction"] == (
        f"intent://message/{message.id}#Intent;scheme=homeframe;package=app.homeframe.tablet;end"
    )


def test_no_public_address_no_link(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"), hosts=())
    run(house, lambda: house.service.send(person="Sam", text="Hi"))
    data = house.ctx.ha.calls[0]["service_data"]["data"]
    assert "clickAction" not in data and "url" not in data


def test_the_signed_link_is_the_only_way_in(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8"))
    good = push.sign(house.ctx, "aaaaaaaaaaaa")
    assert push.signed(house.ctx, "aaaaaaaaaaaa", good)
    assert not push.signed(house.ctx, "bbbbbbbbbbbb", good)
    assert not push.signed(house.ctx, "aaaaaaaaaaaa", "")


def test_the_home_assistant_app_is_suggested_from_their_trackers(tmp_path) -> None:
    house = make(tmp_path, push_to=PersonPush())
    out = push.suggest_ha_notify(house.ctx, "person.sam")
    assert out == {
        "services": ["notify.mobile_app_pixel_8", "notify.mobile_app_tablet"],
        "suggested": "notify.mobile_app_pixel_8",
    }


def test_a_bad_address_or_topic_is_refused() -> None:
    with pytest.raises(ValueError):
        PersonPush(ntfy_url="ftp://ntfy.lan", ntfy_topic="t")
    with pytest.raises(ValueError):
        PersonPush(ntfy_url="https://ntfy.sh", ntfy_topic="has space")
    with pytest.raises(ValueError):
        PersonPush(ha_notify="light.kitchen")


def test_only_when_away_it_waits_for_them_to_leave_and_got_it_still_works_at_home(
    tmp_path,
) -> None:
    house = make(
        tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8", when="away")
    )
    home = PersonView("person.sam", "Sam", None, True, (), "auto", (), True, "away")
    house.state["sam"] = home
    message = run(house, lambda: house.service.send(person="Sam", text="Milk"))
    assert house.ctx.ha.calls == [], "home: the screens show it, the phone is quiet"
    assert message.reason.startswith("On every screen")
    # They go out: now it is pushed, once.
    house.state["sam"] = PersonView("person.sam", "Sam", AWAY, False, (), "auto", (), True, "away")
    run(house, lambda: house.service.tick())
    assert [c["service_data"]["message"] for c in house.ctx.ha.calls] == ["Milk"]
    # Back home, the notification is still on the phone: Got it there ends it.
    house.state["sam"] = home
    run(house, lambda: house.service.tick())
    listener = house.ctx.ha.listeners[push.ACTION_EVENT]
    run(house, lambda: listener({"data": {"action": f"HOMEFRAME_SEEN_{message.id}"}}))
    assert house.service.message(message.id).status == "seen"


def test_the_send_to_the_phone_choice_reaches_the_router(tmp_path) -> None:
    from homeframe.messages import world

    house = make(
        tmp_path, push_to=PersonPush(ha_notify="notify.mobile_app_pixel_8", when="urgent")
    )
    assert world.push_when_of(house.ctx, "person.sam") == "urgent"
    assert world.push_when_of(house.ctx, "person.nobody") == "always"


def test_a_new_setup_defaults_to_only_when_away() -> None:
    assert PersonPush().when == "away"
    assert PersonPush(ha_notify="notify.mobile_app_pixel_8").when == "away"
    assert Person(id="person_sam", entity_id="person.sam").push.when == "away"


def test_a_record_from_before_the_choice_keeps_always() -> None:
    """Migration: notifications set up before "Send to the phone" kept going
    every time, so nothing changes silently on upgrade."""
    old_ha = {"id": "person_sam", "entity_id": "person.sam", "schema_version": 1,
              "push": {"ha_notify": "notify.mobile_app_pixel_8", "ntfy_url": None,
                       "ntfy_topic": None}}
    assert Person.model_validate(old_ha).push.when == "always"
    old_ntfy = {**old_ha, "push": {"ha_notify": None, "ntfy_url": "https://ntfy.sh",
                                   "ntfy_topic": "sam"}}
    assert Person.model_validate(old_ntfy).push.when == "always"
    # Nothing was set up: the new default.
    old_none = {**old_ha, "push": {"ha_notify": None, "ntfy_url": None, "ntfy_topic": None}}
    assert Person.model_validate(old_none).push.when == "away"
    assert Person.model_validate({k: v for k, v in old_ha.items() if k != "push"}).push.when \
        == "away"
    # Saved since, the choice is kept as it is.
    chosen = {**old_ha, "push": {**old_ha["push"], "when": "away"}}
    assert Person.model_validate(chosen).push.when == "away"
    assert Person.model_validate(Person.model_validate(old_ha).model_dump(mode="json")) \
        .push.when == "always"
