"""Presence resolution — the precedence contract, stated as tests (#75).

The contract under test is the numbered list in `homeframe.rules.presence`:
document order wins, absent selectors do not constrain, unknown never matches,
unpublished targets are skipped, one hop only, and a board with no rules is
the identity function — the backward-compatibility clause.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.models.dashboard import Dashboard, PresenceRule, PresenceWhen
from homeframe.rules.presence import (
    RERESOLVE_DEBOUNCE_SECONDS,
    PresenceResolver,
    classify_network,
    viewer_key,
)
from homeframe.storage.dashboards import DashboardStore
from homeframe.storage.json_store import JsonStore
from homeframe.storage.panels import PanelStore

ALEX = "person.alex"
SAM = "person.sam"


async def let_the_debounce_land() -> None:
    """The watcher coalesces a burst of person changes; wait it out."""
    await asyncio.sleep(RERESOLVE_DEBOUNCE_SECONDS + 0.15)


class FakeStates:
    def __init__(self, states: dict[str, str] | None = None) -> None:
        self._states = {
            entity_id: {"entity_id": entity_id, "state": value}
            for entity_id, value in (states or {}).items()
        }
        self._listeners = []
        self.acquired: set[str] = set()

    def get(self, entity_id):
        return self._states.get(entity_id)

    def listen(self, listener):
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def acquire(self, entity_ids, **_kwargs):
        self.acquired |= set(entity_ids)

    async def release(self, entity_ids):
        self.acquired -= set(entity_ids)

    def change(self, entity_id: str, value: str) -> None:
        self._states[entity_id] = {"entity_id": entity_id, "state": value}
        for listener in list(self._listeners):
            listener({entity_id: self._states[entity_id]})


class FakeBus:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []

    def reassign(self, key, dashboard_id):
        self.sent.append((key, {"type": "reassign", "dashboard_id": dashboard_id}))
        return 1

    def reassigns_for(self, key: str) -> list[str]:
        return [d["dashboard_id"] for k, d in self.sent if k == key]


def fake_registry(*persons: str):
    return SimpleNamespace(
        snapshot=SimpleNamespace(
            entities={
                person: SimpleNamespace(domain="person", disabled=False)
                for person in persons
            }
        )
    )


def board(dashboard_id: str, rules: list[PresenceRule] | None = None) -> Dashboard:
    return Dashboard(
        id=dashboard_id,
        name=dashboard_id.title(),
        profile_id="pi-15in-1080p",
        presence_rules=rules or [],
        pages=[],
    )


def rule(dashboard_id: str, **when) -> PresenceRule:
    return PresenceRule(when=PresenceWhen(**when), dashboard_id=dashboard_id)


@pytest.fixture
def dashboards(tmp_path) -> DashboardStore:
    return DashboardStore(JsonStore(tmp_path / "store"))


def publish(dashboards: DashboardStore, *boards: Dashboard) -> None:
    for one in boards:
        dashboards.save_draft(one)
        dashboards.publish(one.id)


def resolver(
    dashboards,
    tmp_path,
    states: dict[str, str] | None = None,
    persons: tuple[str, ...] = (ALEX, SAM),
) -> tuple[PresenceResolver, FakeStates, FakeBus, PanelStore]:
    fake_states = FakeStates(states)
    bus = FakeBus()
    panels = PanelStore(JsonStore(tmp_path / "panels"))
    users = SimpleNamespace(get=lambda _uid: None)
    engine = PresenceResolver(
        fake_states,
        dashboards,
        panels,
        bus,
        users=users,
        registry=fake_registry(*persons),
    )
    return engine, fake_states, bus, panels


# --- the identity clause (backward compatibility) ---------------------------


def test_a_board_with_no_rules_resolves_to_itself(dashboards, tmp_path) -> None:
    publish(dashboards, board("kitchen"))
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home"})

    assert engine.resolve("kitchen") == "kitchen"


def test_an_unpublished_entry_is_returned_unchanged(dashboards, tmp_path) -> None:
    """The caller's own 404 handling must see exactly what it always saw."""
    engine, *_ = resolver(dashboards, tmp_path)

    assert engine.resolve("never-existed") == "never-existed"


def test_draft_rules_do_not_move_anything(dashboards, tmp_path) -> None:
    """Rules take effect at publish, like every other part of the record."""
    publish(dashboards, board("family"), board("family-away"))
    # Add rules to the *draft* only.
    dashboards.save_draft(
        board("family", [rule("family-away", household="nobody_home")])
    )
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "not_home", SAM: "not_home"})

    assert engine.resolve("family") == "family"


# --- selectors ---------------------------------------------------------------


def test_persons_home_requires_all_of_them(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("family", [rule("family-both", persons_home=[ALEX, SAM])]),
        board("family-both"),
    )
    engine, states, *_ = resolver(
        dashboards, tmp_path, {ALEX: "home", SAM: "not_home"}
    )

    assert engine.resolve("family") == "family"
    states.change(SAM, "home")
    assert engine.resolve("family") == "family-both"


def test_persons_home_and_away_compose_into_one_of_two(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board(
            "family",
            [rule("alex-alone", persons_home=[ALEX], persons_away=[SAM])],
        ),
        board("alex-alone"),
    )
    engine, states, *_ = resolver(
        dashboards, tmp_path, {ALEX: "home", SAM: "home"}
    )

    assert engine.resolve("family") == "family"
    states.change(SAM, "work")  # any zone that is not "home" is away
    assert engine.resolve("family") == "alex-alone"


def test_household_shapes(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board(
            "family",
            [
                rule("family-empty", household="nobody_home"),
                rule("family-full", household="everyone_home"),
                rule("family-some", household="anyone_home"),
            ],
        ),
        board("family-empty"),
        board("family-full"),
        board("family-some"),
    )
    engine, states, *_ = resolver(
        dashboards, tmp_path, {ALEX: "not_home", SAM: "not_home"}
    )

    assert engine.resolve("family") == "family-empty"
    states.change(ALEX, "home")
    assert engine.resolve("family") == "family-some"
    states.change(SAM, "home")
    assert engine.resolve("family") == "family-full"


def test_viewer_selector_matches_only_that_person_asking(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("mobile", [rule("mobile-alex", viewer=ALEX)]),
        board("mobile-alex"),
    )
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home"})

    assert engine.resolve("mobile", viewer=ALEX) == "mobile-alex"
    assert engine.resolve("mobile", viewer=SAM) == "mobile"
    # A wall panel has no viewer, so a viewer rule can never move a wall.
    assert engine.resolve("mobile") == "mobile"


def test_viewer_home_is_the_person_asking_selector(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("mobile", [rule("mobile-out", viewer_home=False)]),
        board("mobile-out"),
    )
    engine, states, *_ = resolver(dashboards, tmp_path, {ALEX: "not_home"})

    assert engine.resolve("mobile", viewer=ALEX) == "mobile-out"
    states.change(ALEX, "home")
    assert engine.resolve("mobile", viewer=ALEX) == "mobile"
    # Anonymous caller: the selector needs a viewer, so it never matches.
    assert engine.resolve("mobile") == "mobile"


def test_network_selector(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("guest", [rule("guest-away", network="remote")]),
        board("guest-away"),
    )
    engine, *_ = resolver(dashboards, tmp_path)

    assert engine.resolve("guest", network="remote") == "guest-away"
    assert engine.resolve("guest", network="local") == "guest"
    # Unknown network (no CIDR configured) never matches — rule 4.
    assert engine.resolve("guest", network=None) == "guest"


def test_selectors_within_a_rule_are_and_combined(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board(
            "mobile",
            [rule("both", viewer=ALEX, household="anyone_home")],
        ),
        board("both"),
    )
    engine, *_ = resolver(
        dashboards, tmp_path, {ALEX: "not_home", SAM: "not_home"}
    )

    # Right viewer, wrong household: no match.
    assert engine.resolve("mobile", viewer=ALEX) == "mobile"


# --- precedence --------------------------------------------------------------


def test_first_matching_rule_wins_in_document_order(dashboards, tmp_path) -> None:
    """Rule 2: order is the author's precedence knob. Both rows match; the
    first one is the answer, deterministically."""
    publish(
        dashboards,
        board(
            "family",
            [
                rule("first", household="anyone_home"),
                rule("second", household="anyone_home"),
            ],
        ),
        board("first"),
        board("second"),
    )
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home", SAM: "not_home"})

    assert engine.resolve("family") == "first"


def test_a_general_row_above_shadows_the_specific_row_below(dashboards, tmp_path) -> None:
    """The sharp edge of document order, stated so nobody discovers it on a
    wall: an always-matching default row placed first wins over everything."""
    publish(
        dashboards,
        board(
            "family",
            [
                rule("default-board"),  # empty when: matches everyone
                rule("alex-board", viewer=ALEX),
            ],
        ),
        board("default-board"),
        board("alex-board"),
    )
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home"})

    assert engine.resolve("family", viewer=ALEX) == "default-board"


def test_an_empty_when_is_an_explicit_default_row(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board(
            "family",
            [
                rule("family-empty", household="nobody_home"),
                rule("fallback"),
            ],
        ),
        board("family-empty"),
        board("fallback"),
    )
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home", SAM: "home"})

    assert engine.resolve("family") == "fallback"


def test_a_disabled_rule_is_skipped(dashboards, tmp_path) -> None:
    disabled = rule("family-empty", household="nobody_home")
    disabled.enabled = False
    publish(dashboards, board("family", [disabled]), board("family-empty"))
    engine, *_ = resolver(
        dashboards, tmp_path, {ALEX: "not_home", SAM: "not_home"}
    )

    assert engine.resolve("family") == "family"


def test_resolution_is_one_hop_only(dashboards, tmp_path) -> None:
    """Rule 6: the target's own rules are not consulted — no chains, and a
    cycle written into two boards cannot hang the server."""
    publish(
        dashboards,
        board("a", [rule("b", household="anyone_home")]),
        board("b", [rule("a", household="anyone_home")]),
    )
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home", SAM: "home"})

    assert engine.resolve("a") == "b"
    assert engine.resolve("b") == "a"


# --- the unknown clause -------------------------------------------------------


def test_unknown_presence_never_matches(dashboards, tmp_path) -> None:
    """Rule 4: a cold boot (no person state yet) serves the entry board, not a
    guess that the house is empty."""
    publish(
        dashboards,
        board("family", [rule("family-empty", household="nobody_home")]),
        board("family-empty"),
    )
    engine, *_ = resolver(dashboards, tmp_path, states={})  # HA not up yet

    assert engine.resolve("family") == "family"


@pytest.mark.adversarial
def test_an_unavailable_person_poisons_only_the_rules_that_need_them(
    dashboards, tmp_path
) -> None:
    publish(
        dashboards,
        board(
            "family",
            [
                rule("needs-both", persons_home=[ALEX, SAM]),
                rule("needs-alex", persons_home=[ALEX]),
            ],
        ),
        board("needs-both"),
        board("needs-alex"),
    )
    engine, *_ = resolver(
        dashboards, tmp_path, {ALEX: "home", SAM: "unavailable"}
    )

    assert engine.resolve("family") == "needs-alex"


# --- the published-target guard ----------------------------------------------


@pytest.mark.adversarial
def test_a_rule_pointing_at_an_unpublished_board_is_skipped(
    dashboards, tmp_path
) -> None:
    """Rule 5: the reassign guard, applied to rules — a matched row must not
    be able to blank a wall."""
    publish(
        dashboards,
        board(
            "family",
            [
                rule("never-published", household="anyone_home"),
                rule("fallback", household="anyone_home"),
            ],
        ),
        board("fallback"),
    )
    dashboards.save_draft(board("never-published"))  # draft only
    engine, *_ = resolver(dashboards, tmp_path, {ALEX: "home", SAM: "home"})

    assert engine.resolve("family") == "fallback"


# --- the watcher: re-resolution and push --------------------------------------


@pytest.mark.asyncio
async def test_a_person_change_moves_a_served_panel(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("family", [rule("family-empty", household="nobody_home")]),
        board("family-empty"),
    )
    engine, states, bus, panels = resolver(
        dashboards, tmp_path, {ALEX: "home", SAM: "not_home"}
    )
    panels.create("wall", "Wall", dashboard_id="family")
    await engine.start()
    engine.note_shown("wall", "family")  # what /panel just served

    states.change(ALEX, "not_home")
    await let_the_debounce_land()

    assert bus.reassigns_for("wall") == ["family-empty"]
    await engine.stop()


@pytest.mark.asyncio
async def test_no_push_when_the_answer_did_not_move(dashboards, tmp_path) -> None:
    """Presence flapping between two away zones must not reload a wall."""
    publish(
        dashboards,
        board("family", [rule("family-empty", household="nobody_home")]),
        board("family-empty"),
    )
    engine, states, bus, panels = resolver(
        dashboards, tmp_path, {ALEX: "home", SAM: "not_home"}
    )
    panels.create("wall", "Wall", dashboard_id="family")
    await engine.start()
    engine.note_shown("wall", "family")

    states.change(SAM, "work")  # away → different away
    await let_the_debounce_land()

    assert bus.reassigns_for("wall") == []
    await engine.stop()


@pytest.mark.asyncio
async def test_a_screen_never_served_is_never_pushed(dashboards, tmp_path) -> None:
    """A directive to a panel we have not spoken to would navigate it on the
    strength of a guess."""
    publish(
        dashboards,
        board("family", [rule("family-empty", household="nobody_home")]),
        board("family-empty"),
    )
    engine, states, bus, panels = resolver(
        dashboards, tmp_path, {ALEX: "home", SAM: "not_home"}
    )
    panels.create("wall", "Wall", dashboard_id="family")
    await engine.start()

    states.change(ALEX, "not_home")
    await let_the_debounce_land()

    assert bus.sent == []
    await engine.stop()


@pytest.mark.asyncio
async def test_a_connected_viewers_move_is_not_the_resolvers_to_push(
    dashboards, tmp_path
) -> None:
    """The viewer axis belongs to PresenceSwitchWatcher. This resolver once
    pushed viewers too, and both ride the same state stream: one geofence
    crossing delivered a `reassign` (no cooldown, no mount gate) on top of the
    watcher's `presence_reroute` — two navigations per move. So the strongest
    provocation — a noted viewer, a noted board, a person flip that moves the
    answer — must produce nothing at all from here."""
    publish(
        dashboards,
        board("mobile", [rule("mobile-out", viewer_home=False)]),
        board("mobile-out"),
    )
    states = FakeStates({ALEX: "home"})
    bus = FakeBus()
    panels = PanelStore(JsonStore(tmp_path / "panels"))
    alex = SimpleNamespace(
        id="alex", dashboard_id="mobile", person_entity_id=ALEX
    )
    users = SimpleNamespace(get=lambda uid: alex if uid == "alex" else None)
    engine = PresenceResolver(
        states, dashboards, panels, bus, users=users, registry=fake_registry(ALEX)
    )
    await engine.start()
    engine.note_viewer("alex", None)
    engine.note_shown(viewer_key("alex"), "mobile")

    states.change(ALEX, "not_home")
    await let_the_debounce_land()

    assert bus.reassigns_for(viewer_key("alex")) == []
    assert bus.sent == []
    await engine.stop()


@pytest.mark.asyncio
async def test_only_boards_with_rules_cost_a_subscription(dashboards, tmp_path) -> None:
    """The FR-HA-6 posture: a house that never uses presence rules acquires
    no person entities at all."""
    publish(dashboards, board("kitchen"))
    engine, states, *_ = resolver(dashboards, tmp_path)
    await engine.start()

    assert states.acquired == set()
    await engine.stop()


@pytest.mark.asyncio
async def test_rules_subscribe_the_household(dashboards, tmp_path) -> None:
    publish(
        dashboards,
        board("family", [rule("family-empty", household="nobody_home")]),
        board("family-empty"),
    )
    engine, states, *_ = resolver(dashboards, tmp_path)
    await engine.start()

    assert states.acquired == {ALEX, SAM}
    await engine.stop()


# --- network classification ---------------------------------------------------


def test_classify_network() -> None:
    import ipaddress

    lan = [ipaddress.ip_network("192.0.2.0/24")]
    assert classify_network("192.0.2.120", lan) == "local"
    assert classify_network("8.8.8.8", lan) == "remote"
    # Unknown — not "remote" — when there is nothing to compare against or
    # nothing parseable to compare: rules must not match on a guess.
    assert classify_network("192.0.2.120", []) is None
    assert classify_network(None, lan) is None
    assert classify_network("testclient", lan) is None
