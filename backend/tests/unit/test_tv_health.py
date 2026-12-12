"""The TVs' morning check-in and morning-screen off check (tv/health.py).

Nothing in them names a room or an entity of any house: a TV's own
`morning_check` says when its morning screen is expected (an entity that is on
those mornings) and whether the TV should be off once the screen's time is up.
The off check judges each morning screen once, after its own end, so a brief
that started late is neither flagged early nor missed.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

import pytest

from homeframe.tv import health, screen_watch
from homeframe.tv import store as db

DAY = datetime(2026, 11, 1).astimezone()


def at(hour: int, minute: int = 0) -> datetime:
    return DAY.replace(hour=hour, minute=minute)


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setattr(screen_watch, "current", {})
    # Every TV here is connected: the app's own word (awake) is what it says.
    monkeypatch.setattr(health.hub, "online", lambda _tv_id: True)
    sent: list[str] = []

    async def notify(_title, message, _notification_id):
        sent.append(message)

    states: dict[str, str] = {}

    async def state(entity):
        return states.get(entity)

    health.bind(state=state, notify=notify, panels=list)
    yield {"sent": sent, "states": states}
    health.bind(state=health._no_state, notify=health._no_notify, panels=list)


def add_tv(tv_id: str, *, morning_check: dict | None = None, state: dict | None = None) -> None:
    cfg = {"morning_check": morning_check} if morning_check is not None else {}
    db.x(
        "insert into tvs (id, room, name, token_hash, config, state, last_seen, created) "
        "values (?, ?, ?, '', ?, ?, ?, 0)",
        tv_id, tv_id, tv_id.title(), json.dumps(cfg), json.dumps(state or {}), at(0).timestamp(),
    )


def event(tv_id: str, when: datetime, kind: str, detail: str = "") -> None:
    db.x("insert into events (tv, ts, kind, detail) values (?, ?, ?, ?)",
         tv_id, when.timestamp(), kind, detail)


ON_HOME = {"awake": True, "home_visible": True}


# --- the check-in: an expected morning screen that did not show -------------------


def test_a_morning_screen_is_missed_only_where_one_was_expected(tv_data) -> None:
    add_tv("den", morning_check={"expected": "binary_sensor.school_day", "off_after": False})
    add_tv("attic")  # no expectation: never missed
    tv_data["states"]["binary_sensor.school_day"] = "on"

    report = asyncio.run(health.checkin(at(7, 45)))

    assert report["problems"] == ["Den: the morning screen didn't show"]
    assert [t["morning_expected"] for t in report["tvs"]] == [True, None]
    assert "workday" not in report


def test_no_problem_when_it_showed_or_was_not_expected(tv_data) -> None:
    add_tv("den", morning_check={"expected": "binary_sensor.school_day", "off_after": False})
    tv_data["states"]["binary_sensor.school_day"] = "off"
    assert asyncio.run(health.checkin(at(7, 45)))["problems"] == []

    tv_data["states"]["binary_sensor.school_day"] = "on"
    event("den", at(6, 0), "morning_shown", "120")
    assert asyncio.run(health.checkin(at(7, 45)))["problems"] == []


# --- the off check: judged after each screen's own end ----------------------------


def test_a_late_brief_is_not_flagged_before_its_time_is_up(tv_data) -> None:
    """The weekend brief that starts at 08:55 for two hours: on at 09:15 is right."""
    add_tv("den", morning_check={"expected": "", "off_after": True}, state=ON_HOME)
    event("den", at(8, 55), "morning_shown", "120")

    assert asyncio.run(health.morning_off_check(at(9, 15))) == []
    assert asyncio.run(health.morning_off_check(at(11, 0))) == []
    # 10:55 plus the grace: now it should be off, and it is not.
    problems = asyncio.run(health.morning_off_check(at(11, 15)))
    assert problems == ["Den: still on at 11:15 AM, after the morning screen from 8:55 AM"]
    assert tv_data["sent"] and "Den: still on" in tv_data["sent"][0]
    # Judged once: the next quarter-hour says nothing more.
    assert asyncio.run(health.morning_off_check(at(11, 30))) == []
    assert len(tv_data["sent"]) == 1
    assert problems[0] in health.latest_checkin()["problems"]


def test_a_tv_that_went_off_is_fine(tv_data) -> None:
    add_tv("den", morning_check={"expected": "", "off_after": True}, state=ON_HOME)
    event("den", at(6, 0), "morning_shown", "120")
    event("den", at(8, 0), "screen_off")
    assert asyncio.run(health.morning_off_check(at(8, 30))) == []


def test_the_set_being_off_counts_even_with_the_box_awake(tv_data, monkeypatch) -> None:
    """A remote can turn the set off while the box stays awake: the set's own word wins."""
    add_tv("den", morning_check={"expected": "", "off_after": True}, state=ON_HOME)
    monkeypatch.setitem(screen_watch.current, "den", False)
    event("den", at(6, 0), "morning_shown", "120")
    assert asyncio.run(health.morning_off_check(at(8, 30))) == []


def test_somebody_watching_something_is_not_a_tv_left_on(tv_data) -> None:
    add_tv("den", morning_check={"expected": "", "off_after": True},
           state={"awake": True, "home_visible": False, "screensaver_active": False})
    event("den", at(6, 0), "morning_shown", "120")
    assert asyncio.run(health.morning_off_check(at(8, 30))) == []


def test_only_tvs_set_to_go_off_are_checked(tv_data) -> None:
    add_tv("kitchen", state=ON_HOME)  # stays on after its brief, as it should
    event("kitchen", at(6, 0), "morning_shown", "120")
    assert asyncio.run(health.morning_off_check(at(9, 0))) == []


def test_a_brief_brought_back_is_judged_by_the_later_one(tv_data) -> None:
    add_tv("den", morning_check={"expected": "", "off_after": True}, state=ON_HOME)
    event("den", at(6, 0), "morning_shown", "120")
    event("den", at(7, 30), "morning_shown", "120")  # before the first one's time was up
    assert asyncio.run(health.morning_off_check(at(8, 30))) == []
    assert asyncio.run(health.morning_off_check(at(9, 45))) == [
        "Den: still on at 9:45 AM, after the morning screen from 7:30 AM"
    ]


def test_an_app_that_does_not_say_how_long_gets_the_default(tv_data) -> None:
    add_tv("den", morning_check={"expected": "", "off_after": True}, state=ON_HOME)
    event("den", at(6, 0), "morning_shown", "")
    assert asyncio.run(health.morning_off_check(at(8, 10))) == []
    assert len(asyncio.run(health.morning_off_check(at(8, 15)))) == 1


def test_the_overnight_report_keeps_the_days_off_problems_without_resending(tv_data) -> None:
    add_tv("den", morning_check={"expected": "", "off_after": True}, state=ON_HOME)
    event("den", at(5, 0), "morning_shown", "60")
    asyncio.run(health.morning_off_check(at(6, 15)))
    assert len(tv_data["sent"]) == 1

    report = asyncio.run(health.checkin(at(7, 45)))
    asyncio.run(health.notify(report))

    assert report["problems"] == ["Den: still on at 6:15 AM, after the morning screen from 5:00 AM"]
    assert len(tv_data["sent"]) == 1, "sent when found, not again with the check-in"


# --- whether the TV is on its morning screen (update when idle) --------------------


def test_the_tv_says_whether_its_morning_screen_is_up() -> None:
    add_tv("den", state={"morning": True})
    add_tv("attic", state={"morning": False})
    rows = {r["id"]: r for r in db.q("select * from tvs")}
    assert health.morning_showing(rows["den"]) is True
    assert health.morning_showing(rows["attic"]) is False


def test_an_older_app_is_judged_by_its_events() -> None:
    add_tv("den")
    event("den", at(6, 0), "morning_shown", "120")
    row = db.q("select * from tvs where id = 'den'")[0]
    assert health.morning_showing(row, at(7, 0).timestamp()) is True
    assert health.morning_showing(row, at(8, 1).timestamp()) is False, "its time is up"
    event("den", at(7, 10), "screen_off")
    assert health.morning_showing(row, at(7, 20).timestamp()) is False, "the TV went off"


def test_the_key_service_state_from_dumpsys_accessibility() -> None:
    """Android 11 leaves a service in "Crashed services" after its process dies and never
    binds it again by itself (the Shields' sleep and volume keys went dead, 2026-11-27)."""
    from homeframe.tv.health import key_service_state

    svc = "app.example.tv/app.example.tv.KeyService"
    crashed = (
        "     Bound services:{}\n"
        f"     Enabled services:{{{{{svc}}}}}\n"
        f"     Crashed services:{{{{{svc}}}}}]\n"
    )
    bound = (
        "     Bound services:{Service[label=Homeframe, feedbackType[], capabilities=8]}\n"
        f"     Enabled services:{{{{{svc}}}}}\n"
        "     Crashed services:{}]\n"
    )
    assert key_service_state(crashed, svc) == "crashed"
    assert key_service_state(bound, svc) == "bound"
    assert key_service_state("     Bound services:{}\n     Crashed services:{}]\n", svc) == "off"


def test_the_health_report_names_the_houses_today(tv_data) -> None:
    """The admin's Home row compares the check-in's `day` with this, not the browser's date."""
    import os
    import time

    from homeframe.tv import tvs

    before = os.environ.get("TZ")
    os.environ["TZ"] = "Pacific/Kiritimati"  # UTC+14: a day ahead of UTC most of the day
    time.tzset()
    try:
        report = tvs.health_report(24)
        now = datetime.now().astimezone()
        assert report["today"] == now.strftime("%Y-%m-%d")
        assert report["today"] == health._today(now)["day"]
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


def test_an_apple_tv_closed_overnight_is_not_a_problem(tv_data) -> None:
    """Its app is connected only while it is open (#93): hours away is how an
    Apple TV works. The same night on an Android TV is still reported."""
    for tv_id, state in (("den", {"platform": "tvos"}), ("living", {})):
        add_tv(tv_id, state=state)
        event(tv_id, at(1), "disconnect")
        event(tv_id, at(6), "connect")
    report = asyncio.run(health.checkin(at(7, 45)))
    assert len(report["problems"]) == 1
    assert report["problems"][0].startswith("Living: not connected to the hub")
