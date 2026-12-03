"""Presence-resolved dashboards — who is asking, and who is home (#75).

A board's `presence_rules` make its assignment an *entry point* rather than a
destination: a panel (or a signed-in phone) assigned `mobile-alex` may be
served `mobile-alex-away` while nobody is home. The resolution happens here,
server-side, for the same reason `/panel` exists at all — the device says who
it is, the server says what it shows (ENDPOINT-CONTRACT.md).

The resolver has two halves:

- **`resolve()`** — a pure read. Given an entry board, an optional viewer
  (a `person.*` entity for whoever is signed in) and an optional network side,
  it returns the dashboard id to serve. Every serve path — `/panel`, the agent
  replies, the heartbeat, a manual reassignment — goes through it, so they
  cannot disagree.
- **The watcher** — rides the existing HA state stream (`StateStore.listen`,
  the same rung the rule engine and the alert watcher stand on; nothing polls).
  When a `person.*` entity changes, every served panel is re-resolved and any
  whose answer moved gets the same `reassign` directive a manual reassignment
  sends. Signed-in phones are `PresenceSwitchWatcher`'s (`presence_switch.py`):
  it carries the cooldown and speaks `presence_reroute`, and pushing viewers
  from here as well once doubled every move.

WHICH BOARD A SCREEN SHOWS — the one rule (Phase 4, 2026-10-30). It used to
be decided in six places (a panel's board and its fallback board, the room
window guessing from the room's panels, presence rules, users, guest access);
every serve path now asks `choose_for_panel` / `choose_for_user` /
`choose_for_guest`, which also say *why*, for the admin:

- a wall: its own board if it has one picked, else its room's board;
- a signed-in phone: the person's board — their *away* board instead while
  their own person entity says they are not home, when they have one;
- an anonymous phone on the LAN: the guest board;

then that entry board's presence rules, below. A rule's `switch_dashboard`
and the voice "show …" commands are moments, not assignments: directives that
pass, never stored.

PRECEDENCE — the whole contract, in order:

1. Identity outranks presence: which *entry* board to resolve is decided by
   who is asking (panel token, then signed-in viewer, then the anonymous local
   guest board) before any rule runs. A person's away board is part of who is
   asking: it is their entry while they are away (known away — unknown is
   home, rule 4), and its own rules then run as any entry's do.
2. Rules are evaluated in stored document order; the FIRST enabled rule whose
   every stated selector matches wins. Order is the author's precedence knob —
   put the specific row above the general one.
3. An absent selector does not constrain; a rule with an empty `when` always
   matches and is how an explicit default row is written. Selectors within a
   rule are AND-combined.
4. Unknown never matches: a selector that needs a person whose presence we do
   not have (HA down, entity unavailable) fails the rule, so the fall-through
   is the entry board — a cold boot serves exactly what it served before this
   feature existed, rather than briefly deciding the house is empty.
5. A matched rule whose target has never been published is skipped (with a
   warning): the same guard `PATCH /api/panels` applies, because a rule must
   not be able to blank a wall.
6. One hop only: the winning target's own rules are NOT re-evaluated. No
   chains means no cycles and no rule three boards away moving this one.
7. No matching rule → the entry board itself, unchanged. A board with no rules
   resolves to itself by construction.
"""

from __future__ import annotations

import asyncio
import ipaddress
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from homeframe.core.logging import get_logger
from homeframe.models.dashboard import Dashboard, NetworkSide, PresenceWhen

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.models.panel import Panel

log = get_logger(__name__)

# Person entities report a zone name when away; exactly "home" means home.
_HOME = "home"
# States that mean "we do not actually know" — rule 4 above.
_UNKNOWN_STATES = (None, "", "unknown", "unavailable")

# Coalesce a burst of person changes (two phones crossing the geofence
# together) into one re-resolution — same shape as the alert watcher's push.
RERESOLVE_DEBOUNCE_SECONDS = 0.3

# Directive-bus key for a signed-in phone, which has no panel id. The prefix
# keeps a user called "kitchen" from colliding with the kitchen wall panel.
VIEWER_KEY_PREFIX = "viewer:"


def viewer_key(user_id: str) -> str:
    return f"{VIEWER_KEY_PREFIX}{user_id}"


BoardSource = Literal["screen", "room", "person", "person_away", "guest", "frame", "none"]


@dataclass(frozen=True)
class BoardChoice:
    """Which board, and why — the answer every serve path and the admin share.

    `entry_id` is the board the identity points at; `board_id` is what is
    served after the entry's presence rules (`rule` is the 1-based row that
    moved it, None when none did). `source` says where the entry came from and
    `source_name` names it (the room's name, the person's).
    """

    board_id: str | None
    entry_id: str | None
    source: BoardSource
    source_name: str | None = None
    rule: int | None = None

    def reason(self) -> str:
        """The why, in the admin's words."""
        why = {
            "screen": "picked for this screen",
            "room": f"its room's board ({self.source_name})",
            "person": f"{self.source_name}'s board",
            "person_away": f"{self.source_name}'s away board ({self.source_name} is not home)",
            "guest": "the guest board",
            "frame": "a Frame: it shows photos, not a board",
            "none": "nothing picked: no board of its own and its room has none",
        }[self.source]
        if self.rule is not None:
            why += f", then presence rule {self.rule} of that board"
        return why


def classify_network(host: str | None, trusted: list[ipaddress._BaseNetwork]) -> NetworkSide | None:
    """`local` / `remote` by source address, or None when we cannot say.

    None — not "remote" — when no trusted CIDR is configured or the address is
    unparseable: an unconfigured install must not have `network: remote` rules
    silently matching every request (rule 4: unknown never matches).
    """
    if not trusted or not host:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    return "local" if any(address in network for network in trusted) else "remote"


def guest_reach(access, dashboards) -> set[str]:
    """The boards an anonymous local phone may load: the guest entry plus the
    targets of its own rules. Bounded on purpose — configuring a guest board
    opens exactly that board's audience table to the LAN, not the house."""
    entry = access.get().guest_dashboard_id
    if not entry:
        return set()
    reach = {entry}
    board = dashboards.get_published(entry)
    if board is not None:
        reach |= {rule.dashboard_id for rule in board.presence_rules if rule.enabled}
    return reach


class PresenceResolver:
    def __init__(
        self,
        states,
        dashboards,
        panels,
        directives,
        *,
        users=None,
        registry=None,
    ) -> None:
        self._states = states
        self._dashboards = dashboards
        self._panels = panels
        self._directives = directives
        self._users = users
        self._registry = registry

        self._subscribed: set[str] = set()
        self._unlisten = None
        self._pending: asyncio.Task | None = None
        # directive key → the board it was last served / pushed. Only keys that
        # have actually been served (or connected) are here, and only those are
        # ever pushed to — a directive to a screen we have never spoken to
        # would navigate it on the strength of a guess.
        self._shown: dict[str, str] = {}
        # viewer directive key → (user_id, network side at connect), for
        # re-resolving signed-in phones while they hold a socket.
        self._viewers: dict[str, tuple[str, NetworkSide | None]] = {}
        # panel id → (person entity, monotonic expiry): who Frigate's face
        # recognition saw at a wall (rules/looking.py), for a while. A wall's
        # only viewer: it has no signed-in person.
        self._panel_viewers: dict[str, tuple[str, float]] = {}
        # user id -> (away, monotonic expiry): the admin's test of a phone's
        # away switch (api/admin_test.py), for that account only and for a
        # few minutes. Never consulted for anyone else.
        self._forced: dict[str, tuple[bool, float]] = {}
        self._monotonic = time.monotonic

    # --- resolution (pure reads) -------------------------------------------

    def resolve(
        self,
        entry_id: str,
        *,
        viewer: str | None = None,
        network: NetworkSide | None = None,
    ) -> str:
        """The board to serve for this entry board, viewer and network.

        The precedence contract is the module docstring. Reads the *published*
        record: a draft's rules must not move a wall any more than a draft's
        layout may reach one.
        """
        return self._resolve(entry_id, viewer=viewer, network=network)[0]

    def _resolve(
        self, entry_id: str, *, viewer: str | None, network: NetworkSide | None
    ) -> tuple[str, int | None]:
        """`resolve`, plus the 1-based rule row that moved it (None if none did)."""
        entry = self._dashboards.get_published(entry_id)
        if entry is None:
            # Unpublished/missing entry: nothing to consult; the caller's own
            # existing handling (404 downstream) stays exactly as it was.
            return entry_id, None

        for row, rule in enumerate(entry.presence_rules, start=1):
            if not rule.enabled:
                continue
            if not self._matches(rule.when, viewer=viewer, network=network):
                continue
            if rule.dashboard_id == entry_id:
                return entry_id, None
            if not self._dashboards.is_published(rule.dashboard_id):
                # Rule 5: a rule must not be able to blank a wall.
                log.warning(
                    "presence_rule_target_unpublished",
                    entry=entry_id,
                    target=rule.dashboard_id,
                )
                continue
            return rule.dashboard_id, row
        return entry_id, None

    # --- the one rule: which board, and why --------------------------------

    def _choice(
        self,
        entry: str | None,
        source: BoardSource,
        source_name: str | None = None,
        *,
        viewer: str | None = None,
        network: NetworkSide | None = None,
    ) -> BoardChoice:
        if not entry:
            return BoardChoice(None, None, "none")
        board, rule = self._resolve(entry, viewer=viewer, network=network)
        return BoardChoice(board, entry, source, source_name, rule)

    def choose_for_panel(self, panel: Panel, network: NetworkSide | None = None) -> BoardChoice:
        """A wall: its own pick, else its room's board; then the rules.

        A wall's viewer is whoever Frigate recognized at it in the last few
        minutes (`note_panel_viewer`, rules/looking.py), and nobody otherwise;
        outside `/panel` it has no classified network. Rules using a selector
        the wall cannot answer simply do not match it (rule 3/4).
        """
        if getattr(panel, "frame", None) is not None:
            # A Frame shows the frame board whatever else is set: its own
            # pick and its room's board are kept for when it stops being one,
            # and no board rule moves a photo frame.
            from homeframe.models.frame import FRAME_BOARD_ID

            return BoardChoice(FRAME_BOARD_ID, FRAME_BOARD_ID, "frame")
        if getattr(panel, "use", "room") == "personal":
            # Someone's own app (#90, panels/personal.py): their board, as their
            # signed-in phone gets it. With nobody to be theirs (an account
            # since removed) it is a screen like any other.
            account = (
                self._users.get(panel.user_id)
                if self._users is not None and getattr(panel, "user_id", None)
                else None
            )
            if account is not None:
                return self.choose_for_user(account, network)
        viewer = self.panel_viewer(panel.id)
        if panel.dashboard_id:
            return self._choice(panel.dashboard_id, "screen", viewer=viewer, network=network)
        room = self._panels.get_room(panel.room_id) if panel.room_id else None
        if room is not None and room.board_id:
            return self._choice(room.board_id, "room", room.name, viewer=viewer, network=network)
        return BoardChoice(None, None, "none")

    def choose_for_user(self, user, network: NetworkSide | None = None) -> BoardChoice:
        """A signed-in phone: the person's board, through its rules.

        Their away board instead while their own person entity *says* they are
        away. Each person independently: one adult leaving moves only their own
        phone. Unknown presence (HA down, the entity unavailable) is home —
        rule 4 — and an away board that was never published is skipped like a
        rule's target (rule 5): the phone keeps its home board rather than a
        closed socket. No home board means no board at all, wherever they are.
        """
        viewer = getattr(user, "person_entity_id", None)
        name = getattr(user, "name", None) or getattr(user, "id", None)
        if not getattr(user, "dashboard_id", None):
            return BoardChoice(None, None, "none")
        away = self.away_board_for(user)
        if away is not None:
            return self._choice(away, "person_away", name, viewer=viewer, network=network)
        return self._choice(user.dashboard_id, "person", name, viewer=viewer, network=network)

    def away_board_for(self, user) -> str | None:
        """The away board this user gets right now, or None (home, unknown,
        no away board, or one that cannot be served)."""
        away = getattr(user, "away_dashboard_id", None)
        viewer = getattr(user, "person_entity_id", None)
        forced = self.forced_away(getattr(user, "id", ""))
        if not away or away == user.dashboard_id or (not viewer and forced is None):
            return None
        if forced is False or (forced is None and self._presence(viewer) is not False):
            return None
        if not self._dashboards.is_published(away):
            log.warning("away_board_unpublished", user=user.id, target=away)
            return None
        return away

    def force_away(self, user_id: str, away: bool | None, seconds: float = 0) -> None:
        """Test a phone's away switch: this account reads as away (or home)
        for `seconds`, whatever its person says. None ends the test."""
        if away is None or seconds <= 0:
            self._forced.pop(user_id, None)
            return
        self._forced[user_id] = (bool(away), self._monotonic() + float(seconds))

    def forced_away(self, user_id: str) -> bool | None:
        held = self._forced.get(user_id)
        if held is None:
            return None
        if self._monotonic() >= held[1]:
            self._forced.pop(user_id, None)
            return None
        return held[0]

    def choose_for_guest(
        self, guest_dashboard_id: str | None, network: NetworkSide | None
    ) -> BoardChoice:
        """An anonymous phone: the guest board, and only on the trusted LAN."""
        if network != "local" or not guest_dashboard_id:
            return BoardChoice(None, None, "none")
        return self._choice(guest_dashboard_id, "guest", network=network)

    def resolve_for_panel(self, panel: Panel) -> str | None:
        """A wall panel's answer — `choose_for_panel`'s board."""
        return self.choose_for_panel(panel).board_id

    def _matches(
        self, when: PresenceWhen, *, viewer: str | None, network: NetworkSide | None
    ) -> bool:
        if when.network is not None and network != when.network:
            return False
        if when.viewer is not None and viewer != when.viewer:
            return False
        if when.viewer_home is not None:
            if viewer is None:
                return False
            presence = self._presence(viewer)
            if presence is None or presence != when.viewer_home:
                return False
        for person in when.persons_home:
            if self._presence(person) is not True:
                return False
        for person in when.persons_away:
            if self._presence(person) is not False:
                return False
        if when.household is not None:
            household = self._household()
            if not household:
                return False
            presences = [self._presence(person) for person in sorted(household)]
            if any(presence is None for presence in presences):
                # Rule 4: a household we cannot fully see is not a household
                # shape we will act on.
                return False
            home = sum(1 for presence in presences if presence)
            if when.household == "anyone_home" and home == 0:
                return False
            if when.household == "nobody_home" and home > 0:
                return False
            if when.household == "everyone_home" and home != len(presences):
                return False
        return True

    def _presence(self, person: str) -> bool | None:
        """True home, False away, None unknown — and None never matches."""
        state = self._states.get(person)
        value = state.get("state") if state else None
        if value in _UNKNOWN_STATES:
            return None
        return value == _HOME

    def _household(self) -> set[str]:
        """Every person entity the house has.

        The registry is the honest answer (every `person.*`, 2 on this house);
        the persons named in published rules are the fallback for the window
        before the registry syncs — under-counting there only makes household
        selectors *not* match, which is the safe direction (rule 4).
        """
        persons: set[str] = set()
        if self._registry is not None:
            persons |= {
                entity_id
                for entity_id, info in self._registry.snapshot.entities.items()
                if info.domain == "person" and not info.disabled
            }
        persons |= self._named_in_rules()
        return persons

    def _named_in_rules(self) -> set[str]:
        persons: set[str] = set()
        for dashboard in self._dashboards.list_published():
            for rule in dashboard.presence_rules:
                when = rule.when
                persons.update(when.persons_home)
                persons.update(when.persons_away)
                if when.viewer:
                    persons.add(when.viewer)
        return persons

    def has_any_rules(self) -> bool:
        """Whether any published board carries an enabled presence rule."""
        return any(self._has_rules(d) for d in self._dashboards.list_published())

    def consulted_persons(self) -> set[str]:
        """Every person entity resolution could consult right now.

        The household while any published board has rules; nothing otherwise —
        the FR-HA-6 posture `refresh` enforces, exposed so the live-presence
        watcher subscribes from this one answer rather than re-deriving it.
        """
        return self._household() if self.has_any_rules() else set()

    @staticmethod
    def _has_rules(dashboard: Dashboard) -> bool:
        return any(rule.enabled for rule in dashboard.presence_rules)

    # --- what is on which screen -------------------------------------------

    def note_shown(self, key: str, dashboard_id: str) -> None:
        """Record what a panel/viewer was just served, so a later presence
        change can tell "moved" from "already there" without guessing."""
        self._shown[key] = dashboard_id

    def note_panel_viewer(self, panel_id: str, person: str, seconds: float) -> None:
        """Frigate recognized `person` (a `person.*` entity) at this wall: it
        is the wall's viewer for `seconds` (rules/looking.py)."""
        self._panel_viewers[panel_id] = (person, self._monotonic() + seconds)

    def forget_panel_viewer(self, panel_id: str) -> None:
        self._panel_viewers.pop(panel_id, None)

    def panel_viewer(self, panel_id: str) -> str | None:
        """The person looking at this wall, while the recognition is fresh."""
        record = self._panel_viewers.get(panel_id)
        if record is None:
            return None
        if record[1] <= self._monotonic():
            self._panel_viewers.pop(panel_id, None)
            return None
        return record[0]

    def note_viewer(self, user_id: str, network: NetworkSide | None) -> None:
        """A signed-in phone connected; remember who and from where."""
        self._viewers[viewer_key(user_id)] = (user_id, network)

    def forget_viewer(self, user_id: str) -> None:
        key = viewer_key(user_id)
        self._viewers.pop(key, None)
        self._shown.pop(key, None)

    def viewer_network(self, user_id: str) -> NetworkSide | None:
        """The side this viewer connected from, while they hold a socket.

        Classified once at connect (`note_viewer`) and read here rather than
        re-classified: a socket cannot change address without reconnecting.
        """
        record = self._viewers.get(viewer_key(user_id))
        return record[1] if record else None

    def currently_shown(self) -> dict[str, str]:
        """Directive key → board, for the publish-reload fan-out: a panel
        showing a presence *variant* still needs the reload when that variant
        is republished, and `panel.dashboard_id` no longer says so."""
        return dict(self._shown)

    # --- watching (rides the existing state stream) ------------------------

    async def start(self) -> None:
        self._unlisten = self._states.listen(self._on_change)
        await self.refresh()

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None
        await self._states.release(self._subscribed)
        self._subscribed = set()

    async def refresh(self) -> None:
        """Re-resolve the person subscription (publish, rollback, reconnect).

        Only boards with rules cost anything: a house that never uses presence
        rules acquires no entities and this is a no-op — the FR-HA-6 posture.
        """
        wanted = self.consulted_persons()
        if wanted - self._subscribed:
            await self._states.acquire(wanted - self._subscribed)
        if self._subscribed - wanted:
            await self._states.release(self._subscribed - wanted)
        self._subscribed = wanted
        if wanted:
            log.info("presence_watching", persons=sorted(wanted))
        # Presence may have moved while we were not looking (publish changed
        # the rules, HA reconnected with people elsewhere).
        self._schedule()

    def _on_change(self, changes: dict) -> None:
        """Called from the HA read loop — must not block."""
        if any(entity_id in self._subscribed for entity_id in changes):
            self._schedule()

    def _schedule(self) -> None:
        if not self._shown:
            return  # nothing has ever been served; nobody to move
        if self._pending is not None and not self._pending.done():
            return
        try:
            self._pending = asyncio.get_running_loop().create_task(self._debounced())
        except RuntimeError:
            # No loop (sync test path): re-resolve inline rather than never.
            self.push()

    async def _debounced(self) -> None:
        await asyncio.sleep(RERESOLVE_DEBOUNCE_SECONDS)
        try:
            self.push()
        except Exception:  # noqa: BLE001 - a fire-and-forget task's raise is otherwise lost
            log.exception("presence_push_failed")

    def push(self) -> int:
        """Re-resolve every served *panel*; move whoever's answer moved.

        The directive is the exact one a manual reassignment sends
        (`DirectiveBus.reassign`), so the panel-side handling is a path that
        already exists and is already tested — not a second navigation scheme.

        Panels only. The viewer axis belongs to `PresenceSwitchWatcher`: it
        rides the same state stream, and a reassign from here reached the same
        phone as its `presence_reroute` — a second navigation per move, with
        none of the watcher's cooldown and none of the runtime's mount gate.
        The viewer bookkeeping below (`note_viewer`, `_shown`) stays: the
        watcher reads the connect-time network from it, and the publish-reload
        fan-out reads `currently_shown`.
        """
        moved = 0
        for panel in self._panels.list():
            if panel.id not in self._shown:
                continue
            resolved = self.resolve_for_panel(panel)
            if resolved and resolved != self._shown[panel.id]:
                self._shown[panel.id] = resolved
                moved += self._directives.reassign(panel.id, resolved)
                log.info("presence_moved_panel", panel=panel.id, dashboard=resolved)
        return moved
