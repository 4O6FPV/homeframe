"""A chime when a message arrives on a room's screen (messages/chime.py).

The chime is an observer of the message service: it is handed every message
and the live routes after each tick. Here the routes are written by hand, the
house is a few panels and satellites, and what is checked is what rang, where
and how: never a real sound.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.messages import chime as chime_mod
from homeframe.messages.chime import REPEAT_AFTER, SCREEN_LEVEL, MessageChime
from homeframe.messages.model import Message, MessageSettings
from homeframe.messages.route import Delivery, Route


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


class Bus:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []

    def send(self, key: str, directive: dict) -> int:
        self.sent.append((key, directive))
        return 1


class Tvs:
    def __init__(self) -> None:
        self.sent: list[tuple[dict, list[str]]] = []

    def send_tvs(self, message: dict, ids: list[str]) -> None:
        self.sent.append((message, ids))


def panel(
    pid: str, room: str, kind: str = "agent", chime: bool = True, speaker: bool = False,
    duck: bool = True,
):
    return SimpleNamespace(
        id=pid, room_id=room, kind=kind, message_chime=chime,
        tablet_speaker=SimpleNamespace(enabled=speaker, duck=duck),
    )


def satellite(entity_id: str, area: str, name: str = "Voice PE"):
    return SimpleNamespace(
        entity_id=entity_id, domain="assist_satellite", disabled=False, area_id=area,
        name=name, device_name=name,
    )


@pytest.fixture
def house(monkeypatch):
    clock = Clock()
    panels = {
        "kitchen-wall": panel("kitchen-wall", "kitchen"),
        "office-fully": panel("office-fully", "office", kind="fully"),
        "bed-tab": panel("bed-tab", "bedroom"),
    }
    sats = {
        "assist_satellite.office": satellite("assist_satellite.office", "office"),
        "assist_satellite.office_tablet": satellite(
            "assist_satellite.office_tablet", "office", name="Homeframe Office"
        ),
    }
    ctx = SimpleNamespace(
        directives=Bus(),
        house=Tvs(),
        panels=SimpleNamespace(get=panels.get),
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities=sats)),
    )
    service = SimpleNamespace(settings=MessageSettings())
    asleep: set[str] = set()
    monkeypatch.setattr(MessageChime, "_asleep", lambda self, room: room in asleep)
    monkeypatch.setattr(MessageChime, "_tv_room", lambda self, tv: "kitchen")
    chime = MessageChime(ctx, service, clock=clock)
    played = []
    real_play = chime.play
    chime.play = lambda ring: (played.append(ring), real_play(ring))  # type: ignore[method-assign]
    clock.now += 1
    return SimpleNamespace(
        ctx=ctx, service=service, chime=chime, clock=clock, panels=panels, asleep=asleep,
        played=played,
    )


def message(mid: str = "a" * 12, *, sent_at: float = 1_000_001.0, **over) -> Message:
    fields = dict(
        id=mid, to_kind="person", to="person.sam", to_name="Sam", text="Hi",
        sent_at=sent_at, expires_at=sent_at + 3600, status="showing",
    )
    fields.update(over)
    return Message(**fields)


def screen(key: str, masked: bool = False) -> Delivery:
    return Delivery(key, key, "screen", masked)


def tick(house, messages: list[Message], routes: dict[str, Route]) -> None:
    house.chime({m.id: m for m in messages}, routes)


def test_a_message_chimes_once_on_the_screen_it_arrives_on(house) -> None:
    m = message()
    route = Route((screen("kitchen-wall"),), "On the screens in Kitchen")
    tick(house, [m], {m.id: route})
    tick(house, [m], {m.id: route})  # the next tick, the same screen: nothing
    assert [r.screens for r in house.played] == [("kitchen-wall",)]
    [(key, directive)] = house.ctx.directives.sent
    assert key == "kitchen-wall"
    assert directive == {
        "type": "message_chime", "id": m.id, "urgent": False, "repeat": False,
        "level": SCREEN_LEVEL,
    }
    assert SCREEN_LEVEL <= 0.2, "soft: a bedside tablet's stream is at 100%"


def test_a_tablet_used_as_a_speaker_dips_its_music_for_the_chime(house) -> None:
    house.panels["bed-tab"] = panel("bed-tab", "bedroom", speaker=True)
    m = message()
    tick(house, [m], {m.id: Route((screen("bed-tab"),), "On the screens in Bedroom")})
    sent = house.ctx.directives.sent
    assert [d["type"] for _, d in sent] == ["message_chime", "speaker_duck"]
    duck = {"type": "speaker_duck", "seconds": chime_mod.SPEAKER_DUCK_SECONDS}
    assert sent[1] == ("bed-tab", duck)


def test_a_speaker_tablet_with_ducking_off_keeps_its_music_up(house) -> None:
    house.panels["bed-tab"] = panel("bed-tab", "bedroom", speaker=True, duck=False)
    m = message()
    tick(house, [m], {m.id: Route((screen("bed-tab"),), "On the screens in Bedroom")})
    assert [d["type"] for _, d in house.ctx.directives.sent] == ["message_chime"]


def test_it_chimes_again_only_where_it_moves_to(house) -> None:
    m = message()
    tick(house, [m], {m.id: Route((screen("kitchen-wall"),))})
    tick(house, [m], {m.id: Route((screen("bed-tab"),))})
    tick(house, [m], {m.id: Route((screen("kitchen-wall"),))})  # back: heard there already
    assert [r.screens for r in house.played] == [("kitchen-wall",), ("bed-tab",)]


def test_a_silent_message_and_the_house_setting_off_never_chime(house) -> None:
    quiet = message("b" * 12, silent=True)
    tick(house, [quiet], {quiet.id: Route((screen("kitchen-wall"),))})
    house.service.settings = MessageSettings(chime=False)
    m = message()
    tick(house, [m], {m.id: Route((screen("kitchen-wall"),))})
    assert house.played == []


def test_a_screen_with_its_chime_off_is_left_out(house) -> None:
    house.panels["kitchen-wall"].message_chime = False
    m = message()
    tick(house, [m], {m.id: Route((screen("kitchen-wall"), screen("bed-tab")))})
    assert [r.screens for r in house.played] == [("bed-tab",)]


def test_a_phone_never_chimes_here(house) -> None:
    m = message()
    phone = Delivery("sams-pixel", "Sam's phone", "phone")
    tick(house, [m], {m.id: Route((phone,), "On Sam's phone")})
    assert house.played == [] and house.ctx.directives.sent == []


def test_a_private_message_on_every_screen_does_not_chime_unless_urgent(house) -> None:
    m = message()
    tick(house, [m], {m.id: Route((screen("kitchen-wall", True), screen("bed-tab", True)))})
    assert house.played == []
    u = message("c" * 12, urgent=True)
    tick(house, [u], {u.id: Route((screen("kitchen-wall", True),))})
    assert [r.screens for r in house.played] == [("kitchen-wall",)]


def test_an_urgent_one_unseen_chimes_once_more_after_30_seconds(house) -> None:
    m = message(urgent=True)
    route = Route((screen("kitchen-wall"),))
    tick(house, [m], {m.id: route})
    house.clock.now += REPEAT_AFTER - 1
    tick(house, [m], {m.id: route})
    assert len(house.played) == 1
    house.clock.now += 1
    tick(house, [m], {m.id: route})
    house.clock.now += REPEAT_AFTER * 3
    tick(house, [m], {m.id: route})
    assert [(r.screens, r.repeat) for r in house.played] == [
        (("kitchen-wall",), False), (("kitchen-wall",), True),
    ]


def test_a_plain_message_never_repeats(house) -> None:
    m = message()
    route = Route((screen("kitchen-wall"),))
    tick(house, [m], {m.id: route})
    house.clock.now += REPEAT_AFTER * 4
    tick(house, [m], {m.id: route})
    assert len(house.played) == 1


def test_a_seen_message_does_not_repeat(house) -> None:
    m = message(urgent=True)
    tick(house, [m], {m.id: Route((screen("kitchen-wall"),))})
    house.clock.now += REPEAT_AFTER + 1
    seen = m.model_copy(update={"status": "seen"})
    tick(house, [seen], {})
    assert len(house.played) == 1


def test_a_tv_plays_its_own_soft_chime(house) -> None:
    m = message()
    tv = Delivery("kitchen-tv", "Kitchen TV", "tv")
    tick(house, [m], {m.id: Route((tv,))})
    assert house.ctx.house.sent == [
        ({"action": "chime", "data": {"key": f"msg:{m.id}"}}, ["kitchen-tv"])
    ]


def test_a_screen_that_cannot_sound_uses_the_rooms_speaker(house, monkeypatch) -> None:
    monkeypatch.setattr(MessageChime, "_spawn", lambda self, coro: coro.close())
    m = message()
    tick(house, [m], {m.id: Route((screen("office-fully"),))})
    # The Homeframe tablet app's own satellite is a screen, not the room's speaker.
    assert [r.speakers for r in house.played] == [("assist_satellite.office",)]
    assert house.ctx.directives.sent == []


def test_the_speaker_is_quiet_in_a_room_asleep_unless_urgent(house, monkeypatch) -> None:
    monkeypatch.setattr(MessageChime, "_spawn", lambda self, coro: coro.close())
    house.asleep.add("office")
    m = message()
    tick(house, [m], {m.id: Route((screen("office-fully"),))})
    assert house.played == []
    u = message("d" * 12, urgent=True)
    tick(house, [u], {u.id: Route((screen("office-fully"),))})
    assert [r.speakers for r in house.played] == [("assist_satellite.office",)]


async def test_the_speaker_chime_is_an_announcement_with_no_preannounce(house) -> None:
    calls = []

    class Services:
        async def call(self, domain, service, **kwargs):
            calls.append((domain, service, kwargs))
            return SimpleNamespace(ok=True)

    house.ctx.services = Services()
    house.ctx.settings = SimpleNamespace(allowed_hosts_list=["10.0.0.5:8080"], port=8080)
    await house.chime._announce(["assist_satellite.office"])
    assert calls == [(
        "assist_satellite", "announce",
        {
            "service_data": {
                "media_id": "http://10.0.0.5:8080/api/voice/chime.wav", "preannounce": False,
            },
            "target": {"entity_id": ["assist_satellite.office"]},
            "caller": chime_mod.CALLER,
        },
    )]


def test_messages_from_before_a_restart_do_not_chime(house) -> None:
    old = message(sent_at=900_000.0)
    tick(house, [old], {old.id: Route((screen("kitchen-wall"),))})
    assert house.played == []
