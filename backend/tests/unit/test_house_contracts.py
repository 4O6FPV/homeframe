"""Home Assistant's house_alert / display_request, as the panels receive them."""

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.alerts.house import HouseActionError, HouseContracts


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class Bus:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.popups: list[tuple[str, dict, float]] = []

    def send(self, panel_id, directive):
        self.sent.append((panel_id, directive))
        return 1

    def popup(self, panel_id, widget, *, duration=30.0, dismiss_on="tap", label=None):
        self.popups.append((panel_id, widget, duration))
        return 1


def make():
    pushes: list[int] = []
    panels = [SimpleNamespace(id="kitchen", room_id="kitchen"),
              SimpleNamespace(id="bedroom", room_id="bedroom"),
              SimpleNamespace(id="desk", room_id=None)]
    ctx = SimpleNamespace(
        panels=SimpleNamespace(list=lambda: panels),
        directives=Bus(),
        alert_watcher=SimpleNamespace(push=lambda: pushes.append(1)),
    )
    clock = Clock()
    return HouseContracts(ctx, clock=clock), ctx, clock, pushes


def event(**data):
    return {"event_type": "house_alert", "data": data}


def test_a_raised_key_reaches_the_panels_and_its_clear_removes_it():
    house, _ctx, clock, pushes = make()
    house.on_house_alert(event(key="washer", title="Washer is done", message="Move it",
                               severity="info", kind="laundry"))
    wire = house.wire()
    assert wire[0]["rule_id"] == "house:washer"
    assert wire[0]["text"] == "Washer is done — Move it"
    assert wire[0]["severity"] == "info"
    clock.t += 60
    house.on_house_alert(event(key="washer", title="Washer is done", severity="info"))
    assert house.wire()[0]["seconds"] == 60, "a repeat keeps its age"
    house.on_house_alert(event(key="washer", clear=True))
    assert house.wire() == []
    assert len(pushes) == 3


def test_severity_maps_onto_the_panels_three_levels():
    house, *_ = make()
    for level, expected in [("info", "info"), ("warn", "warning"), ("alert", "critical"),
                            ("critical", "critical")]:
        house.on_house_alert(event(key=level, title=level, severity=level))
        assert next(a for a in house.wire() if a["key"] == level)["severity"] == expected


def test_a_time_limited_alert_expires_on_its_own():
    house, _ctx, clock, _ = make()
    house.on_house_alert(event(key="timer", title="Timer", seconds=120))
    clock.t += 119
    house.expire()
    assert house.wire()
    clock.t += 2
    house.expire()
    assert house.wire() == []


def test_an_event_without_a_key_is_ignored():
    house, _ctx, _clock, pushes = make()
    house.on_house_alert(event(title="no key"))
    assert house.wire() == [] and pushes == []


def test_a_camera_goes_up_on_the_panels_in_those_rooms_only():
    house, ctx, *_ = make()
    house.on_display_request({"data": {"what": "camera", "camera": "front_porch",
                                       "rooms": "kitchen,bedroom", "seconds": 45}})
    assert [(p, w["config"]["camera"], d) for p, w, d in ctx.directives.popups] == [
        ("kitchen", "front_porch", 45.0), ("bedroom", "front_porch", 45.0)]


def test_all_rooms_reaches_every_panel_and_clear_takes_it_down():
    house, ctx, *_ = make()
    house.on_display_request({"data": {"what": "clear", "rooms": "all"}})
    assert sorted(p for p, d in ctx.directives.sent if d["type"] == "dismiss_overlay") == [
        "bedroom", "desk", "kitchen"]


class Services:
    def __init__(self, ok=True) -> None:
        self.calls: list[tuple] = []
        self.ok = ok

    async def call(self, domain, service, *, service_data=None, caller="unknown", **_):
        self.calls.append((domain, service, service_data, caller))
        return SimpleNamespace(ok=self.ok, error=None if self.ok else "not connected")


class Ha:
    is_connected = True

    def __init__(self) -> None:
        self.commands: list[tuple[str, dict]] = []

    async def send_command(self, command, **payload):
        self.commands.append((command, payload))


class Hooks:
    def __init__(self, **scripts) -> None:
        self.scripts = scripts

    def script(self, hook):
        return self.scripts.get(hook, "")


async def test_a_screen_dismissal_clears_it_everywhere_and_tells_home_assistant():
    house, ctx, _clock, pushes = make()
    ctx.services = Services()
    ctx.ha = Ha()
    house.tv_send = tvs = TvLog()
    house.on_house_alert(event(key="garage", title="Garage open", severity="warn"))
    assert await house.dismiss("garage", caller="panel:kitchen") is True
    assert house.wire() == [], "gone from the glass before HA hears of it"
    await asyncio.sleep(0)
    assert tvs.sent[-1] == ({"action": "clear_alert", "data": {"key": "garage"}}, None)
    assert ctx.ha.commands == [("fire_event", {
        "event_type": "homeframe_alert_dismissed",
        "event_data": {"key": "garage", "by": "panel:kitchen"},
    })], "the integration takes the phones' notification down from this"
    assert ctx.services.calls == [], "no house script unless one is set"
    # An echo from HA is an ordinary clear of a key already gone: no second push.
    house.on_house_alert(event(key="garage", clear=True))
    assert len(pushes) == 2
    assert await house.dismiss("garage", caller="panel:kitchen") is False


async def test_a_house_with_its_own_alert_script_has_it_called_with_clear():
    house, ctx, *_ = make()
    ctx.services = Services()
    ctx.ha_hooks = Hooks(alert_dismissed="script.house_alert")
    house.on_house_alert(event(key="garage", title="Garage open", severity="warn"))
    assert await house.dismiss("garage", caller="panel:kitchen") is True
    assert ctx.services.calls == [("script", "house_alert", {"key": "garage", "clear": True},
                                   "panel:kitchen")]


async def test_a_dismissal_holds_on_the_glass_when_ha_is_unreachable():
    house, ctx, *_ = make()
    ctx.services = Services(ok=False)
    ctx.ha_hooks = Hooks(alert_dismissed="script.house_alert")
    house.on_house_alert(event(key="washer", title="Washer is done"))
    assert await house.dismiss("washer", caller="user:alex") is True
    assert house.wire() == []



def test_a_rooms_target_rides_the_wire_so_panels_can_hold_it_to_their_room():
    house, *_ = make()
    house.on_house_alert(event(key="washer", title="Washer is done", rooms="kitchen, living_room"))
    house.on_house_alert(event(key="door", title="Front door", rooms="all"))
    wire = {a["key"]: a for a in house.wire()}
    assert sorted(wire["washer"]["rooms"]) == ["kitchen", "living_room"]
    assert wire["door"]["rooms"] == [], "all is every screen"


# --- raised here, by a rule ---------------------------------------------------


class TvLog:
    def __init__(self) -> None:
        self.sent: list[tuple[dict, list | None]] = []

    async def __call__(self, message, rooms):
        self.sent.append((message, rooms))


async def test_an_alert_raised_here_reaches_the_walls_and_the_tvs_of_its_rooms():
    house, _ctx, _clock, pushes = make()
    house.tv_send = tvs = TvLog()
    house.raise_alert(key="camera-gate", title="Someone at the gate", message="4:05 PM",
                      kind="camera", camera="gate", rooms=["kitchen", "bedroom"], seconds=120)
    wire = house.wire()[0]
    assert (wire["kind"], wire["camera"], sorted(wire["rooms"])) == (
        "camera", "gate", ["bedroom", "kitchen"])
    assert pushes == [1]
    await asyncio.sleep(0)
    message, rooms = tvs.sent[0]
    assert message["action"] == "show_alert"
    assert (message["data"]["key"], message["data"]["seconds"]) == ("camera-gate", 120)
    assert sorted(rooms) == ["bedroom", "kitchen"]


async def test_an_alert_raised_here_for_every_room_reaches_every_tv():
    house, *_ = make()
    house.tv_send = tvs = TvLog()
    house.raise_alert(key="x", title="X")
    await asyncio.sleep(0)
    assert tvs.sent[0][1] is None


async def test_dismissing_an_alert_raised_here_never_asks_home_assistant():
    house, ctx, *_ = make()
    ctx.services = Services()
    house.tv_send = tvs = TvLog()
    house.raise_alert(key="rule-x", title="X")
    assert await house.dismiss("rule-x", caller="user:alex") is True
    await asyncio.sleep(0)
    assert ctx.services.calls == []
    assert tvs.sent[-1] == ({"action": "clear_alert", "data": {"key": "rule-x"}}, None)


# --- an alert's action button -------------------------------------------------


class Calls:
    """ServiceCaller's shape: records each call, answers `ok` (or raises)."""

    def __init__(self, ok: bool = True, raises: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, dict, str]] = []
        self.ok = ok
        self.raises = raises

    async def call(self, domain, service, *, service_data=None, caller="unknown", **_kw):
        self.calls.append((domain, service, service_data, caller))
        if self.raises is not None:
            raise self.raises
        from homeframe.ha.service import ServiceCallResult

        return ServiceCallResult(ok=self.ok, error=None if self.ok else "Script not found")


class FiringHa:
    is_connected = True

    def __init__(self) -> None:
        self.fired: list[dict] = []

    async def send_command(self, command, **kw):
        self.fired.append({"command": command, **kw})


WARM = {"action_label": "Warm up the car", "action_script": "script.warm_up_car",
        "action_data": {"minutes": 10}}


def with_action(ok: bool = True, raises: Exception | None = None):
    house, ctx, clock, pushes = make()
    ctx.services = Calls(ok=ok, raises=raises)
    ctx.ha = FiringHa()
    house.tv_send = None
    return house, ctx, clock


def test_an_alerts_action_is_kept_and_reaches_the_panels():
    house, _ctx, _clock, _pushes = make()
    house.on_house_alert(event(key="car", title="Cold morning", **WARM))
    alert = house.alerts["car"]
    assert (alert.action_label, alert.action_script, alert.action_data, alert.action_confirm) == (
        "Warm up the car", "script.warm_up_car", {"minutes": 10}, True)
    assert house.wire()[0]["action"] == {
        "label": "Warm up the car", "script": "script.warm_up_car", "confirm": True}
    house.on_house_alert(event(key="quick", action_label="Go", action_script="script.go",
                               action_confirm=False))
    assert house.alerts["quick"].action_confirm is False
    assert house.alerts["quick"].action_data == {}
    house.on_house_alert(event(key="plain", title="Washer is done"))
    assert next(a for a in house.wire() if a["key"] == "plain")["action"] is None


def test_an_action_that_is_not_a_small_script_call_is_no_button():
    house, _ctx, _clock, _pushes = make()
    for i, bad in enumerate([
        {"action_script": "light.turn_on"},
        {"action_script": "script.Warm-Up"},
        {"action_script": "script.x; rm"},
        {"action_script": "script.ok", "action_data": ["not", "an", "object"]},
        {"action_script": "script.ok", "action_data": {"big": "x" * 3000}},
    ]):
        house.on_house_alert(event(key=f"k{i}", action_label="Do", **bad))
        assert not house.alerts[f"k{i}"].has_action, bad
        assert house.wire()[-1]["action"] is None
    house.on_house_alert(event(key="long", action_label="L" * 80, action_script="script.ok"))
    assert len(house.alerts["long"].action_label) == 40


async def test_the_action_runs_the_script_once_and_clears_the_alert_everywhere():
    house, ctx, _clock = with_action()
    house.on_house_alert(event(key="car", title="Cold morning", **WARM))
    assert await house.run_action("car", caller="panel:kitchen") == {"ok": True, "already": False}
    assert ctx.services.calls == [("script", "turn_on", {
        "entity_id": "script.warm_up_car", "variables": {"minutes": 10}}, "panel:kitchen")]
    assert "car" not in house.alerts
    fired = [(f["event_type"], f["event_data"]) for f in ctx.ha.fired]
    # Cleared as Dismiss clears it (the phones lose it), then HA hears it ran.
    assert fired == [
        ("homeframe_alert_dismissed", {"key": "car", "by": "panel:kitchen"}),
        ("homeframe_alert_action",
         {"key": "car", "script": "script.warm_up_car", "by": "panel:kitchen"}),
    ]


async def test_a_second_tap_soon_after_is_the_same_tap():
    house, ctx, clock = with_action()
    house.on_house_alert(event(key="car", **WARM))
    await house.run_action("car", caller="user:a")
    clock.t += 10
    assert await house.run_action("car", caller="user:b") == {"ok": True, "already": True}
    assert len(ctx.services.calls) == 1
    clock.t += 30
    with pytest.raises(HouseActionError) as gone:
        await house.run_action("car", caller="user:b")
    assert gone.value.status == 404


async def test_unknown_or_actionless_alerts_are_refused():
    house, ctx, _clock = with_action()
    with pytest.raises(HouseActionError) as unknown:
        await house.run_action("nope", caller="user:a")
    assert unknown.value.status == 404
    house.on_house_alert(event(key="washer", title="Washer is done"))
    with pytest.raises(HouseActionError) as none:
        await house.run_action("washer", caller="user:a")
    assert none.value.status == 409
    assert ctx.services.calls == [] and "washer" in house.alerts


async def test_home_assistant_failing_keeps_the_alert_and_says_so():
    from homeframe.ha.service import ServiceCallError

    for services in (dict(ok=False), dict(raises=ServiceCallError("Too many service calls"))):
        house, ctx, _clock = with_action(**services)
        house.on_house_alert(event(key="car", **WARM))
        with pytest.raises(HouseActionError) as failed:
            await house.run_action("car", caller="user:a")
        assert failed.value.status == 502
        assert "Warm up the car" in failed.value.message
        assert "car" in house.alerts and ctx.ha.fired == []
    # Not counted as a run: the next tap tries again.
    ctx.services.raises = None
    ctx.services.ok = True
    assert (await house.run_action("car", caller="user:a"))["already"] is False


def test_a_tv_chip_for_the_alert_offers_its_action_first():
    house, _ctx, _clock, _pushes = make()
    house.on_house_alert(event(key="car", **WARM))
    got = house.tv_actions_for("car", [{"label": "Later", "service": "script.later"}])
    assert got[0] == {"label": "Warm up the car", "service": "script.warm_up_car",
                      "data": {"minutes": 10}, "resolves": True, "house_action": True}
    assert got[1]["label"] == "Later"
    assert house.tv_actions_for("car", got) == got, "not twice"
    assert house.tv_actions_for("other", None) == []


# --- a tablet used as a speaker dips its music for a timer's chime (#112) -----------


def _with_speakers(ctx, **speakers):
    """Give panels a `tablet_speaker`; `name=(enabled, duck)`."""
    for panel in ctx.panels.list():
        enabled, duck = speakers.get(panel.id, (False, True))
        panel.tablet_speaker = SimpleNamespace(enabled=enabled, duck=duck)


def _ducks(ctx) -> list[str]:
    return [panel for panel, d in ctx.directives.sent if d["type"] == "speaker_duck"]


def test_a_timer_going_off_dips_the_music_on_the_speaker_tablets_that_ring():
    house, ctx, *_ = make()
    _with_speakers(ctx, kitchen=(True, True), bedroom=(True, True), desk=(False, True))
    house.raise_alert(key="cook-timer-1", title="Pasta timer done", kind="timer",
                      rooms=["kitchen"], tvs=False)
    assert _ducks(ctx) == ["kitchen"], "only the room that rings, only a speaker"
    assert ctx.directives.sent[0][1] == {"type": "speaker_duck", "seconds": 3}
    # Raised again (a repeat keeps its age and does not chime): no second dip.
    house.raise_alert(key="cook-timer-1", title="Pasta timer done", kind="timer",
                      rooms=["kitchen"], tvs=False)
    assert _ducks(ctx) == ["kitchen"]


def test_a_timer_from_home_assistant_and_the_doorbell_dip_it_everywhere_they_ring():
    house, ctx, *_ = make()
    _with_speakers(ctx, kitchen=(True, True), bedroom=(True, False))
    house.on_house_alert(event(key="ha-timer-pasta", title="Pasta", kind="timer"))
    house.raise_alert(key="doorbell", title="Front door", kind="doorbell", tvs=False)
    assert _ducks(ctx) == ["kitchen", "kitchen"], "the bedroom turned the dip off"


def test_other_alerts_leave_the_music_alone():
    house, ctx, *_ = make()
    _with_speakers(ctx, kitchen=(True, True))
    house.raise_alert(key="washer", title="Washer is done", kind="laundry", tvs=False)
    house.on_house_alert(event(key="door", title="Door open", severity="warn"))
    assert _ducks(ctx) == []
