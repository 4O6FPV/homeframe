"""The doorbell rings, with no automation (moments/doorbell.py, #142)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeframe.moments import doorbell as bell_mod
from homeframe.moments.doorbell import (
    Doorbell,
    DoorbellMoment,
    PersonView,
    ScreenView,
    TvView,
    camera_for,
    discover,
    plan,
    pressed,
)


def entity(entity_id, name="", *, area=None, device=None, device_class=None, disabled=False):
    return SimpleNamespace(
        entity_id=entity_id, domain=entity_id.split(".", 1)[0], name=name, area_id=area,
        device_id=device, device_class=device_class, disabled=disabled,
    )


# --- finding it ------------------------------------------------------------------


def test_an_event_doorbell_is_found_with_the_camera_on_its_device() -> None:
    found = discover([
        entity("event.g4_doorbell_ring", "G4 Doorbell", area="porch", device="d1",
               device_class="doorbell"),
        entity("binary_sensor.g4_doorbell_doorbell", "G4 Doorbell", area="porch", device="d1"),
        entity("binary_sensor.g4_doorbell_motion", "Motion", device="d1", device_class="motion"),
        entity("camera.g4_doorbell_high", "G4 Doorbell High", area="porch", device="d1"),
        entity("camera.garden", "Garden", area="garden"),
    ])
    # One per device, the event first; its motion is not a press.
    assert found == [Doorbell("event.g4_doorbell_ring", "G4 Doorbell", "porch", "g4_doorbell_high")]


def test_a_sensor_named_for_a_doorbell_finds_its_camera_by_name() -> None:
    found = discover([
        entity("binary_sensor.front_door_ding", "Front Door Ding"),
        entity("binary_sensor.front_door", "Front Door", device_class="door"),
        entity("camera.front_door", "Front Door"),
        entity("camera.front", "Front"),
    ])
    assert [(b.entity_id, b.camera) for b in found] == [("binary_sensor.front_door_ding",
                                                         "front_door")]
    assert found[0].place == "the front door"
    assert found[0].key == "doorbell-front_door_ding"


def test_frigates_own_name_wins_for_the_screens() -> None:
    bell = entity("event.front_door_doorbell", "Front Door Doorbell", area="hall",
                  device_class="doorbell")
    cams = [entity("camera.front_door_camera", "Front Door Camera", area="hall")]
    assert camera_for(bell, cams) == "front_door_camera"
    assert camera_for(bell, cams, ["front_door", "garden"]) == "front_door"
    # A camera elsewhere and nothing named like it: the words alone.
    assert camera_for(bell, [entity("camera.garden", area="garden")]) == ""


def test_the_admin_can_name_the_doorbells_and_a_camera() -> None:
    entities = [
        entity("event.front_door_doorbell", "Front Door Doorbell", device_class="doorbell"),
        entity("input_button.ring", "Ring"),
        entity("binary_sensor.gate_button", "Gate"),
    ]
    found = discover(entities, only=["binary_sensor.gate_button"],
                     cameras_set={"binary_sensor.gate_button": "drive"})
    assert [(b.entity_id, b.camera) for b in found] == [("binary_sensor.gate_button", "drive")]


def test_nothing_disabled_and_nothing_that_is_not_a_button() -> None:
    assert discover([
        entity("event.front_doorbell", device_class="doorbell", disabled=True),
        entity("binary_sensor.doorbell_battery", device_class="battery"),
        entity("sensor.doorbell_last_ring"),
        # The doorbell's own detections are not its button.
        entity("event.front_doorbell_motion", device_class="motion"),
        entity("event.front_doorbell_package"),
        entity("binary_sensor.front_doorbell_person"),
    ]) == []


def test_a_press_is_a_new_event_or_a_sensor_going_on() -> None:
    event = "event.front_door_doorbell"
    assert pressed(event, {"state": "2026-12-04T10:00:00"}, {"state": "2026-12-04T10:05:00"})
    assert pressed(event, {"state": "unknown"}, {"state": "2026-12-04T10:05:00"})
    # Home Assistant restarting restores the last press: not a new one.
    assert not pressed(event, {"state": "unavailable"}, {"state": "2026-12-04T10:00:00"})
    assert not pressed(event, {"state": "2026-12-04T10:00:00"}, {"state": "unavailable"})
    assert not pressed(event, None, {"state": "2026-12-04T10:05:00"})
    sensor = "binary_sensor.front_door_ding"
    assert pressed(sensor, {"state": "off"}, {"state": "on"})
    assert not pressed(sensor, {"state": "on"}, {"state": "off"})
    assert not pressed(sensor, {"state": "unavailable"}, {"state": "on"})


# --- where it goes ------------------------------------------------------------------


def test_awake_rooms_get_the_camera_and_a_sleeping_room_stays_quiet() -> None:
    screens = [
        ScreenView("kitchen-wall", "kitchen"),
        ScreenView("living-tab", "living_room"),
        ScreenView("jamie-tab", "kids_room", quiet=True),
        ScreenView("guest-tab", "guest_room", cameras=False),
        ScreenView("a-phone-on-no-room", None),
    ]
    tvs = [TvView("living", "living_room"), TvView("kids", "kids_room", quiet=True),
           TvView("guest", "guest_room", cameras=False)]
    people = [PersonView("person.alex", "Alex", True, True),
              PersonView("person.sam", "Sam", False, True),
              PersonView("person.jamie", "Jamie", False, False)]
    decided = plan(screens, tvs, people, camera="front_door")
    assert decided.camera_rooms == ("kitchen", "living_room")
    assert decided.plain_rooms == ("guest_room",)
    assert decided.quiet_rooms == ("kids_room",)
    assert decided.tvs_camera == ("living",)
    assert decided.tvs_plain == ("guest",)
    # Out, with a phone: Sam. Alex is home; Jamie has no phone.
    assert decided.phones == ("person.sam",)


def test_no_camera_found_is_the_words_everywhere_and_phones_can_be_off() -> None:
    decided = plan([ScreenView("k", "kitchen")], [TvView("t", "kitchen")],
                   [PersonView("person.sam", "Sam", False, True)], camera="", phones=False)
    assert decided.camera_rooms == ()
    assert decided.plain_rooms == ("kitchen",)
    assert decided.tvs_plain == ("t",)
    assert decided.phones == ()


# --- the moment -----------------------------------------------------------------------


class House:
    def __init__(self) -> None:
        self.alerts: dict = {}
        self.raised: list[dict] = []
        self.tv: list[tuple[dict, list]] = []
        self.camera_shown_at = 0.0

    def raise_alert(self, **kwargs):
        self.raised.append(kwargs)

    def send_tvs(self, message, rooms):
        self.tv.append((message, rooms))


def moment_with(monkeypatch, *, settings=None, gathered=None):
    from homeframe.moments import settings as moment_settings

    monkeypatch.setattr(moment_settings, "load",
                        lambda _ctx: settings or moment_settings.MomentSettings())
    screens, tvs, people = gathered or (
        [ScreenView("kitchen-wall", "kitchen"), ScreenView("jamie-tab", "kids", quiet=True)],
        [TvView("living", "living_room")],
        [],
    )
    monkeypatch.setattr(bell_mod, "gather", lambda _ctx: (screens, tvs, people))
    ctx = SimpleNamespace(house=House())
    moment = DoorbellMoment(ctx, clock=lambda: 1000.0)
    moment.house_says_within = 0
    moment.house_late_within = 0
    learned: list = []
    monkeypatch.setattr(moment_settings, "note_house_rings_doorbell",
                        lambda _ctx, when: learned.append(when))
    monkeypatch.setattr(moment_settings, "house_rings_doorbell",
                        lambda _ctx: learned[-1] if learned else None)
    ctx.learned = learned
    return moment, ctx


BELL = Doorbell("event.front_door_doorbell", "Front Door Doorbell", "hall", "front_door")


def test_a_press_rings_the_awake_rooms_and_opens_the_tvs_camera(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)

    async def run() -> None:
        assert moment.press(BELL)
        # The same visitor pressing again at once is one ring.
        assert not moment.press(BELL)
        await asyncio.sleep(0.01)

    asyncio.run(run())
    [alert] = ctx.house.raised
    assert alert["key"] == "doorbell-front_door_doorbell"
    assert alert["camera"] == "front_door"
    assert alert["rooms"] == ["kitchen"]
    assert alert["kind"] == "doorbell"
    assert alert["title"] == "Someone is at the front door"
    assert alert["tvs"] is False
    [(chip, tvs)] = ctx.house.tv
    assert tvs == ["living"]
    assert chip["data"]["pip"] is True and chip["data"]["camera"] == "front_door"


def test_the_houses_own_automation_rings_first_and_alone(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    ctx.house.alerts["doorbell"] = SimpleNamespace(local=False, since=1000.5, kind="door",
                                                   camera="front_door")
    asyncio.run(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
    assert ctx.house.raised == []
    # A camera the house showed (homeframe.show_camera) counts too.
    ctx.house.alerts.clear()
    ctx.house.camera_shown_at = 1001.0
    asyncio.run(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
    assert ctx.house.raised == []
    # Learned: from now on the doorbell is the house's, without waiting.
    assert ctx.learned == [1000.0, 1000.0]
    assert not moment.press(BELL)


def test_a_slower_automation_of_the_house_takes_over(monkeypatch) -> None:
    moment, ctx = moment_with(monkeypatch)
    moment.house_late_within = 2.0
    dismissed: list[str] = []

    def raise_alert(**kwargs):
        ctx.house.raised.append(kwargs)
        ctx.house.alerts[kwargs["key"]] = SimpleNamespace(local=True, since=1000.0, kind="doorbell",
                                                          camera="front_door")

    async def dismiss(key, *, caller):
        dismissed.append(key)
        ctx.house.alerts.pop(key, None)

    ctx.house.raise_alert = raise_alert
    ctx.house.dismiss = dismiss

    async def run() -> None:
        task = asyncio.create_task(moment._ring_unless_said(BELL, 1000.0))  # noqa: SLF001
        await asyncio.sleep(0.2)
        # The house's own automation, a second later (an AI check first).
        ctx.house.alerts["front_doorbell"] = SimpleNamespace(local=False, since=1001.0,
                                                             kind="door", camera="front_door")
        await task

    asyncio.run(run())
    assert [a["key"] for a in ctx.house.raised] == ["doorbell-front_door_doorbell"]
    assert dismissed == ["doorbell-front_door_doorbell"]
    assert ctx.learned == [1000.0]


def test_switched_off_it_does_nothing(monkeypatch) -> None:
    from homeframe.moments.settings import MomentSettings

    moment, ctx = moment_with(monkeypatch, settings=MomentSettings(doorbell=False))
    assert not moment.press(BELL)
    assert ctx.house.raised == []


def test_a_change_in_the_state_stream_is_a_press(monkeypatch) -> None:
    moment, _ctx = moment_with(monkeypatch)
    moment.bells = {BELL.entity_id: BELL}
    pressed_now: list = []
    monkeypatch.setattr(moment, "press", pressed_now.append)
    moment._on_change({BELL.entity_id: {"state": "unknown"}})  # noqa: SLF001
    moment._on_change({BELL.entity_id: {"state": "2026-12-04T10:05:00"}})  # noqa: SLF001
    moment._on_change({"light.hall": {"state": "on"}})  # noqa: SLF001
    assert pressed_now == [BELL]
