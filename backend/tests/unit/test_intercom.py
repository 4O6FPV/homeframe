"""The intercom's calls (intercom/calls.py): who can be called, the ring, the
call and its end, the walkie-talkie leg, and the relay that keeps nothing."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.intercom.calls import (
    AUDIO_GRACE_SECONDS,
    MAX_CALL_SECONDS,
    RING_SECONDS,
    Intercom,
    IntercomError,
    attach_mqtt,
)
from homeframe.models.panel import AndroidHealth, Panel, Room
from homeframe.rules.presence import viewer_key


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@dataclass
class Panels:
    panels: dict[str, Panel] = field(default_factory=dict)
    rooms: list[Room] = field(default_factory=list)

    def list(self):
        return list(self.panels.values())

    def get(self, panel_id):
        return self.panels.get(panel_id)

    def list_rooms(self):
        return self.rooms


class Users:
    def __init__(self, *users) -> None:
        self._users = {u.id: u for u in users}

    def list_ids(self):
        return list(self._users)

    def get(self, user_id):
        return self._users.get(user_id)


class Services:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.calls: list[tuple] = []

    async def call(self, domain, service, *, service_data=None, target=None, caller=""):
        self.calls.append((domain, service, service_data, target))
        return SimpleNamespace(ok=self.ok)


class Events:
    def __init__(self) -> None:
        self.recorded: list[tuple] = []

    def record(self, panel_id, kind, **detail):
        self.recorded.append((panel_id, kind, detail))


def tablet(panel_id: str, room: str, *, auto: bool = False) -> Panel:
    return Panel(
        id=panel_id,
        name=panel_id.title(),
        room_id=room,
        intercom_auto_answer=auto,
        android=AndroidHealth(platform="android", intercom=True),
    )


def puck(entity_id: str, area: str, name: str = "Speaker") -> SimpleNamespace:
    return SimpleNamespace(
        entity_id=entity_id,
        domain="assist_satellite",
        disabled=False,
        area_id=area,
        area_name=area.title(),
        name=name,
        device_name=name,
    )


@pytest.fixture
def house():
    bus = DirectiveBus()
    heard: dict[str, list[dict]] = {}
    panels = Panels(
        panels={
            "bedside": tablet("bedside", "bedroom"),
            "lounge": tablet("lounge", "living_room"),
            "kitchenpi": Panel(id="kitchenpi", name="Kitchen Pi", room_id="kitchen"),
        },
        rooms=[
            Room(id="bedroom", name="Bedroom"),
            Room(id="living_room", name="Living room"),
            Room(id="kitchen", name="Kitchen"),
            Room(id="garage", name="Garage"),
        ],
    )
    for panel_id in ("bedside", "lounge", "kitchenpi"):
        bus.subscribe(
            panel_id, lambda d, p=panel_id: heard.setdefault(p, []).append(d), kind="agent"
        )
    alex = SimpleNamespace(
        id="alex", name="Alex", password_hash="x", person_entity_id="person.alex"
    )
    bus.subscribe(
        viewer_key("alex"), lambda d: heard.setdefault("alex", []).append(d), kind="browser"
    )
    # The operator's account, signed in from a laptop: nobody to call.
    operator = SimpleNamespace(id="ops", name="Ops", password_hash="x", person_entity_id=None)
    bus.subscribe(viewer_key("ops"), lambda d: None, kind="browser")
    asleep: set[str] = set()
    ctx = SimpleNamespace(
        directives=bus,
        panels=panels,
        users=Users(alex, operator),
        registry=SimpleNamespace(
            snapshot=SimpleNamespace(
                entities={
                    "assist_satellite.kitchen_puck": puck(
                        "assist_satellite.kitchen_puck", "kitchen"
                    ),
                    "assist_satellite.homeframe_bedside": puck(
                        "assist_satellite.homeframe_bedside", "bedroom", "Homeframe bedside"
                    ),
                }
            )
        ),
        screens=SimpleNamespace(is_night=lambda panel: panel.id in asleep),
        services=Services(),
        events=Events(),
        settings=SimpleNamespace(allowed_hosts_list=lambda: ["10.0.0.5:8080"]),
    )
    clock = Clock()
    service = Intercom(ctx, clock=clock, wall=lambda: 1_700_000_000.0)
    return SimpleNamespace(
        service=service, ctx=ctx, heard=heard, clock=clock, alex=alex, asleep=asleep
    )


def last(heard, who):
    return [d for d in heard.get(who, []) if d["type"] == "intercom"][-1]["call"]


def bedside(h):
    return h.service.screen_end(h.ctx.panels.get("bedside"))


def lounge(h):
    return h.service.screen_end(h.ctx.panels.get("lounge"))


def test_the_directory_is_rooms_with_a_microphone_or_a_puck_and_phones(house) -> None:
    rooms = house.service.directory(bedside(house))
    by_target = {r["target"]: r for r in rooms}
    # Not its own room; the Pi-only room is reached through its puck; a room
    # with nothing is not offered; the phone of a signed-in person is, an
    # account linked to nobody (the operator) is not.
    assert set(by_target) == {"room:living_room", "room:kitchen", "user:alex"}
    assert by_target["room:living_room"]["how"] == "live"
    assert by_target["room:kitchen"]["how"] == "walkie"
    assert house.service.can_talk(house.ctx.panels.get("kitchenpi")) is False


def test_a_call_rings_is_answered_relays_and_hangs_up(house) -> None:
    s, h = house.service, house
    call = s.place(bedside(h), "room:living_room")
    assert call["state"] == "ringing" and call["role"] == "caller"
    ring = last(h.heard, "lounge")
    assert ring["state"] == "ringing" and ring["role"] == "callee"
    assert ring["peer"]["name"] == "Bedside"
    s.answer(call["id"], lounge(h))
    assert last(h.heard, "bedside")["state"] == "live"

    got_bedside, got_lounge = [], []
    s.attach(call["id"], bedside(h), got_bedside.append)
    s.attach(call["id"], lounge(h), got_lounge.append)
    assert s.frame(call["id"], bedside(h), b"\x01\x02") is True
    assert got_lounge == [b"\x01\x02"] and got_bedside == []
    assert s.frame(call["id"], lounge(h), b"x" * 10_000) is False  # oversized: dropped

    s.hangup(call["id"], lounge(h))
    assert last(h.heard, "bedside")["state"] == "ended"
    assert last(h.heard, "bedside")["reason"] == "hung_up"
    assert s.frame(call["id"], bedside(h), b"\x01") is False
    kinds = [(p, d["what"]) for p, k, d in h.ctx.events.recorded if k == "intercom"]
    assert ("lounge", "ended") in kinds and ("bedside", "answered") in kinds


def test_busy_asleep_and_urgent(house) -> None:
    s, h = house.service, house
    first = s.place(bedside(h), "room:living_room")
    with pytest.raises(IntercomError) as busy:
        s.place(h.service.phone_end(h.alex), "room:living_room")
    assert busy.value.code == "busy"
    with pytest.raises(IntercomError) as twice:
        s.place(bedside(h), "user:alex")
    assert twice.value.code == "caller_busy"
    s.decline(first["id"], lounge(h))
    assert last(h.heard, "bedside")["reason"] == "declined"

    h.asleep.add("lounge")
    with pytest.raises(IntercomError) as asleep:
        s.place(bedside(h), "room:living_room")
    assert asleep.value.code == "asleep"
    urgent = s.place(bedside(h), "room:living_room", urgent=True)
    assert urgent["urgent"] is True and last(h.heard, "lounge")["state"] == "ringing"


def test_nobody_answers_and_calls_are_capped(house) -> None:
    s, h = house.service, house
    call = s.place(bedside(h), "room:living_room")
    h.clock.t += RING_SECONDS + 1
    s.tick()
    assert last(h.heard, "bedside")["reason"] == "no_answer"

    call = s.place(bedside(h), "room:living_room")
    s.answer(call["id"], lounge(h))
    s.attach(call["id"], bedside(h), lambda d: None)
    s.attach(call["id"], lounge(h), lambda d: None)
    h.clock.t += MAX_CALL_SECONDS + 1
    s.tick()
    assert last(h.heard, "lounge")["reason"] == "time_up"


def test_an_end_that_never_brings_audio_ends_the_call(house) -> None:
    s, h = house.service, house
    call = s.place(bedside(h), "room:living_room")
    s.answer(call["id"], lounge(h))
    s.attach(call["id"], bedside(h), lambda d: None)
    h.clock.t += AUDIO_GRACE_SECONDS - 1
    s.tick()
    assert last(h.heard, "bedside")["state"] == "live"
    h.clock.t += 2
    s.tick()
    assert last(h.heard, "bedside")["reason"] == "dropped"


def test_auto_answer_still_rings_through_the_bar(house) -> None:
    s, h = house.service, house
    h.ctx.panels.panels["lounge"] = tablet("lounge", "living_room", auto=True)
    call = s.place(bedside(h), "room:living_room")
    assert call["state"] == "live"
    assert last(h.heard, "lounge")["auto"] is True


def test_a_puck_gets_the_message_and_the_reply_comes_back(house) -> None:
    s, h = house.service, house
    call = s.place(bedside(h), "room:kitchen")
    assert call["mode"] == "walkie" and call["state"] == "recording"
    s.finish_recording(call["id"], bedside(h))
    assert last(h.heard, "bedside")["state"] == "sending"
    with pytest.raises(IntercomError):
        asyncio.run(s.send_clip(call["id"], bedside(h), b"not a wav"))
    wav = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 64
    sent = asyncio.run(s.send_clip(call["id"], bedside(h), wav))
    assert sent["state"] == "waiting"
    domain, verb, data, target = h.ctx.services.calls[-1]
    assert (domain, verb, target) == (
        "assist_satellite",
        "announce",
        {"entity_id": "assist_satellite.kitchen_puck"},
    )
    token = data["media_id"].rsplit("/", 1)[-1].removesuffix(".wav")
    assert data["media_id"].startswith("http://10.0.0.5:8080/api/intercom/clips/")
    assert s.clip(token) == wav
    assert s.reply("bedroom", "hi") is False  # not the room it went to
    assert s.reply("kitchen", "  Dinner's   ready ") is True
    done = last(h.heard, "bedside")
    assert done["reason"] == "replied" and done["reply"] == "Dinner's ready"


def test_voice_calls_come_from_the_screen_in_that_room(house) -> None:
    s = house.service
    call = s.voice_call("bedroom", "Living room")
    assert call["peer"]["room"] == "living_room"
    assert s.voice_hangup("bedroom") is True
    with pytest.raises(IntercomError) as none_here:
        s.voice_call("garage", "bedroom")
    assert none_here.value.code == "no_caller"


def test_home_assistants_voice_commands_arrive_over_mqtt(house) -> None:
    heard = {}
    house.ctx.mqtt = SimpleNamespace(
        listen=lambda key, topics, fn: heard.update(topics=topics, fn=fn)
    )
    house.ctx.mqtt_config = SimpleNamespace(get=lambda: SimpleNamespace(prefix="house"))
    attach_mqtt(house.ctx, house.service)
    assert heard["topics"] == [
        "house/intercom/call", "house/intercom/reply", "house/intercom/hangup"
    ]
    heard["fn"]("house/intercom/call", '{"from_area": "bedroom", "room": "living room"}')
    assert last(house.heard, "lounge")["state"] == "ringing"
    heard["fn"]("house/intercom/hangup", '{"area": "bedroom"}')
    assert last(house.heard, "lounge")["reason"] == "hung_up"
    heard["fn"]("house/intercom/call", "not json")  # logged, ignored
    heard["fn"]("house/intercom/call", '{"from_area": "garage", "room": "bedroom"}')  # refused


def test_everyone_is_one_message_on_every_rooms_speaker(house) -> None:
    s, h = house.service, house
    entities = h.ctx.registry.snapshot.entities
    # One speaker: no "Everyone" — it would be the kitchen by another name.
    assert "everyone" not in {r["target"] for r in s.directory(bedside(h))}
    entities["assist_satellite.garage_puck"] = puck("assist_satellite.garage_puck", "garage")
    assert s.directory(bedside(h))[0]["target"] == "everyone"
    call = s.place(bedside(h), "everyone")
    assert call["mode"] == "walkie" and call["state"] == "recording"
    s.finish_recording(call["id"], bedside(h))
    wav = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 64
    asyncio.run(s.send_clip(call["id"], bedside(h), wav))
    domain, verb, _data, target = h.ctx.services.calls[-1]
    assert (domain, verb) == ("assist_satellite", "announce")
    # Not the caller's own room's satellite; both other rooms' speakers.
    assert target == {
        "entity_id": ["assist_satellite.garage_puck", "assist_satellite.kitchen_puck"]
    }
