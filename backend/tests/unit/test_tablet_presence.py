"""A tablet camera's "only when nobody is home" (panels/tablet_presence.py).

Pinned:

- the house is empty only when every household person is known to be out;
  one home is "not empty", and one unknown (or no people kept) is "unknown",
  never "empty" — the camera rule's gate 3 reads the same answer;
- a `camera_presence` directive goes to each tablet in `away`, and only when
  its answer moved; a tablet in `always` or `off`, or a Pi, hears nothing;
- the household's people are held only while some tablet is in `away`;
- an old record (no `mode`) keeps meaning what it meant: on is `always`.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeframe.models.panel import AndroidHealth, CameraStream, Panel
from homeframe.models.person import Person
from homeframe.panels.tablet_presence import (
    DEBOUNCE_SECONDS,
    TabletCameraPresence,
    heartbeat,
    presence,
)
from homeframe.rules.camera import house_empty
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from homeframe.storage.people import PeopleStore
from tests.unit.test_presence_resolution import FakeStates

ALEX = "person.alex"
SAM = "person.sam"
TABLET = AndroidHealth(platform="android", battery=80, plugged=True)


class Bus:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []

    def send(self, panel_id: str, directive: dict) -> int:
        self.sent.append((panel_id, directive))
        return 1

    def told(self, panel_id: str) -> list[bool | None]:
        return [d["house_empty"] for p, d in self.sent
                if p == panel_id and d["type"] == "camera_presence"]


def world(tmp_path, *, states: dict[str, str] | None = None, people=(ALEX, SAM)):
    panels = PanelStore(JsonStore(tmp_path / "store"))
    panels.save(Panel(id="hall", name="Hall", android=TABLET,
                      camera_stream=CameraStream(mode="away")))
    panels.save(Panel(id="desk", name="Desk", android=TABLET,
                      camera_stream=CameraStream(mode="always")))
    panels.save(Panel(id="pi", name="Pi"))
    store = PeopleStore(JsonStore(tmp_path / "people-store"), tmp_path / "people")
    for entity_id in people:
        store.save(Person(id=entity_id.replace(".", "_"), entity_id=entity_id))
    ctx = SimpleNamespace(panels=panels, people=store, states=FakeStates(states),
                          directives=Bus())
    return ctx


# --- the answer ----------------------------------------------------------------------


def test_the_house_is_empty_only_when_everyone_is_known_to_be_out(tmp_path) -> None:
    ctx = world(tmp_path, states={ALEX: "not_home", SAM: "Work"})
    assert house_empty(ctx) is True
    assert presence(ctx) == (True, "everyone is away")

    ctx.states.change(SAM, "home")
    assert presence(ctx) == (False, "someone is home")

    # Unknown is never empty: the camera stays off on a guess.
    for unknown in ("unknown", "unavailable", ""):
        ctx.states.change(SAM, unknown)
        assert presence(ctx) == (None, "a household member's presence is unknown"), unknown
    # ...but one known home is enough to say "not empty".
    ctx.states.change(ALEX, "home")
    assert presence(ctx)[0] is False


def test_no_people_kept_is_unknown_not_empty(tmp_path) -> None:
    ctx = world(tmp_path, people=())
    assert presence(ctx) == (None, "no household people are set up")
    # A person never seen by Home Assistant is unknown too.
    assert presence(world(tmp_path / "b", states={ALEX: "not_home"}))[0] is None


# --- telling the tablets ---------------------------------------------------------------


async def test_a_change_is_told_to_the_tablets_in_away_only(tmp_path) -> None:
    ctx = world(tmp_path, states={ALEX: "home", SAM: "not_home"})
    watcher = TabletCameraPresence(ctx)
    await watcher.start()
    try:
        assert ctx.states.acquired == {ALEX, SAM}
        assert ctx.directives.told("hall") == [False]

        ctx.states.change(ALEX, "not_home")
        await asyncio.sleep(DEBOUNCE_SECONDS + 0.15)
        assert ctx.directives.told("hall") == [False, True]
        assert {p for p, _ in ctx.directives.sent} == {"hall"}, "always, off and a Pi hear nothing"

        # Nothing moved: nothing sent. An unrelated entity does not even look.
        ctx.states.change("light.porch", "on")
        ctx.states.change(SAM, "Work")
        await asyncio.sleep(DEBOUNCE_SECONDS + 0.15)
        assert ctx.directives.told("hall") == [False, True]

        # Coming home goes unknown -> off at once, never "still empty".
        ctx.states.change(SAM, "unavailable")
        await asyncio.sleep(DEBOUNCE_SECONDS + 0.15)
        assert ctx.directives.told("hall") == [False, True, None]
    finally:
        await watcher.stop()
    assert ctx.states.acquired == set()


async def test_people_are_held_only_while_a_tablet_is_in_away(tmp_path) -> None:
    ctx = world(tmp_path, states={ALEX: "not_home", SAM: "not_home"})
    ctx.panels.update("hall", {"camera_stream": CameraStream(mode="always").model_dump()})
    watcher = TabletCameraPresence(ctx)
    await watcher.refresh()
    assert ctx.states.acquired == set()
    assert ctx.directives.sent == []

    ctx.panels.update("hall", {"camera_stream": CameraStream(mode="away").model_dump()})
    await watcher.refresh()
    assert ctx.states.acquired == {ALEX, SAM}
    assert ctx.directives.told("hall") == [True]
    # A sweep with nothing new tells nobody again.
    await watcher.refresh()
    assert ctx.directives.told("hall") == [True]


def test_the_heartbeat_reply_carries_it_to_a_tablet_in_away(tmp_path) -> None:
    ctx = world(tmp_path, states={ALEX: "not_home", SAM: "not_home"})
    assert heartbeat(ctx, ctx.panels.get("hall")) == {"camera_presence": {"house_empty": True}}
    assert heartbeat(ctx, ctx.panels.get("desk")) == {}
    assert heartbeat(ctx, ctx.panels.get("pi")) == {}


# --- the setting ---------------------------------------------------------------------


def test_an_old_record_without_a_mode_keeps_its_meaning() -> None:
    assert CameraStream.model_validate({"enabled": True}).mode == "always"
    assert CameraStream.model_validate({"enabled": False}).mode == "off"
    assert CameraStream.model_validate({}).mode == "off"
    # `mode` decides, and `enabled` follows it.
    away = CameraStream.model_validate({"enabled": False, "mode": "away"})
    assert (away.mode, away.enabled) == ("away", True)
    assert CameraStream.model_validate({"enabled": True, "mode": "off"}).enabled is False
    assert CameraStream().motion_sensor is False
