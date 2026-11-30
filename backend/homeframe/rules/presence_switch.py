"""Live presence switch — a signed-in phone re-resolves when the household moves.

Presence resolution (#75) decides a viewer's board when `/panel` is opened, and
an open phone never asks again: leave the house and the board is stale until
the next cold open. This watcher closes that gap, and only for viewer sockets —
walls are steered by the context rules engine and the resolver's own
reassignments, not by who is logged in, so a bare panel-id key is never touched.

Same standing as the alert watcher: a scoped acquisition of exactly the person
entities resolution can consult (FR-HA-6), re-resolved when the boards or the
accounts change and on every HA reconnect, riding the one state stream.

The directive is `presence_reroute`, not `reassign`: the phone is being told
its *resolution* moved, and it carries the resolved board so a page already
there can ignore it — plus `why: "away" | "home"` when the person's own away
board decided it (`User.away_dashboard_id`), so the phone can say so in a
line. Two dampers keep a person entity flapping at the edge of a geofence —
the car at the boundary — from strobing the phone:

- a short debounce coalescing a burst of person changes into one pass, and
- a per-viewer cooldown between directives. A move suppressed by the cooldown
  is deferred, never dropped: the settled answer is re-checked when the
  cooldown expires, because a suppression that could leave the phone stale
  would be the very bug this watcher exists to fix.
"""

from __future__ import annotations

import asyncio
import time

from homeframe.core.logging import get_logger
from homeframe.rules.presence import VIEWER_KEY_PREFIX

log = get_logger(__name__)

# Coalesce a burst of person changes (two phones crossing the geofence
# together) into one pass — the alert watcher's shape.
PUSH_DEBOUNCE_SECONDS = 0.3

# Between directives to one viewer. Long enough that a boundary flap cannot
# strobe the phone through navigations; short enough that a real move still
# lands while the phone is in the hand that caused it.
REROUTE_COOLDOWN_SECONDS = 5.0


def _why(user, choice) -> str | None:
    """`away` / `home` when this person's own presence picked the board."""
    if not getattr(user, "away_dashboard_id", None):
        return None
    if choice.source == "person_away":
        return "away"
    if choice.source == "person" and choice.board_id == choice.entry_id:
        return "home"
    return None


class PresenceSwitchWatcher:
    def __init__(self, ctx, *, cooldown_seconds: float = REROUTE_COOLDOWN_SECONDS) -> None:
        self._ctx = ctx
        self._cooldown_seconds = cooldown_seconds
        self._subscribed: set[str] = set()
        self._unlisten = None
        self._pending: asyncio.Task | None = None
        self._retry: asyncio.Task | None = None
        # viewer key → monotonic deadline before which no further directive
        # goes out to that phone.
        self._cooldown: dict[str, float] = {}

    # --- resolving ----------------------------------------------------------

    def _wanted(self) -> set[str]:
        """Every person entity presence resolution can consult right now.

        The resolver's own knowledge, not a re-derivation: the household plus
        anyone named in rules (`consulted_persons`), and each account's own
        person entity — the viewer axis consults it without any rule naming
        it, and before the registry syncs the account record is the only place
        it is written down. Nothing at all while no published board has rules
        and no account has an away board, which is the FR-HA-6 posture the
        resolver itself keeps.
        """
        resolver = self._ctx.presence
        accounts = [self._ctx.users.get(user_id) for user_id in self._ctx.users.list_ids()]
        has_away = any(
            getattr(account, "away_dashboard_id", None)
            and getattr(account, "person_entity_id", None)
            for account in accounts
        )
        if not resolver.has_any_rules() and not has_away:
            return set()
        wanted = set(resolver.consulted_persons())
        for account in accounts:
            person = getattr(account, "person_entity_id", None)
            if person:
                wanted.add(person)
        return wanted

    async def refresh(self) -> None:
        """Re-resolve the subscription (publish, account change, reconnect)."""
        wanted = self._wanted()
        if wanted - self._subscribed:
            await self._ctx.states.acquire(wanted - self._subscribed)
        if self._subscribed - wanted:
            await self._ctx.states.release(self._subscribed - wanted)
        self._subscribed = wanted
        if wanted:
            log.info("presence_switch_watching", persons=sorted(wanted))
        # Presence may have moved while we were not looking (a publish changed
        # the rules, HA reconnected with people elsewhere).
        self._schedule()

    # --- running ------------------------------------------------------------

    async def start(self) -> None:
        self._unlisten = self._ctx.states.listen(self._on_change)
        await self.refresh()

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        for task in (self._pending, self._retry):
            if task is not None:
                task.cancel()
        self._pending = None
        self._retry = None
        await self._ctx.states.release(self._subscribed)
        self._subscribed = set()
        self._cooldown.clear()

    def _on_change(self, changes: dict) -> None:
        """Called from the HA read loop — must not block."""
        if any(entity_id in self._subscribed for entity_id in changes):
            self._schedule()

    def _schedule(self) -> None:
        if self._pending is not None and not self._pending.done():
            return
        try:
            self._pending = asyncio.get_running_loop().create_task(self._debounced())
        except RuntimeError:
            # No loop (a sync call path): re-check inline rather than never.
            self.push()

    async def _debounced(self) -> None:
        await asyncio.sleep(PUSH_DEBOUNCE_SECONDS)
        self.push()

    # --- pushing ------------------------------------------------------------

    def push(self) -> int:
        """Re-resolve every connected viewer; reroute whoever's answer moved.

        The live sockets are enumerated from the directive bus — the
        subscriptions themselves — and what each is showing comes from the
        socket's own declaration (`DirectiveBus.showing`), not from serve-time
        bookkeeping that assumes earlier pushes landed.
        """
        bus = self._ctx.directives
        resolver = self._ctx.presence
        users = self._ctx.users
        now = time.monotonic()
        sent = 0
        retry_at: float | None = None
        for key in sorted(bus.connected_panels):
            if not key.startswith(VIEWER_KEY_PREFIX):
                # A wall panel. Walls are moved by the rules engine and the
                # resolver's reassignments — never by who is logged in.
                continue
            user = users.get(key[len(VIEWER_KEY_PREFIX):])
            entry = getattr(user, "dashboard_id", None)
            if user is None or not entry:
                continue
            showing = bus.showing(key)
            if not showing:
                continue
            # The one rule for a person (`choose_for_user`): their home board
            # or, while they are away, their away board — then its rules.
            choice = resolver.choose_for_user(user, network=resolver.viewer_network(user.id))
            resolved = choice.board_id
            if not resolved:
                continue
            if resolved in showing:
                # Already right — including the reconnect window where the old
                # and new sockets briefly coexist; a directive then would send
                # the phone in a circle. `showing` is the union across every
                # socket under this key, so the comparison is per-viewer, not
                # per-socket: two devices signed in as one account stay quiet
                # while EITHER matches, and the stale one waits for its own
                # next open or the pocket-resume check. Accepted — the bus
                # cannot aim at one socket, and one phone per account is the
                # house this serves.
                continue
            deadline = self._cooldown.get(key, 0.0)
            if now < deadline:
                retry_at = deadline if retry_at is None else min(retry_at, deadline)
                continue
            self._cooldown[key] = now + self._cooldown_seconds
            directive = {"type": "presence_reroute", "dashboard_id": resolved}
            why = _why(user, choice)
            if why:
                # Only when the away axis decided: the phone says so in a
                # line ("You're away — …"), and a rule-driven move has no
                # sentence the server can vouch for.
                directive["why"] = why
            sent += bus.send(key, directive)
            log.info("presence_reroute", user=user.id, dashboard=resolved)
        if retry_at is not None:
            self._schedule_retry(retry_at - now)
        return sent

    def _schedule_retry(self, delay: float) -> None:
        """A suppressed move is deferred, never dropped.

        Without this, home→away→home inside one cooldown would leave the phone
        on the away board until the *next* person change — stale in exactly
        the way the watcher exists to prevent. When the cooldown expires the
        answer is re-resolved fresh, so a flap that settled back where the
        phone already is sends nothing at all.
        """
        if self._retry is not None and not self._retry.done():
            return
        try:
            self._retry = asyncio.get_running_loop().create_task(
                self._retry_later(delay)
            )
        except RuntimeError:
            # No loop: the sync path re-checks on the next change instead.
            self._retry = None

    async def _retry_later(self, delay: float) -> None:
        # A hair past the deadline, so the re-check cannot land inside it.
        await asyncio.sleep(max(delay, 0.0) + 0.05)
        self.push()
