"""The live presence switch — an open phone re-resolves when the household moves.

The contract under test, from `homeframe.rules.presence_switch`:

- a person flip sends exactly one `presence_reroute`, to the right viewer key,
  carrying the resolved board;
- nothing is sent while resolution matches what any of the viewer's live
  sockets declared (a union, deliberately — the reconnect window);
- the per-viewer cooldown collapses a geofence-edge flap into at most a move
  out and a move back — and a move it suppresses is deferred, never dropped;
- wall panels are never touched, whatever their resolution does;
- a person the watcher is not subscribed to cannot trigger it;
- the subscription re-derives when the boards or the accounts change.

The state store fake and the board/rule builders are the presence-resolution
suite's own; the bus is the real `DirectiveBus`, because "who is connected and
showing what" is exactly the honesty this watcher lives on.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.core.directives import DirectiveBus
from homeframe.rules.presence import PresenceResolver, viewer_key
from homeframe.rules.presence_switch import (
    PUSH_DEBOUNCE_SECONDS,
    PresenceSwitchWatcher,
)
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

ALEX = "person.alex"
SAM = "person.sam"
STRANGER = "person.stranger"


async def let_the_debounce_land() -> None:
    await asyncio.sleep(PUSH_DEBOUNCE_SECONDS + 0.15)


class FakeViewerSocket:
    """A signed-in phone's directive subscription, as the runtime makes it.

    Subscribes under the viewer key, declares the board it is showing, and —
    when told to — navigates the way the phone does: the old socket goes away
    and a new one arrives declaring the resolved board.
    """

    def __init__(self, bus: DirectiveBus, user_id: str, dashboard_id: str) -> None:
        self._bus = bus
        self._key = viewer_key(user_id)
        self.board = dashboard_id
        self.received: list[dict] = []
        self._drop = bus.subscribe(
            self._key, self._on_directive, kind="browser", dashboard_id=dashboard_id
        )

    def _on_directive(self, directive: dict) -> None:
        self.received.append(directive)

    def reroutes(self) -> list[str]:
        return [
            d["dashboard_id"]
            for d in self.received
            if d.get("type") == "presence_reroute"
        ]

    def navigate(self, dashboard_id: str) -> None:
        self._drop()
        self.board = dashboard_id
        self._drop = self._bus.subscribe(
            self._key, self._on_directive, kind="browser", dashboard_id=dashboard_id
        )

    def close(self) -> None:
        self._drop()


class ObedientViewerSocket(FakeViewerSocket):
    """A phone that honours every reroute immediately — the flap harness."""

    def _on_directive(self, directive: dict) -> None:
        super()._on_directive(directive)
        if directive.get("type") == "presence_reroute" and directive.get("dashboard_id"):
            self.navigate(directive["dashboard_id"])


def viewer_account(user_id: str = "alex", entry: str = "mobile", person: str = ALEX):
    return SimpleNamespace(id=user_id, dashboard_id=entry, person_entity_id=person)


@pytest.fixture
def dashboards(tmp_path) -> DashboardStore:
    return DashboardStore(JsonStore(tmp_path / "store"))


def harness(
    dashboards,
    tmp_path,
    states_map: dict[str, str] | None = None,
    persons: tuple[str, ...] = (ALEX, SAM),
    accounts: tuple[SimpleNamespace, ...] = (),
    cooldown_seconds: float = 2.0,
):
    states = FakeStates(states_map)
    bus = DirectiveBus()
    by_id = {account.id: account for account in accounts}
    users = SimpleNamespace(
        get=lambda user_id: by_id.get(user_id),
        list_ids=lambda: list(by_id),
    )
    resolver = PresenceResolver(
        states,
        dashboards,
        PanelStore(JsonStore(tmp_path / "panels")),
        bus,
        users=users,
        registry=fake_registry(*persons),
    )
    ctx = SimpleNamespace(presence=resolver, users=users, states=states, directives=bus)
    return PresenceSwitchWatcher(ctx, cooldown_seconds=cooldown_seconds), states, bus


def mobile_boards(dashboards) -> None:
    """The live pair: entry `mobile`, with `viewer_home: true -> mobile-home`."""
    publish(
        dashboards,
        board("mobile", [rule("mobile-home", viewer_home=True)]),
        board("mobile-home"),
    )


# --- the flip ----------------------------------------------------------------


async def test_a_person_flip_sends_exactly_one_reroute_with_the_resolved_board(
    dashboards, tmp_path
) -> None:
    mobile_boards(dashboards)
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "not_home"}, accounts=(viewer_account(),)
    )
    await watcher.start()
    phone = FakeViewerSocket(bus, "alex", "mobile")

    states.change(ALEX, "home")
    await let_the_debounce_land()

    assert phone.received == [
        {"type": "presence_reroute", "dashboard_id": "mobile-home"}
    ]
    phone.close()
    await watcher.stop()


async def test_nothing_is_sent_while_resolution_matches_the_socket(
    dashboards, tmp_path
) -> None:
    """Away → a different away zone: the answer did not move, the phone must
    not hear about it."""
    mobile_boards(dashboards)
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "not_home"}, accounts=(viewer_account(),)
    )
    await watcher.start()
    phone = FakeViewerSocket(bus, "alex", "mobile")

    states.change(ALEX, "work")
    await let_the_debounce_land()

    assert phone.received == []
    phone.close()
    await watcher.stop()


async def test_a_viewer_already_on_the_resolved_board_is_left_alone(
    dashboards, tmp_path
) -> None:
    """The reconnect window: the socket that just navigated declares the
    resolved board, and rerouting it again would send the phone in a circle."""
    mobile_boards(dashboards)
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "home"}, accounts=(viewer_account(),)
    )
    await watcher.start()
    phone = FakeViewerSocket(bus, "alex", "mobile-home")

    states.change(ALEX, "home")  # a re-assertion of the same presence
    await let_the_debounce_land()

    assert phone.received == []
    phone.close()
    await watcher.stop()


async def test_two_devices_on_one_account_are_compared_as_a_union(
    dashboards, tmp_path
) -> None:
    """The documented trade-off behind the reconnect window: `showing` is the
    union across every socket under one viewer key, so while EITHER device
    matches resolution, neither hears anything — the stale second device waits
    for its own next open or the pocket-resume check. The bus cannot aim at
    one socket, and one phone per account is the house this serves."""
    mobile_boards(dashboards)
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "home"}, accounts=(viewer_account(),)
    )
    await watcher.start()
    current = FakeViewerSocket(bus, "alex", "mobile-home")  # matches resolution
    stale = FakeViewerSocket(bus, "alex", "mobile")  # does not

    states.change(ALEX, "home")  # a re-assertion of the same presence
    await let_the_debounce_land()

    assert current.received == []
    assert stale.received == []
    current.close()
    stale.close()
    await watcher.stop()


# --- the cooldown ------------------------------------------------------------


async def test_the_cooldown_collapses_a_geofence_flap(dashboards, tmp_path) -> None:
    """Four boundary flips in quick succession must cost the phone at most a
    move out and a move back — never a navigation per flip — and the move the
    cooldown suppressed still arrives once it expires, leaving the phone
    consistent with where the person actually settled."""
    mobile_boards(dashboards)
    watcher, states, bus = harness(
        dashboards,
        tmp_path,
        {ALEX: "not_home"},
        accounts=(viewer_account(),),
        cooldown_seconds=2.0,
    )
    await watcher.start()
    phone = ObedientViewerSocket(bus, "alex", "mobile")

    for state in ("home", "not_home", "home", "not_home"):
        states.change(ALEX, state)
        await asyncio.sleep(PUSH_DEBOUNCE_SECONDS + 0.1)

    # Inside the cooldown: exactly the first move went out.
    assert phone.reroutes() == ["mobile-home"]

    # Past it: the deferred re-check sends the settled answer, once.
    await asyncio.sleep(2.0)
    assert phone.reroutes() == ["mobile-home", "mobile"]
    assert phone.board == "mobile"
    phone.close()
    await watcher.stop()


# --- who is never touched ----------------------------------------------------


async def test_wall_panels_never_receive_a_reroute(dashboards, tmp_path) -> None:
    """Walls are steered by the rules engine and the resolver's reassignments,
    not by who is logged in — even when the wall's own resolution moves."""
    publish(
        dashboards,
        board("family", [rule("family-empty", household="nobody_home")]),
        board("family-empty"),
    )
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "home", SAM: "not_home"}, accounts=()
    )
    await watcher.start()
    wall: list[dict] = []
    drop = bus.subscribe("wall", wall.append, kind="browser", dashboard_id="family")

    states.change(ALEX, "not_home")  # the wall's resolution moves to family-empty
    await let_the_debounce_land()

    assert [d for d in wall if d.get("type") == "presence_reroute"] == []
    drop()
    await watcher.stop()


async def test_an_unsubscribed_persons_change_is_ignored(dashboards, tmp_path) -> None:
    """A stranger's entity flipping must not run the re-resolution at all —
    proven against a viewer whose socket is knowingly on the wrong board, so a
    wrongly-triggered push would have something to send."""
    mobile_boards(dashboards)
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "not_home"}, accounts=(viewer_account(),)
    )
    await watcher.start()
    phone = FakeViewerSocket(bus, "alex", "mobile")
    await let_the_debounce_land()  # the start-time re-check, already in balance

    # Presence moves without the change event reaching us: the mismatch now
    # stands, and any push from here on would send a reroute.
    states._states[ALEX] = {"entity_id": ALEX, "state": "home"}  # noqa: SLF001

    states.change(STRANGER, "home")
    await let_the_debounce_land()
    assert phone.received == []

    # The control: a subscribed person's change runs the very push the
    # stranger could not, against the same standing mismatch.
    states.change(SAM, "home")
    await let_the_debounce_land()
    assert phone.reroutes() == ["mobile-home"]
    phone.close()
    await watcher.stop()


async def test_a_viewer_with_no_entry_board_is_skipped(dashboards, tmp_path) -> None:
    mobile_boards(dashboards)
    account = SimpleNamespace(id="kid", dashboard_id=None, person_entity_id=ALEX)
    watcher, states, bus = harness(
        dashboards, tmp_path, {ALEX: "not_home"}, accounts=(account,)
    )
    await watcher.start()
    phone = FakeViewerSocket(bus, "kid", "mobile")

    states.change(ALEX, "home")
    await let_the_debounce_land()

    assert phone.received == []
    phone.close()
    await watcher.stop()


# --- the subscription --------------------------------------------------------


async def test_no_rules_means_no_subscription_at_all(dashboards, tmp_path) -> None:
    """The FR-HA-6 posture the resolver keeps, kept here too."""
    publish(dashboards, board("kitchen"))
    watcher, states, _bus = harness(
        dashboards, tmp_path, accounts=(viewer_account(),)
    )
    await watcher.start()

    assert states.acquired == set()
    await watcher.stop()


async def test_refresh_reacquires_after_dashboards_and_accounts_change(
    dashboards, tmp_path
) -> None:
    """The wanted set follows the boards and the accounts, both directions —
    the same re-check the alert watcher runs when its rules change."""
    publish(dashboards, board("kitchen"))
    states = FakeStates()
    bus = DirectiveBus()
    accounts: dict[str, SimpleNamespace] = {}
    users = SimpleNamespace(
        get=lambda user_id: accounts.get(user_id),
        list_ids=lambda: list(accounts),
    )
    resolver = PresenceResolver(
        states,
        dashboards,
        PanelStore(JsonStore(tmp_path / "panels")),
        bus,
        users=users,
        registry=fake_registry(ALEX),
    )
    ctx = SimpleNamespace(presence=resolver, users=users, states=states, directives=bus)
    watcher = PresenceSwitchWatcher(ctx)
    await watcher.start()
    assert states.acquired == set()

    # Rules published: the household is watched.
    mobile_boards(dashboards)
    await watcher.refresh()
    assert states.acquired == {ALEX}

    # An account appears whose person the registry does not know yet: the
    # viewer axis consults it, so it joins the subscription.
    accounts["sam"] = SimpleNamespace(
        id="sam", dashboard_id="mobile", person_entity_id=SAM
    )
    await watcher.refresh()
    assert states.acquired == {ALEX, SAM}

    # The account goes; so does its person.
    accounts.clear()
    await watcher.refresh()
    assert states.acquired == {ALEX}

    # The rules go; so does everything (FR-HA-6, the release direction).
    publish(dashboards, board("mobile"))
    await watcher.refresh()
    assert states.acquired == set()
    await watcher.stop()
