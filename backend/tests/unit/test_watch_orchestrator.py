"""The watch chain's state machine, against a scripted state store.

The integration suite proves the chain against the mock HA end to end; this
file drives the orchestrator directly where the interesting timing lives:
what each poll of the state store reads, and two presses genuinely racing on
one event loop.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from homeframe.ha.service import ServiceCallResult
from homeframe.media.watch import (
    WatchInProgress,
    WatchOrchestrator,
    WatchTarget,
)

TARGET = WatchTarget(
    name="Living Room TV",
    power_remote="remote.living_room_hub_remote",
    power_activity="Watch NVIDIA SHIELD",
    app_remote="remote.living_room_tv",
    app_activity="com.plexapp.android",
    plex_entity="media_player.plex_shield",
    wait_seconds=1,  # poll every 0.1s — same machine, faster clock
)


class ScriptedStates:
    """A StateStore stand-in whose `get` reads from a script.

    The script is the sequence of states successive polls see; the last entry
    repeats forever. `None` means "the store holds nothing for this entity".
    """

    def __init__(self, script: list[str | None]) -> None:
        self._script = list(script)
        self.acquired: list[str] = []
        self.released: list[str] = []

    async def acquire(self, entity_ids, **_kwargs) -> None:
        self.acquired += list(entity_ids)

    async def release(self, entity_ids) -> None:
        self.released += list(entity_ids)

    def get(self, entity_id: str):
        state = self._script.pop(0) if len(self._script) > 1 else self._script[0]
        if state is None:
            return None
        return {"entity_id": entity_id, "state": state, "attributes": {}}


class RecordingServices:
    """A ServiceCaller stand-in: records calls, optionally fails or stalls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, dict]] = []
        self.fail: set[tuple[str, str]] = set()
        self.gate: asyncio.Event | None = None

    async def call(self, domain, service, *, service_data=None, target=None, **_kwargs):
        self.calls.append((domain, service, service_data or {}, target or {}))
        if self.gate is not None:
            await self.gate.wait()
        if (domain, service) in self.fail:
            return ServiceCallResult(ok=False, error="HA refused", code="ha_error")
        return ServiceCallResult(ok=True)


def build(script):
    states = ScriptedStates(script)
    services = RecordingServices()
    return WatchOrchestrator(states, services), states, services


async def run(orchestrator, media_type="movie", title="Dune", year=2021):
    return await orchestrator.watch(
        TARGET, media_type=media_type, title=title, year=year, caller="test"
    )


async def test_the_happy_chain_polls_until_plex_appears() -> None:
    orchestrator, states, services = build(["unavailable", "unavailable", "idle"])
    ok, steps = await run(orchestrator)
    assert ok is True
    assert [(s.step, s.ok) for s in steps] == [
        ("check", True), ("power", True), ("app", True), ("wait", True), ("play", True),
    ]
    assert [(d, s) for d, s, *_ in services.calls] == [
        ("remote", "turn_on"), ("remote", "turn_on"), ("media_player", "play_media"),
    ]
    # Interest was borrowed for the chain and given back.
    assert states.acquired == ["media_player.plex_shield"]
    assert states.released == ["media_player.plex_shield"]


async def test_a_timeout_reports_wait_and_releases_interest() -> None:
    orchestrator, states, _services = build(["unavailable"])
    ok, steps = await run(orchestrator)
    assert ok is False
    assert steps[-1].step == "wait"
    assert steps[-1].ok is False
    assert "Plex never appeared" in steps[-1].detail
    # The fallback rung is released even when the chain fails.
    assert states.released == ["media_player.plex_shield"]


async def test_an_entity_ha_has_never_seen_counts_as_unavailable() -> None:
    orchestrator, _states, services = build([None, "idle"])
    ok, steps = await run(orchestrator)
    assert ok is True
    assert [s.step for s in steps] == ["check", "power", "app", "wait", "play"]
    assert services.calls[0][:2] == ("remote", "turn_on")


async def test_already_available_goes_straight_to_play() -> None:
    orchestrator, _states, services = build(["paused"])
    ok, steps = await run(orchestrator)
    assert ok is True
    assert [s.step for s in steps] == ["check", "play"]
    assert [s for _, s, *_ in services.calls] == ["play_media"]


async def test_a_refused_power_step_stops_the_chain() -> None:
    orchestrator, _states, services = build(["unavailable"])
    services.fail.add(("remote", "turn_on"))
    ok, steps = await run(orchestrator)
    assert ok is False
    assert [(s.step, s.ok) for s in steps] == [("check", True), ("power", False)]
    # One refused call; no app launch, no play into a dead room.
    assert len(services.calls) == 1


@pytest.mark.adversarial
async def test_two_racing_presses_fire_the_harmony_exactly_once() -> None:
    orchestrator, _states, services = build(["unavailable", "idle"])
    services.gate = asyncio.Event()  # holds the first press inside its power call

    first = asyncio.create_task(run(orchestrator))
    await asyncio.sleep(0.05)  # let the first press reach the gate
    with pytest.raises(WatchInProgress):
        # Bounded: with the guard broken, the second press would *join* the
        # gate and hang — the timeout turns that regression into a clean
        # failure rather than a stuck suite.
        await asyncio.wait_for(run(orchestrator), timeout=2)

    services.gate.set()
    ok, _steps = await first
    assert ok is True
    power_calls = [c for c in services.calls if c[:2] == ("remote", "turn_on")
                   and c[3] == {"entity_id": TARGET.power_remote}]
    assert len(power_calls) == 1


async def test_the_lock_is_per_target_and_releases() -> None:
    orchestrator, _states, _services = build(["paused"])
    await run(orchestrator)
    # Sequential presses are fine — the guard covers in-flight only.
    ok, _steps = await run(orchestrator)
    assert ok is True


async def test_play_payloads_movie_and_show() -> None:
    orchestrator, _states, services = build(["paused"])
    await run(orchestrator, media_type="movie", title="Dune", year=2021)
    await run(orchestrator, media_type="tv", title="From", year=2022)
    await run(orchestrator, media_type="movie", title="Undated", year=None)

    payloads = [data for d, s, data, _t in services.calls if s == "play_media"]
    assert payloads[0]["media_content_type"] == "movie"
    assert json.loads(payloads[0]["media_content_id"]) == {
        "library_name": "Movies", "title": "Dune", "year": 2021,
    }
    # A show: type "episode", show_name only — HA resolves the show and Plex
    # builds the queue. No year: the episode search takes none.
    assert payloads[1]["media_content_type"] == "episode"
    assert json.loads(payloads[1]["media_content_id"]) == {
        "library_name": "TV Shows", "show_name": "From",
    }
    # No year → none sent, rather than year: null confusing the search.
    assert "year" not in json.loads(payloads[2]["media_content_id"])


async def test_a_room_without_library_names_uses_plexs_own() -> None:
    from dataclasses import replace

    class Plex:
        async def library_titles(self):
            return {"movie": "Films", "show": "Series"}

    states, services = build(["paused"])[1:]
    orchestrator = WatchOrchestrator(states, services, plex=Plex())
    unnamed = replace(TARGET, movie_library="", show_library="")
    resolved = await orchestrator.libraries_for(unnamed)
    assert (resolved.movie_library, resolved.show_library) == ("Films", "Series")
    # A room that names its own keeps them; without Plex, Plex's usual names.
    named = replace(TARGET, movie_library="Movies", show_library="TV Shows")
    assert (await orchestrator.libraries_for(named)).movie_library == "Movies"
    bare = await WatchOrchestrator(states, services).libraries_for(unnamed)
    assert (bare.movie_library, bare.show_library) == ("Movies", "TV Shows")


# --- live progress (v2: the animated chain) ----------------------------------


async def test_progress_is_visible_while_the_chain_runs() -> None:
    """A concurrent poll sees the steps so far, marked running.

    The widget renders the artifact's step ladder from these polls — the
    contract is that appended steps are visible before the chain finishes,
    not only in the final response.
    """
    orchestrator, _states, services = build(["unavailable", "idle"])
    services.gate = asyncio.Event()  # holds the chain inside its power call

    task = asyncio.create_task(run(orchestrator))
    await asyncio.sleep(0.05)
    mid = orchestrator.progress(TARGET.name)
    assert mid is not None
    assert mid["running"] is True
    assert mid["ok"] is None
    # check has reported; power is in flight and not yet in the ladder.
    assert [s["step"] for s in mid["steps"]] == ["check"]

    services.gate.set()
    ok, _steps = await task
    assert ok is True

    done = orchestrator.progress(TARGET.name)
    assert done["running"] is False
    assert done["ok"] is True
    assert [s["step"] for s in done["steps"]] == [
        "check", "power", "app", "wait", "play",
    ]
    # Public-shaped, exactly what the endpoint relays.
    assert all(set(s) == {"step", "ok", "detail"} for s in done["steps"])


async def test_progress_survives_the_chain_and_reports_failure() -> None:
    orchestrator, _states, services = build(["unavailable"])
    services.fail.add(("remote", "turn_on"))
    ok, _steps = await run(orchestrator)
    assert ok is False

    record = orchestrator.progress(TARGET.name)
    assert record["running"] is False
    assert record["ok"] is False
    assert [(s["step"], s["ok"]) for s in record["steps"]] == [
        ("check", True), ("power", False),
    ]


async def test_progress_for_a_never_run_target_is_none() -> None:
    orchestrator, _states, _services = build(["paused"])
    assert orchestrator.progress("Bedroom TV") is None


async def test_a_new_run_replaces_the_previous_ladder() -> None:
    orchestrator, _states, _services = build(["paused"])
    await run(orchestrator)
    first = orchestrator.progress(TARGET.name)["steps"]
    await run(orchestrator)
    second = orchestrator.progress(TARGET.name)
    # Fresh ladder, not an append onto the old one.
    assert [s["step"] for s in second["steps"]] == [s["step"] for s in first]
    assert len(second["steps"]) == 2  # check (already there) + play
