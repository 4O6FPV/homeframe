"""Watch-on-TV orchestration — the #111 follow-on.

The chain under test: press "Watch on TV" on a tablet and the *television*
comes on (through the Harmony activity), switches to Plex (through the ADB
remote's deep-link), and plays the title. Nothing plays on the tablet.

The things worth protecting hardest:

1. THE HOUSE RULE, pinned: TV power always goes through the Harmony activity.
   No chain outcome — success, timeout, skip — may ever call
   `media_player.turn_on`, or the physical remote is stranded out of sync.
2. The step log is honest: "TV woke but Plex never appeared" is actionable;
   "error" is not.
3. Single-flight per target: a second press while a chain runs is refused,
   because a repeated Harmony activity press can toggle the room OFF.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from tests.conftest import AdminClient, without_session
from tests.doubles.mock_ha import (
    VALID_TOKEN,
    MockHA,
    ServiceCall,
    ThreadedMockHA,
    threaded_mock_ha,
)

PLEX_ENTITY = "media_player.plex_plex_for_android_tv_living_room_tv"

LIVING_ROOM = {
    "name": "Living Room TV",
    "power_remote": "remote.living_room_hub_remote",
    "power_activity": "Watch NVIDIA SHIELD",
    "app_remote": "remote.living_room_tv",
    "app_activity": "com.plexapp.android",
    "plex_entity": PLEX_ENTITY,
    "wait_seconds": 5,
}


def _stock_state(entity_id: str, state: str) -> dict:
    return {
        "entity_id": entity_id,
        "state": state,
        "attributes": {},
        "last_changed": "2025-07-25T12:00:00+00:00",
        "last_updated": "2025-07-25T12:00:00+00:00",
        "context": {"id": "01", "parent_id": None, "user_id": None},
    }


@pytest.fixture
def runner() -> ThreadedMockHA:
    with threaded_mock_ha() as runner:
        for entity_id, state in [
            ("remote.living_room_hub_remote", "off"),
            ("remote.living_room_tv", "off"),
            # The Plex client on the Shield: unavailable until the app is
            # foregrounded — exactly the live instance's behaviour.
            (PLEX_ENTITY, "unavailable"),
        ]:
            runner.mock.state.states[entity_id] = _stock_state(entity_id, state)
        yield runner


@pytest.fixture
def ha(runner: ThreadedMockHA) -> MockHA:
    return runner.mock


@pytest.fixture
def connected(admin_client: AdminClient, ha: MockHA) -> AdminClient:
    response = admin_client.post(
        "/api/setup/ha", json={"base_url": ha.http_url, "token": VALID_TOKEN}
    )
    assert response.status_code == 200
    return admin_client


def save_targets(client: AdminClient, **overrides) -> None:
    response = client.post(
        "/api/media/watch/targets", json={"targets": [{**LIVING_ROOM, **overrides}]}
    )
    assert response.status_code == 200, response.text


def plex_appears_when_the_app_launches(runner: ThreadedMockHA) -> None:
    """Script the world: the ADB deep-link foregrounds Plex, and a beat later
    HA's Plex client entity comes alive."""

    async def react(call: ServiceCall) -> None:
        if (
            call.domain == "remote"
            and call.service == "turn_on"
            and call.target.get("entity_id") == "remote.living_room_tv"
        ):
            await runner.mock.set_state(PLEX_ENTITY, "idle")

    runner.mock.on_service_call = react


def hub_fires(ha: MockHA) -> list[ServiceCall]:
    return [
        c for c in ha.service_calls
        if (c.domain, c.service) == ("remote", "turn_on")
        and c.target.get("entity_id") == "remote.living_room_hub_remote"
    ]


def assert_the_house_rule(ha: MockHA) -> None:
    """No chain outcome is allowed to power a TV behind the Harmony's back."""
    offenders = [
        c for c in ha.service_calls
        if c.domain == "media_player" and c.service == "turn_on"
    ]
    assert offenders == [], f"media_player.turn_on was called: {offenders}"


def watch(client: AdminClient, **overrides):
    return client.post(
        "/api/media/watch",
        json={
            "target": "Living Room TV",
            "media_type": "movie",
            "title": "Dune",
            "year": 2021,
            **overrides,
        },
    )


# --- the chain --------------------------------------------------------------


def test_the_full_chain_wakes_the_room_and_plays(
    connected: AdminClient, runner: ThreadedMockHA, ha: MockHA
) -> None:
    save_targets(connected)
    plex_appears_when_the_app_launches(runner)

    response = watch(connected)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert [(s["step"], s["ok"]) for s in body["steps"]] == [
        ("check", True), ("power", True), ("app", True), ("wait", True), ("play", True),
    ]

    calls = [(c.domain, c.service, c.target.get("entity_id")) for c in ha.service_calls]
    assert calls == [
        ("remote", "turn_on", "remote.living_room_hub_remote"),
        ("remote", "turn_on", "remote.living_room_tv"),
        ("media_player", "play_media", PLEX_ENTITY),
    ]
    assert ha.service_calls[0].service_data == {"activity": "Watch NVIDIA SHIELD"}
    assert ha.service_calls[1].service_data == {"activity": "com.plexapp.android"}

    play = ha.service_calls[2].service_data
    assert play["media_content_type"] == "movie"
    assert json.loads(play["media_content_id"]) == {
        "library_name": "Movies", "title": "Dune", "year": 2021,
    }


def test_a_tv_show_plays_as_its_show_queue(
    connected: AdminClient, runner: ThreadedMockHA, ha: MockHA
) -> None:
    # v1 semantics, deliberate: a show is sent as content type "episode" with
    # only show_name — HA resolves the show and Plex builds the play queue
    # (next-up in practice). The year is omitted: the episode search takes
    # none, and Overseerr's year is the *premiere* year anyway.
    save_targets(connected)
    plex_appears_when_the_app_launches(runner)

    response = watch(connected, media_type="tv", title="From", year=2022)
    assert response.json()["ok"] is True

    play = ha.service_calls[-1]
    assert (play.domain, play.service) == ("media_player", "play_media")
    assert play.service_data["media_content_type"] == "episode"
    assert json.loads(play.service_data["media_content_id"]) == {
        "library_name": "TV Shows", "show_name": "From",
    }


def test_an_already_available_plex_skips_power_and_app(
    connected: AdminClient, runner: ThreadedMockHA, ha: MockHA
) -> None:
    save_targets(connected)
    runner.call(runner.mock.set_state(PLEX_ENTITY, "idle"))

    body = watch(connected).json()
    assert body["ok"] is True
    assert [s["step"] for s in body["steps"]] == ["check", "play"]
    # The room was already on: the Harmony was never touched, because firing
    # its activity again could have toggled the room OFF.
    assert hub_fires(ha) == []
    assert [c.service for c in ha.service_calls] == ["play_media"]


def test_plex_never_appearing_is_named_in_the_step_log(
    connected: AdminClient, ha: MockHA
) -> None:
    # No scripted reaction: the TV wakes, the app is asked for, and the Plex
    # entity stays unavailable until the bounded wait gives up.
    save_targets(connected, wait_seconds=1)

    body = watch(connected).json()
    assert body["ok"] is False
    failed = body["steps"][-1]
    assert failed["step"] == "wait"
    assert failed["ok"] is False
    assert "Plex never appeared" in failed["detail"]
    # The earlier rungs are reported as the successes they were — "TV woke
    # but Plex never appeared" is the actionable whole.
    assert [(s["step"], s["ok"]) for s in body["steps"][:-1]] == [
        ("check", True), ("power", True), ("app", True),
    ]
    # And nothing was asked to play into the void.
    assert not [c for c in ha.service_calls if c.service == "play_media"]


def test_without_ha_the_chain_fails_at_power_not_with_a_500(
    admin_client: AdminClient,
) -> None:
    save_targets(admin_client)
    response = watch(admin_client)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["steps"][-1]["step"] == "power"
    assert body["steps"][-1]["ok"] is False


# --- the pinned house rule --------------------------------------------------


@pytest.mark.adversarial
def test_no_outcome_ever_calls_turn_on_on_a_tv_media_player(
    connected: AdminClient, runner: ThreadedMockHA, ha: MockHA
) -> None:
    """THE HOUSE RULE: power goes through the Harmony activity, always.

    Exercises every chain shape — full chain, skip, timeout — and pins that
    `media_player.turn_on` was never called on anything.
    """
    save_targets(connected, wait_seconds=1)

    watch(connected)                                      # timeout shape
    plex_appears_when_the_app_launches(runner)
    runner.call(runner.mock.set_state(PLEX_ENTITY, "unavailable"))
    watch(connected)                                      # full chain
    watch(connected)                                      # already-available skip

    assert len(ha.service_calls) > 0
    assert {(c.domain, c.service) for c in ha.service_calls} <= {
        ("remote", "turn_on"), ("media_player", "play_media"),
    }
    assert_the_house_rule(ha)


@pytest.mark.adversarial
def test_a_second_press_while_the_chain_runs_is_refused_not_double_fired(
    connected: AdminClient, runner: ThreadedMockHA, ha: MockHA
) -> None:
    # No reaction scripted, so the first press sits in its wait step with the
    # Harmony already fired — the exact window a double-tap lands in.
    save_targets(connected, wait_seconds=10)

    first_response: list = []

    def first_press() -> None:
        first_response.append(watch(connected))

    thread = threading.Thread(target=first_press)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not hub_fires(ha) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert hub_fires(ha), "the first press never reached the Harmony"

        second = watch(connected)
        assert second.status_code == 409
        assert second.json()["detail"]["code"] == "busy"

        # Let the first chain finish quickly and well.
        runner.call(runner.mock.set_state(PLEX_ENTITY, "idle"))
    finally:
        thread.join(timeout=15)

    assert first_response and first_response[0].json()["ok"] is True
    # The guard did its one job: the Harmony activity fired exactly once —
    # a second fire could have toggled the room OFF under the first chain.
    assert len(hub_fires(ha)) == 1
    assert_the_house_rule(ha)


def test_the_lock_releases_when_the_chain_ends(
    connected: AdminClient, runner: ThreadedMockHA, ha: MockHA
) -> None:
    save_targets(connected, wait_seconds=1)
    assert watch(connected).json()["ok"] is False          # times out, releases
    plex_appears_when_the_app_launches(runner)
    assert watch(connected).json()["ok"] is True           # runs again fine


# --- targets configuration --------------------------------------------------


def test_targets_are_admin_written_and_viewer_read(
    admin_client: AdminClient,
) -> None:
    save_targets(admin_client)
    body = admin_client.get("/api/media/watch/targets").json()
    assert [t["name"] for t in body["targets"]] == ["Living Room TV"]
    assert body["targets"][0]["plex_entity"] == PLEX_ENTITY
    assert body["targets"][0]["wait_seconds"] == 5

    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/media/watch/targets").status_code == 401
        response = anonymous.post(
            "/api/media/watch/targets", json={"targets": []}
        )
        assert response.status_code in (401, 403)


def test_nothing_is_seeded(admin_client: AdminClient) -> None:
    # Targets are authored against the real house, never guessed by code.
    assert admin_client.get("/api/media/watch/targets").json() == {"targets": []}


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "overrides",
    [
        # A TV media_player as the power target is exactly the house-rule
        # violation the config layer must make unrepresentable.
        {"power_remote": "media_player.living_room_tv"},
        {"app_remote": "media_player.living_room_tv"},
        {"plex_entity": "remote.living_room_tv"},
        {"power_activity": ""},
        {"wait_seconds": 0},
    ],
)
def test_a_misconfigured_target_is_refused_before_being_stored(
    admin_client: AdminClient, overrides: dict
) -> None:
    response = admin_client.post(
        "/api/media/watch/targets", json={"targets": [{**LIVING_ROOM, **overrides}]}
    )
    assert response.status_code == 422, response.text
    assert admin_client.get("/api/media/watch/targets").json() == {"targets": []}


def test_duplicate_target_names_are_refused(admin_client: AdminClient) -> None:
    response = admin_client.post(
        "/api/media/watch/targets", json={"targets": [LIVING_ROOM, LIVING_ROOM]}
    )
    assert response.status_code == 422


def test_an_unknown_target_is_a_404_with_a_code(connected: AdminClient) -> None:
    save_targets(connected)
    response = watch(connected, target="Bedroom TV")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "unknown_target"


# --- live progress (v2: the widget's animated chain) --------------------------


def test_progress_answers_idle_for_a_chain_that_never_ran(
    admin_client: AdminClient,
) -> None:
    # "Nothing has happened yet" is a normal state, not a 404 — the widget
    # may poll before its first press.
    body = admin_client.get(
        "/api/media/watch/progress", params={"target": "Living Room TV"}
    ).json()
    assert body == {"running": False, "ok": None, "steps": []}


def test_progress_reports_the_finished_ladder_after_a_chain(
    connected: AdminClient, runner: ThreadedMockHA
) -> None:
    save_targets(connected)
    plex_appears_when_the_app_launches(runner)
    assert watch(connected).json()["ok"] is True

    body = connected.get(
        "/api/media/watch/progress", params={"target": "Living Room TV"}
    ).json()
    assert body["running"] is False
    assert body["ok"] is True
    assert [s["step"] for s in body["steps"]] == [
        "check", "power", "app", "wait", "play",
    ]


def test_progress_is_viewer_surface_like_the_watch_itself(
    admin_client: AdminClient,
) -> None:
    with without_session(admin_client) as anonymous:
        response = anonymous.get(
            "/api/media/watch/progress", params={"target": "Living Room TV"}
        )
        assert response.status_code == 401
