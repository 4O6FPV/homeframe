"""Bedroom presence and the sleep guess (sleep/model.py), on synthetic nights.

A fake clock throughout: `Night` starts at 22:00 house time and moves on in
minutes; every input is told to the model at that time and the model decides
at it. Made-up entities, panels and cameras.
"""

from __future__ import annotations

import pytest

from homeframe.sleep.config import NightWindow, RoomSleepConfig
from homeframe.sleep.model import (
    ASLEEP,
    AWAKE,
    EMPTY,
    HIGH,
    IN_BED,
    RoomModel,
    in_window,
    speed_mps,
)

ROOM = "binary_sensor.radar_occupancy"
BED = "binary_sensor.radar_zone_1_occupancy"
SPEED = "sensor.radar_target_1_speed"
LUX = "sensor.radar_illuminance"
LIGHT = "light.bedroom_lamp"
PHONE = "sensor.alex_phone_battery_state"
TABLET = "nightstand"
HALL = "hall"


def config(**changes) -> RoomSleepConfig:
    base = dict(
        occupancy_entities=[ROOM, BED], bed_entities=[BED], presence_entities=[ROOM],
        movement_entities=[SPEED], light_entities=[LIGHT], illuminance_entities=[LUX],
        charging_entities=[PHONE], panel_ids=[TABLET], leave_cameras=[HALL],
        night_window=NightWindow(start="21:00", end="09:00"),
    )
    base.update(changes)
    return RoomSleepConfig(**base)


class Night:
    """The room from 22:00, minute by minute."""

    def __init__(self, cfg: RoomSleepConfig | None = None, start_minute: int = 22 * 60) -> None:
        self.model = RoomModel("bedroom", cfg or config())
        self.t = 1_000_000.0
        self.start = self.t
        self.start_minute = start_minute
        self.set(ROOM, "off")
        self.set(BED, "off")
        self.set(LIGHT, "off")
        self.set(LUX, "1.0")
        self.set(PHONE, "Not Charging")
        self.set(SPEED, "0.0", unit="mph")

    @property
    def minute(self) -> int:
        return int(self.start_minute + (self.t - self.start) // 60) % 1440

    def set(self, entity: str, state: str, unit: str | None = None) -> Night:
        attributes = {"unit_of_measurement": unit} if unit else None
        self.model.observe(entity, state, self.t, attributes)
        return self.decide()

    def decide(self) -> Night:
        self.model.evaluate(self.t, self.minute)
        return self

    def wait(self, minutes: float, *, step: float = 1.0) -> Night:
        """Let time pass, deciding every `step` minutes (the service's tick)."""
        end = self.t + minutes * 60
        while self.t < end:
            self.t = min(end, self.t + step * 60)
            self.decide()
        return self

    def tablet(self, people: int, dogs: int = 0, light: float | None = 0.05) -> Night:
        self.model.tablet(TABLET, people, dogs, light, self.t)
        return self.decide()

    @property
    def occupied(self) -> bool:
        return self.model.occupancy.occupied

    @property
    def sleep(self) -> str:
        return self.model.sleep.state


def into_bed(night: Night) -> Night:
    """Lights on, walk in, plug the phone in, lie down, lights off."""
    night.set(LIGHT, "on").set(LUX, "80").set(ROOM, "on")
    night.set(SPEED, "1.5", unit="mph").wait(2)
    night.set(PHONE, "Charging").set(BED, "on").set(SPEED, "0.0", unit="mph")
    night.set(LIGHT, "off").set(LUX, "1.0")
    return night


# --- helpers ---------------------------------------------------------------------


@pytest.mark.parametrize(("minute", "inside"), [
    (21 * 60, True), (23 * 60 + 59, True), (0, True), (8 * 60 + 59, True),
    (9 * 60, False), (15 * 60, False), (20 * 60 + 59, False),
])
def test_the_night_window_wraps_midnight(minute: int, inside: bool) -> None:
    assert in_window(minute, 21 * 60, 9 * 60) is inside


def test_a_daytime_window_and_an_all_day_one() -> None:
    assert in_window(13 * 60, 12 * 60, 14 * 60)
    assert not in_window(15 * 60, 12 * 60, 14 * 60)
    assert in_window(3, 600, 600)


def test_target_speed_in_any_unit() -> None:
    assert speed_mps("1", {"unit_of_measurement": "mph"}) == pytest.approx(0.44704)
    assert speed_mps("-36", {"unit_of_measurement": "km/h"}) == pytest.approx(10.0)
    assert speed_mps("25", {"unit_of_measurement": "cm/s"}) == pytest.approx(0.25)
    assert speed_mps("0.3", None) == pytest.approx(0.3)
    assert speed_mps("unavailable", None) is None


def test_a_config_refuses_a_bad_entity_or_time() -> None:
    with pytest.raises(ValueError):
        config(light_entities=["not an entity"])
    with pytest.raises(ValueError):
        NightWindow(start="25:00")
    with pytest.raises(ValueError):
        config(leave_cameras=["hall cam/1"])
    assert config(bed_entities=[]).beds() == [ROOM, BED]


# --- stickiness --------------------------------------------------------------------


def test_nothing_heard_is_empty() -> None:
    night = Night()
    assert not night.occupied
    assert night.sleep == EMPTY


def test_the_radar_occupies_and_a_quiet_dark_room_stays_occupied() -> None:
    night = Night().set(ROOM, "on")
    assert night.occupied
    night.set(ROOM, "off").wait(180)
    assert night.occupied
    assert night.model.occupancy.reason.startswith("Held")


def test_a_lit_room_quiet_for_ten_minutes_is_empty() -> None:
    night = Night().set(LIGHT, "on").set(ROOM, "on").wait(5)
    night.set(ROOM, "off").wait(9)
    assert night.occupied
    night.wait(1.5)
    assert not night.occupied
    assert "No presence" in night.model.occupancy.reason


def test_the_quiet_counts_only_from_the_light_coming_on() -> None:
    night = Night().set(ROOM, "on").set(ROOM, "off").wait(30)
    assert night.occupied  # dark: a sleeper the radar lost
    night.set(LIGHT, "on").wait(9)
    assert night.occupied
    night.wait(1.5)
    assert not night.occupied


def test_seen_leaving_on_a_hall_camera_clears_it() -> None:
    night = Night().set(LIGHT, "on").set(ROOM, "on").wait(5)
    night.model.left(HALL, night.t)  # on the hall camera before the radar's off delay
    night.wait(0.25).set(ROOM, "off")
    assert not night.occupied
    assert night.model.occupancy.reason == "Seen leaving on the hall camera"
    assert night.sleep == EMPTY
    assert night.model.sleep.confidence == HIGH


def test_a_leave_camera_does_not_clear_while_the_radar_still_sees_someone() -> None:
    night = Night().set(ROOM, "on").set(BED, "on")
    night.model.left(HALL, night.t + 30)
    night.wait(1)
    assert night.occupied


def test_somebody_on_the_hall_camera_hours_later_is_not_the_sleeper_leaving() -> None:
    night = into_bed(Night()).wait(5)
    night.set(BED, "off").set(ROOM, "off").wait(120)  # the radar lost a still sleeper
    night.model.left(HALL, night.t)
    night.decide()
    assert night.occupied
    assert night.sleep == ASLEEP


def test_where_is_everyone_moving_them_away_clears_it() -> None:
    night = Night().set(ROOM, "on").set(ROOM, "off").wait(2)
    night.model.moved_away("Moved to Kitchen (where is everyone)", night.t)
    night.decide()
    assert not night.occupied
    assert night.model.occupancy.reason.startswith("Moved to Kitchen")


def test_a_move_from_before_the_room_was_occupied_does_not_count() -> None:
    night = Night()
    night.model.moved_away("Moved to Kitchen (where is everyone)", night.t)
    night.wait(1).set(ROOM, "on").set(ROOM, "off").wait(1)
    assert night.occupied


def test_the_tablet_seeing_people_occupies_and_a_stale_count_is_not_heard() -> None:
    night = Night().tablet(1, light=0.05)
    assert night.occupied
    assert night.model.occupancy.reason == "Tablet sees 1 person"
    night.wait(3)
    assert night.model.fresh_tablets(night.t) == {}
    assert night.occupied  # held, not cleared, by a tablet gone quiet


def test_the_tablet_seeing_nobody_in_the_light_with_the_radar_quiet_clears_it() -> None:
    night = Night().tablet(1, light=0.6).wait(1)
    for _ in range(6):
        night.tablet(0, light=0.6).wait(1)
    assert not night.occupied
    assert night.model.occupancy.reason == "Tablet sees nobody in the light"


def test_nobody_on_the_tablet_but_the_radar_on_and_no_dog_is_someone_out_of_view() -> None:
    night = Night().set(ROOM, "on")
    for _ in range(10):
        night.tablet(0, light=0.6).wait(1)
    assert night.occupied


def test_the_tablet_in_the_dark_sees_nothing_and_proves_nothing() -> None:
    night = Night().set(ROOM, "on").set(ROOM, "off")
    for _ in range(30):
        night.tablet(0, light=0.02).wait(1)
    assert night.occupied


def test_a_tablet_resting_in_the_dark_is_forgotten_not_read_as_empty() -> None:
    """`presence_paused` (sleep/service.py): the tablet's last counts are dropped at
    once, as a stale tablet's are; the room it occupied stays occupied."""
    night = Night().tablet(1, light=0.6)
    assert night.occupied
    night.model.forget_tablet(TABLET)
    night.decide()
    assert night.model.fresh_tablets(night.t) == {}
    assert not night.model.lit(night.t)[0]  # its light is unknown too
    night.wait(60)
    assert night.occupied
    night.model.forget_tablet("never-seen")  # a tablet it never heard of: nothing to do


# --- dogs ----------------------------------------------------------------------------


def test_dogs_never_count_as_people() -> None:
    night = Night()
    for _ in range(10):
        night.tablet(0, dogs=2, light=0.02).wait(1)
    assert not night.occupied
    assert night.sleep == EMPTY


def test_a_dog_on_the_radar_is_cleared_by_the_tablet_and_stays_cleared_in_the_dark() -> None:
    night = Night().set(LIGHT, "on").set(ROOM, "on").set(BED, "on")  # the dog on the bed
    assert night.occupied
    for _ in range(6):
        night.tablet(0, dogs=1, light=0.6).wait(1)
    assert not night.occupied
    assert night.model.occupancy.reason == "Tablet sees only the dogs in the light"
    night.set(LIGHT, "off")
    for _ in range(30):
        night.tablet(0, dogs=1, light=0.02).wait(1)
    assert not night.occupied  # the radar readings from the dog's time are ignored
    assert night.sleep == EMPTY
    night.tablet(1, dogs=1, light=0.02)
    assert night.occupied  # a person, seen, always counts


# --- the sleep guess -------------------------------------------------------------------


def test_going_to_bed_and_falling_asleep() -> None:
    night = Night().set(LIGHT, "on").set(ROOM, "on")
    assert (night.occupied, night.sleep) == (True, AWAKE)
    assert night.model.sleep.reasons == ("Lights on",)
    night = into_bed(night)
    assert night.sleep == IN_BED
    assert "Phone charging" in night.model.sleep.reasons
    assert night.model.sleep.confidence == HIGH
    night.wait(19)
    assert night.sleep == IN_BED
    night.wait(1.5)
    assert night.sleep == ASLEEP
    assert night.model.sleep.reasons[0] == "Still in bed for 20 min"


def test_turning_over_restarts_the_twenty_minutes_but_not_once_asleep() -> None:
    night = into_bed(Night()).wait(15)
    night.set(SPEED, "2.0", unit="mph").set(SPEED, "0.0", unit="mph")
    night.wait(19)
    assert night.sleep == IN_BED
    night.wait(1.5)
    assert night.sleep == ASLEEP
    night.set(SPEED, "2.0", unit="mph").set(SPEED, "0.0", unit="mph")
    assert night.sleep == ASLEEP


def test_reading_with_the_light_on_is_awake_and_then_in_bed() -> None:
    night = into_bed(Night()).set(LIGHT, "on").set(LUX, "60")
    night.wait(60)
    assert (night.occupied, night.sleep) == (True, AWAKE)  # the radar's bed zone sees them
    night.set(LIGHT, "off").set(LUX, "1.0")
    assert night.sleep == IN_BED
    night.wait(21)
    assert night.sleep == ASLEEP


def test_a_touch_on_the_tablet_keeps_them_awake_in_bed() -> None:
    night = into_bed(Night()).wait(15)
    night.model.touched(night.t)
    night.wait(19)
    assert night.sleep == IN_BED
    night.wait(2)
    assert night.sleep == ASLEEP
    night.model.touched(night.t)
    night.decide()
    assert night.sleep == IN_BED


def test_the_bathroom_at_night_and_back() -> None:
    night = into_bed(Night()).wait(25)
    assert night.sleep == ASLEEP
    night.set(BED, "off").set(SPEED, "1.5", unit="mph")  # up, walking in the room
    assert night.sleep == AWAKE
    assert night.model.sleep.reasons == ("Out of bed",)
    night.set(ROOM, "off").set(SPEED, "0.0", unit="mph").wait(4)  # in the bathroom
    assert night.occupied  # no leave camera saw them: held
    assert night.sleep == AWAKE  # the phone still charging is not them back in bed
    night.set(ROOM, "on").set(BED, "on")
    assert night.sleep == IN_BED
    night.wait(21)
    assert night.sleep == ASLEEP


def test_the_radar_losing_a_still_sleeper_does_not_wake_them() -> None:
    night = into_bed(Night()).wait(25)
    night.set(BED, "off").set(ROOM, "off").wait(240)
    assert night.sleep == ASLEEP
    assert "Bed zone occupied" not in night.model.sleep.reasons


def test_without_a_room_presence_sensor_an_empty_bed_is_left() -> None:
    night = into_bed(Night(config(presence_entities=[], charging_entities=[]))).wait(5)
    assert night.sleep == IN_BED
    night.set(BED, "off")
    assert night.sleep == AWAKE


def test_a_nap_outside_the_night_window_is_awake() -> None:
    night = Night(start_minute=15 * 60)
    into_bed(night)
    assert night.sleep == AWAKE
    assert "Outside the night window" in night.model.sleep.reasons


def test_asleep_holds_past_the_window_until_the_lights_come_on() -> None:
    night = Night(start_minute=8 * 60)
    into_bed(night).wait(80)  # to 09:22
    assert night.minute > 9 * 60
    assert night.sleep == ASLEEP
    night.set(LIGHT, "on")
    assert night.sleep == AWAKE


def test_an_alarm_dismissed_is_awake_for_a_while_in_the_dark() -> None:
    night = into_bed(Night()).wait(25)
    night.model.alarm_dismissed(night.t)
    night.decide()
    assert night.sleep == AWAKE
    assert night.model.sleep.reasons == ("Alarm dismissed",)
    night.wait(44)
    assert night.sleep == AWAKE
    night.wait(2)
    assert night.sleep == IN_BED


def test_leaving_the_house() -> None:
    night = into_bed(Night()).wait(25)
    night.set(BED, "off").set(LIGHT, "on").set(SPEED, "1.5", unit="mph")
    assert night.sleep == AWAKE
    night.model.left(HALL, night.t + 10)
    night.wait(0.5).set(ROOM, "off").set(SPEED, "0.0", unit="mph")
    assert not night.occupied
    assert night.sleep == EMPTY
    night.wait(600)
    assert night.sleep == EMPTY


def test_a_dark_room_without_light_sensors_is_lower_confidence() -> None:
    night = Night(config(light_entities=[], illuminance_entities=[]))
    night.set(ROOM, "on").set(BED, "on")
    assert night.sleep == IN_BED
    assert night.model.sleep.confidence == "low"


def test_nobody_placed_here_in_the_daytime_clears_a_phantom() -> None:
    # The radar's fan-driven phantom by the window held the room all afternoon with the
    # house empty: where/ placing nobody here for ten minutes in daylight clears it.
    day = Night(start_minute=14 * 60).set(BED, "on").set(BED, "off")
    assert day.occupied
    day.model.placed(0, day.t)
    day.wait(9)
    assert day.occupied
    day.wait(1.5)
    assert not day.occupied
    assert day.model.occupancy.reason.startswith("Nobody is placed here")


def test_nobody_placed_here_in_the_dark_at_night_still_holds_a_sleeper() -> None:
    # A sleeper whose watch drifted to another room must not be emptied out of bed.
    night = into_bed(Night())
    night.set(BED, "off")
    night.model.placed(0, night.t)
    night.wait(30)
    assert night.occupied


def test_somebody_placed_here_again_restarts_the_count() -> None:
    day = Night(start_minute=14 * 60).set(BED, "on").set(BED, "off")
    day.model.placed(0, day.t)
    day.wait(8)
    day.model.placed(1, day.t)
    day.wait(5)
    day.model.placed(0, day.t)
    day.wait(5)
    assert day.occupied


FAN = "fan.bedroom_ceiling"


def test_the_fan_ghost_on_the_pillows_does_not_occupy_an_empty_room() -> None:
    # Walk test, 2026-11-02: fan on, nobody home, the radar puts a target on the pillows.
    day = Night(config(interference_entities=[FAN]), start_minute=14 * 60)
    day.set(FAN, "on")
    day.model.placed(0, day.t)
    day.set(BED, "on").set(ROOM, "on").wait(5)
    assert not day.occupied
    assert day.sleep == EMPTY


def test_with_the_fan_on_the_radar_counts_once_where_is_everyone_agrees() -> None:
    night = Night(config(interference_entities=[FAN]))
    night.set(FAN, "on")
    night.model.placed(1, night.t)
    night.set(BED, "on").wait(2)
    assert night.occupied
    assert night.sleep == IN_BED


def test_with_the_fan_on_a_charging_phone_also_agrees() -> None:
    night = Night(config(interference_entities=[FAN]))
    night.set(FAN, "on").set(PHONE, "Charging")
    night.set(BED, "on").wait(2)
    assert night.occupied
    assert night.sleep == IN_BED


def test_with_the_fan_off_the_radar_counts_on_its_own_as_before() -> None:
    night = Night(config(interference_entities=[FAN]))
    night.set(FAN, "off").set(BED, "on").wait(2)
    assert night.occupied


PRESSURE = "binary_sensor.bed_occupied_either"
TV = "binary_sensor.bedroom_tv_screen"


def test_a_pressure_strip_counts_with_the_fan_on() -> None:
    night = Night(config(interference_entities=[FAN], pressure_entities=[PRESSURE]))
    night.set(FAN, "on").set(PRESSURE, "on").wait(2)
    assert night.occupied
    assert night.sleep == IN_BED
    assert "Bed pressure" in night.model.sleep.reasons


def test_a_still_sleeper_stays_in_bed_on_pressure_with_the_radar_lost() -> None:
    night = Night(config(pressure_entities=[PRESSURE]))
    night.set(PRESSURE, "on").set(BED, "on").wait(2)
    night.set(BED, "off").set(ROOM, "off").wait(60)
    assert night.sleep == ASLEEP


def test_off_the_bed_at_night_waits_out_a_bathroom_trip() -> None:
    night = Night(config(pressure_entities=[PRESSURE]), start_minute=2 * 60)
    night.set(PRESSURE, "on").wait(30)
    assert night.sleep == ASLEEP
    night.set(PRESSURE, "off").set(ROOM, "on").set(SPEED, "2.0", unit="mph").wait(5)
    assert night.sleep in (IN_BED, ASLEEP)
    night.set(SPEED, "0.0", unit="mph").set(PRESSURE, "on").wait(1)
    assert night.sleep in (IN_BED, ASLEEP)
    night.set(PRESSURE, "off").wait(11)
    assert night.sleep == AWAKE


def test_off_the_bed_in_the_morning_is_up_after_three_minutes() -> None:
    night = Night(config(pressure_entities=[PRESSURE]), start_minute=6 * 60)
    night.set(PRESSURE, "on").wait(30)
    night.set(PRESSURE, "off").wait(2)
    assert night.sleep != AWAKE
    night.wait(2)
    assert night.sleep == AWAKE


def test_tv_on_in_bed_is_in_bed_not_asleep() -> None:
    night = Night(config(pressure_entities=[PRESSURE], awake_entities=[TV]))
    night.set(TV, "on").set(PRESSURE, "on").wait(60)
    assert night.sleep == IN_BED
    night.set(TV, "off").wait(10)
    assert night.sleep == IN_BED
    night.wait(15)
    assert night.sleep == ASLEEP


def test_the_tv_coming_on_wakes_an_asleep_room_to_in_bed() -> None:
    night = Night(config(pressure_entities=[PRESSURE], awake_entities=[TV]))
    night.set(PRESSURE, "on").wait(30)
    assert night.sleep == ASLEEP
    night.set(TV, "on").wait(1)
    assert night.sleep == IN_BED
