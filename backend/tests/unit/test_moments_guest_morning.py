"""A guest arrives, and the morning (moments/guest.py, moments/morning.py, #142, #155)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

from homeframe.moments import house
from homeframe.moments import settings as moment_settings
from homeframe.moments.guest import GuestRoom, evening, plan
from homeframe.moments.morning import (
    Bedroom,
    MorningMoment,
    Riser,
    Trip,
    Walk,
    follow,
    lights_out,
    next_screen,
    trip_step,
    usual,
    wake_now,
)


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


def entity(entity_id: str, area: str, device_class: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(entity_id=entity_id, domain=entity_id.split(".")[0], area_id=area,
                           disabled=False, hidden=False, device_class=device_class)


def morning_with(monkeypatch, *, settings, states, rooms, placements, clock, more=(),
                 panels=(("bed-tab", "bedroom"),), stored=None, live=False):
    """`more`: entities beside the hall's and the kitchen's light. `live`: the
    stand-in Home Assistant switches the lights it is asked to, as a real one does."""
    stored = {} if stored is None else stored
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
    entities.update({e.entity_id: e for e in more})
    calls: list = []

    class Services:
        async def call(self, domain, service, **kwargs):
            calls.append((domain, service, kwargs["target"]["entity_id"]))
            for light in kwargs["target"]["entity_id"] if live else []:
                # The live stream's times are numbers, and only the one that moved is sent.
                states[light] = {**states.get(light, {}), "last_changed": clock["t"],
                                 "state": "on" if service == "turn_on" else "off"}
            return SimpleNamespace(ok=True)

    from homeframe.messages import world

    monkeypatch.setattr(world, "household", lambda _ctx: [("person.alex", "Alex")])
    ctx = SimpleNamespace(
        panels=SimpleNamespace(
            list_rooms=lambda: [room(r, r.title()) for r in rooms],
            list=lambda: [SimpleNamespace(id=i, room_id=r, use="room") for i, r in panels],
        ),
        registry=SimpleNamespace(snapshot=SimpleNamespace(entities=entities)),
        states=SimpleNamespace(get=states.get),
        services=Services(),
        screens=Screens(),
        where=SimpleNamespace(placement=lambda e: SimpleNamespace(room=placements[e],
                                                                 confidence="high")),
    )
    moment = MorningMoment(ctx, now=lambda: clock["now"], clock=lambda: clock["t"])
    moment.house_first = 0
    monkeypatch.setattr(moment, "bedrooms", lambda: {"bedroom": clock.get("sleep")}
                        if "bedroom" in rooms else {})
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



# --- morning: the next screen you pass (#155) ----------------------------------------------------


def test_the_next_screen_is_the_first_one_after_a_bedroom_that_stayed_dark() -> None:
    rules = {"bedrooms": {"bedroom", "kids"}, "with_screens": {"bedroom", "kitchen"}}
    riser = Riser()
    # Up before the morning began: no bedroom to have left.
    assert next_screen(riser, "kitchen", woken=set(), **rules) is None
    assert next_screen(riser, "bedroom", woken=set(), **rules) is None
    # The hall has no screen: the next one, then. Once.
    assert next_screen(riser, "hall", woken=set(), **rules) is None
    assert next_screen(riser, "kitchen", woken=set(), **rules) == "kitchen"
    assert next_screen(riser, "kitchen", woken=set(), **rules) is None
    # The bedroom's own screen woke with their day: nothing more to wake.
    alone = Riser(bedroom="bedroom")
    assert next_screen(alone, "kitchen", woken={"bedroom"}, **rules) is None
    # A bedroom with no screen that "woke" still sends the day on; never to a bedroom.
    kid = Riser(bedroom="kids")
    assert next_screen(kid, "bedroom", woken={"kids"}, **rules) is None
    assert next_screen(Riser(bedroom="kids"), "kitchen", woken={"kids"}, **rules) == "kitchen"
    # Out of the house is not passing a screen.
    assert next_screen(Riser(bedroom="bedroom"), "away", woken=set(), **rules) is None


def test_one_gets_up_while_the_other_sleeps_and_the_hall_wakes_not_the_bedroom(monkeypatch) -> None:
    clock = {"now": at(6, 10), "t": 1000.0, "sleep": "asleep"}
    placements = {"person.alex": "bedroom"}
    moment, ctx, _calls, _stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states={},
        rooms=["bedroom", "hall"], placements=placements, clock=clock,
        panels=(("bed-tab", "bedroom"), ("hall-tab", "hall")))

    async def run() -> None:
        await moment.tick()
        placements["person.alex"] = "hall"  # the room still says asleep: somebody else
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert moment.woke == [("hall", "next")]
    assert ctx.screens.forced == [("hall-tab", "awake")]
    # Switched off, nothing follows anybody.
    clock2 = {"now": at(6, 10), "t": 1000.0, "sleep": "asleep"}
    placements["person.alex"] = "bedroom"
    quiet, ctx2, _c, _s = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(morning_wake_next=False), states={},
        rooms=["bedroom", "hall"], placements=placements, clock=clock2,
        panels=(("bed-tab", "bedroom"), ("hall-tab", "hall")))

    async def again() -> None:
        await quiet.tick()
        placements["person.alex"] = "hall"
        await quiet.tick()

    asyncio.run(again())
    assert ctx2.screens.forced == []


def test_first_motion_in_a_bedroom_with_no_screen_wakes_the_next_room_that_stirs(
        monkeypatch) -> None:
    clock = {"now": at(6, 10), "t": 1000.0}
    states = {"binary_sensor.kids_motion": {"state": "off"},
              "binary_sensor.hall_motion": {"state": "off"},
              "binary_sensor.kitchen_motion": {"state": "on"}}  # somebody is up already
    moment, ctx, _calls, stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states=states,
        rooms=["kids_bedroom", "hall", "kitchen"], placements={"person.alex": "kitchen"},
        clock=clock, panels=(("hall-tab", "hall"), ("kitchen-tab", "kitchen")),
        more=[entity("binary_sensor.kids_motion", "kids_bedroom", "motion"),
              entity("binary_sensor.hall_motion", "hall", "occupancy"),
              entity("binary_sensor.kitchen_motion", "kitchen", "motion")])
    monkeypatch.setattr(moment, "bedrooms", lambda: {"kids_bedroom": None})

    async def run() -> None:
        await moment.tick()
        assert ctx.screens.forced == []
        states["binary_sensor.kids_motion"] = {"state": "on"}
        await moment.tick()
        # Up, and its time is learned though it has no screen; the kitchen's
        # motion was on already and is nobody new.
        assert stored["woke"] == {"kids_bedroom": [370]}
        assert ctx.screens.forced == []
        states["binary_sensor.hall_motion"] = {"state": "on"}
        clock["t"] += 20
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert ctx.screens.forced == [("hall-tab", "awake")]
    assert moment.woke == [("hall", "next")]


def test_motion_later_than_ten_minutes_is_not_theirs(monkeypatch) -> None:
    clock = {"now": at(6, 10), "t": 1000.0}
    states = {"binary_sensor.kids_motion": {"state": "off"},
              "binary_sensor.hall_motion": {"state": "off"}}
    moment, ctx, _calls, _stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states=states,
        rooms=["kids_bedroom", "hall"], placements={}, clock=clock,
        panels=(("hall-tab", "hall"),),
        more=[entity("binary_sensor.kids_motion", "kids_bedroom", "motion"),
              entity("binary_sensor.hall_motion", "hall", "motion")])
    monkeypatch.setattr(moment, "bedrooms", lambda: {"kids_bedroom": None})

    async def run() -> None:
        await moment.tick()
        states["binary_sensor.kids_motion"] = {"state": "on"}
        await moment.tick()
        clock["t"] += 700
        states["binary_sensor.hall_motion"] = {"state": "on"}
        await moment.tick()

    asyncio.run(run())
    assert ctx.screens.forced == []


def test_a_presence_sensor_on_all_night_is_nobody_getting_up(monkeypatch) -> None:
    clock = {"now": at(5, 0), "t": 1000.0}
    states = {"binary_sensor.kids_presence": {"state": "on"},  # the sleeper, all night
              "binary_sensor.hall_motion": {"state": "off"}}
    moment, ctx, _calls, stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states=states,
        rooms=["kids_bedroom", "hall"], placements={}, clock=clock,
        panels=(("kids-tab", "kids_bedroom"), ("hall-tab", "hall")),
        more=[entity("binary_sensor.kids_presence", "kids_bedroom", "presence"),
              entity("binary_sensor.hall_motion", "hall", "motion")])
    monkeypatch.setattr(moment, "bedrooms", lambda: {"kids_bedroom": None})

    async def run() -> None:
        await moment.tick()
        await moment.tick()
        # Still there at 5 AM is not first motion: the screen stays dark.
        assert ctx.screens.forced == [] and "woke" not in stored
        clock["now"] = at(7, 5)
        states["binary_sensor.kids_presence"] = {"state": "off"}
        await moment.tick()
        assert ctx.screens.forced == []
        states["binary_sensor.kids_presence"] = {"state": "on"}  # motion that starts
        await moment.tick()

    asyncio.run(run())
    assert ctx.screens.forced == [("kids-tab", "awake")]
    assert stored["woke"] == {"kids_bedroom": [425]}


def test_a_rooms_own_sensor_counts_whatever_area_it_is_in(monkeypatch) -> None:
    clock = {"now": at(6, 10), "t": 1000.0}
    states = {"binary_sensor.radar_3": {"state": "off"},
              "binary_sensor.hall_motion": {"state": "off"}}
    moment, ctx, _calls, stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states=states,
        rooms=["kids_bedroom", "hall"], placements={}, clock=clock,
        panels=(("hall-tab", "hall"),),
        more=[entity("binary_sensor.radar_3", "", "occupancy"),  # in no area
              entity("binary_sensor.hall_motion", "hall", "motion")])
    monkeypatch.setattr(moment, "bedrooms", lambda: {"kids_bedroom": None})
    sources = {"kids_bedroom": ["binary_sensor.radar_3", "sensor.kids_people", "camera.kids"]}
    ctx.panels.get_room = lambda room: SimpleNamespace(
        id=room, occupancy_sources=sources.get(room, []))
    # Only what says on or off: a count or a camera is not read as motion.
    assert house.room_motion(ctx, "kids_bedroom") == ["binary_sensor.radar_3"]
    assert house.room_motion(ctx, "hall") == ["binary_sensor.hall_motion"]

    async def run() -> None:
        await moment.tick()
        states["binary_sensor.radar_3"] = {"state": "on"}
        await moment.tick()
        assert stored["woke"] == {"kids_bedroom": [370]}
        states["binary_sensor.hall_motion"] = {"state": "on"}
        clock["t"] += 20
        await moment.tick()

    asyncio.run(run())
    # No screen in the bedroom: the day wakes on the hall's.
    assert ctx.screens.forced == [("hall-tab", "awake")]


# --- morning: the lights go back off (#155) ------------------------------------------------------


def test_home_assistants_times_are_numbers_on_the_live_stream_and_text_elsewhere() -> None:
    assert house.changed_at({"last_changed": 1765000000.5}) == 1765000000.5
    text = "2026-12-04T06:30:00+00:00"
    assert house.changed_at({"last_changed": text}) == datetime.fromisoformat(text).timestamp()
    assert house.changed_at({"last_changed": "soon"}) is None
    assert house.changed_at(None) is None
    # The stream sends only the time that moved: the later one is the last update.
    assert house.updated_at({"last_changed": 20.0, "last_updated": 10.0}) == 20.0
    assert house.updated_at({"last_changed": 20.0, "last_updated": 30.0}) == 30.0
    assert house.updated_at({}) is None


def test_a_lit_room_goes_out_when_the_morning_is_over_and_it_has_been_empty() -> None:
    rules = {"today": True, "after_minutes": 10}
    # In the morning the lights stay on, however empty the room.
    assert lights_out(mode="end", minute=7 * 60, empty_seconds=3600, **rules) == "wait"
    # Over (10:30): out once the room has been empty long enough, and only then.
    assert lights_out(mode="end", minute=10 * 60 + 30, empty_seconds=600, **rules) == "off"
    assert lights_out(mode="end", minute=10 * 60 + 30, empty_seconds=599, **rules) == "wait"
    assert lights_out(mode="end", minute=11 * 60, empty_seconds=None, **rules) == "wait"
    # "left": behind you, in the morning too.
    assert lights_out(mode="left", minute=7 * 60, empty_seconds=600, **rules) == "off"
    assert lights_out(mode="left", minute=7 * 60, empty_seconds=None, **rules) == "wait"
    # Never, another day's, or two hours on: let go of, lit as they are.
    assert lights_out(mode="never", minute=11 * 60, empty_seconds=3600, **rules) == "forget"
    assert lights_out(mode="end", minute=12 * 60 + 30, empty_seconds=3600, **rules) == "forget"
    assert lights_out(mode="end", minute=11 * 60, today=False, empty_seconds=3600,
                      after_minutes=10) == "forget"


OLD = "2026-12-03T00:00:00+00:00"
HALL = [entity("light.hall_lamp", "hall"),
        entity("binary_sensor.hall_motion", "hall", "motion")]


def lit_hall(monkeypatch, *, settings=None, more=HALL, stored=None, **states):
    """Alex walks from the bedroom into the dark hall at 6:30 and on to the
    kitchen: Homeframe lights the hall's two lights, and the turn-on settles."""
    clock = {"now": at(6, 30), "t": T, "sleep": "awake"}
    all_states = {"sun.sun": {"state": "below_horizon"},
                  "light.hall": {"state": "off", "last_changed": OLD},
                  "light.hall_lamp": {"state": "off", "last_changed": OLD},
                  "light.kitchen": {"state": "on", "last_changed": OLD},
                  "binary_sensor.hall_motion": {"state": "off"}, **states}
    placements = {"person.alex": "bedroom"}
    settings = settings or moment_settings.MomentSettings(morning_lights=True, morning_wake=False)
    moment, ctx, calls, stored = morning_with(
        monkeypatch, settings=settings, states=all_states, rooms=["bedroom", "hall", "kitchen"],
        placements=placements, clock=clock, more=more, stored=stored, live=True)

    async def walk() -> None:
        await moment.tick()
        placements["person.alex"] = "hall"
        await moment.tick()
        await asyncio.sleep(0.01)
        placements["person.alex"] = "kitchen"
        clock["t"] = T + 15
        await moment.tick()

    return moment, ctx, calls, stored, all_states, clock, placements, walk


def later(clock, hour, minute, seconds=0.0):
    clock["now"] = at(hour, minute)
    clock["t"] = at(hour, minute).timestamp() + seconds


def test_the_lights_homeframe_lit_go_out_after_the_morning_but_not_one_somebody_changed(
        monkeypatch) -> None:
    moment, _ctx, calls, stored, states, clock, _placements, walk = lit_hall(monkeypatch)

    async def run() -> None:
        await walk()
        assert calls == [("light", "turn_on", ["light.hall", "light.hall_lamp"])]
        assert set(stored["morning_lit"]) == {"hall"}
        # Somebody dims the lamp at seven: only its last update moves.
        states["light.hall_lamp"] = {**states["light.hall_lamp"], "last_updated": T + 1800}
        for hour, minute in ((9, 0), (10, 29)):
            later(clock, hour, minute)
            await moment.tick()
        assert len(calls) == 1  # empty for hours, but the morning is not over
        later(clock, 10, 30)
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    # The untouched light goes off; the dimmed lamp is theirs. Once.
    assert calls[1:] == [("light", "turn_off", ["light.hall"])]
    assert moment.put_out == [("hall", ["light.hall"])]
    assert stored["morning_lit"] == {}
    assert "lights_left_to_house" not in stored


def ctx_of(user: str | None, ident: str = "c1") -> dict:
    return {"id": ident, "user_id": user, "parent_id": None}


def with_context(**extra):
    """The hall's lights as the live stream carries them: with who last changed each."""
    return {name: {"state": "off", "last_changed": OLD, "context": ctx_of("homeframe"), **extra}
            for name in ("light.hall", "light.hall_lamp")}


def test_adaptive_lighting_drifting_a_light_does_not_stop_it_going_out(monkeypatch) -> None:
    moment, _ctx, calls, stored, states, clock, _placements, walk = lit_hall(
        monkeypatch, **with_context())

    async def run() -> None:
        await walk()
        for n, light in enumerate(("light.hall", "light.hall_lamp")):
            # An automation (no user) dims and warms both while they stay on.
            states[light] = {**states[light], "last_updated": T + 1800 + n,
                             "context": ctx_of(None, "auto")}
        later(clock, 10, 30)
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert calls[1:] == [("light", "turn_off", ["light.hall", "light.hall_lamp"])]


def test_a_person_dimming_a_light_counts_even_if_an_automation_adjusts_it_after(
        monkeypatch) -> None:
    moment, _ctx, calls, _stored, states, clock, _placements, walk = lit_hall(
        monkeypatch, **with_context())

    async def run() -> None:
        await walk()
        # Alex dims the lamp from the Home Assistant app (their own user id) ...
        states["light.hall_lamp"] = {**states["light.hall_lamp"], "last_updated": T + 1800,
                                     "context": ctx_of("alex-id", "ui")}
        moment._on_states({"light.hall_lamp": states["light.hall_lamp"]})
        # ... then adaptive lighting adjusts it again, hiding who did last.
        states["light.hall_lamp"] = {**states["light.hall_lamp"], "last_updated": T + 1900,
                                     "context": ctx_of(None, "auto")}
        later(clock, 10, 30)
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert calls[1:] == [("light", "turn_off", ["light.hall"])]


def test_a_persons_change_is_seen_even_when_it_is_the_last_one(monkeypatch) -> None:
    moment, _ctx, calls, _stored, states, clock, _placements, walk = lit_hall(
        monkeypatch, **with_context())

    async def run() -> None:
        await walk()
        states["light.hall"] = {**states["light.hall"], "last_updated": T + 1800,
                                "context": ctx_of("alex-id", "ui")}
        later(clock, 10, 30)
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert calls[1:] == [("light", "turn_off", ["light.hall_lamp"])]


def test_the_admin_sees_which_rooms_are_tending(monkeypatch) -> None:
    moment, _ctx, _calls, _stored, states, clock, placements, walk = lit_hall(monkeypatch)

    async def run() -> None:
        await walk()
        await moment.tick()
        assert [(v["room"], v["why"]) for v in moment.tending()] == [("hall", "empty")]
        # Ten minutes empty, but the morning is not over: out at 10:30.
        assert moment.tending()[0]["at"] == clock["t"] + (at(10, 30) - clock["now"]).total_seconds()
        states["binary_sensor.hall_motion"] = {"state": "on"}
        await moment.tick()
        assert moment.tending()[0]["why"] == "occupied"
        states["binary_sensor.hall_motion"] = {"state": "off"}
        states["light.hall"] = {**states["light.hall"], "last_updated": T + 1800}
        states["light.hall_lamp"] = {**states["light.hall_lamp"], "last_updated": T + 1800}
        await moment.tick()
        assert moment.tending()[0]["why"] == "changed"
        later(clock, 10, 30)
        await moment.tick()
        assert moment.tending() == []

    asyncio.run(run())


def test_a_light_switched_off_and_on_again_by_hand_is_left_on(monkeypatch) -> None:
    moment, _ctx, calls, stored, states, clock, _placements, walk = lit_hall(monkeypatch)

    async def run() -> None:
        await walk()
        # Off and on again at eight (after the three minutes a disagreement is read in).
        for light in ("light.hall", "light.hall_lamp"):
            states[light] = {**states[light], "last_changed": T + 5400}
        later(clock, 10, 30)
        await moment.tick()
        later(clock, 10, 45)
        await moment.tick()

    asyncio.run(run())
    assert len(calls) == 1
    assert stored["morning_lit"] == {}


def test_a_room_with_somebody_in_it_waits_and_is_let_go_of_after_two_hours(monkeypatch) -> None:
    moment, _ctx, calls, stored, states, clock, placements, walk = lit_hall(monkeypatch)

    async def run() -> None:
        await walk()
        states["binary_sensor.hall_motion"] = {"state": "on"}  # a guest nobody follows
        for hour, minute in ((10, 30), (10, 45), (11, 30)):
            later(clock, hour, minute)
            await moment.tick()
        assert len(calls) == 1
        # The sensor quiet, but Alex back in the hall: still not empty.
        states["binary_sensor.hall_motion"] = {"state": "off"}
        placements["person.alex"] = "hall"
        for hour, minute in ((11, 31), (11, 50)):
            later(clock, hour, minute)
            await moment.tick()
        # Alex leaves again: empty, but not for ten minutes yet.
        placements["person.alex"] = "kitchen"
        for hour, minute in ((11, 51), (12, 0)):
            later(clock, hour, minute)
            await moment.tick()
        assert len(calls) == 1 and set(stored["morning_lit"]) == {"hall"}
        states["binary_sensor.hall_motion"] = {"state": "on"}
        later(clock, 12, 30)
        await moment.tick()

    asyncio.run(run())
    assert len(calls) == 1
    assert stored["morning_lit"] == {}


def test_a_room_with_no_sensor_stays_lit_unless_asked(monkeypatch) -> None:
    no_sensor = [entity("light.hall_lamp", "hall")]
    moment, _ctx, calls, _stored, _states, clock, _placements, walk = lit_hall(
        monkeypatch, more=no_sensor)

    async def run(moment, walk, clock) -> None:
        await walk()
        later(clock, 10, 30)
        await moment.tick()
        later(clock, 10, 45)
        await moment.tick()

    asyncio.run(run(moment, walk, clock))
    assert len(calls) == 1
    asked = moment_settings.MomentSettings(morning_lights=True, morning_wake=False,
                                           morning_lights_off_no_sensor=True)
    moment, _ctx, calls, _stored, _states, clock, _placements, walk = lit_hall(
        monkeypatch, more=no_sensor, settings=asked)
    asyncio.run(run(moment, walk, clock))
    assert calls[1:] == [("light", "turn_off", ["light.hall", "light.hall_lamp"])]


def test_as_soon_as_the_room_is_left_and_never(monkeypatch) -> None:
    left = moment_settings.MomentSettings(morning_lights=True, morning_wake=False,
                                          morning_lights_off="left",
                                          morning_lights_off_minutes=2)
    moment, _ctx, calls, stored, _states, clock, _placements, walk = lit_hall(
        monkeypatch, settings=left)

    async def run(moment, walk, clock, minutes) -> None:
        await walk()
        for minute in minutes:
            later(clock, 6, minute)
            await moment.tick()

    asyncio.run(run(moment, walk, clock, (31, 32, 34)))
    # Its own turning off is not the house disagreeing.
    assert calls[1:] == [("light", "turn_off", ["light.hall", "light.hall_lamp"])]
    assert "lights_left_to_house" not in stored
    never = moment_settings.MomentSettings(morning_lights=True, morning_wake=False,
                                           morning_lights_off="never")
    moment, _ctx, calls, stored, _states, clock, _placements, walk = lit_hall(
        monkeypatch, settings=never)
    asyncio.run(run(moment, walk, clock, (31, 32, 34, 40)))
    assert len(calls) == 1 and stored["morning_lit"] == {}


def test_a_restart_does_not_forget_what_it_lit_and_another_day_does(monkeypatch) -> None:
    moment, _ctx, calls, stored, states, clock, placements, walk = lit_hall(monkeypatch)
    asyncio.run(walk())
    assert set(stored["morning_lit"]) == {"hall"}
    # A new process, the same store.
    settings = moment_settings.MomentSettings(morning_lights=True, morning_wake=False)
    again, _ctx, calls2, stored, = morning_with(
        monkeypatch, settings=settings, states=states, rooms=["bedroom", "hall", "kitchen"],
        placements=placements, clock=clock, more=HALL, stored=stored, live=True)

    async def run(moment) -> None:
        later(clock, 10, 30)
        await moment.tick()
        later(clock, 10, 45)
        await moment.tick()

    asyncio.run(run(again))
    assert calls2 == [("light", "turn_off", ["light.hall", "light.hall_lamp"])]
    # Lit yesterday (the server was off over the morning's end): not Homeframe's any more.
    moment, _ctx, calls, stored, states, clock, placements, walk = lit_hall(monkeypatch)
    asyncio.run(walk())
    stale, _ctx, calls3, stored = morning_with(
        monkeypatch, settings=settings, states=states, rooms=["bedroom", "hall", "kitchen"],
        placements=placements, clock=clock, more=HALL, stored=stored, live=True)
    clock["now"] = datetime(2026, 12, 5, 10, 45)
    clock["t"] = clock["now"].timestamp()
    asyncio.run(stale.tick())
    assert calls3 == [] and stored["morning_lit"] == {}


def test_a_light_that_goes_off_right_after_is_the_house_disagreeing(monkeypatch) -> None:
    moment, _ctx, calls, stored, states, clock, _placements, walk = lit_hall(monkeypatch)

    async def run() -> None:
        await walk()
        clock["t"] = T + 60
        states["light.hall"] = {"state": "off", "last_changed": T + 55}
        await moment.tick()

    asyncio.run(run())
    assert len(calls) == 1
    assert set(stored["lights_left_to_house"]) == {"hall"}
    assert stored["morning_lit"] == {}


# --- the edge cases (#240, from #155): simulated mornings --------------------------------------


def test_a_wall_dimmer_is_a_hand_and_an_automation_easing_a_light_is_not() -> None:
    warm = {"brightness": 153, "color_temp_kelvin": 2700}
    before = house.shade({"attributes": warm})
    dimmer = {"state": "on", "attributes": {**warm, "brightness": 51}, "context": ctx_of(None)}
    assert house.dimmed_by_hand(before, dimmer)
    # Adaptive lighting: a small step, and the color moves with it.
    eased = {**dimmer, "attributes": {"brightness": 140, "color_temp_kelvin": 2600}}
    assert not house.dimmed_by_hand(before, eased)
    # A big step that is the color too (a scene), or brightness alone but small.
    assert not house.dimmed_by_hand(before, {**dimmer, "attributes": {
        "brightness": 51, "color_temp_kelvin": 4000}})
    assert not house.dimmed_by_hand(before, {**dimmer, "attributes": {**warm, "brightness": 120}})
    # An automation's change has its trigger as parent; a person's has a user
    # (counted already, as a person); no context, or nothing known before: not a hand.
    assert not house.dimmed_by_hand(before, {**dimmer, "context": {
        "id": "a", "user_id": None, "parent_id": "trigger"}})
    assert not house.dimmed_by_hand(before, {**dimmer, "context": ctx_of("alex-id")})
    assert not house.dimmed_by_hand(before, {k: v for k, v in dimmer.items() if k != "context"})
    assert not house.dimmed_by_hand(None, dimmer)
    assert not house.dimmed_by_hand(before, {**dimmer, "state": "off"})


def test_a_light_dimmed_at_the_wall_is_left_on_and_one_an_automation_dimmed_goes_out(
        monkeypatch) -> None:
    warm = {"brightness": 153, "color_temp_kelvin": 2700}
    moment, _ctx, calls, _stored, states, clock, _placements, walk = lit_hall(
        monkeypatch, **with_context(attributes=warm))

    def change(light: str, at: float, context: dict, **attributes) -> None:
        states[light] = {**states[light], "last_updated": at, "context": context,
                         "attributes": {**states[light]["attributes"], **attributes}}
        moment._on_states({light: states[light]})  # noqa: SLF001 - the live stream

    async def run() -> None:
        await walk()
        # 7:00 Sam turns the hall lamp's wall dimmer down: no user, no parent, brightness only.
        change("light.hall_lamp", T + 1800, ctx_of(None, "zwave"), brightness=51)
        # 7:30 a "dim the hall at half past" automation does the same to the other light.
        change("light.hall", T + 3600, {"id": "auto", "user_id": None, "parent_id": "time"},
               brightness=51)
        # 8:00 adaptive lighting eases both, color with brightness.
        for n, light in enumerate(("light.hall", "light.hall_lamp")):
            change(light, T + 5400 + n, ctx_of(None, "al"), brightness=45,
                   color_temp_kelvin=3000)
        later(clock, 10, 30)
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    # The lamp is Sam's: it stays on. The automation's light goes out.
    assert calls[1:] == [("light", "turn_off", ["light.hall"])]


def test_an_early_trip_to_the_bathroom_does_not_use_up_the_morning(monkeypatch) -> None:
    clock = {"now": at(4, 30), "t": 1000.0, "sleep": "asleep"}
    moment, ctx, _calls, stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states={}, rooms=["bedroom"],
        placements={"person.alex": "bedroom"}, clock=clock)

    async def run() -> None:
        await moment.tick()  # 4:30 asleep
        clock.update(now=at(5, 20), sleep="awake")  # up for the bathroom
        await moment.tick()
        assert moment.woke == [("bedroom", "up")] and stored["woke"] == {"bedroom": [320]}
        clock.update(now=at(5, 30), sleep="asleep")  # back to bed
        await moment.tick()
        assert stored["woke"] == {"bedroom": []}  # 5:20 was not the day
        clock.update(now=at(5, 31))
        await moment.tick()
        clock.update(now=at(7, 0), sleep="awake")  # up for good
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert moment.woke == [("bedroom", "up"), ("bedroom", "up")]
    assert ctx.screens.forced == [("bed-tab", "awake"), ("bed-tab", "awake")]
    assert stored["woke"] == {"bedroom": [420]}


def test_an_early_trip_while_the_other_sleeps_wakes_the_next_screen_again_later(
        monkeypatch) -> None:
    clock = {"now": at(5, 20), "t": 1000.0, "sleep": "asleep"}  # Sam sleeps all along
    placements = {"person.alex": "bedroom"}
    moment, ctx, _calls, stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states={},
        rooms=["bedroom", "bathroom"], placements=placements, clock=clock,
        panels=(("bed-tab", "bedroom"), ("bath-tab", "bathroom")))

    async def run() -> None:
        await moment.tick()
        placements["person.alex"] = "bathroom"  # 5:20, the bathroom's screen wakes
        await moment.tick()
        clock["now"] = at(5, 25)
        placements["person.alex"] = "bedroom"  # back to bed
        await moment.tick()
        clock["now"] = at(7, 0)
        placements["person.alex"] = "bathroom"  # up for good
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert moment.woke == [("bathroom", "next"), ("bathroom", "next")]
    assert ctx.screens.forced == [("bath-tab", "awake"), ("bath-tab", "awake")]
    assert "woke" not in stored  # the bedroom itself never woke: Sam is still asleep


def test_a_bedroom_guessed_at_low_confidence_still_sends_the_day_on(monkeypatch) -> None:
    clock = {"now": at(6, 10), "t": 1000.0, "sleep": "asleep"}
    placements = {"person.alex": "bedroom"}
    sure = {"person.alex": "low"}  # no sensor in the bedroom says it is Alex: a guess, all night
    moment, ctx, _calls, _stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states={},
        rooms=["bedroom", "hall", "kitchen"], placements=placements, clock=clock,
        panels=(("bed-tab", "bedroom"), ("hall-tab", "hall"), ("kitchen-tab", "kitchen")))
    ctx.where = SimpleNamespace(placement=lambda e: SimpleNamespace(
        room=placements[e], confidence=sure[e]))

    async def run() -> None:
        for _ in range(3):  # all morning, a guess
            await moment.tick()
        placements["person.alex"] = "kitchen"  # a guess somewhere else wakes nothing
        await moment.tick()
        assert ctx.screens.forced == []
        placements["person.alex"], sure["person.alex"] = "hall", "high"  # the hall sees Alex
        await moment.tick()
        placements["person.alex"] = "kitchen"
        await moment.tick()

    asyncio.run(run())
    # The first screen past the bedroom, once; never the bedroom's, where Sam sleeps.
    assert moment.woke == [("hall", "next")]
    assert ctx.screens.forced == [("hall-tab", "awake")]


def test_next_screen_takes_a_guess_for_the_bedroom_only_and_a_way_back_to_bed() -> None:
    rules = {"bedrooms": {"bedroom"}, "with_screens": {"bedroom", "hall"}, "woken": set()}
    riser = Riser()
    assert next_screen(riser, "bedroom", sure=False, **rules) is None
    assert riser.bedroom == "bedroom"
    assert next_screen(riser, "hall", sure=False, **rules) is None  # a guess walks nowhere
    assert next_screen(riser, "away", sure=False, **rules) is None and not riser.done
    assert next_screen(riser, "hall", **rules) == "hall" and riser.done
    # Back in a bedroom that is awake (dressing): done stays done.
    assert next_screen(riser, "bedroom", back_to_bed=set(), **rules) is None
    assert next_screen(riser, "hall", **rules) is None
    # Back in one asleep again: the next way out wakes the next screen again.
    assert next_screen(riser, "bedroom", back_to_bed={"bedroom"}, **rules) is None
    assert next_screen(riser, "hall", **rules) == "hall"


def test_a_nap_an_hour_after_getting_up_is_not_a_trip(monkeypatch) -> None:
    clock = {"now": at(4, 30), "t": 1000.0, "sleep": "asleep"}
    moment, _ctx, _calls, stored = morning_with(
        monkeypatch, settings=moment_settings.MomentSettings(), states={}, rooms=["bedroom"],
        placements={"person.alex": "bedroom"}, clock=clock)

    async def run() -> None:
        await moment.tick()
        clock.update(now=at(6, 40), sleep="awake")
        await moment.tick()
        clock.update(now=at(7, 41))
        await moment.tick()
        clock.update(now=at(7, 45), sleep="in_bed")  # back on the bed with a book
        await moment.tick()
        clock.update(now=at(8, 30), sleep="awake")
        await moment.tick()

    asyncio.run(run())
    assert moment.woke == [("bedroom", "up")]
    assert stored["woke"] == {"bedroom": [400]}


# --- a bedroom with only motion: a trip or the day (#240) ---------------------------------


def test_a_short_absence_elsewhere_that_ends_back_in_the_bedroom_is_a_trip() -> None:
    window = 15 * 60.0
    look = lambda trip, t, here, bath: trip_step(  # noqa: E731
        trip, now=t, here=here, around={"bathroom": bath}, window_seconds=window)
    # 5:20 up; out at 5:21, the bathroom's motion starts; back at 5:27.
    trip = Trip(up=0.0)
    assert look(trip, 0, True, False) == "watch"
    assert look(trip, 60, False, True) == "watch" and trip.away
    assert look(trip, 400, True, False) == "trip"
    # Out longer than the window: the day.
    trip = Trip(up=0.0)
    look(trip, 0, True, False)
    look(trip, 60, False, True)
    assert look(trip, 60 + window + 1, False, False) == "day"
    # Lying still (the bedroom quiet a while, nothing elsewhere), then a turn: not a trip.
    trip = Trip(up=0.0)
    look(trip, 0, True, False)
    assert look(trip, 300, False, False) == "watch"
    assert look(trip, 600, True, False) == "watch"
    # A motion sensor's off delay flapping (quiet under a minute) is not an absence,
    # even with somebody else moving about the house.
    trip = Trip(up=0.0)
    look(trip, 0, True, False)
    look(trip, 10, False, True)
    assert look(trip, 40, True, True) == "watch"
    # The bathroom on already when the bedroom wakes is somebody else; it has to start.
    trip = Trip(up=0.0)
    look(trip, 0, True, True)
    look(trip, 60, False, True)
    assert look(trip, 400, True, True) == "watch"


def motion_only(monkeypatch, *, stored=None, settings=None):
    clock = {"now": at(5, 0), "t": at(5, 0).timestamp()}
    states = {"binary_sensor.kids_motion": {"state": "off"},
              "binary_sensor.bath_motion": {"state": "off"}}
    moment, ctx, _calls, stored = morning_with(
        monkeypatch, settings=settings or moment_settings.MomentSettings(), states=states,
        rooms=["kids_bedroom", "bathroom"], placements={}, clock=clock,
        panels=(("kids-tab", "kids_bedroom"),), stored=stored,
        more=[entity("binary_sensor.kids_motion", "kids_bedroom", "motion"),
              entity("binary_sensor.bath_motion", "bathroom", "motion")])
    monkeypatch.setattr(moment, "bedrooms", lambda: {"kids_bedroom": None})

    async def go(hour: int, minute: int, seconds: int = 0, **motion: str) -> None:
        clock["now"] = at(hour, minute)
        clock["t"] = at(hour, minute).timestamp() + seconds
        for name, value in motion.items():
            states[f"binary_sensor.{name}_motion"] = {"state": value}
        await moment.tick()

    return moment, ctx, stored, go


def test_a_bathroom_trip_from_a_motion_only_bedroom_does_not_use_up_the_morning(
        monkeypatch) -> None:
    moment, ctx, stored, go = motion_only(monkeypatch)

    async def run() -> None:
        await go(5, 0)  # quiet
        await go(5, 20, kids="on")  # up
        assert moment.woke == [("kids_bedroom", "up")]
        assert stored["woke"] == {"kids_bedroom": [320]}
        await go(5, 21, kids="off", bath="on")  # out, and the bathroom stirs
        await go(5, 24, bath="off")
        await go(5, 26, kids="on")  # back in the bedroom: a trip
        assert stored["woke"] == {"kids_bedroom": []}
        await go(5, 27)  # the motion it came back with wakes nothing
        await go(5, 30, kids="off")  # asleep again
        await go(7, 0, kids="on")  # up for good
        await go(7, 1)

    asyncio.run(run())
    assert moment.woke == [("kids_bedroom", "up"), ("kids_bedroom", "up")]
    assert ctx.screens.forced == [("kids-tab", "awake"), ("kids-tab", "awake")]
    assert stored["woke"] == {"kids_bedroom": [420]}


def test_out_longer_than_the_window_or_back_after_the_usual_time_is_the_day(
        monkeypatch) -> None:
    moment, _ctx, stored, go = motion_only(
        monkeypatch, settings=moment_settings.MomentSettings(morning_trip_minutes=10))

    async def run() -> None:
        await go(5, 0)
        await go(5, 20, kids="on")
        await go(5, 21, kids="off", bath="on")
        await go(5, 32, bath="off")  # eleven minutes out: past the window of ten
        await go(5, 35, kids="on")  # back to get dressed

    asyncio.run(run())
    assert moment.woke == [("kids_bedroom", "up")]
    assert stored["woke"] == {"kids_bedroom": [320]}

    # Usually up at 7:00; up at 6:50 and back at 7:02 is getting ready, not a trip.
    moment, _ctx, stored, go = motion_only(monkeypatch, stored={"woke": {
        "kids_bedroom": [420, 420, 420]}})

    async def usual_morning() -> None:
        await go(6, 0)
        await go(6, 50, kids="on")
        await go(6, 51, kids="off", bath="on")
        await go(7, 2, kids="on")

    asyncio.run(usual_morning())
    assert moment.woke == [("kids_bedroom", "up")]
    assert stored["woke"] == {"kids_bedroom": [420, 420, 420, 410]}


# --- a dimmer that reports lots of tiny steps (#240) ------------------------------------


def test_a_quick_run_of_small_dimmer_steps_is_one_turn_by_hand() -> None:
    warm = {"brightness": 200, "color_temp_kelvin": 2700}
    step = lambda b, ident="z": {"state": "on", "context": ctx_of(None, ident),  # noqa: E731
                                 "attributes": {**warm, "brightness": b}}
    run, before = None, house.shade({"attributes": warm})
    hands = []
    for n, b in enumerate(range(190, 90, -10)):  # ten steps of ten, a third of a second apart
        run, by_hand = house.dimmer_step(run, before, step(b), n / 3)
        before = house.shade(step(b))
        hands.append(by_hand)
    assert not any(hands[:5]) and all(hands[5:])  # once they add up to a fifth (51)
    # The same small steps a minute and a half apart (adaptive lighting): never.
    run, before = None, house.shade({"attributes": warm})
    for n, b in enumerate(range(190, 90, -10)):
        run, by_hand = house.dimmer_step(run, before, step(b), n * 90.0)
        before = house.shade(step(b))
        assert not by_hand
    # A step with an automation behind it, or the color moving, ends the run.
    before = house.shade({"attributes": warm})
    run, _ = house.dimmer_step(None, before, step(170), 0.0)
    eased = {**step(150), "attributes": {"brightness": 150, "color_temp_kelvin": 3000}}
    assert house.dimmer_step(run, house.shade(step(170)), eased, 0.3) == (None, False)
    auto = {**step(140), "context": {"id": "a", "user_id": None, "parent_id": "trigger"}}
    assert house.dimmer_step(run, house.shade(step(170)), auto, 0.3) == (None, False)
    # One big step is still a hand, on its own.
    assert house.dimmer_step(None, house.shade({"attributes": warm}), step(120), 0.0)[1]


def test_a_dimmer_that_reports_as_it_turns_keeps_its_light_on(monkeypatch) -> None:
    warm = {"brightness": 153, "color_temp_kelvin": 2700}
    moment, _ctx, calls, _stored, states, clock, _placements, walk = lit_hall(
        monkeypatch, **with_context(attributes=warm))

    def change(light: str, at: float, context: dict, **attributes) -> None:
        clock["t"] = at
        states[light] = {**states[light], "last_updated": at, "context": context,
                         "attributes": {**states[light]["attributes"], **attributes}}
        moment._on_states({light: states[light]})  # noqa: SLF001 - the live stream

    async def run() -> None:
        await walk()
        # 7:00 Sam holds the lamp's dimmer down: eight small reports in two seconds.
        for n in range(8):
            change("light.hall_lamp", T + 1800 + n / 4, ctx_of(None, f"z{n}"),
                   brightness=153 - 8 * (n + 1))
        # Adaptive lighting nudges the other one by the same, minutes apart.
        for n in range(8):
            change("light.hall", T + 2400 + n * 120, ctx_of(None, f"al{n}"),
                   brightness=153 - 8 * (n + 1))
        later(clock, 10, 30)
        await moment.tick()
        await moment.tick()

    asyncio.run(run())
    assert calls[1:] == [("light", "turn_off", ["light.hall"])]
