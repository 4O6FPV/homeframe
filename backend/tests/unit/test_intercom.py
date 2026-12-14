"""The intercom's calls (intercom/calls.py): who can be called (a room, a
person wherever they are, everyone), the ring on several screens with one
answer, the call and its end, missed calls, quiet hours, who may call and
answer, the walkie-talkie leg, the relay that keeps nothing, and the doorbell's
ring (#135): a call from the door, with its camera, on every screen and phone."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.intercom.calls import (
    AUDIO_GRACE_SECONDS,
    CAMERA_HOLD_EVERY,
    CAMERA_HOLD_SECONDS,
    DOOR_REPLY_EVERY_SECONDS,
    DOOR_REPLY_KEEP_SECONDS,
    DOOR_REPLY_MAX,
    DOOR_RING_SECONDS,
    MAX_CALL_SECONDS,
    MAX_PICTURE_BYTES,
    MISSED_KEEP_SECONDS,
    RING_SECONDS,
    Intercom,
    IntercomError,
    attach_mqtt,
)
from homeframe.models.panel import AndroidHealth, Panel, Room, ScreenAv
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
    # Where is everyone: person entity -> a room id, "away", or absent (not placed).
    placed: dict[str, str] = {}
    # The permissions service: caller key -> the profiles that apply.
    profiles: dict[str, list] = {}
    ctx = SimpleNamespace(
        where=SimpleNamespace(
            placement=lambda entity: SimpleNamespace(room=placed.get(entity))
        ),
        permissions=SimpleNamespace(policies_for=lambda key: profiles.get(key, [])),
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
        service=service, ctx=ctx, heard=heard, clock=clock, alex=alex, asleep=asleep,
        placed=placed, profiles=profiles, bus=bus,
    )


def add_tablet(h, panel_id: str, room: str):
    """One more tablet with its app connected; its end."""
    h.ctx.panels.panels[panel_id] = tablet(panel_id, room)
    h.bus.subscribe(
        panel_id, lambda d, p=panel_id: h.heard.setdefault(p, []).append(d), kind="agent"
    )
    return h.service.screen_end(h.ctx.panels.get(panel_id))


def profile(name: str, *, ended: bool = False) -> list:
    return [SimpleNamespace(profile=name, ended=ended)]


def phone(h):
    return h.service.phone_end(h.alex)


def rang(heard, who) -> list[dict]:
    return [d["call"] for d in heard.get(who, []) if d["type"] == "intercom"]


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
    # with nothing is not offered; a person who can be reached is (here on
    # their signed-in phone), an account linked to nobody (the operator) is
    # not; with a tablet and a phone to ring, so is everyone.
    assert set(by_target) == {
        "everyone", "room:living_room", "room:kitchen", "person:person.alex"
    }
    assert by_target["person:person.alex"]["via"] == "phone"
    assert by_target["everyone"]["how"] == "live"
    assert by_target["room:living_room"]["how"] == "live"
    assert by_target["room:kitchen"]["how"] == "walkie"
    assert house.service.can_talk(house.ctx.panels.get("kitchenpi")) is False


def test_an_iphone_or_ipad_as_a_rooms_screen_is_an_end_like_a_tablet(house) -> None:
    """The iOS app (ios-app/) does a call's audio itself, as the Android app
    does, and says so the same way: `platform: "ios"` with `intercom`. Before
    it says so (no microphone permission yet) it is no end at all."""
    def ipad(said: bool | None) -> Panel:
        panel = Panel(id="lounge", name="Lounge", room_id="living_room", platform="ios",
                      android=AndroidHealth(platform="ios", intercom=said))
        house.ctx.panels.panels["lounge"] = panel
        return panel

    assert house.service.can_talk(ipad(None)) is False
    assert house.service.can_talk(ipad(True)) is True
    house.service.place(bedside(house), "room:living_room")
    ring = last(house.heard, "lounge")
    assert ring["state"] == "ringing" and ring["audio"] == "native"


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
    # Given up before anyone answered: a missed call in the living room.
    assert last(house.heard, "lounge")["reason"] == "withdrawn"
    heard["fn"]("house/intercom/call", "not json")  # logged, ignored
    heard["fn"]("house/intercom/call", '{"from_area": "garage", "room": "bedroom"}')  # refused


def test_everyone_is_one_message_on_every_rooms_speaker(house) -> None:
    s, h = house.service, house
    entities = h.ctx.registry.snapshot.entities
    # One speaker is the kitchen by another name: everyone is the tablets and
    # phones, rung at once. Speakers in two rooms: one message on all of them.
    assert s.directory(bedside(h))[0] == {
        "target": "everyone", "kind": "everyone", "name": "Everyone", "how": "live",
        "busy": False, "asleep": False,
    }
    entities["assist_satellite.garage_puck"] = puck("assist_satellite.garage_puck", "garage")
    assert s.directory(bedside(h))[0]["how"] == "walkie"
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


# --- who is called -------------------------------------------------------------


def test_a_room_rings_every_tablet_in_it_and_the_first_answer_takes_the_call(house) -> None:
    s, h = house.service, house
    second = add_tablet(h, "lounge2", "living_room")
    call = s.place(bedside(h), "room:living_room")
    # The caller sees the room while both ring.
    assert call["state"] == "ringing"
    assert call["peer"] == {
        "id": "room:living_room", "kind": "room", "name": "Living room", "room": "living_room"
    }
    assert last(h.heard, "lounge")["state"] == last(h.heard, "lounge2")["state"] == "ringing"

    # Two answers at once: the first has the call, the second is told so.
    assert s.answer(call["id"], second)["state"] == "live"
    with pytest.raises(IntercomError) as late:
        s.answer(call["id"], lounge(h))
    assert (late.value.status, late.value.code) == (409, "answered_elsewhere")
    stopped = last(h.heard, "lounge")
    assert (stopped["state"], stopped["reason"]) == ("ended", "answered_elsewhere")
    assert last(h.heard, "lounge2")["state"] == "live"
    assert last(h.heard, "bedside")["peer"]["id"] == "panel:lounge2"

    # The screen that lost carries no audio, is free for another call, and
    # hears nothing more of this one.
    with pytest.raises(IntercomError):
        s.attach(call["id"], lounge(h), lambda d: None)
    assert s.frame(call["id"], lounge(h), b"\x01") is False
    assert s.calls_for(lounge(h)) == []
    heard_before = len(h.heard["lounge"])
    s.hangup(call["id"], bedside(h))
    assert len(h.heard["lounge"]) == heard_before
    assert last(h.heard, "lounge2")["reason"] == "hung_up"


def test_a_person_is_called_where_they_are(house) -> None:
    s, h = house.service, house
    # In the living room: its tablet and their phone ring together.
    h.placed["person.alex"] = "living_room"
    reach = s.reach("person:person.alex", bedside(h))
    assert [e.key for e in reach.ends] == ["panel:lounge", "user:alex"]
    assert (reach.via, reach.room_id) == ("room", "living_room")
    call = s.place(bedside(h), "person:person.alex")
    assert call["peer"]["name"] == "Alex" and call["peer"]["kind"] == "person"
    assert last(h.heard, "lounge")["state"] == last(h.heard, "alex")["state"] == "ringing"
    s.answer(call["id"], phone(h))
    assert last(h.heard, "lounge")["reason"] == "answered_elsewhere"
    assert last(h.heard, "bedside")["peer"]["name"] == "Alex's phone"
    s.hangup(call["id"], phone(h))

    # The short form of the target is the same person.
    assert s.reach("person:alex", bedside(h)).ends == reach.ends
    # Their own phone does not ring itself, and does not list them.
    assert [e.key for e in s.reach("person:person.alex", phone(h)).ends] == ["panel:lounge"]
    assert "person:person.alex" not in {r["target"] for r in s.directory(phone(h))}

    # Away, or not placed: their phone alone.
    for where in ("away", None):
        h.placed.pop("person.alex", None)
        if where:
            h.placed["person.alex"] = where
        reach = s.reach("person:person.alex", bedside(h))
        assert [e.key for e in reach.ends] == ["user:alex"] and reach.via == "phone"


def test_a_person_in_the_askers_own_room_is_not_offered(house) -> None:
    s, h = house.service, house
    h.placed["person.alex"] = "bedroom"
    assert "person:person.alex" not in {r["target"] for r in s.directory(bedside(h))}
    # Anyone elsewhere still sees them.
    assert "person:person.alex" in {r["target"] for r in s.directory(lounge(h))}


def test_a_person_with_no_phone_open_falls_back_to_the_speaker_or_says_why(house) -> None:
    s, h = house.service, house
    # Their phone is not signed in any more.
    h.ctx.directives._subscribers.pop(viewer_key("alex"), None)  # noqa: SLF001
    # In a room with only a speaker: a spoken message there.
    h.placed["person.alex"] = "kitchen"
    entry = next(r for r in s.directory(bedside(h)) if r["target"] == "person:person.alex")
    assert (entry["how"], entry["via"], entry["room"]) == ("walkie", "speaker", "kitchen")
    assert entry["where"] == "Kitchen"
    call = s.place(bedside(h), "person:person.alex")
    assert (call["mode"], call["state"]) == ("walkie", "recording")
    s.hangup(call["id"], bedside(h))
    # In a room with nothing, away, or not placed: nobody rings, and the
    # refusal says which. The whole house is never rung to find one person.
    for where, code in (("garage", "nobody"), ("away", "away"), (None, "unplaced")):
        h.placed.pop("person.alex", None)
        if where:
            h.placed["person.alex"] = where
        with pytest.raises(IntercomError) as refused:
            s.place(bedside(h), "person:person.alex")
        assert (refused.value.status, refused.value.code) == (404, code)
        assert "person:person.alex" not in {r["target"] for r in s.directory(bedside(h))}
    with pytest.raises(IntercomError) as unknown:
        s.place(bedside(h), "person:person.nobody")
    assert unknown.value.code == "nobody"


def test_everyone_without_speakers_rings_every_screen_and_one_decline_is_not_all(house) -> None:
    s, h = house.service, house
    den = add_tablet(h, "den", "garage")
    call = s.place(bedside(h), "everyone")
    assert call["mode"] == "live" and call["peer"]["name"] == "Everyone"
    for who in ("lounge", "den", "alex"):
        assert last(h.heard, who)["state"] == "ringing"
    # One room says not now: it stops there, and rings on elsewhere.
    declined = s.decline(call["id"], den)
    assert (declined["state"], declined["reason"]) == ("ended", "declined")
    assert last(h.heard, "den")["reason"] == "declined"
    assert last(h.heard, "bedside")["state"] == "ringing"
    assert last(h.heard, "lounge")["state"] == "ringing"
    with pytest.raises(IntercomError):
        s.answer(call["id"], den)
    # The last ones decline: the call is declined.
    s.decline(call["id"], lounge(h))
    s.decline(call["id"], phone(h))
    assert last(h.heard, "bedside")["reason"] == "declined"

    # A call to one room is one party: its decline ends the call at once.
    add_tablet(h, "lounge2", "living_room")
    call = s.place(bedside(h), "room:living_room")
    s.decline(call["id"], lounge(h))
    assert last(h.heard, "lounge2")["reason"] == "declined"
    assert last(h.heard, "bedside")["reason"] == "declined"


# --- missed calls and quiet hours -------------------------------------------------


def test_a_ring_that_runs_out_or_is_given_up_is_a_missed_call(house) -> None:
    s, h = house.service, house
    add_tablet(h, "lounge2", "living_room")
    call = s.place(bedside(h), "room:living_room")
    h.clock.t += RING_SECONDS + 1
    s.tick()
    for who in ("bedside", "lounge", "lounge2"):
        assert last(h.heard, who)["reason"] == "no_answer"
    missed = s.missed(lounge(h))
    assert missed == [{
        "id": call["id"],
        "from": {"id": "panel:bedside", "kind": "screen", "name": "Bedside", "room": "bedroom"},
        "target": "room:bedroom", "why": "no_answer", "urgent": False,
        "at_ms": 1_700_000_000_000,
    }]
    assert len(s.missed(h.service.screen_end(h.ctx.panels.get("lounge2")))) == 1
    assert s.missed(bedside(h)) == []
    assert ("lounge", "missed") in [
        (p, d["what"]) for p, k, d in h.ctx.events.recorded if k == "intercom"
    ]

    # The caller hangs up while it rings: missed there too, newest first.
    call = s.place(phone(h), "room:living_room")
    s.hangup(call["id"], phone(h))
    assert last(h.heard, "lounge")["reason"] == "withdrawn"
    assert [(m["why"], m["target"]) for m in s.missed(lounge(h))] == [
        ("withdrawn", "user:alex"), ("no_answer", "room:bedroom")
    ]
    # An answered or declined call is not missed.
    call = s.place(bedside(h), "room:living_room")
    s.decline(call["id"], lounge(h))
    assert len(s.missed(lounge(h))) == 2

    # Seen, they go; unseen, they go after a day.
    s.clear_missed(lounge(h))
    assert s.missed(lounge(h)) == []
    h.clock.t += MISSED_KEEP_SECONDS + 1
    s.tick()
    assert s._missed == {}  # noqa: SLF001


def test_quiet_hours_do_not_ring_or_light_the_screen_and_leave_a_missed_call(house) -> None:
    s, h = house.service, house
    h.asleep.add("lounge")
    with pytest.raises(IntercomError) as asleep:
        s.place(bedside(h), "room:living_room")
    assert (asleep.value.status, asleep.value.code) == (409, "asleep")
    # Nothing reached the sleeping screen: no card, no chime, no light.
    assert rang(h.heard, "lounge") == []
    assert [(m["why"], m["from"]["name"]) for m in s.missed(lounge(h))] == [("quiet", "Bedside")]
    assert s.calls_for(bedside(h)) == []
    entry = next(r for r in s.directory(bedside(h)) if r["target"] == "room:living_room")
    assert entry["asleep"] is True

    # One tablet of the room asleep, one awake: only the awake one rings.
    add_tablet(h, "lounge2", "living_room")
    call = s.place(bedside(h), "room:living_room")
    assert last(h.heard, "lounge2")["state"] == "ringing"
    assert rang(h.heard, "lounge") == []
    assert call["peer"]["id"] == "panel:lounge2"
    s.hangup(call["id"], bedside(h))

    # Urgent rings both.
    call = s.place(bedside(h), "room:living_room", urgent=True)
    assert last(h.heard, "lounge")["state"] == "ringing"
    assert last(h.heard, "lounge")["urgent"] is True


def test_a_person_asleep_is_not_rung_on_their_phone_either(house, monkeypatch) -> None:
    s, h = house.service, house
    h.placed["person.alex"] = "living_room"
    monkeypatch.setattr(s, "_room_asleep", lambda room: room == "living_room")
    with pytest.raises(IntercomError) as asleep:
        s.place(bedside(h), "person:person.alex")
    assert asleep.value.code == "asleep"
    assert rang(h.heard, "alex") == [] and rang(h.heard, "lounge") == []
    assert [m["why"] for m in s.missed(phone(h))] == ["quiet"]
    call = s.place(bedside(h), "person:person.alex", urgent=True)
    assert call["state"] == "ringing" and last(h.heard, "alex")["state"] == "ringing"


# --- who may call and answer ---------------------------------------------------------


def test_a_guest_answers_but_does_not_call_and_a_kid_does_not_call_everyone(house) -> None:
    s, h = house.service, house
    h.profiles["panel:bedside"] = profile("guest")
    assert s.rights(bedside(h)) == {"call": False, "everyone": False, "answer": True}
    assert s.directory(bedside(h)) == []
    with pytest.raises(IntercomError) as refused:
        s.place(bedside(h), "room:living_room")
    assert (refused.value.status, refused.value.code) == (403, "not_permitted")
    assert rang(h.heard, "lounge") == []
    # By voice from that room as well.
    with pytest.raises(IntercomError) as by_voice:
        s.voice_call("bedroom", "Living room")
    assert by_voice.value.code == "not_permitted"
    # It still rings there, and the guest answers.
    call = s.place(lounge(h), "room:bedroom")
    assert s.answer(call["id"], bedside(h))["state"] == "live"
    s.hangup(call["id"], bedside(h))

    h.profiles["panel:bedside"] = profile("kid")
    assert "everyone" not in {r["target"] for r in s.directory(bedside(h))}
    with pytest.raises(IntercomError) as everyone:
        s.place(bedside(h), "everyone")
    assert everyone.value.code == "not_permitted"
    assert s.place(bedside(h), "room:living_room")["state"] == "ringing"

    # A person's profile is their phone's.
    h.profiles["user:alex"] = profile("guest")
    with pytest.raises(IntercomError) as from_phone:
        s.place(phone(h), "room:kitchen")
    assert from_phone.value.code == "not_permitted"


def test_a_screen_whose_access_has_ended_is_not_rung_and_cannot_answer(house) -> None:
    s, h = house.service, house
    second = add_tablet(h, "lounge2", "living_room")
    h.profiles["panel:lounge"] = profile("guest", ended=True)
    assert s.rights(lounge(h)) == {"call": False, "everyone": False, "answer": False}
    call = s.place(bedside(h), "room:living_room")
    assert rang(h.heard, "lounge") == [] and last(h.heard, "lounge2")["state"] == "ringing"
    # Access that ends while it rings: Answer is refused, the ring goes on.
    h.profiles["panel:lounge2"] = profile("guest", ended=True)
    with pytest.raises(IntercomError) as refused:
        s.answer(call["id"], second)
    assert (refused.value.status, refused.value.code) == (403, "not_permitted")
    assert last(h.heard, "bedside")["state"] == "ringing"
    s.hangup(call["id"], bedside(h))
    # With nobody left who may answer, the room is nobody to call.
    with pytest.raises(IntercomError) as nobody:
        s.place(bedside(h), "room:living_room")
    assert nobody.value.code == "nobody"


# --- the doorbell (#135) --------------------------------------------------------------


def with_pages(h, *panel_ids):
    """The screens' pages are open (a doorbell rings a page; no microphone needed)."""
    for panel_id in panel_ids or ("bedside", "lounge", "kitchenpi"):
        h.bus.subscribe(
            panel_id, lambda d, p=panel_id: h.heard.setdefault(p, []).append(d), kind="browser"
        )


def ring(h, **kwargs):
    s = h.service
    door = s.door_end("event.front_door_doorbell", "the front door")
    return s.ring_door(door, place="the front door", camera="front_door", **kwargs)


def kitchenpi(h):
    return h.service.screen_end(h.ctx.panels.get("kitchenpi"))


def test_the_doorbell_rings_every_screen_and_phone_with_the_camera(house) -> None:
    s, h = house.service, house
    with_pages(h)
    add_tablet(h, "lounge2", "living_room")
    call = ring(h)
    # The tablets, the Pi with no microphone, and the signed-in phone; not the
    # account linked to nobody.
    assert set(call.ringing) == {"panel:bedside", "panel:lounge", "panel:kitchenpi", "user:alex"}
    view = last(h.heard, "kitchenpi")
    assert (view["mode"], view["state"], view["role"]) == ("doorbell", "ringing", "callee")
    assert view["peer"] == {"id": "doorbell:event.front_door_doorbell", "kind": "doorbell",
                            "name": "the front door", "room": None}
    assert view["door"] == {"place": "the front door", "camera": "front_door", "who": None,
                            "by": None, "test": False, "silent": False, "rings": 1}
    assert view["ring_seconds"] == DOOR_RING_SECONDS
    # A page that loads while it rings asks, and is told.
    assert [c["id"] for c in s.calls_for(kitchenpi(h))] == [call.id]
    # A screen with no page open (its app alone) has nothing to draw it: not rung.
    assert "panel:lounge2" not in call.ringing
    # The door ringing again while it rings is the same call, and chimes again.
    assert ring(h) is call
    assert last(h.heard, "kitchenpi")["door"]["rings"] == 2


@pytest.fixture
def heard_moments():
    from homeframe.system import household_report as hr

    heard: list[tuple[str, str]] = []
    hr.bind(SimpleNamespace(happened=lambda moment, once="": heard.append((moment, once))))
    yield heard
    hr.bind(None)


def test_the_first_answer_takes_the_door_and_the_others_stop_ringing(house, heard_moments) -> None:
    s, h = house.service, house
    with_pages(h)
    ended: list[str] = []
    call = ring(h, on_end=lambda c: ended.append(c.reason))
    took = s.answer(call.id, kitchenpi(h))
    # Never live: the tablet app opens its microphone for a live call.
    assert (took["state"], took["reason"], took["door"]["by"]) == ("ended", "answered",
                                                                   "Kitchen Pi")
    assert took["door"]["camera"] == "front_door"
    for other in ("bedside", "lounge", "alex"):
        view = last(h.heard, other)
        assert (view["state"], view["reason"]) == ("ended", "answered_elsewhere")
        assert view["door"]["by"] == "Kitchen Pi"
    assert all(c["state"] != "live" for who in h.heard for c in rang(h.heard, who))
    with pytest.raises(IntercomError) as late:
        s.answer(call.id, bedside(h))
    assert (late.value.status, late.value.code) == (409, "answered_elsewhere")
    assert ended == ["answered"]
    # The household report counts one doorbell answered (#239).
    assert heard_moments == [("doorbell_answered", "")]
    # Nobody missed it, and every screen is free for a call at once.
    assert s.missed(bedside(h)) == [] and s.missed(kitchenpi(h)) == []
    talk = s.place(bedside(h), "room:living_room")
    assert talk["state"] == "ringing"
    # Who is there, learned a moment later, still reaches the screen that has the door.
    assert s.door_who(call.id, {"names": ["Sam"], "person": True, "package": False})
    assert last(h.heard, "kitchenpi")["door"]["who"]["names"] == ["Sam"]


def test_who_is_there_is_not_sent_to_a_screen_that_is_in_a_call_since(house) -> None:
    s, h = house.service, house
    with_pages(h)
    call = ring(h)
    s.answer(call.id, lounge(h))
    # The lounge took the door, then a call from the bedroom rings there.
    talk = s.place(bedside(h), "room:living_room")
    assert last(h.heard, "lounge")["id"] == talk["id"]
    # The tablet app stops its audio on any "ended" view: the door's is held back.
    assert s.door_who(call.id, {"names": ["Sam"], "person": True, "package": False})
    assert last(h.heard, "lounge")["id"] == talk["id"]


# --- quick replies at the door (#211) ----------------------------------------------


class Speaker:
    """The door's speaker, as moments/doorbell.py `say` answers the intercom."""

    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []
        self.why: str | None = None

    async def __call__(self, words: str, by: str) -> str | None:
        if self.why is None:
            self.said.append((words, by))
        return self.why


REPLIES = ["Be right there", "Leave it at the door", "No thanks"]


def test_a_door_without_a_speaker_has_no_replies(house) -> None:
    s, h = house.service, house
    with_pages(h)
    call = ring(h)
    assert "replies" not in last(h.heard, "kitchenpi")["door"]
    with pytest.raises(IntercomError) as none:
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert (none.value.status, none.value.code) == (409, "no_speaker")


def test_a_quick_reply_is_said_at_the_door_and_the_ring_goes_on(house) -> None:
    s, h = house.service, house
    with_pages(h)
    speaker = Speaker()
    call = ring(h, replies=REPLIES, say=speaker)
    assert last(h.heard, "kitchenpi")["door"]["replies"] == REPLIES
    view = asyncio.run(s.door_reply(call.id, kitchenpi(h), 1))
    assert speaker.said == [("Leave it at the door", "panel:kitchenpi")]
    # Still ringing, here and everywhere; every screen is told what was said.
    assert view["state"] == "ringing" and call.active
    assert set(call.ringing) == {"panel:bedside", "panel:lounge", "panel:kitchenpi", "user:alex"}
    for who in ("kitchenpi", "bedside", "alex"):
        assert last(h.heard, who)["door"]["said"] == {
            "text": "Leave it at the door", "by": "Kitchen Pi", "count": 1}
    # One at a time for the whole house, then the next.
    with pytest.raises(IntercomError) as soon:
        asyncio.run(s.door_reply(call.id, bedside(h), 0))
    assert (soon.value.status, soon.value.code) == (429, "too_soon")
    h.clock.t += DOOR_REPLY_EVERY_SECONDS
    asyncio.run(s.door_reply(call.id, bedside(h), 0))
    assert speaker.said[-1] == ("Be right there", "panel:bedside")
    # Only one of the ring's own replies.
    h.clock.t += DOOR_REPLY_EVERY_SECONDS
    with pytest.raises(IntercomError) as bad:
        asyncio.run(s.door_reply(call.id, bedside(h), 3))
    assert (bad.value.status, bad.value.code) == (422, "bad_reply")
    assert len(speaker.said) == 2


def test_only_who_the_door_rings_for_may_reply(house) -> None:
    s, h = house.service, house
    with_pages(h)
    speaker = Speaker()
    call = ring(h, replies=REPLIES, say=speaker)
    # Dismissed here: no longer this screen's door.
    s.decline(call.id, kitchenpi(h))
    with pytest.raises(IntercomError) as gone:
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert (gone.value.status, gone.value.code) == (409, "not_ringing")
    # A profile that no longer answers calls does not speak at the door either.
    h.profiles["panel:bedside"] = profile("guest", ended=True)
    with pytest.raises(IntercomError) as refused:
        asyncio.run(s.door_reply(call.id, bedside(h), 0))
    assert (refused.value.status, refused.value.code) == (403, "not_permitted")
    # A screen the door never rang knows no such call.
    stranger = add_tablet(h, "den", "garage")
    with pytest.raises(IntercomError) as unknown:
        asyncio.run(s.door_reply(call.id, stranger, 0))
    assert unknown.value.status == 404
    assert speaker.said == []


def test_a_tv_replies_while_the_door_rings_and_every_screen_is_told(house) -> None:
    # A TV is not one of the call's ends (#261): its chip's reply is said all the same.
    s, h = house.service, house
    with_pages(h)
    speaker = Speaker()
    call = ring(h, replies=REPLIES, say=speaker)
    said = asyncio.run(s.door_reply_tv(call.id, "living", "Living room TV", 2))
    assert said == {"text": "No thanks", "by": "Living room TV", "count": 1}
    assert speaker.said == [("No thanks", "tv:living")]
    assert call.active and last(h.heard, "bedside")["door"]["said"] == said
    # The house's one-at-a-time limit is shared with the screens.
    with pytest.raises(IntercomError) as soon:
        asyncio.run(s.door_reply_tv(call.id, "living", "Living room TV", 0))
    assert (soon.value.status, soon.value.code) == (429, "too_soon")
    h.clock.t += DOOR_REPLY_EVERY_SECONDS
    for bad in (3, -1, True, "1"):
        with pytest.raises(IntercomError) as none:
            asyncio.run(s.door_reply_tv(call.id, "living", "Living room TV", bad))
        assert none.value.code == "bad_reply"
    # Somebody has the door: the TV's chip is gone, and so is its say.
    s.answer(call.id, kitchenpi(h))
    with pytest.raises(IntercomError) as over:
        asyncio.run(s.door_reply_tv(call.id, "living", "Living room TV", 0))
    assert (over.value.status, over.value.code) == (409, "not_ringing")
    with pytest.raises(IntercomError) as gone:
        asyncio.run(s.door_reply_tv("nope", "living", "Living room TV", 0))
    assert gone.value.code == "not_ringing"
    # No speaker at the door: nothing to say with.
    plain = ring(h)
    with pytest.raises(IntercomError) as none:
        asyncio.run(s.door_reply_tv(plain.id, "living", "Living room TV", 0))
    assert none.value.code == "no_speaker"


def test_the_screen_that_took_the_door_replies_while_its_camera_is_up(house) -> None:
    s, h = house.service, house
    with_pages(h)
    speaker = Speaker()
    call = ring(h, replies=REPLIES, say=speaker)
    s.answer(call.id, kitchenpi(h))
    view = asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert (view["state"], view["reason"]) == ("ended", "answered")
    assert view["door"]["said"]["text"] == "Be right there"
    # The others stopped ringing: the door is the kitchen's now.
    with pytest.raises(IntercomError) as late:
        asyncio.run(s.door_reply(call.id, bedside(h), 0))
    assert (late.value.status, late.value.code) == (409, "answered_elsewhere")
    # Kept while the camera is up on that screen, then gone.
    h.clock.t += DOOR_REPLY_KEEP_SECONDS - 1
    s.tick()
    asyncio.run(s.door_reply(call.id, kitchenpi(h), 2))
    h.clock.t += 2
    s.tick()
    with pytest.raises(IntercomError) as over:
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 2))
    assert over.value.status == 404
    assert [words for words, _ in speaker.said] == ["Be right there", "No thanks"]


def test_a_speaker_that_did_not_take_it_says_so_and_may_be_tried_again(house) -> None:
    s, h = house.service, house
    with_pages(h)
    speaker = Speaker()
    call = ring(h, replies=REPLIES, say=speaker)
    speaker.why = "failed"
    with pytest.raises(IntercomError) as failed:
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert (failed.value.status, failed.value.code) == (502, "speaker_failed")
    speaker.why = "no_tts"
    with pytest.raises(IntercomError) as no_tts:
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert (no_tts.value.status, no_tts.value.code) == (503, "no_tts")
    assert "said" not in last(h.heard, "kitchenpi")["door"]
    # Nothing was said: the next tap is not made to wait.
    speaker.why = None
    asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert speaker.said == [("Be right there", "panel:kitchenpi")]


def test_a_ring_takes_only_so_many_replies(house) -> None:
    s, h = house.service, house
    with_pages(h)
    speaker = Speaker()
    call = ring(h, replies=REPLIES, say=speaker)
    for _ in range(DOOR_REPLY_MAX):
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
        h.clock.t += DOOR_REPLY_EVERY_SECONDS
    with pytest.raises(IntercomError) as enough:
        asyncio.run(s.door_reply(call.id, kitchenpi(h), 0))
    assert (enough.value.status, enough.value.code) == (429, "too_soon")
    assert len(speaker.said) == DOOR_REPLY_MAX


def test_dismissed_in_one_room_it_rings_on_in_the_others(house) -> None:
    s, h = house.service, house
    with_pages(h)
    call = ring(h)
    gone = s.decline(call.id, kitchenpi(h))
    assert (gone["state"], gone["reason"]) == ("ended", "declined")
    assert last(h.heard, "bedside")["state"] == "ringing"
    for end in (bedside(h), lounge(h)):
        s.decline(call.id, end)
    assert call.active
    ended = s.decline(call.id, phone(h))
    # Dismissed everywhere: over, and nobody's missed call.
    assert (ended["state"], ended["reason"]) == ("ended", "declined")
    assert not call.active
    assert s.missed(bedside(h)) == [] and s.missed(phone(h)) == []


def test_a_ring_nobody_took_is_a_missed_call_from_the_door(house) -> None:
    s, h = house.service, house
    with_pages(h)
    call = ring(h)
    h.clock.t += RING_SECONDS + 5
    s.tick()
    # A visitor is given longer than a call between rooms.
    assert call.state == "ringing"
    h.clock.t += DOOR_RING_SECONDS
    s.tick()
    view = last(h.heard, "kitchenpi")
    assert (view["state"], view["reason"]) == ("ended", "no_answer")
    [missed] = s.missed(kitchenpi(h))
    assert missed["from"]["kind"] == "doorbell" and missed["from"]["name"] == "the front door"
    # With its camera, to open the picture of that moment.
    assert missed["camera"] == "front_door" and missed["at_ms"] == call.started_ms
    assert (missed["why"], missed["target"]) == ("no_answer", "doorbell:event.front_door_doorbell")
    assert len(s.missed(phone(h))) == 1
    # A door is not somebody to call back.
    with pytest.raises(IntercomError) as nobody:
        s.place(bedside(h), missed["target"])
    assert nobody.value.code == "nobody"


def test_a_missed_ring_keeps_no_camera_for_a_screen_that_may_not_see_it(house) -> None:
    s, h = house.service, house
    with_pages(h)
    h.profiles["panel:lounge"] = [SimpleNamespace(profile="guest", ended=False, cameras=False)]
    ring(h)
    h.clock.t += DOOR_RING_SECONDS + 1
    s.tick()
    assert "camera" not in s.missed(lounge(h))[0]
    assert s.missed(kitchenpi(h))[0]["camera"] == "front_door"


def test_a_test_ring_is_marked_never_missed_and_can_be_one_screen_and_silent(house) -> None:
    s, h = house.service, house
    with_pages(h)
    h.asleep.add("bedside")
    call = ring(h, test=True, silent=True, only="kitchenpi")
    # One screen, not the phone, and quiet hours are still the call's own rules.
    assert set(call.ringing) == {"panel:kitchenpi"}
    view = last(h.heard, "kitchenpi")
    assert (view["door"]["test"], view["door"]["silent"]) == (True, True)
    assert rang(h.heard, "lounge") == []
    # Pressing Try it again with the sound on chimes again.
    assert ring(h, test=True, silent=False, only="kitchenpi") is call
    again = last(h.heard, "kitchenpi")["door"]
    assert (again["silent"], again["rings"]) == (False, 2)
    h.clock.t += DOOR_RING_SECONDS + 1
    s.tick()
    assert call.state == "ended"
    for end in (kitchenpi(h), bedside(h), lounge(h), phone(h)):
        assert s.missed(end) == []
    # A test of the quiet screen is not a missed ring either.
    h.asleep.add("kitchenpi")
    assert ring(h, test=True, only="kitchenpi") is None
    assert s.missed(kitchenpi(h)) == []


def test_a_test_ring_says_why_a_screen_did_not_ring_and_can_ring_anyway(house) -> None:
    s, h = house.service, house
    with_pages(h, "kitchenpi", "bedside")
    h.asleep.add("kitchenpi")
    why: list = []
    assert ring(h, test=True, only="kitchenpi", skipped=why) is None
    assert why == [{"screen": "kitchenpi", "name": kitchenpi(h).name, "why": "quiet"}]
    # No page open is said as such, for the one chosen.
    why = []
    assert ring(h, test=True, only="lounge", skipped=why) is None
    assert [(x["screen"], x["why"]) for x in why] == [("lounge", "no_page")]
    # Anyway: the chosen screen rings through quiet hours, still a test, never missed.
    why = []
    call = ring(h, test=True, silent=True, only="kitchenpi", anyway=True, skipped=why)
    assert set(call.ringing) == {"panel:kitchenpi"} and call.test and why == []
    assert last(h.heard, "kitchenpi")["door"]["silent"] is True
    s.cancel_door(call.id)
    assert s.missed(kitchenpi(h)) == []
    # A real press ignores `anyway`.
    assert ring(h, anyway=True, only="kitchenpi") is None
    assert [m["why"] for m in s.missed(kitchenpi(h))] == ["quiet"]


def test_quiet_hours_keep_the_doorbell_off_a_sleeping_screen_and_phone(house, monkeypatch) -> None:
    s, h = house.service, house
    with_pages(h)
    h.asleep.add("bedside")
    # Alex is in a room that is asleep: their phone is not rung either.
    h.placed["person.alex"] = "living_room"
    monkeypatch.setattr(s, "_room_asleep", lambda room: room == "living_room")
    call = ring(h)
    assert set(call.ringing) == {"panel:kitchenpi"}
    assert rang(h.heard, "bedside") == [] and rang(h.heard, "alex") == []
    for end in (bedside(h), lounge(h), phone(h)):
        [missed] = s.missed(end)
        assert (missed["why"], missed["from"]["kind"]) == ("quiet", "doorbell")
    # Every screen quiet: nothing rings, and each keeps the missed ring.
    s.cancel_door(call.id)
    h.asleep.add("kitchenpi")
    assert ring(h) is None
    assert s.missed(kitchenpi(h))[0]["why"] == "quiet"


def test_a_screen_places_a_call_while_the_door_rings_on_it(house) -> None:
    """#212: a doorbell ringing on a screen is not "already on a call"."""
    s, h = house.service, house
    with_pages(h, "bedside", "kitchenpi")
    door = ring(h)
    assert set(door.ringing) == {"panel:bedside", "panel:kitchenpi", "user:alex"}
    # A call that does not go through leaves the door ringing here.
    with pytest.raises(IntercomError) as nobody:
        s.place(bedside(h), "room:garage")
    assert nobody.value.code == "nobody" and "panel:bedside" in door.ringing
    view = s.place(bedside(h), "room:living_room")
    assert (view["mode"], view["state"], view["role"]) == ("live", "ringing", "caller")
    # The door stopped ringing on this screen alone, and rings on elsewhere.
    assert door.state == "ringing"
    assert set(door.ringing) == {"panel:kitchenpi", "user:alex"}
    gone = [c for c in rang(h.heard, "bedside") if c["id"] == door.id][-1]
    assert (gone["state"], gone["reason"]) == ("ended", "declined")
    assert last(h.heard, "kitchenpi")["state"] == "ringing"
    # A call of its own still holds a screen.
    with pytest.raises(IntercomError) as busy:
        s.place(bedside(h), "room:kitchen")
    assert busy.value.code == "caller_busy"


def test_the_last_screen_ringing_places_a_call_and_the_door_is_dismissed(house) -> None:
    s, h = house.service, house
    with_pages(h, "bedside")
    ended: list[str] = []
    door = ring(h, on_end=lambda c: ended.append(c.reason))
    for key in [k for k in door.ringing if k != "panel:bedside"]:
        s.decline(door.id, door.ringing[key])
    assert set(door.ringing) == {"panel:bedside"}
    s.place(bedside(h), "room:living_room")
    assert (door.state, door.reason) == ("ended", "declined") and ended == ["declined"]
    # Seen and passed over: nobody's missed call.
    assert s.missed(bedside(h)) == []


def test_a_real_ring_takes_back_a_test_ring_and_a_second_door_is_a_missed_one(house) -> None:
    """#212: the admin's Try it does not keep a visitor waiting, and a second
    door that finds the screens ringing is not lost."""
    s, h = house.service, house
    with_pages(h)
    trial = s.ring_door(s.door_end("event.test_ring", "the door"), place="the door", test=True)
    assert trial is not None and trial.state == "ringing"
    call = ring(h)
    assert (trial.state, trial.reason) == ("ended", "cancelled")
    assert set(call.ringing) == {"panel:bedside", "panel:lounge", "panel:kitchenpi", "user:alex"}
    assert s.missed(kitchenpi(h)) == []
    # The back door, while the front door rings on every screen: no ring, and
    # each keeps it as a missed doorbell with that door's camera. A profile
    # that may not see cameras keeps the words alone.
    h.profiles["panel:lounge"] = [SimpleNamespace(profile="guest", ended=False, cameras=False)]
    back = s.door_end("event.back_door_doorbell", "the back door")
    assert s.ring_door(back, place="the back door", camera="back_door") is None
    for end in (bedside(h), kitchenpi(h), phone(h)):
        [missed] = s.missed(end)
        assert (missed["why"], missed["camera"]) == ("busy", "back_door")
        assert missed["from"]["name"] == "the back door"
    [plain] = s.missed(lounge(h))
    assert plain["why"] == "busy" and "camera" not in plain
    # The front door goes on ringing; a test ring over it leaves no missed call.
    assert call.state == "ringing"
    assert s.ring_door(s.door_end("event.test_ring", "the door"), place="the door",
                       test=True) is None
    assert len(s.missed(kitchenpi(h))) == 1


def test_profiles_decide_who_is_rung_and_who_sees_the_camera(house) -> None:
    s, h = house.service, house
    with_pages(h)
    # Access that has ended: not rung. A Guest answers, but sees no camera
    # and no names.
    h.profiles["panel:bedside"] = profile("guest", ended=True)
    h.profiles["panel:lounge"] = [SimpleNamespace(profile="guest", ended=False, cameras=False)]
    call = ring(h)
    assert "panel:bedside" not in call.ringing and rang(h.heard, "bedside") == []
    s.door_who(call.id, {"names": ["Sam"], "person": True, "package": True})
    guest, pi = last(h.heard, "lounge"), last(h.heard, "kitchenpi")
    assert (guest["door"]["camera"], guest["door"]["who"]) == ("", None)
    assert pi["door"]["who"] == {"names": ["Sam"], "person": True, "package": True}
    # The same again is not sent twice.
    assert not s.door_who(call.id, {"names": ["Sam"], "person": True, "package": True})
    assert s.answer(call.id, lounge(h))["reason"] == "answered"


def test_a_screen_in_a_call_is_skipped_and_a_ring_taken_back_is_not_missed(house) -> None:
    s, h = house.service, house
    with_pages(h)
    talk = s.place(bedside(h), "room:living_room")
    s.answer(talk["id"], lounge(h))
    ended: list[str] = []
    call = ring(h, on_end=lambda c: ended.append(c.reason))
    assert set(call.ringing) == {"panel:kitchenpi", "user:alex"}
    # The house's own automation rang its screens too: ours is taken back.
    assert s.cancel_door(call.id) and not s.cancel_door(call.id)
    view = last(h.heard, "kitchenpi")
    assert (view["state"], view["reason"]) == ("ended", "cancelled")
    assert ended == ["cancelled"]
    assert s.missed(kitchenpi(h)) == [] and not s.door_open(call.id)
    # The call between the rooms went on undisturbed.
    assert last(h.heard, "lounge")["state"] == "live"


# --- the follow-ups (#197) --------------------------------------------------------


class Messages:
    """The messages service, as far as a missed call's notification needs it."""

    def __init__(self, *, refuse: bool = False) -> None:
        self.refuse = refuse
        self.sent: list[dict] = []
        self.cancelled: list[str] = []

    def send(self, **message):
        if self.refuse:
            raise ValueError("no phone")
        self.sent.append(message)
        return SimpleNamespace(id=f"m{len(self.sent)}")

    def cancel(self, message_id):
        self.cancelled.append(message_id)


def with_sam(h, *, where: str | None = None):
    """One more person, whose phone does not have Homeframe open; their phone's end."""
    sam = SimpleNamespace(id="sam", name="Sam", password_hash="x", person_entity_id="person.sam")
    h.ctx.users._users["sam"] = sam  # noqa: SLF001
    if where:
        h.placed["person.sam"] = where
    messages = Messages()
    h.service.messages = lambda: messages
    return h.service.phone_end(sam), messages


def test_who_may_call_is_the_profiles_setting(house) -> None:
    s, h = house.service, house

    def setting(name: str, level: str) -> list:
        return [SimpleNamespace(profile=name, ended=False, intercom=level)]

    # A Guest given rooms and people calls them, not everyone.
    h.profiles["panel:bedside"] = setting("guest", "rooms")
    assert s.rights(bedside(h)) == {"call": True, "everyone": False, "answer": True}
    call = s.place(bedside(h), "room:living_room")
    assert call["state"] == "ringing"
    s.hangup(call["id"], bedside(h))
    with pytest.raises(IntercomError) as everyone:
        s.place(bedside(h), "everyone")
    assert (everyone.value.status, everyone.value.code) == (403, "not_permitted")
    # A Kid given everyone is offered it; a Simple screen set to nobody only answers.
    h.profiles["panel:bedside"] = setting("kid", "everyone")
    assert s.rights(bedside(h))["everyone"] is True
    assert "everyone" in {r["target"] for r in s.directory(bedside(h))}
    h.profiles["panel:bedside"] = setting("simple", "none")
    assert s.rights(bedside(h)) == {"call": False, "everyone": False, "answer": True}
    with pytest.raises(IntercomError) as by_voice:
        s.voice_call("bedroom", "Living room")
    assert by_voice.value.code == "not_permitted"
    # A screen's profile and its owner's both apply: the stricter one decides.
    h.profiles["panel:bedside"] = [*setting("kid", "everyone"), *setting("guest", "rooms")]
    assert s.rights(bedside(h)) == {"call": True, "everyone": False, "answer": True}


def test_missed_calls_survive_a_restart_and_still_go_after_a_day(house, tmp_path) -> None:
    from homeframe.storage.json_store import JsonStore

    h = house
    wall = Clock()
    wall.t = 1_700_000_000.0
    store = JsonStore(tmp_path).collection("intercom")
    s = Intercom(h.ctx, clock=h.clock, wall=wall, store=store)
    call = s.place(bedside(h), "room:living_room")
    h.clock.t += RING_SECONDS + 1
    s.tick()
    before = s.missed(lounge(h))
    assert [m["id"] for m in before] == [call["id"]]

    # A restart an hour later: a new service on the same store lists them as they were.
    wall.t += 3600
    again = Intercom(h.ctx, clock=Clock(), wall=wall, store=store)
    assert again.missed(lounge(h)) == before
    # A day is a day from the call, not from the restart.
    again._clock.t += MISSED_KEEP_SECONDS - 3600 + 1  # noqa: SLF001
    again.tick()
    assert again.missed(lounge(h)) == []
    assert Intercom(h.ctx, clock=Clock(), wall=wall, store=store).missed(lounge(h)) == []

    # Cleared, they stay cleared; one older than a day is not read back at all.
    s.clear_missed(lounge(h))
    call = s.place(bedside(h), "room:living_room")
    s.hangup(call["id"], bedside(h))
    assert len(Intercom(h.ctx, clock=Clock(), wall=wall, store=store).missed(lounge(h))) == 1
    wall.t += MISSED_KEEP_SECONDS + 3600 + 1
    assert Intercom(h.ctx, clock=Clock(), wall=wall, store=store).missed(lounge(h)) == []
    s.clear_missed(lounge(h))
    assert store.get("missed")["ends"] == {}


def test_a_person_whose_phone_is_closed_hears_of_a_missed_call(house) -> None:
    s, h = house.service, house
    sams_phone, messages = with_sam(h, where="away")
    # Away, Homeframe closed on the phone: nobody rings, the caller is told why
    # and that the phone was told; the call is kept for the phone.
    with pytest.raises(IntercomError) as away:
        s.place(bedside(h), "person:sam")
    assert (away.value.status, away.value.code) == (404, "away")
    assert away.value.detail == {"name": "Sam", "notified": True}
    assert messages.sent == [{
        "text": "Missed call from Bedside.", "person": "person.sam", "deliver": "phone",
        "hours": 12, "sender": "Bedside", "urgent": False,
    }]
    assert [(m["why"], m["target"]) for m in s.missed(sams_phone)] == [
        ("no_answer", "room:bedroom")
    ]
    # Again within the minute: kept, not sent twice.
    with pytest.raises(IntercomError) as again:
        s.place(bedside(h), "person:sam")
    assert "notified" not in again.value.detail
    assert len(messages.sent) == 1 and len(s.missed(sams_phone)) == 2
    # Seen in Homeframe: the notification is taken off the phone.
    s.clear_missed(sams_phone)
    assert messages.cancelled == ["m1"] and s.missed(sams_phone) == []

    # In a room with a tablet, which rings and is not answered: the phone hears.
    h.clock.t += 120
    s.tick()
    h.placed["person.sam"] = "living_room"
    call = s.place(bedside(h), "person:sam", urgent=True)
    assert call["state"] == "ringing"
    s.hangup(call["id"], bedside(h))
    assert len(messages.sent) == 2 and messages.sent[-1]["urgent"] is True
    assert [m["why"] for m in s.missed(sams_phone)] == ["withdrawn"]
    assert [m["why"] for m in s.missed(lounge(h))] == ["withdrawn"]

    # A room that is asleep: kept for the morning, and nothing is sent.
    h.clock.t += 120
    s.tick()
    s._room_asleep = lambda room: room == "living_room"  # noqa: SLF001
    with pytest.raises(IntercomError) as asleep:
        s.place(bedside(h), "person:sam")
    assert asleep.value.code == "asleep" and asleep.value.detail == {"name": "Sam"}
    assert len(messages.sent) == 2
    assert [m["why"] for m in s.missed(sams_phone)] == ["quiet", "withdrawn"]


def test_a_phone_that_rang_is_not_sent_the_missed_call_again(house) -> None:
    s, h = house.service, house
    messages = Messages()
    s.messages = lambda: messages
    h.placed["person.alex"] = "living_room"
    call = s.place(bedside(h), "person:alex")
    h.clock.t += RING_SECONDS + 1
    s.tick()
    # Homeframe was open on the phone: it rang there and says so itself, once.
    assert [m["id"] for m in s.missed(phone(h))] == [call["id"]]
    assert messages.sent == []
    # A call to a room, or to everyone, is nobody's phone to tell.
    call = s.place(bedside(h), "room:living_room")
    s.hangup(call["id"], bedside(h))
    assert messages.sent == []


def test_a_person_with_no_phone_set_up_is_still_refused_plainly(house) -> None:
    s, h = house.service, house
    _phone, messages = with_sam(h, where="away")
    messages.refuse = True
    with pytest.raises(IntercomError) as away:
        s.place(bedside(h), "person:sam")
    assert away.value.code == "away" and away.value.detail == {"name": "Sam"}


def test_everyone_also_plays_on_the_screens_of_a_room_with_no_speaker(house) -> None:
    s, h = house.service, house
    entities = h.ctx.registry.snapshot.entities
    entities["assist_satellite.garage_puck"] = puck("assist_satellite.garage_puck", "garage")
    # The living room has no speaker: its tablet is a satellite of its own.
    entities["assist_satellite.homeframe_lounge"] = puck(
        "assist_satellite.homeframe_lounge", "living_room", "Homeframe lounge"
    )
    # The den has neither: a wall screen with its page open, and one without.
    h.ctx.panels.rooms.append(Room(id="den", name="Den"))
    for panel_id in ("denwall", "denoff"):
        h.ctx.panels.panels[panel_id] = Panel(id=panel_id, name=panel_id, room_id="den")
    h.bus.subscribe("denwall", lambda d: h.heard.setdefault("denwall", []).append(d),
                    kind="browser")
    h.bus.subscribe("denoff", lambda d: h.heard.setdefault("denoff", []).append(d), kind="agent")

    wav = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 64

    def send(urgent: bool = False):
        call = s.place(bedside(h), "everyone", urgent=urgent)
        assert call["mode"] == "walkie"
        asyncio.run(s.send_clip(call["id"], bedside(h), wav))
        s.hangup(call["id"], bedside(h))
        return call, h.ctx.services.calls[-1][3]["entity_id"]

    call, target = send()
    # The speakers, the living room's tablet, and never the caller's own room.
    assert target == [
        "assist_satellite.garage_puck", "assist_satellite.homeframe_lounge",
        "assist_satellite.kitchen_puck",
    ]
    played = last(h.heard, "denwall")
    assert (played["id"], played["state"], played["reason"]) == (call["id"], "ended", "message")
    assert played["role"] == "callee" and played["peer"]["name"] == "Bedside"
    token = played["clip"].removeprefix("/api/intercom/clips/").removesuffix(".wav")
    assert s.clip(token) == wav
    assert rang(h.heard, "denoff") == []
    assert ("denwall", "message") in [
        (p, d["what"]) for p, k, d in h.ctx.events.recorded if k == "intercom"
    ]

    # A screen in its night, and one whose access has ended, hear nothing; urgent
    # plays in the night anyway.
    heard = len(rang(h.heard, "denwall"))
    h.asleep.update({"denwall", "lounge"})
    _call, target = send()
    assert target == ["assist_satellite.garage_puck", "assist_satellite.kitchen_puck"]
    assert len(rang(h.heard, "denwall")) == heard
    _call, target = send(urgent=True)
    assert "assist_satellite.homeframe_lounge" in target
    assert len(rang(h.heard, "denwall")) == heard + 1
    h.asleep.clear()
    h.profiles["panel:denwall"] = profile("guest", ended=True)
    h.profiles["panel:lounge"] = profile("guest", ended=True)
    _call, target = send()
    assert target == ["assist_satellite.garage_puck", "assist_satellite.kitchen_puck"]
    assert len(rang(h.heard, "denwall")) == heard + 1


# --- a wall screen in a call, and its camera (#242) -------------------------------

NO_VIDEO = {"send": False, "receive": False, "upside_down": False}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def add_wall(h, *, calls: bool = True, camera: bool = True, microphone: bool = True,
             has_camera: bool = True, page: bool = True, auto: bool = False):
    """A wall screen in the garage with its agent (and its page) connected, a
    microphone and a camera as its agent listed them; its end."""
    h.ctx.panels.panels["wall"] = Panel(
        id="wall", name="Garage wall", room_id="garage", intercom_auto_answer=auto,
        av=ScreenAv(intercom=calls, intercom_camera=camera),
    )
    h.ctx.av = {"wall": {"devices": {
        "audio": {"ok": True, "inputs": [{"id": "mic", "name": "Mic"}] if microphone else []},
        "cameras": [{"id": "cam", "name": "Cam"}] if has_camera else [],
    }}}
    h.bus.subscribe("wall", lambda d: h.heard.setdefault("wall-agent", []).append(d), kind="agent")
    if page:
        h.bus.subscribe("wall", lambda d: h.heard.setdefault("wall", []).append(d), kind="browser")
    return h.service.screen_end(h.ctx.panels.get("wall"))


def holds(heard) -> list[int]:
    return [d["seconds"] for d in heard.get("wall-agent", []) if d["type"] == "camera_hold"]


def test_a_wall_is_an_end_only_with_its_setting_a_microphone_and_its_page(house) -> None:
    s, h = house.service, house

    def panel():
        return h.ctx.panels.get("wall")

    add_wall(h, page=False)
    assert s.can_talk(panel()) is False
    add_wall(h, calls=False)
    assert s.can_talk(panel()) is False and s.browser_audio(panel()) is False
    assert "room:garage" not in {r["target"] for r in s.directory(bedside(h))}
    add_wall(h, microphone=False)
    assert s.can_talk(panel()) is False
    add_wall(h)
    assert s.can_talk(panel()) is True and s.browser_audio(panel()) is True
    assert s.browser_audio(h.ctx.panels.get("bedside")) is False
    by_target = {r["target"]: r for r in s.directory(bedside(h))}
    assert by_target["room:garage"]["how"] == "live"


def test_a_wall_shows_its_camera_to_the_phone_it_called(house) -> None:
    s, h = house.service, house
    wall = add_wall(h)
    call = s.place(wall, "user:alex")
    # Ringing: no camera yet, on either end.
    assert call["video"] == NO_VIDEO
    assert holds(h.heard) == []
    s.answer(call["id"], phone(h))
    assert last(h.heard, "wall")["video"] == {"send": True, "receive": False, "upside_down": False}
    assert last(h.heard, "alex")["video"] == {"send": False, "receive": True, "upside_down": False}
    # Each end is told who does its audio: the page, on a wall and a phone.
    assert last(h.heard, "wall")["audio"] == "browser"
    assert last(h.heard, "alex")["audio"] == "browser"
    # The wall's agent keeps the camera for the page; the page is not told that.
    assert holds(h.heard) == [CAMERA_HOLD_SECONDS]
    assert not [d for d in h.heard["wall"] if d["type"] == "camera_hold"]

    seen, back = [], []
    s.attach_video(call["id"], phone(h), seen.append)
    s.attach_video(call["id"], wall, back.append)
    assert s.picture(call["id"], wall, JPEG) is True
    assert seen == [JPEG]
    # Too soon after the last, not a JPEG, too big, or from the end that
    # shows no camera: dropped.
    assert s.picture(call["id"], wall, JPEG) is False
    h.clock.t += 1
    assert s.picture(call["id"], wall, b"GIF89a" + b"\x00" * 20) is False
    assert s.picture(call["id"], wall, JPEG + b"\x00" * MAX_PICTURE_BYTES) is False
    assert s.picture(call["id"], phone(h), JPEG) is False
    assert seen == [JPEG] and back == []

    # Told again while the call is live, so an agent that misses the end lets go.
    s.attach(call["id"], wall, lambda data: None)
    s.attach(call["id"], phone(h), lambda data: None)
    h.clock.t += CAMERA_HOLD_EVERY
    s.tick()
    assert holds(h.heard) == [CAMERA_HOLD_SECONDS, CAMERA_HOLD_SECONDS]
    s.hangup(call["id"], phone(h))
    assert holds(h.heard)[-1] == 0
    assert last(h.heard, "wall")["video"] == NO_VIDEO
    assert s.picture(call["id"], wall, JPEG) is False
    with pytest.raises(IntercomError):
        s.attach_video(call["id"], wall, back.append)


def test_a_wall_that_answers_by_hand_is_seen_and_one_that_answers_itself_is_not(house) -> None:
    s, h = house.service, house
    wall = add_wall(h)
    call = s.place(phone(h), "room:garage")
    s.answer(call["id"], wall)
    assert last(h.heard, "wall")["video"]["send"] is True
    assert last(h.heard, "alex")["video"]["receive"] is True
    s.hangup(call["id"], wall)

    wall = add_wall(h, auto=True)
    call = s.place(phone(h), "room:garage")
    assert call["state"] == "live" and call["auto"] is True
    assert call["video"] == NO_VIDEO
    assert last(h.heard, "wall")["video"] == NO_VIDEO
    assert holds(h.heard) == [CAMERA_HOLD_SECONDS, 0]
    with pytest.raises(IntercomError):
        s.attach_video(call["id"], wall, lambda data: None)


@pytest.mark.parametrize("why", ["setting", "no_camera", "no_page", "no_cameras_right"])
def test_a_call_without_the_camera_is_a_call_all_the_same(house, why) -> None:
    s, h = house.service, house
    wall = add_wall(h, camera=why != "setting", has_camera=why != "no_camera")
    # The other end: a tablet, whose app has the audio and whose page would
    # show the picture.
    if why != "no_page":
        h.bus.subscribe("bedside", lambda d: None, kind="browser")
    if why == "no_cameras_right":
        h.profiles["panel:bedside"] = [SimpleNamespace(profile="kid", ended=False, cameras=False)]
    call = s.place(wall, "room:bedroom")
    s.answer(call["id"], bedside(h))
    assert last(h.heard, "wall")["state"] == "live"
    assert last(h.heard, "wall")["video"] == NO_VIDEO
    assert last(h.heard, "bedside")["video"] == NO_VIDEO
    assert holds(h.heard) == []
    got = []
    s.attach(call["id"], bedside(h), got.append)
    s.attach(call["id"], wall, lambda data: None)
    assert s.frame(call["id"], wall, b"\x01\x02") is True and got == [b"\x01\x02"]


def test_a_tablet_with_its_page_open_sees_the_wall(house) -> None:
    s, h = house.service, house
    wall = add_wall(h)
    # A camera mounted upside down: the wall's page is told to turn the picture.
    h.ctx.panels.get("wall").camera_stream.upside_down = True
    h.bus.subscribe("bedside", lambda d: None, kind="browser")
    call = s.place(bedside(h), "room:garage")
    s.answer(call["id"], wall)
    assert last(h.heard, "bedside")["video"] == {
        "send": False, "receive": True, "upside_down": False}
    assert last(h.heard, "bedside")["audio"] == "native"
    assert last(h.heard, "wall")["video"] == {"send": True, "receive": False, "upside_down": True}


# --- a tablet's own camera in a call (#242) -----------------------------------------


def camera_tablet(h, panel_id: str = "bedside", *, on: bool = True, app: bool = True,
                  page: bool = True, auto: bool = False, platform: str = "android"):
    """A tablet (or, `platform="ios"`, an iPhone or iPad as a room's screen)
    with its camera-in-calls switch `on`, an app that said it can send the
    front camera (`app`), and its page open (`page`); its end."""
    old = h.ctx.panels.get(panel_id)
    h.ctx.panels.panels[panel_id] = Panel(
        id=panel_id, name=old.name, room_id=old.room_id, intercom_auto_answer=auto,
        intercom_camera=on,
        android=AndroidHealth(
            platform=platform, intercom=True, intercom_camera=True if app else None),
    )
    if page:
        h.bus.subscribe(
            panel_id, lambda d: h.heard.setdefault(f"{panel_id}-page", []).append(d),
            kind="browser")
    return h.service.screen_end(h.ctx.panels.get(panel_id))


def test_a_tablet_shows_its_camera_only_while_the_call_is_live(house) -> None:
    s, h = house.service, house
    tab = camera_tablet(h)
    call = s.place(tab, "user:alex")
    # Ringing: no camera, on either end.
    assert call["video"] == NO_VIDEO
    s.answer(call["id"], phone(h))
    # The app has the camera (`native`), turned upright by the app itself.
    assert last(h.heard, "bedside")["video"] == {
        "send": True, "receive": False, "upside_down": False, "native": True, "off": False}
    assert last(h.heard, "alex")["video"] == {"send": False, "receive": True, "upside_down": False}
    # No wall agent's `camera_hold` for a tablet: the app hands over itself.
    assert not [d for d in h.heard["bedside"] if d["type"] == "camera_hold"]

    seen, back = [], []
    s.attach_video(call["id"], phone(h), seen.append)
    # The tablet's page is shown the other end's pictures; the app's socket
    # only sends, and never takes the page's place.
    s.attach_video(call["id"], tab, back.append)
    detach = s.attach_video(call["id"], tab, lambda data: None, send_only=True)
    assert s.picture(call["id"], tab, JPEG) is True
    assert seen == [JPEG] and back == []
    detach()
    assert (call["id"], tab.key) in s._pictures
    # A send-only socket is a tablet's alone.
    with pytest.raises(IntercomError):
        s.attach_video(call["id"], phone(h), seen.append, send_only=True)

    s.hangup(call["id"], phone(h))
    assert last(h.heard, "bedside")["video"] == NO_VIDEO
    h.clock.t += 1
    assert s.picture(call["id"], tab, JPEG) is False


def test_an_iphone_or_ipad_shows_its_camera_as_a_tablet_does(house) -> None:
    # The iPhone and iPad app (ios-app/ Intercom/CallCamera.swift) sends its
    # front camera the tablet's way: the app has it, the page shows its word.
    s, h = house.service, house
    pad = camera_tablet(h, platform="ios")
    call = s.place(pad, "user:alex")
    s.answer(call["id"], phone(h))
    assert last(h.heard, "bedside")["video"] == {
        "send": True, "receive": False, "upside_down": False, "native": True, "off": False}
    detach = s.attach_video(call["id"], pad, lambda data: None, send_only=True)
    seen = []
    s.attach_video(call["id"], phone(h), seen.append)
    assert s.picture(call["id"], pad, JPEG) is True and seen == [JPEG]
    detach()


def test_stop_camera_on_a_tablet_tells_the_app_and_drops_its_pictures(house) -> None:
    s, h = house.service, house
    tab = camera_tablet(h)
    call = s.place(tab, "user:alex")
    # Not while it rings: nothing changes.
    assert s.camera_off(call["id"], tab)["video"] == NO_VIDEO
    s.answer(call["id"], phone(h))
    seen = []
    s.attach_video(call["id"], phone(h), seen.append)
    told = len(rang(h.heard, "bedside"))
    view = s.camera_off(call["id"], tab)
    assert view["video"]["send"] is True and view["video"]["off"] is True
    # The app (and the page) hear it at once, and a late picture goes nowhere.
    assert len(rang(h.heard, "bedside")) == told + 1
    assert last(h.heard, "bedside")["video"]["off"] is True
    assert s.picture(call["id"], tab, JPEG) is False and seen == []
    # The other end's choice is not this one's to make.
    assert s.camera_on(call["id"], phone(h))["video"] == {
        "send": False, "receive": True, "upside_down": False}
    assert last(h.heard, "bedside")["video"]["off"] is True
    assert s.camera_on(call["id"], tab)["video"]["off"] is False
    assert s.picture(call["id"], tab, JPEG) is True and seen == [JPEG]


@pytest.mark.parametrize("why", ["switch_off", "old_app", "no_page", "auto_answer"])
def test_a_tablet_shows_no_camera_without(house, why) -> None:
    s, h = house.service, house
    tab = camera_tablet(
        h, on=why != "switch_off", app=why != "old_app", page=why != "no_page",
        auto=why == "auto_answer")
    if why == "auto_answer":
        # A call that answered itself opens the microphone, never the camera.
        call = s.place(phone(h), "room:bedroom")
    else:
        call = s.place(tab, "user:alex")
        s.answer(call["id"], phone(h))
    assert last(h.heard, "bedside")["state"] == "live"
    assert last(h.heard, "bedside")["video"] == NO_VIDEO
    assert last(h.heard, "alex")["video"] == NO_VIDEO
    with pytest.raises(IntercomError):
        s.attach_video(call["id"], tab, lambda data: None, send_only=True)


def test_two_tablets_see_each_other(house) -> None:
    s, h = house.service, house
    one = camera_tablet(h, "bedside")
    two = camera_tablet(h, "lounge")
    call = s.place(one, "room:living_room")
    s.answer(call["id"], two)
    for who in ("bedside", "lounge"):
        assert last(h.heard, who)["video"] == {
            "send": True, "receive": True, "upside_down": False, "native": True, "off": False}
    at_one, at_two = [], []
    s.attach_video(call["id"], one, at_one.append)
    s.attach_video(call["id"], two, at_two.append)
    assert s.picture(call["id"], one, JPEG) is True
    assert s.picture(call["id"], two, JPEG) is True
    assert at_one == [JPEG] and at_two == [JPEG]
