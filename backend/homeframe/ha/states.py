"""Scoped entity state subscription and fan-out — FR-HA-3, FR-HA-6, §7½.

FR-HA-6 is the requirement that shapes this file: *"a dashboard with 12 entities
results in a subscription of exactly those 12, not all entities."* So the
upstream subscription is not "everything" filtered locally — it is an explicit
`subscribe_entities` over precisely the union of what connected panels are
displaying. With one kitchen dashboard open, HA is streaming us 12 entities out
of 2,199.

Interest is reference-counted because panels overlap: the kitchen panel and the
builder preview may both want `light.kitchen_main`, and the last one to
disconnect is what releases it. Resubscription is coalesced on a short delay so
a panel loading twenty widgets causes one upstream change, not twenty.

HA's compressed-state wire format is decoded here (`a` add / `c` change /
`r` remove). The `+`/`-` inside a change are partial: `+` merges attributes,
`-` deletes them. Treating `+` as a full replacement silently drops every
attribute HA did not resend — which for a light means brightness and color
vanish on the first state change.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.client import HAClient
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.ha.errors import HAError
from homeframe.ha.local import is_local

log = get_logger(__name__)

# Window over which subscription changes are batched before hitting HA.
RESUBSCRIBE_DEBOUNCE_SECONDS = 0.05

StateDict = dict[str, Any]
# Called with {entity_id: state|None}; None means the entity went away.
StateListener = Callable[[dict[str, StateDict | None]], None]


def screen_players(entities: Iterable[Any]) -> dict[str, str]:
    """The Homeframe integration's screen players in the entity registry, by
    entity id: the screen each one is. The integration names each entity
    `<server>:<screen>:<key>` (custom_components/homeframe/entity.py), and a
    screen's player is its `player`."""
    found: dict[str, str] = {}
    for info in entities:
        platform, domain = getattr(info, "platform", ""), getattr(info, "domain", "")
        if platform != "homeframe" or domain != "media_player":
            continue
        parts = str(getattr(info, "unique_id", "") or "").rsplit(":", 2)
        if len(parts) == 3 and parts[2] == "player" and parts[1]:
            found[info.entity_id] = parts[1]
    return found


class StateStore:
    """Holds live state for exactly the entities panels are showing."""

    def __init__(self, client: HAClient) -> None:
        self._client = client
        self._states: dict[str, StateDict] = {}
        self._interest: Counter[str] = Counter()
        self._subscribed: frozenset[str] = frozenset()
        self._subscription_key: int | None = None
        # The malformed ids currently in the interest set, as last logged.
        # Logged once per distinct set rather than on every resubscribe,
        # which runs on every interest change.
        self._rejected_logged: frozenset[str] = frozenset()
        self._listeners: list[StateListener] = []
        self._lock = asyncio.Lock()
        self._resubscribe_task: asyncio.Task | None = None
        # Set whenever HA delivers an initial-snapshot (`a`) payload, so a
        # newly connecting panel can wait for real state instead of rendering
        # an empty dashboard and filling in a beat later.
        self._snapshot_event = asyncio.Event()
        # Official weather alerts read from Home Assistant's alert entities
        # (standalone/ha_alerts.py), shown on its weather entities.
        self._weather_alerts: list[dict[str, Any]] = []
        # The Homeframe integration's screen players, by entity id: the
        # screen each one is (`set_screen_players`).
        self._screen_players: dict[str, str] = {}

    # --- reads -------------------------------------------------------------

    def get(self, entity_id: str) -> StateDict | None:
        local = self._local_state(entity_id)
        return local if local is not None else self._dressed(entity_id, self._states.get(entity_id))

    # --- official weather alerts on Home Assistant's weather entities ----------

    def set_weather_alerts(self, alerts: list[dict[str, Any]]) -> None:
        """The official alerts the household's Home Assistant alert entities
        carry (standalone/ha_alerts.py): every Home Assistant weather entity a
        screen shows gets them as its `alerts` attribute, as Homeframe's own
        weather entity has its service's, so one banner serves both."""
        if alerts == self._weather_alerts:
            return
        self._weather_alerts = list(alerts)
        self._emit({
            entity_id: state for entity_id, state in self._states.items()
            if entity_id.startswith("weather.")
        })

    # --- a screen's own player, said as one ----------------------------------

    def set_screen_players(self, players: dict[str, str]) -> None:
        """The Homeframe integration's media players that are screens
        (`media_player.<screen>`, from the entity registry: platform
        `homeframe`, unique id `<server>:<screen>:player`), by entity id.

        Each one's state is served with `homeframe_screen: <screen>`, the
        attribute the integration itself writes since 0.3.6 (#242): it is
        how the phone's mini player tells a wall screen's video from a TV.
        With an older integration in Home Assistant the attribute was
        missing, and the mini player did not see wall video until the
        integration was updated. Now Homeframe says it either way."""
        if players == self._screen_players:
            return
        self._screen_players = dict(players)
        self._emit({
            entity_id: state for entity_id, state in self._states.items()
            if entity_id in self._screen_players
        })

    def _dressed(self, entity_id: str, state: StateDict | None) -> StateDict | None:
        if state is None:
            return state
        screen = self._screen_players.get(entity_id)
        if screen is not None:
            attributes = state.get("attributes") or {}
            if not isinstance(attributes.get("homeframe_screen"), str):
                return {**state, "attributes": {**attributes, "homeframe_screen": screen}}
            return state
        if (
            not self._weather_alerts
            or not entity_id.startswith("weather.")
            or self._owned_locally(entity_id)  # Homeframe's own carries its own
        ):
            return state
        return {**state, "attributes": {**(state.get("attributes") or {}),
                                        "alerts": self._weather_alerts}}

    def get_many(self, entity_ids: Iterable[str]) -> dict[str, StateDict]:
        out: dict[str, StateDict] = {}
        for entity_id in entity_ids:
            state = self.get(entity_id)
            if state is not None:
                out[entity_id] = state
        return out

    # --- Homeframe's own entities (standalone/hub.py) ------------------------

    def attach_local(self, local: Any) -> None:
        """Serve the local sources' entities beside Home Assistant's: read
        here, never subscribed upstream, their changes fanned out the same way."""
        self._local = local
        local.listen(self._emit_local)

    def _local_state(self, entity_id: str) -> StateDict | None:
        local = getattr(self, "_local", None)
        if local is None or not is_local(entity_id):
            return None
        return local.get(entity_id)

    def _owned_locally(self, entity_id: str) -> bool:
        local = getattr(self, "_local", None)
        if local is None or not is_local(entity_id):
            return False
        owns = getattr(local, "owns", None)
        return owns(entity_id) if owns is not None else local.get(entity_id) is not None

    def _emit_local(self, changes: dict[str, StateDict | None]) -> None:
        wanted = {e: s for e, s in changes.items() if e in self._interest}
        self._emit(wanted)

    @property
    def subscribed_entities(self) -> frozenset[str]:
        """What we currently ask HA for — the FR-HA-6 assertion surface."""
        return self._subscribed

    @property
    def tracked_count(self) -> int:
        return len(self._states)

    # --- listeners ---------------------------------------------------------

    def listen(self, listener: StateListener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unlisten() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unlisten

    def _emit(self, changes: dict[str, StateDict | None]) -> None:
        if not changes:
            return
        if self._weather_alerts or self._screen_players:
            changes = {e: self._dressed(e, s) for e, s in changes.items()}
        for listener in list(self._listeners):
            try:
                listener(changes)
            except Exception:  # noqa: BLE001 - one bad panel must not stall the rest
                log.exception("state_listener_failed")

    # --- interest ----------------------------------------------------------

    async def acquire(
        self, entity_ids: Iterable[str], *, wait_timeout: float = 2.0
    ) -> None:
        """Register interest in entities (a panel opened a dashboard).

        When the entities are not already covered we resubscribe *immediately*
        rather than on the debounce, and wait briefly for HA's initial
        snapshot. Without that wait a connecting panel is handed an empty state
        map and renders a dashboard full of blanks for a beat.

        The wait is bounded and best-effort: some referenced entities may not
        exist in HA at all (FR-HA-9), so we must never block on them arriving.
        """
        wanted = {e for e in entity_ids if e}
        if not wanted:
            return

        self._interest.update(wanted)
        # Only an id HA will accept can bring a snapshot; waiting on a
        # malformed one would hold every connecting panel for the timeout.
        desired, _rejected = self._partition()
        needs_snapshot = bool((wanted & desired) - self._subscribed)

        if not needs_snapshot:
            await self._schedule_resubscribe()
            return

        self._snapshot_event.clear()
        await self.resubscribe()
        if self._client.is_connected:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._snapshot_event.wait(), timeout=wait_timeout)

    async def release(self, entity_ids: Iterable[str]) -> None:
        """Drop interest (a panel disconnected or navigated away)."""
        for entity_id in entity_ids:
            if self._interest[entity_id] <= 1:
                del self._interest[entity_id]
            else:
                self._interest[entity_id] -= 1
        await self._schedule_resubscribe()

    def _desired(self) -> frozenset[str]:
        return frozenset(self._interest)

    def _partition(self) -> tuple[frozenset[str], frozenset[str]]:
        """The interest set split into what HA will take and what it would
        refuse — and the refusal said once per distinct set.

        A malformed id is filtered here rather than at `acquire`, because the
        interest is reference-counted and the caller releasing it later must
        find it. It is logged at ERROR: the dashboard or policy that named it
        is wrong and somebody has to fix it, but the other panels keep their
        stream meanwhile, which is the whole point.
        """
        wanted = self._desired()
        # Homeframe's own entities are never asked of Home Assistant; an id that
        # only looks like one (HA's own `todo.homeframe_x`) is.
        desired = frozenset(e for e in wanted if valid_entity_id(e) and not self._owned_locally(e))
        rejected = frozenset(e for e in wanted - desired if not self._owned_locally(e))
        if rejected and rejected != self._rejected_logged:
            log.error("entity_ids_rejected", entity_ids=sorted(rejected))
        self._rejected_logged = rejected
        return desired, rejected

    async def _schedule_resubscribe(self) -> None:
        desired, _rejected = self._partition()
        if desired == self._subscribed:
            return
        if self._resubscribe_task is not None and not self._resubscribe_task.done():
            return  # one already pending; it will pick up the latest desired set
        self._resubscribe_task = asyncio.create_task(self._debounced_resubscribe())

    async def _debounced_resubscribe(self) -> None:
        await asyncio.sleep(RESUBSCRIBE_DEBOUNCE_SECONDS)
        try:
            await self.resubscribe()
        except Exception as exc:  # noqa: BLE001
            log.warning("resubscribe_failed", error=str(exc))

    # --- upstream subscription --------------------------------------------

    async def resubscribe(self, force: bool = False) -> None:
        """Make the upstream subscription match current interest."""
        async with self._lock:
            desired, _rejected = self._partition()
            if desired == self._subscribed and not force:
                return
            if not self._client.is_connected:
                # The on-connect hook will run this again once HA is back.
                self._subscribed = frozenset()
                return

            old_key = self._subscription_key

            if desired:
                # Subscribe first, unsubscribe second: doing it the other way
                # leaves a window where a state change lands in neither
                # subscription and is lost until the next update.
                try:
                    new_key = await self._client.subscribe(
                        self._on_entities_event,
                        command_type="subscribe_entities",
                        entity_ids=sorted(desired),
                    )
                except HAError as exc:
                    log.error(
                        "subscribe_entities_failed", error=str(exc), entity_count=len(desired)
                    )
                    # Say only what is streaming. The old subscription, if
                    # the client still holds it live, is what panels are
                    # getting; otherwise nothing is, and `subscribed_entities`
                    # must not describe a set nobody is receiving.
                    self._subscribed = (
                        self._subscribed
                        if old_key is not None and self._client.subscription_active(old_key)
                        else frozenset()
                    )
                    return
                self._subscription_key = new_key
            else:
                self._subscription_key = None

            if old_key is not None:
                try:
                    await self._client.unsubscribe(old_key)
                except HAError as exc:
                    log.warning("unsubscribe_failed", error=str(exc))

            self._subscribed = desired
            # Anything no longer subscribed must not linger as stale truth.
            dropped = {e for e in self._states if e not in desired}
            for entity_id in dropped:
                self._states.pop(entity_id, None)

            log.info("state_subscription_updated", entity_count=len(desired))

    async def on_ha_connected(self) -> None:
        """Re-establish the scoped subscription after an HA reconnect.

        The client has already re-issued the old key in `_resubscribe_all`
        by the time this runs, so the key is deliberately *kept*: a forced
        resubscribe subscribes the current desired set and then unsubscribes
        that re-issued key, leaving exactly one subscription live. Resetting
        the key here — which this method used to do — left the re-issued one
        orphaned, and every HA restart added another live `subscribe_entities`
        whose events fanned out to every panel a second time.
        """
        await self.resubscribe(force=True)

    # --- wire format -------------------------------------------------------

    def _on_entities_event(self, event: dict[str, Any]) -> None:
        changes: dict[str, StateDict | None] = {}

        added = event.get("a") or {}
        for entity_id, compressed in added.items():
            state = _expand_added(entity_id, compressed)
            self._states[entity_id] = state
            changes[entity_id] = state
        if "a" in event:
            # Even an empty snapshot counts: it means HA has answered, and a
            # panel waiting on entities that do not exist should stop waiting.
            self._snapshot_event.set()

        for entity_id, delta in (event.get("c") or {}).items():
            current = self._states.get(entity_id)
            updated = _apply_delta(entity_id, current, delta)
            if updated is not None:
                self._states[entity_id] = updated
                changes[entity_id] = updated

        for entity_id in event.get("r") or []:
            # Removed in HA (FR-HA-9): tell panels so they can show a broken
            # placeholder rather than a stale value that will never update.
            self._states.pop(entity_id, None)
            changes[entity_id] = None

        self._emit(changes)


def _expand_added(entity_id: str, compressed: dict[str, Any]) -> StateDict:
    return {
        "entity_id": entity_id,
        "state": compressed.get("s"),
        "attributes": dict(compressed.get("a") or {}),
        "last_changed": compressed.get("lc"),
        "last_updated": compressed.get("lu"),
        **_context_of(compressed),
    }


def _context_of(compressed: dict[str, Any]) -> dict[str, Any]:
    """Who or what made the change: Home Assistant's context, `{id, user_id,
    parent_id}`. It sends the bare id when no person and no parent is behind
    it, the whole context otherwise. Nothing sent, nothing kept: unknown."""
    value = compressed.get("c")
    if isinstance(value, str):
        return {"context": {"id": value, "user_id": None, "parent_id": None}}
    if isinstance(value, dict):
        return {"context": {"id": value.get("id"), "user_id": value.get("user_id"),
                            "parent_id": value.get("parent_id")}}
    return {}


def _apply_delta(
    entity_id: str, current: StateDict | None, delta: dict[str, Any]
) -> StateDict | None:
    """Apply HA's partial `+`/`-` change to a held state.

    `+` is a *merge*, not a replacement: HA sends only what changed. Replacing
    wholesale drops every attribute it did not resend, so a light loses its
    brightness and color on the first toggle.
    """
    if not isinstance(delta, dict):
        return None

    base: StateDict = (
        dict(current)
        if current is not None
        else {
            "entity_id": entity_id,
            "state": None,
            "attributes": {},
            "last_changed": None,
            "last_updated": None,
        }
    )
    base["attributes"] = dict(base.get("attributes") or {})

    added = delta.get("+") or {}
    if "s" in added:
        base["state"] = added["s"]
    if "lc" in added:
        base["last_changed"] = added["lc"]
    if "lu" in added:
        base["last_updated"] = added["lu"]
    if isinstance(added.get("a"), dict):
        base["attributes"].update(added["a"])
    if "c" in added:
        base.update(_context_of(added))

    removed = delta.get("-") or {}
    for attribute in removed.get("a") or []:
        base["attributes"].pop(attribute, None)

    return base
