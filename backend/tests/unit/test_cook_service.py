"""Cook mode on the server: steps done per recipe, and timers on its clock.

What matters: progress is one answer for every screen and goes stale on its
own; a timer counts from when it ends, so pausing holds it and a restart loses
nothing; a finished timer becomes a house alert once, and dismissing that
alert anywhere takes the timer off every screen; the house's own script hears
about it only when one is named.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.alerts.house import HouseContracts
from homeframe.cook.service import (
    ALERT_PREFIX,
    DONE_KEEP_SECONDS,
    MAX_TIMERS,
    CookError,
    CookService,
    done_message,
    timer_remaining,
)
from homeframe.storage.json_store import JsonStore


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


class Bus:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_all(self, directive):
        self.sent.append(directive)
        return 1

    def send(self, panel_id, directive):
        return 1


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def call(self, domain, service, *, service_data=None, caller=""):
        self.calls.append((domain, service, service_data))
        return SimpleNamespace(ok=True, error=None)


def make(tmp_path, *, stale_hours=12, hook=""):
    clock = Clock()
    ctx = SimpleNamespace(
        directives=Bus(),
        alert_watcher=SimpleNamespace(push=lambda: None),
        mealie_config=SimpleNamespace(meal_settings=lambda: {"cook_stale_hours": stale_hours}),
        ha_hooks=SimpleNamespace(script=lambda name: hook if name == "cook_timer_done" else ""),
        services=Services(),
    )
    ctx.house = HouseContracts(ctx, clock=clock)
    ctx.house.tv_send = None
    collection = JsonStore(tmp_path).collection("cook")
    return CookService(ctx, collection, clock=clock), ctx, clock, collection


def start(service, seconds=600, step=2, slug="chili"):
    body = service.start(slug=slug, recipe="Chili", step=step, key=f"{step}:0",
                         label="10 min", seconds=seconds)
    return body["timers"][-1]


# --- progress -------------------------------------------------------------------


def test_steps_are_ticked_and_unticked_and_pushed(tmp_path):
    service, ctx, _clock, _ = make(tmp_path)
    service.set_step("chili", 0, True)
    body = service.set_step("chili", 2, True)
    assert body["progress"]["chili"]["done"] == [0, 2]
    body = service.set_step("chili", 0, False)
    assert body["progress"]["chili"]["done"] == [2]
    assert ctx.directives.sent[-1]["type"] == "cook"
    assert ctx.directives.sent[-1]["progress"]["chili"]["done"] == [2]


def test_progress_survives_a_restart(tmp_path):
    service, ctx, clock, collection = make(tmp_path)
    service.set_step("chili", 1, True)
    again = CookService(ctx, collection, clock=clock)
    assert again.state()["progress"]["chili"]["done"] == [1]


def test_start_over_is_step_one_everywhere(tmp_path):
    service, ctx, _clock, _ = make(tmp_path)
    service.set_step("chili", 1, True)
    body = service.reset("chili")
    assert "chili" not in body["progress"]
    assert "chili" not in ctx.directives.sent[-1]["progress"]


def test_untouched_progress_starts_fresh(tmp_path):
    service, _ctx, clock, _ = make(tmp_path, stale_hours=12)
    service.set_step("chili", 3, True)
    clock.t += 11 * 3600
    assert service.state()["progress"]["chili"]["done"] == [3], "still today's dinner"
    service.set_step("chili", 4, True)
    clock.t += 12 * 3600 + 1
    assert service.state()["progress"] == {}, "tomorrow it begins at step 1"


def test_stale_hours_come_from_the_settings(tmp_path):
    service, _ctx, clock, _ = make(tmp_path, stale_hours=2)
    service.set_step("chili", 0, True)
    clock.t += 2 * 3600 + 1
    assert service.state()["progress"] == {}
    assert service.state()["stale_hours"] == 2


@pytest.mark.parametrize("slug", ["", "../etc", "a b", "x" * 200])
def test_nonsense_slugs_are_refused(tmp_path, slug):
    service, *_ = make(tmp_path)
    with pytest.raises(CookError):
        service.set_step(slug, 0, True)


# --- timers -----------------------------------------------------------------------


def test_a_timer_counts_down_on_the_servers_clock(tmp_path):
    service, _ctx, clock, _ = make(tmp_path)
    timer = start(service, seconds=600)
    assert timer["state"] == "running"
    assert timer["remaining"] == 600
    clock.t += 125
    assert service.state()["timers"][0]["remaining"] == 475


def test_pause_holds_the_time_and_resume_carries_on(tmp_path):
    service, _ctx, clock, _ = make(tmp_path)
    timer = start(service, seconds=600)
    clock.t += 100
    service.pause(timer["id"])
    clock.t += 1000
    paused = service.state()["timers"][0]
    assert paused["state"] == "paused"
    assert paused["remaining"] == 500
    service.resume(timer["id"])
    clock.t += 50
    assert service.state()["timers"][0]["remaining"] == 450


def test_several_run_at_once_and_have_a_ceiling(tmp_path):
    service, *_ = make(tmp_path)
    for step in range(MAX_TIMERS):
        start(service, step=step)
    assert len(service.state()["timers"]) == MAX_TIMERS
    with pytest.raises(CookError) as refused:
        start(service)
    assert refused.value.status == 409


def test_a_running_timer_survives_a_restart(tmp_path):
    service, ctx, clock, collection = make(tmp_path)
    start(service, seconds=600)
    clock.t += 200
    again = CookService(ctx, collection, clock=clock)
    assert again.state()["timers"][0]["remaining"] == 400


def test_cancel_stops_it(tmp_path):
    service, *_ = make(tmp_path)
    timer = start(service)
    body = asyncio.run(service.cancel(timer["id"]))
    assert body["timers"] == []


def test_unknown_timer_is_a_404(tmp_path):
    service, *_ = make(tmp_path)
    with pytest.raises(CookError) as missing:
        service.pause("nope")
    assert missing.value.status == 404


def test_a_finished_timer_raises_one_house_alert(tmp_path):
    service, ctx, clock, _ = make(tmp_path)
    timer = start(service, seconds=60, step=2)
    assert service.tick() is False
    clock.t += 61
    assert service.tick() is True
    done = service.state()["timers"][0]
    assert done["state"] == "done"
    assert done["remaining"] == 0
    wire = ctx.house.wire()
    assert len(wire) == 1
    assert wire[0]["key"] == ALERT_PREFIX + timer["id"]
    assert wire[0]["kind"] == "timer"
    assert "Chili" in wire[0]["text"] and "step 3" in wire[0]["text"]
    service.tick()
    assert len(ctx.house.wire()) == 1, "raised once, not every tick"


def test_a_timer_with_no_recipe_says_only_itself(tmp_path):
    # The screens' Timers (window-timers.js): no recipe, so no step in the alert or the sentence.
    service, ctx, clock, _ = make(tmp_path)
    service.start(slug="timer", recipe="", step=0, key="5m", label="5 min", seconds=300)
    clock.t += 301
    service.tick()
    text = ctx.house.wire()[0]["text"]
    assert "5 min" in text and "step" not in text
    assert done_message({"label": "5 min", "recipe": "", "step": 0}) == "The 5 min timer is done"


def test_dismissing_the_alert_anywhere_takes_the_timer_away(tmp_path):
    service, ctx, clock, _ = make(tmp_path)
    timer = start(service, seconds=60)
    clock.t += 61
    service.tick()
    asyncio.run(ctx.house.dismiss(ALERT_PREFIX + timer["id"], caller="panel:x"))
    service.tick()
    assert service.state()["timers"] == []
    assert ctx.directives.sent[-1]["timers"] == []


def test_cancelling_a_finished_timer_dismisses_its_alert(tmp_path):
    service, ctx, clock, _ = make(tmp_path)
    timer = start(service, seconds=60)
    clock.t += 61
    service.tick()
    asyncio.run(service.cancel(timer["id"]))
    assert ctx.house.wire() == []


def test_a_timer_that_ran_out_during_a_restart_still_goes_off(tmp_path):
    service, ctx, clock, collection = make(tmp_path)
    start(service, seconds=60)
    clock.t += 3600
    again = CookService(ctx, collection, clock=clock)
    again.tick()
    assert len(ctx.house.wire()) == 1


def test_a_forgotten_finished_timer_goes_on_its_own(tmp_path):
    service, _ctx, clock, _ = make(tmp_path)
    start(service, seconds=60)
    clock.t += 61
    service.tick()
    clock.t += DONE_KEEP_SECONDS + 1
    service.tick()
    assert service.state()["timers"] == []


def test_a_paused_timer_nobody_came_back_to_goes_stale(tmp_path):
    service, _ctx, clock, _ = make(tmp_path, stale_hours=1)
    timer = start(service)
    service.pause(timer["id"])
    clock.t += 3601
    assert service.state()["timers"] == []


# --- the hook ----------------------------------------------------------------------


def test_no_hook_calls_nothing(tmp_path):
    service, ctx, clock, _ = make(tmp_path, hook="")

    async def run():
        start(service, seconds=1)
        clock.t += 2
        service.tick()
        await asyncio.sleep(0)

    asyncio.run(run())
    assert ctx.services.calls == []


def test_the_hook_hears_a_sentence_it_can_say(tmp_path):
    service, ctx, clock, _ = make(tmp_path, hook="script.announce_kitchen")

    async def run():
        start(service, seconds=1, step=2)
        clock.t += 2
        service.tick()
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert len(ctx.services.calls) == 1
    domain, name, data = ctx.services.calls[0]
    assert (domain, name) == ("script", "announce_kitchen")
    assert data["recipe"] == "Chili"
    assert data["step"] == 3
    assert data["message"] == "The 10 min timer for Chili, step 3, is done"


# --- small pieces ----------------------------------------------------------------


def test_remaining_by_state():
    assert timer_remaining({"state": "running", "ends_at": 160.4}, 100) == 60
    assert timer_remaining({"state": "running", "ends_at": 90}, 100) == 0
    assert timer_remaining({"state": "paused", "remaining": 42.2}, 100) == 42
    assert timer_remaining({"state": "done"}, 100) == 0


def test_done_message_without_a_recipe():
    assert done_message({"label": "5 min", "step": -1}) == "The 5 min timer is done"
    assert done_message({"label": "", "recipe": "Rice", "step": 0}) == \
        "The timer for Rice, step 1, is done"
