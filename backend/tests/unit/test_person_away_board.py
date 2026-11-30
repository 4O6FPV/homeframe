"""Per-person home and away phone boards (`User.away_dashboard_id`).

The contract, from `PresenceResolver.choose_for_user` and the live switch:

- home → the person's home board; known away → their away board;
- unknown presence is home (rule 4); an unpublished away board is skipped
  (rule 5); no away board is exactly the old behaviour;
- each person independently: one adult leaving moves only their own phone,
  and both away means both see their own away boards;
- the away board is then an entry like any other: its own rules run;
- live: leaving sends one `presence_reroute` with `why: "away"`, coming back
  one with `why: "home"`, and the other person's phone hears nothing;
- an away board is reason enough to watch presence, with no rules anywhere.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.rules.presence import PresenceResolver
from homeframe.rules.presence_switch import PresenceSwitchWatcher
from homeframe.storage.dashboards import DashboardStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore
from tests.unit.test_presence_resolution import (
    FakeStates,
    board,
    fake_registry,
    publish,
    rule,
)
from tests.unit.test_presence_switch import FakeViewerSocket, let_the_debounce_land

ALEX = "person.alex"
SAM = "person.sam"


def account(user_id: str, person: str, home: str | None, away: str | None = None):
    return SimpleNamespace(
        id=user_id,
        name=user_id.title(),
        person_entity_id=person,
        dashboard_id=home,
        away_dashboard_id=away,
    )


ALEX_ACCOUNT = account("alex", ALEX, "alex-phone", "alex-away")
SAM_ACCOUNT = account("sam", SAM, "sam-phone", "sam-away")


@pytest.fixture
def dashboards(tmp_path) -> DashboardStore:
    store = DashboardStore(JsonStore(tmp_path / "store"))
    publish(store, board("alex-phone"), board("alex-away"), board("sam-phone"), board("sam-away"))
    return store


def make(dashboards, tmp_path, states: dict[str, str] | None = None, accounts=()):
    fake_states = FakeStates(states)
    bus = DirectiveBus()
    by_id = {one.id: one for one in accounts}
    users = SimpleNamespace(get=by_id.get, list_ids=lambda: list(by_id))
    resolver = PresenceResolver(
        fake_states,
        dashboards,
        PanelStore(JsonStore(tmp_path / "panels")),
        bus,
        users=users,
        registry=fake_registry(ALEX, SAM),
    )
    ctx = SimpleNamespace(presence=resolver, users=users, states=fake_states, directives=bus)
    return resolver, fake_states, bus, ctx


# --- resolution ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "expected", "source"),
    [
        ("home", "alex-phone", "person"),
        ("not_home", "alex-away", "person_away"),
        ("work", "alex-away", "person_away"),  # a named zone is away
        ("unknown", "alex-phone", "person"),  # rule 4: unknown is home
        ("unavailable", "alex-phone", "person"),
    ],
)
def test_the_person_presence_picks_home_or_away(
    dashboards, tmp_path, state, expected, source
) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: state})

    choice = resolver.choose_for_user(ALEX_ACCOUNT)

    assert (choice.board_id, choice.source) == (expected, source)


def test_no_person_state_at_all_is_home(dashboards, tmp_path) -> None:
    """Cold boot, HA not connected yet: the home board, never a guess."""
    resolver, *_ = make(dashboards, tmp_path)

    assert resolver.choose_for_user(ALEX_ACCOUNT).board_id == "alex-phone"


def test_without_an_away_board_away_is_the_home_board(dashboards, tmp_path) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home"})

    choice = resolver.choose_for_user(account("alex", ALEX, "alex-phone"))

    assert (choice.board_id, choice.source) == ("alex-phone", "person")


def test_an_unpublished_away_board_is_skipped(dashboards, tmp_path) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home"})

    choice = resolver.choose_for_user(account("alex", ALEX, "alex-phone", "never-published"))

    assert choice.board_id == "alex-phone"


def test_no_home_board_is_no_board_even_when_away(dashboards, tmp_path) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home"})

    choice = resolver.choose_for_user(account("alex", ALEX, None, "alex-away"))

    assert choice.board_id is None


def test_each_person_independently(dashboards, tmp_path) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home", SAM: "home"})
    assert resolver.choose_for_user(ALEX_ACCOUNT).board_id == "alex-away"
    assert resolver.choose_for_user(SAM_ACCOUNT).board_id == "sam-phone"


def test_both_away_both_see_their_own_away_board(dashboards, tmp_path) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home", SAM: "not_home"})
    assert resolver.choose_for_user(ALEX_ACCOUNT).board_id == "alex-away"
    assert resolver.choose_for_user(SAM_ACCOUNT).board_id == "sam-away"


def test_the_away_board_is_an_entry_whose_rules_run(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("alex-away-empty"),
        board("alex-away", [rule("alex-away-empty", household="nobody_home")]),
    )
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home", SAM: "not_home"})

    choice = resolver.choose_for_user(ALEX_ACCOUNT)

    assert (choice.board_id, choice.entry_id, choice.rule) == ("alex-away-empty", "alex-away", 1)


def test_the_reason_says_away(dashboards, tmp_path) -> None:
    resolver, *_ = make(dashboards, tmp_path, {ALEX: "not_home"})

    assert "away board" in resolver.choose_for_user(ALEX_ACCOUNT).reason()


# --- the live switch -------------------------------------------------------------


async def test_leaving_reroutes_only_the_leaver_and_says_why(dashboards, tmp_path) -> None:
    _resolver, states, bus, ctx = make(
        dashboards, tmp_path, {ALEX: "home", SAM: "home"}, accounts=(ALEX_ACCOUNT, SAM_ACCOUNT)
    )
    watcher = PresenceSwitchWatcher(ctx, cooldown_seconds=0.0)
    await watcher.start()
    alex = FakeViewerSocket(bus, "alex", "alex-phone")
    sam = FakeViewerSocket(bus, "sam", "sam-phone")

    states.change(ALEX, "not_home")
    await let_the_debounce_land()

    assert alex.received == [
        {"type": "presence_reroute", "dashboard_id": "alex-away", "why": "away"}
    ]
    assert sam.received == []

    alex.navigate("alex-away")
    states.change(ALEX, "home")
    await let_the_debounce_land()

    assert alex.received[-1] == {
        "type": "presence_reroute", "dashboard_id": "alex-phone", "why": "home"
    }
    assert sam.received == []
    alex.close()
    sam.close()
    await watcher.stop()


async def test_an_away_board_alone_is_reason_to_watch_presence(dashboards, tmp_path) -> None:
    """No presence rule on any board: without the away board the watcher
    would hold no subscription at all (FR-HA-6) and the phone would never move."""
    _resolver, states, _bus, ctx = make(
        dashboards, tmp_path, {ALEX: "home"}, accounts=(ALEX_ACCOUNT,)
    )
    watcher = PresenceSwitchWatcher(ctx)
    await watcher.start()

    assert ALEX in states.acquired
    await watcher.stop()


async def test_no_away_boards_and_no_rules_watch_nothing(dashboards, tmp_path) -> None:
    _resolver, states, _bus, ctx = make(
        dashboards, tmp_path, {ALEX: "home"}, accounts=(account("alex", ALEX, "alex-phone"),)
    )
    watcher = PresenceSwitchWatcher(ctx)
    await watcher.start()

    assert states.acquired == set()
    await watcher.stop()
