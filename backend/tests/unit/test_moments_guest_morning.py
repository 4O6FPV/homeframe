"""A guest arrives, and the morning (moments/guest.py, moments/morning.py, #142)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

from homeframe.moments import settings as moment_settings
from homeframe.moments.guest import GuestRoom, evening, plan
from homeframe.moments.morning import Bedroom, MorningMoment, Walk, follow, usual, wake_now


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 4, hour, minute)


# --- the guests' Wi-Fi --------------------------------------------------------------------


class Secrets(dict):
    def set(self, key, value):
        self[key] = value

    def has(self, key):
        return key in self

    def delete(self, key):
        self.pop(key, None)


def test_the_wifi_lives_in_the_secret_store_and_reads_as_a_code() -> None:
    ctx = SimpleNamespace(secrets=Secrets())
    assert moment_settings.wifi(ctx) is None
    moment_settings.set_wifi(ctx, "Guest; net", "pa:ss\\word", "WPA")
    details = moment_settings.wifi(ctx)
    assert details == {"ssid": "Guest; net", "password": "pa:ss\\word", "security": "WPA"}
    # A phone's camera reads it; the special characters are escaped.
    assert moment_settings.wifi_qr_text(details) == r"WIFI:T:WPA;S:Guest\; net;P:pa\:ss\\word;;"
    # No password given keeps the one kept; an empty one removes it.
    moment_settings.set_wifi(ctx, "Guests", None, "WPA")
    assert moment_settings.wifi(ctx)["password"] == "pa:ss\\word"
    moment_settings.set_wifi(ctx, "Cafe", "", "nopass")
    assert moment_settings.wifi_qr_text(moment_settings.wifi(ctx)) == "WIFI:T:nopass;S:Cafe;;"
    moment_settings.set_wifi(ctx, "", None, "WPA")
    assert moment_settings.wifi(ctx) is None and dict(ctx.secrets) == {}


# --- a guest's evening lights -------------------------------------------------------------


def test_the_evening_is_dark_and_before_bedtime() -> None:
    assert evening(at(18), True)
    assert not evening(at(18), False)
    assert not evening(at(18), None)
    assert not evening(at(23, 30), True)
    assert not evening(at(6), True)


def test_lights_come_on_when_a_stay_starts_or_the_guest_comes_in_once_an_evening() -> None:
    started = GuestRoom("guest_room", ("panel:guest-tab",))
    came_in = GuestRoom("den", ("tv:den",), occupied=True)
    already_lit = GuestRoom("loft", ("panel:loft",), occupied=True, dark_room=False)
    quiet = GuestRoom("attic", ("panel:attic",))
    rooms = [started, came_in, already_lit, quiet]
    known = {"tv:den", "panel:loft", "panel:attic"}
    assert plan(rooms, known=known, lit_today=set(), now=at(19), dark=True) == ["guest_room", "den"]
    assert plan(rooms, known=known, lit_today={"guest_room", "den"}, now=at(19), dark=True) == []
    # Not in daylight, not at night.
    assert plan(rooms, known=known, lit_today=set(), now=at(13), dark=True) == []
    assert plan(rooms, known=known, lit_today=set(), now=at(19), dark=False) == []


# --- morning: waking ------------------------------------------------------------------------


def test_a_bedroom_wakes_when_somebody_gets_up_or_at_its_usual_time() -> None:
    up = Bedroom("bedroom", sleep="awake", was_down=True)
    assert wake_now(up, minute=400, usual_minute=None) == "up"
    still = Bedroom("bedroom", sleep="asleep", was_down=True)
    # Still asleep at the usual time: the screen stays dark.
    assert wake_now(still, minute=420, usual_minute=410) is None
    in_bed = Bedroom("bedroom", sleep="in_bed", was_down=True)
    assert wake_now(in_bed, minute=420, usual_minute=410) == "usual"
    # No sleep guess: the room's first motion.
    assert wake_now(Bedroom("kids", sleep=None, moving=True), minute=380, usual_minute=None) == "up"
    assert wake_now(Bedroom("kids", sleep=None), minute=380, usual_minute=None) is None


def test_the_usual_time_needs_three_mornings() -> None:
    assert usual([400, 410]) is None
    assert usual([400, 410, 430]) == 410
    assert usual([400, 410, 430, 700]) == 420


def test_the_lights_follow_towards_the_kitchen_and_never_into_a_bedroom() -> None:
    walk = Walk(room="bedroom")
    rules = {"kitchen": "kitchen", "bedrooms": {"bedroom", "kids"}, "asleep": {"kids"},
             "left": {"office"}}
    assert follow(walk, "hall", **rules) == "hall"
    assert follow(walk, "kids", **rules) is None  # a bedroom, and asleep
    assert follow(walk, "office", **rules) is None  # left to the house
    assert follow(walk, "away", **rules) is None
    assert follow(walk, "kitchen", **rules) == "kitchen"
    walk.arrived = True
    assert follow(walk, "living_room", **rules) is None
    assert follow(Walk(room="bedroom"), "hall", kitchen=None, bedrooms=set(), asleep=set(),
                  left=set()) is None


# --- morning: the moment, with a stand-in house ------------------------------------------------


class Screens:
    def __init__(self) -> None:
        self.forced: list[tuple[str, str]] = []

    def force(self, panel_id, target, *, source):
        self.forced.append((panel_id, target))


def morning_with(monkeypatch, *, settings, states, rooms, placements, clock):
    stored: dict = {}
    monkeypatch.setattr(moment_settings, "load", lambda _ctx: settings)
    monkeypatch.setattr(moment_settings, "_learn", lambda _ctx, **c: stored.update(c))
    monkeypatch.setattr(moment_settings, "learned", lambda _ctx: dict(stored))
    room = lambda i, n: SimpleNamespace(id=i, name=n)  # noqa: E731
    entities = {
        "light.hall": SimpleNamespace(entity_id="light.hall", domain="light", area_id="hall",
                                      disabled=False, hidden=False, device_class=None),
        "light.kitchen": SimpleNamespace(entity_id="light.kitchen", domain="light",
                                         area_id="kitchen", disabled=False, hidden=False,
                                         device_class=None),
    }
    calls: list = []

    class Services:
        async def call(self, domain, service, **kwargs):
            calls.append((domain, service, kwargs["target"]["entity_id"]))
            return SimpleNamespace(ok=True)

    from homeframe.messages import world

    monkeypatch.setattr(world, "household", lambda _ctx: [("person.alex", "Alex")])
    ctx = SimpleNamespace(
        panels=SimpleNamespace(
            list_rooms=lambda: [room(r, r.title()) for r in rooms],
            list=lambda: [SimpleNamespace(id="bed-tab", room_id="bedroom", use="room")],
        ),
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities=entities)),
        states=SimpleNamespace(get=states.get),
        services=Services(),
        screens=Screens(),
        where=SimpleNamespace(placement=lambda e: SimpleNamespace(room=placements[e])),
    )
    moment = MorningMoment(ctx, now=lambda: clock["now"], clock=lambda: clock["t"])
    moment.house_first = 0
    monkeypatch.setattr(moment, "bedrooms", lambda: {"bedroom": clock.get("sleep")})
    return moment, ctx, calls, stored


def test_getting_up_wakes_the_bedroom_and_learns_the_time(monkeypatch) -> None:
    clock = {"now": at(4, 30), "t": 1000.0, "sleep": "asleep"}
    settings = moment_settings.MomentSettings()
    moment, ctx, _calls, stored = morning_with(monkeypatch, settings=settings, states={},
                                               rooms=["bedroom"],
                                               placements={"person.alex": "bedroom"},
                                               clock=clock)

    async def run() -> None:
        await moment.tick()  # the night: asleep is noted
        clock.update(now=at(6, 40), sleep="awake")
        await moment.tick()
        await moment.tick()  # once a morning

    asyncio.run(run())
    assert moment.woke == [("bedroom", "up")]
    assert ctx.screens.forced == [("bed-tab", "awake")]
    assert stored["woke"] == {"bedroom": [400]}


T = at(6, 30).timestamp()


def test_the_lights_follow_to_the_kitchen_in_the_dark(monkeypatch) -> None:
    clock = {"now": at(6, 30), "t": T, "sleep": "awake"}
    states = {"sun.sun": {"state": "below_horizon"},
              "light.hall": {"state": "off", "last_changed": "2026-12-03T00:00:00+00:00"},
              "light.kitchen": {"state": "off", "last_changed": "2026-12-03T00:00:00+00:00"}}
    placements = {"person.alex": "bedroom"}
    settings = moment_settings.MomentSettings(morning_lights=True, morning_wake=False)
    moment, _ctx, calls, _stored = morning_with(monkeypatch, settings=settings, states=states,
                                                rooms=["bedroom", "hall", "kitchen"],
                                                placements=placements, clock=clock)

    async def run() -> None:
        await moment.tick()
        placements["person.alex"] = "hall"
        await moment.tick()
        await asyncio.sleep(0.01)
        placements["person.alex"] = "kitchen"
        await moment.tick()
        await asyncio.sleep(0.01)

    asyncio.run(run())
    assert calls == [("light", "turn_on", ["light.hall"]), ("light", "turn_on", ["light.kitchen"])]
    assert moment.lit == ["hall", "kitchen"]


def test_a_room_the_house_lights_itself_is_left_to_it(monkeypatch) -> None:
    clock = {"now": at(6, 30), "t": datetime(2026, 12, 4, 6, 30, 5).timestamp(), "sleep": "awake"}
    # A motion automation turned the hall on a moment ago, as Alex walked in.
    states = {"sun.sun": {"state": "below_horizon"},
              "light.hall": {"state": "on", "last_changed": datetime(2026, 12, 4, 6, 30, 1)
                             .astimezone().isoformat()}}
    placements = {"person.alex": "bedroom"}
    settings = moment_settings.MomentSettings(morning_lights=True, morning_wake=False)
    moment, _ctx, calls, stored = morning_with(monkeypatch, settings=settings, states=states,
                                               rooms=["bedroom", "hall", "kitchen"],
                                               placements=placements, clock=clock)

    async def run() -> None:
        await moment.tick()
        placements["person.alex"] = "hall"
        await moment.tick()
        await asyncio.sleep(0.01)

    asyncio.run(run())
    assert calls == []
    assert set(stored["lights_left_to_house"]) == {"hall"}


def test_a_change_after_homeframe_lit_a_room_leaves_it_to_the_house(monkeypatch) -> None:
    clock = {"now": at(6, 30), "t": T, "sleep": "awake"}
    states = {"sun.sun": {"state": "below_horizon"},
              "light.hall": {"state": "off", "last_changed": "2026-12-03T00:00:00+00:00"}}
    placements = {"person.alex": "bedroom"}
    settings = moment_settings.MomentSettings(morning_lights=True, morning_wake=False)
    moment, _ctx, calls, stored = morning_with(monkeypatch, settings=settings, states=states,
                                               rooms=["bedroom", "hall", "kitchen"],
                                               placements=placements, clock=clock)

    async def run() -> None:
        await moment.tick()
        placements["person.alex"] = "hall"
        await moment.tick()
        await asyncio.sleep(0.01)
        # An automation (or a person) turned it off a minute later.
        clock["t"] = T + 60
        states["light.hall"] = {"state": "off", "last_changed": datetime.fromtimestamp(T + 50)
                                .astimezone().isoformat()}
        await moment.tick()

    asyncio.run(run())
    assert calls == [("light", "turn_on", ["light.hall"])]
    assert set(stored["lights_left_to_house"]) == {"hall"}

