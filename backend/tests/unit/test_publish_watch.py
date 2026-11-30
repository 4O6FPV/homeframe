"""A publish is watched on the walls and taken back if it breaks them."""

import asyncio

from homeframe.rules.publish_watch import PublishWatch


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def run(watch: PublishWatch, clock: Clock, reports: dict, script) -> str:
    """Drive `run` with a fake clock; `script(step)` mutates the reports."""

    async def main():
        task = asyncio.ensure_future(watch.run("kitchen", 8, 7, watch.baseline("kitchen")))
        step = 0
        while not task.done():
            await asyncio.sleep(0)
            clock.t += 30.0
            script(step)
            step += 1
            await asyncio.sleep(0)
        return task.result()

    return asyncio.run(main())


def report(version: int, errors: int) -> dict:
    return {"dashboard_id": "kitchen", "dashboard_version": version, "render_errors": errors}


def make(reports):
    clock = Clock()
    rolled: list[tuple[str, int]] = []
    watch = PublishWatch(
        reports, rollback=lambda d, v: rolled.append((d, v)), clock=clock,
        settle_seconds=120, window_seconds=900, interval_seconds=0.0,
    )
    return watch, clock, rolled


def test_a_board_that_renders_clean_is_confirmed():
    reports = {"kitchen-wall": report(7, 0)}
    watch, clock, rolled = make(reports)

    def script(step):
        if step == 2:  # the panel reloads onto the new version when idle
            reports["kitchen-wall"] = report(8, 0)

    assert run(watch, clock, reports, script) == "confirmed"
    assert rolled == []


def test_a_board_whose_widgets_throw_is_rolled_back():
    reports = {"kitchen-wall": report(7, 0)}
    watch, clock, rolled = make(reports)

    def script(step):
        if step == 1:
            reports["kitchen-wall"] = report(8, 3)

    assert run(watch, clock, reports, script) == "rolled_back"
    assert rolled == [("kitchen", 7)]
    assert watch.outcomes["kitchen"]["panel"] == "kitchen-wall"


def test_errors_the_old_version_already_had_are_not_blamed_on_the_new_one():
    reports = {"kitchen-wall": report(7, 2)}
    watch, clock, rolled = make(reports)

    def script(step):
        if step == 1:
            reports["kitchen-wall"] = report(8, 2)

    assert run(watch, clock, reports, script) == "confirmed"
    assert rolled == []


def test_a_panel_that_never_picks_it_up_is_unconfirmed_not_a_failure():
    reports = {"kitchen-wall": report(7, 0)}
    watch, clock, rolled = make(reports)
    assert run(watch, clock, reports, lambda _step: None) == "unconfirmed"
    assert rolled == []
