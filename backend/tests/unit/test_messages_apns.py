"""A message to a person on their Homeframe app for iPhone or iPad, through
Apple Push Notification service (messages/apns.py).

Apple is a fake: what it is sent, once, with the words and a provider token
signed by the server's key; nothing at all without a key; the app's own check
leaves out what its phone was sent; seen elsewhere takes it off the phone; a
token Apple no longer knows is forgotten.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from homeframe.messages import apns
from homeframe.messages.route import AWAY, PersonView, Screen, World
from homeframe.messages.service import MessageService
from homeframe.panels import personal
from homeframe.storage.json_store import JsonStore

ROOMS = {"kitchen": "Kitchen"}
KITCHEN = Screen("kitchen-wall", "Kitchen wall", "kitchen")
TOKEN = "ab" * 32
IPHONE = SimpleNamespace(id="sams-iphone", use="personal", user_id="sam")
PIXEL = SimpleNamespace(id="sams-pixel", use="personal", user_id="sam")


class Bus:
    def send(self, key: str, directive: dict) -> int:
        return 1


class Ha:
    is_connected = True

    async def send_command(self, command: str, **kwargs) -> None:
        return None

    async def subscribe(self, callback, event_type: str) -> int:
        return 1


class Apple:
    def __init__(self, status: int = 200, reason: str = "") -> None:
        self.status = status
        self.reason = reason
        self.posts: list[tuple[str, dict, dict]] = []

    async def __call__(self, url: str, body: dict, headers: dict) -> tuple[int, str]:
        self.posts.append((url, body, headers))
        return self.status, self.reason


@pytest.fixture
def key(tmp_path):
    private = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "AuthKey_TESTKEY123.p8"
    path.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return SimpleNamespace(path=path, public=private.public_key())


def make(tmp_path, *, key_file=None, topic="app.homeframe.ios", apple: Apple | None = None):
    (tmp_path / "data").mkdir(exist_ok=True)
    store = JsonStore(tmp_path / "data")
    entity = SimpleNamespace(domain="person", disabled=False, name="Sam")
    ctx = SimpleNamespace(
        directives=Bus(),
        ha=Ha(),
        registry=SimpleNamespace(
            snapshot=SimpleNamespace(entities={"person.sam": entity}), services={}
        ),
        states=SimpleNamespace(get=lambda _e: None),
        house=SimpleNamespace(send_tvs=lambda *_: None),
        store=store,
        panels=SimpleNamespace(list_rooms=lambda: [], list=lambda: [IPHONE, PIXEL]),
        users=SimpleNamespace(
            list_ids=lambda: ["sam"],
            get=lambda _id: SimpleNamespace(id="sam", person_entity_id="person.sam"),
        ),
        people=SimpleNamespace(get=lambda _pid: None, list=lambda: []),
        settings=SimpleNamespace(
            apns_key_file=key_file, apns_key_id="TESTKEY123", apns_team_id="TEAM123456",
            apns_topic=topic,
        ),
    )
    service = MessageService(ctx, store.collection("messages"))
    ctx._messages = service  # noqa: SLF001 - what messages_of(ctx) finds
    fake = apple or Apple()
    service.apns._post = fake  # noqa: SLF001 - the fake Apple
    sam = PersonView(
        "person.sam", "Sam", AWAY, False, ("sams-iphone", "sams-pixel"), "auto", (), False
    )
    service.world = lambda: World((KITCHEN,), (), ROOMS, {"person.sam": sam})
    return SimpleNamespace(ctx=ctx, service=service, apple=fake)


def run(house, fn):
    async def go():
        result = fn()
        if asyncio.iscoroutine(result):
            result = await result
        await house.service.apns.settle()
        return result

    return asyncio.run(go())


def inbox_ids(house, panel) -> list[str]:
    return [m["id"] for m in personal.inbox(house.ctx, panel)]


def test_without_a_key_nothing_is_sent_and_the_app_s_own_check_has_it(tmp_path) -> None:
    house = make(tmp_path)
    assert house.service.apns.enabled is False
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Call me", sender="Alex"))
    assert house.apple.posts == []
    assert inbox_ids(house, IPHONE) == [message.id]


def test_with_a_key_it_goes_to_the_phone_once_with_its_words(tmp_path, key) -> None:
    house = make(tmp_path, key_file=key.path)
    house.service.apns.register("sams-iphone", TOKEN, "development", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Call me", sender="Alex"))
    [(url, body, headers)] = house.apple.posts
    assert url == f"https://api.sandbox.push.apple.com/3/device/{TOKEN}"
    assert body == {
        "aps": {
            "alert": {"title": "From Alex", "body": "Call me"},
            "sound": "default",
            "category": "HOMEFRAME_MESSAGE",
            "thread-id": "homeframe-messages",
        },
        "homeframe_message": message.id,
    }
    assert headers["apns-topic"] == "app.homeframe.ios"
    assert headers["apns-push-type"] == "alert" and headers["apns-priority"] == "10"
    assert headers["apns-collapse-id"] == f"homeframe-msg-{message.id}"
    assert int(headers["apns-expiration"]) == int(message.expires_at)
    # The provider token: signed by the server's key, as Apple checks it.
    scheme, signed = headers["authorization"].split(" ")
    assert scheme == "bearer"
    assert jwt.get_unverified_header(signed) == {"alg": "ES256", "kid": "TESTKEY123", "typ": "JWT"}
    assert jwt.decode(signed, key.public, algorithms=["ES256"])["iss"] == "TEAM123456"

    run(house, lambda: house.service.tick())
    assert len(house.apple.posts) == 1, "once, not on every tick"
    # The phone that was sent it is not told again by its own check; their
    # other phone, which has no token, still is.
    assert inbox_ids(house, IPHONE) == []
    assert inbox_ids(house, PIXEL) == [message.id]


def test_an_urgent_one_is_time_sensitive_and_production_goes_to_apple_s_own(tmp_path, key) -> None:
    house = make(tmp_path, key_file=key.path)
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    run(house, lambda: house.service.send(person="Sam", text="Now", urgent=True))
    [(url, body, _headers)] = house.apple.posts
    assert url.startswith("https://api.push.apple.com/3/device/")
    assert body["aps"]["interruption-level"] == "time-sensitive"
    assert body["aps"]["alert"]["title"] == "A message for you"


def test_a_restart_never_notifies_twice(tmp_path, key) -> None:
    house = make(tmp_path, key_file=key.path)
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    again = make(tmp_path, key_file=key.path)
    assert again.service.apns.device("sams-iphone")["token"] == TOKEN
    run(again, lambda: again.service.tick())
    assert again.apple.posts == []
    assert inbox_ids(again, IPHONE) == [] and inbox_ids(again, PIXEL) == [message.id]


def test_seen_elsewhere_takes_it_off_the_phone(tmp_path, key) -> None:
    house = make(tmp_path, key_file=key.path)
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    run(house, lambda: house.service.acknowledge(message.id, "sams-pixel"))
    run(house, lambda: house.service.tick())
    _url, body, headers = house.apple.posts[-1]
    assert body == {"aps": {"content-available": 1}, "homeframe_seen": message.id}
    assert headers["apns-push-type"] == "background" and headers["apns-priority"] == "5"
    assert len(house.apple.posts) == 2
    run(house, lambda: house.service.tick())
    assert len(house.apple.posts) == 2, "cleared once"


def test_a_token_apple_no_longer_knows_is_forgotten_and_the_check_still_has_it(
    tmp_path, key
) -> None:
    house = make(tmp_path, key_file=key.path, apple=Apple(410, "Unregistered"))
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    assert len(house.apple.posts) == 1
    assert house.service.apns.device("sams-iphone") is None
    assert inbox_ids(house, IPHONE) == [message.id]


def test_a_refusal_is_not_tried_again_on_every_tick(tmp_path, key) -> None:
    house = make(tmp_path, key_file=key.path, apple=Apple(503))
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    run(house, lambda: house.service.tick())
    assert len(house.apple.posts) == 1
    assert house.service.apns.device("sams-iphone") is not None
    assert inbox_ids(house, IPHONE) == [message.id]


def test_an_app_built_under_another_bundle_id_is_not_sent_to(tmp_path, key) -> None:
    house = make(tmp_path, key_file=key.path)
    house.service.apns.register("sams-iphone", TOKEN, "production", "com.example.homeframe")
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    assert house.apple.posts == []
    assert inbox_ids(house, IPHONE) == [message.id]


def test_a_key_file_that_is_not_a_key_sends_nothing(tmp_path) -> None:
    bad = tmp_path / "not-a-key.p8"
    bad.write_text("nothing", encoding="utf-8")
    house = make(tmp_path, key_file=bad)
    house.service.apns.register("sams-iphone", TOKEN, "production", "app.homeframe.ios")
    message = run(house, lambda: house.service.send(person="Sam", text="Hi"))
    assert house.apple.posts == []
    assert inbox_ids(house, IPHONE) == [message.id]


def test_the_provider_token_is_kept_for_a_while_then_made_again(tmp_path, key) -> None:
    now = [1_000_000.0]
    service = apns.ApnsService(SimpleNamespace(), None, clock=lambda: now[0])
    config = apns.ApnsConfig(key.path, "TESTKEY123", "TEAM123456")
    first = service.provider_token(config)
    now[0] += 60
    assert service.provider_token(config) == first
    now[0] += apns.TOKEN_SECONDS
    assert service.provider_token(config) != first
