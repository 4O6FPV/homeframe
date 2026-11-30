"""Keeping the alert set live, and telling panels when it changes.

Two jobs the engine deliberately does not do.

**Subscribing.** A rule matches a *kind* — every lock, every garage door — but
Home Assistant's subscription is by entity id, and FR-HA-6 says we ask for what
we need and nothing more. So the rules are resolved against the registry into a
concrete set of ids, and that set is acquired as an interest like any other. It
is re-resolved when the rules change or the registry syncs, because "every lock"
has to include the lock somebody installed this afternoon.

**Pushing.** Panels are told when the live set changes rather than polling for
it. A poll interval is a delay between a smoke alarm and the wall, and it is
the one alert where that is not acceptable.

The push is debounced, because a state change that clears one alert and raises
another arrives as two events and a panel that repainted twice would flicker.

**Notifying.** A rule with `notify` set is also raised in Home Assistant when
it enters the live set and taken down when it leaves — the tray card, or a
message to a `notify.<target>`. Two panels sat dark for five and seven days
with the chip on every wall and nobody acting on it; a phone is a different
kind of wall. Hooked here, at the same evaluation the panels are pushed, so
the rule's enable, delay and exclusions govern the notification exactly as
they govern the chip: one source of truth about what is wrong.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeframe.alerts.remedy import kind_for, remedy_for, tv_actions
from homeframe.core.logging import get_logger
from homeframe.models.alert import PERSISTENT_NOTIFICATION, AlertRule

log = get_logger(__name__)

# Long enough to coalesce a burst of state changes, short enough that nobody
# perceives it as lag on a wall.
PUSH_DEBOUNCE_SECONDS = 0.4

# Pseudo-entities for the screens' own health (panel liveness, tablet batteries).
FLEET_PREFIXES = ("panel.", "panel_battery.")

def tv_chip(key: str, alert: dict) -> dict:
    """A rule alert as a TV's `show_alert`: its kind for the icon, and its
    remedy (alerts/remedy.py) as the chip's button — OK on the remote locks the
    door. Up until it clears (`seconds: 0`)."""
    entity_id = str(alert.get("entity_id") or "")
    return {
        "key": key,
        "kind": alert.get("kind") or kind_for(entity_id),
        "title": alert.get("name") or alert.get("text", ""),
        "message": alert.get("text", ""),
        "severity": alert.get("severity") or "info",
        "seconds": 0,
        "actions": tv_actions({**alert, "remedy": alert.get("remedy", remedy_for(entity_id))}),
    }


# (rule id, entity id) — one notification per live alert.
NotifyKey = tuple[str, str]


class NotifyCall:
    """One owed service call: a create on entry, a dismiss on exit."""

    __slots__ = ("action", "domain", "service", "data", "notify_service")

    def __init__(
        self, action: str, domain: str, service: str, data: dict[str, Any], notify_service: str
    ) -> None:
        self.action = action
        self.domain = domain
        self.service = service
        self.data = data
        self.notify_service = notify_service


def notification_id(rule_id: str, entity_id: str) -> str:
    """Stable per (rule, entity), so `persistent_notification.create` is
    idempotent across a backend restart with the alert still live: the same
    card, never a duplicate."""
    return f"hadash_{rule_id}_{entity_id.replace('.', '_')}"


class AlertWatcher:
    def __init__(self, ctx) -> None:
        self._ctx = ctx
        self._subscribed: set[str] = set()
        self._unlisten = None
        self._pending: asyncio.Task | None = None
        self._last: list[dict] = []
        # entity_id -> device_class, from a one-shot state snapshot. See
        # `_load_classes` for why the registry cannot answer this.
        self._classes: dict[str, str | None] = {}
        # Notifications: what has been raised in Home Assistant (key → the
        # service it went to), what is owed and not yet answered, which keys
        # have a call in flight, and the tasks carrying them — held, so a
        # refusal is retrieved rather than lost with the task.
        self._notified: dict[NotifyKey, str] = {}
        self._notify_pending: dict[NotifyKey, NotifyCall] = {}
        self._notify_in_flight: set[NotifyKey] = set()
        self._notify_tasks: set[asyncio.Task] = set()
        # The TVs' chips for the rule alerts (`_sync_tvs`): key → what was sent.
        self._tv_chips: dict[str, dict] = {}
        self._tv_tasks: set[asyncio.Task] = set()

    # --- resolving ---------------------------------------------------------

    def _watched(self) -> set[str]:
        """Every entity id the current rules could fire on.

        The device class comes from a *state snapshot*, not the registry, and
        that is the subtle part. Home Assistant's
        `config/entity_registry/list` returns `device_class: null` and
        `original_device_class: null` for plenty of entities whose state
        attributes carry one — on this house that includes the garage door and
        every problem sensor. Resolving from the registry alone therefore fails
        *silently*: nothing is subscribed, the engine never sees a state, and
        the alert never fires with nothing on screen to say so.

        The snapshot is one `get_states` call, taken on connect and cached. The
        obvious alternative — subscribe to the whole domain and narrow once the
        states arrive — would put 223 binary sensors into the subscription for
        as long as it took, which is exactly what FR-HA-6 exists to prevent.
        """
        wanted: set[str] = set()
        snapshot = self._ctx.registry.snapshot
        for rule in self._ctx.alerts.list():
            if not rule.enabled:
                continue
            wanted.update(rule.entity_ids)
            if not rule.domain:
                continue
            for entity_id, info in snapshot.entities.items():
                if info.disabled or info.domain != rule.domain:
                    continue
                if rule.matches(entity_id, self._device_class(entity_id, info)):
                    wanted.add(entity_id)
        return wanted

    def _device_class(self, entity_id: str, info) -> str | None:
        """The effective class: live state, then snapshot, then registry."""
        live = self._ctx.states.get(entity_id)
        if live:
            found = (live.get("attributes") or {}).get("device_class")
            if found:
                return found
        found = self._classes.get(entity_id)
        return found if found else getattr(info, "device_class", None)

    async def _load_classes(self) -> None:
        """One `get_states`, for the classes the registry does not carry.

        Cheap and bounded — a single request/response, no standing interest —
        and re-taken on each reconnect, which is also how a sensor added this
        afternoon gets a class we can match on.
        """
        try:
            states = await self._ctx.ha.send_command("get_states")
        except Exception as exc:  # noqa: BLE001 — HA down is not an alert failure
            log.warning("alert_classes_unavailable", error=str(exc))
            return
        self._classes = {
            state["entity_id"]: (state.get("attributes") or {}).get("device_class")
            for state in states or []
            if isinstance(state, dict) and state.get("entity_id")
        }

    async def refresh(self) -> None:
        """Re-resolve the rules and adjust the subscription to match."""
        await self._load_classes()
        wanted = self._watched()
        if wanted - self._subscribed:
            await self._ctx.states.acquire(wanted - self._subscribed)
        if self._subscribed - wanted:
            await self._ctx.states.release(self._subscribed - wanted)
        self._subscribed = wanted
        log.info("alerts_watching", entities=len(wanted))
        self._schedule_push()

    # --- running -----------------------------------------------------------

    async def start(self) -> None:
        self._unlisten = self._ctx.states.listen(self._on_change)
        await self.refresh()

    async def stop(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None
        for task in list(self._notify_tasks):
            task.cancel()
        self._notify_tasks.clear()
        self._notify_in_flight.clear()
        await self._ctx.states.release(self._subscribed)
        self._subscribed = set()

    def _on_change(self, changes: dict) -> None:
        # Cheap enough to run on every batch: the engine walks the rules, not
        # the 2,821 entities, and only the watched ones are in the store.
        if any(entity_id in self._subscribed for entity_id in changes):
            self._schedule_push()

    def _schedule_push(self) -> None:
        if self._pending is not None and not self._pending.done():
            return
        try:
            self._pending = asyncio.create_task(self._debounced_push())
        except RuntimeError:
            # No loop — a test or a synchronous call path. Evaluating is still
            # correct, pushing is not possible, and neither is worth an error.
            self._pending = None

    async def _debounced_push(self) -> None:
        await asyncio.sleep(PUSH_DEBOUNCE_SECONDS)
        try:
            self.push()
        except Exception:  # noqa: BLE001 - a fire-and-forget task's raise is otherwise lost
            log.exception("alert_push_failed")

    def current(self) -> list[dict]:
        states = dict(self._ctx.states.get_many(self._subscribed))
        # Panels are alertable too. The liveness watcher renders each one as a
        # pseudo-entity (`panel.<id>`, state online/offline) so a panel-offline
        # rule runs through the same engine, delay and all. Merged on every
        # evaluation, not just some: the engine drops timers for entities it
        # stops seeing, so a view that flickered would reset the very delay
        # that makes "offline ten minutes" mean ten minutes.
        liveness = getattr(self._ctx, "panel_liveness", None)
        if liveness is not None:
            states.update(liveness.alert_states())
        # And each wall tablet's battery (`panel_battery.<id>`, panels/battery.py),
        # on the same terms.
        battery = getattr(self._ctx, "battery_care", None)
        if battery is not None:
            states.update(battery.alert_states())
        wired = [self._with_remedy(alert) for alert in
                 self._ctx.alert_engine.wire(self._ctx.alerts.list(), states)]
        # And Home Assistant's own alerts (script.house_alert, alerts/house.py),
        # so a key raised in HA reads on the panels beside the rule alerts.
        house = getattr(self._ctx, "house", None)
        return wired + house.wire() if house is not None else wired

    def upcoming(self) -> list[dict]:
        """The rule alerts counting down their delay, as of the last
        `current()`: what each will say and how many seconds until it does.
        Rule alerts are for every screen, so these carry no rooms."""
        out = []
        for rule, entity_id, seconds in self._ctx.alert_engine.upcoming(self._ctx.alerts.list()):
            state = self._ctx.states.get(entity_id) if not entity_id.startswith(
                FLEET_PREFIXES) else None
            name = ((state or {}).get("attributes") or {}).get("friendly_name") or entity_id
            out.append({"rule_id": rule.id, "entity_id": entity_id, "text": rule.render(name),
                        "name": name, "severity": rule.severity, "due_in": seconds})
        return out

    def _with_remedy(self, alert: dict) -> dict:
        """A rule alert with its one obvious fix and what it is about
        (alerts/remedy.py): the walls' remedy chip and a TV popup's OK button,
        and the icon, from one answer on the server."""
        entity_id = str(alert.get("entity_id") or "")
        if entity_id.startswith(FLEET_PREFIXES):
            # A screen's own health: no remedy, no TV chip, sent as it was.
            return alert
        live = self._ctx.states.get(entity_id) if entity_id else None
        device_class = ((live or {}).get("attributes") or {}).get("device_class") \
            or self._classes.get(entity_id)
        return {**alert, "remedy": remedy_for(entity_id),
                "kind": alert.get("kind") or kind_for(entity_id, device_class)}

    def push(self) -> None:
        alerts = self.current()
        # Before the unchanged-early-return: a create that HA refused while
        # it was down is owed, and the next push — the reconnect's refresh —
        # must retry it even though the wall's set has not moved.
        self._sync_notifications(alerts)
        self._sync_tvs(alerts)
        # Unchanged sets are not sent. A panel repainting its alert area every
        # time a light changed would animate for no reason, and on the resting
        # screen that is a moving element in a dark room at 3am.
        if alerts == self._last:
            return
        self._last = alerts
        self._ctx.directives.send_all({"type": "alerts", "alerts": alerts})

    # --- the TVs -------------------------------------------------------------

    def _sync_tvs(self, alerts: list[dict]) -> None:
        """The rule alerts on the TVs too, as their chips (Phase 4: one alert
        list, every screen). Home Assistant's own alerts reach the TVs from HA
        already (script.house_alert), and a screen's health (`panel.*`,
        `panel_battery.*`) is the
        admin's business, not the living room's, so neither is sent here."""
        live = {
            f"screens-{alert['rule_id']}-{alert['entity_id']}": alert
            for alert in alerts
            if not str(alert.get("rule_id", "")).startswith("house:")
            and not str(alert.get("entity_id", "")).startswith(FLEET_PREFIXES)
        }
        shown, gone = live.keys() - self._tv_chips.keys(), self._tv_chips.keys() - live.keys()
        if not shown and not gone:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a synchronous test): nothing could be sent anyway
        self._tv_chips = {key: tv_chip(key, alert) for key, alert in live.items()}
        messages = [
            {"action": "show_alert", "data": self._tv_chips[key]} for key in sorted(shown)
        ] + [{"action": "clear_alert", "data": {"key": key}} for key in sorted(gone)]
        task = loop.create_task(self._send_tvs(messages))
        self._tv_tasks.add(task)
        task.add_done_callback(self._tv_tasks.discard)

    def tv_chips(self) -> list[dict]:
        """The rule chips up now, as `show_alert` commands: for a TV that has
        just connected, which missed them while it was away. A TV keeps the
        ones it was already showing (and the ones put away there) as they were."""
        return [
            {"action": "show_alert", "data": data} for _key, data in sorted(self._tv_chips.items())
        ]

    def dismissed_on_tv(self, key: str, tv_id: str) -> bool:
        """A rule alert's chip put away on a TV (Back). The walls' own Dismiss
        is per glass: it keeps the alert off that screen until it clears, and
        every other screen still says it — the garage is still open. The same
        here: that TV has already taken its chip down, the others keep theirs,
        and nothing is sent. True when the key is one of the rule chips."""
        if key not in self._tv_chips:
            return False
        log.info("alert_dismissed_on_tv", key=key, tv=tv_id)
        return True

    @staticmethod
    async def _send_tvs(messages: list[dict]) -> None:
        import uuid

        from homeframe.tv.pubsub import hub

        for message in messages:
            try:
                await hub.broadcast({"type": "command", "id": uuid.uuid4().hex[:12], **message})
            except Exception:  # noqa: BLE001 - a TV that cannot be told is a TV, not the walls
                log.exception("alert_tv_push_failed", action=message["action"])

    # --- notifications ------------------------------------------------------

    def _sync_notifications(self, alerts: list[dict]) -> None:
        """Diff the live set against what Home Assistant has been told."""
        rules = {rule.id: rule for rule in self._ctx.alerts.list()}
        live: dict[NotifyKey, tuple[AlertRule, dict]] = {}
        for alert in alerts:
            rule = rules.get(alert.get("rule_id"))
            if rule is None or not rule.notify:
                continue
            live[(rule.id, alert["entity_id"])] = (rule, alert)

        # What is owed follows what is live: a create for an alert that has
        # since cleared is dropped, and so is a dismiss for one that came
        # back before the dismiss went out.
        for key, call in list(self._notify_pending.items()):
            if (call.action == "create") != (key in live):
                del self._notify_pending[key]

        for key in live.keys() - self._notified.keys():
            if key in self._notify_pending:
                continue
            rule, alert = live[key]
            self._notify_pending[key] = self._create_call(rule, alert)

        for key in self._notified.keys() - live.keys():
            if key in self._notify_pending:
                continue
            call = self._dismiss_call(key, self._notified[key])
            if call is None:
                # A `notify.*` message cannot be taken back; it was a message
                # on entry, and the entry has ended.
                del self._notified[key]
                continue
            self._notify_pending[key] = call

        self._flush_notifications()

    @staticmethod
    def _create_call(rule: AlertRule, alert: dict) -> NotifyCall:
        if rule.notify_service == PERSISTENT_NOTIFICATION:
            return NotifyCall(
                "create",
                PERSISTENT_NOTIFICATION,
                "create",
                {
                    "notification_id": notification_id(rule.id, alert["entity_id"]),
                    "title": rule.name,
                    "message": alert["text"],
                },
                rule.notify_service,
            )
        _domain, target = rule.notify_service.split(".", 1)
        return NotifyCall(
            "create",
            "notify",
            target,
            {"title": rule.name, "message": alert["text"]},
            rule.notify_service,
        )

    @staticmethod
    def _dismiss_call(key: NotifyKey, notify_service: str) -> NotifyCall | None:
        if notify_service != PERSISTENT_NOTIFICATION:
            return None
        rule_id, entity_id = key
        return NotifyCall(
            "dismiss",
            PERSISTENT_NOTIFICATION,
            "dismiss",
            {"notification_id": notification_id(rule_id, entity_id)},
            notify_service,
        )

    def _flush_notifications(self) -> None:
        services = getattr(self._ctx, "services", None)
        if services is None:
            return
        for key, call in list(self._notify_pending.items()):
            if key in self._notify_in_flight:
                continue
            try:
                task = asyncio.get_running_loop().create_task(self._notify(key, call))
            except RuntimeError:
                # No loop — a synchronous call path. The call stays owed and
                # the next push, on the loop, carries it.
                return
            self._notify_in_flight.add(key)
            self._notify_tasks.add(task)
            task.add_done_callback(self._notify_tasks.discard)

    def _note_phone(self, state: str, message: str) -> None:
        board = getattr(self._ctx, "status", None)
        if board is not None:
            board.report("phone_notifications", state, message,
                         fix="" if state == "ok" else "Check the phone it sends to in the "
                         "alert's settings: it must be a notify action Home Assistant has.",
                         help="phone-notifications")

    async def _notify(self, key: NotifyKey, call: NotifyCall) -> None:
        rule_id, entity_id = key
        try:
            try:
                result = await self._ctx.services.call(
                    call.domain, call.service, service_data=call.data, caller="alerts"
                )
            except Exception as exc:  # noqa: BLE001 — refused before HA (limiter, validation)
                log.warning(
                    "alert_notify_failed", rule=rule_id, entity=entity_id,
                    action=call.action, error=str(exc),
                )
                return
            if not result.ok:
                # Owed still: HA down is the usual reason, and the reconnect's
                # refresh pushes again.
                log.warning(
                    "alert_notify_failed", rule=rule_id, entity=entity_id,
                    action=call.action, code=result.code,
                )
                if getattr(self._ctx.ha, "is_connected", False):
                    # Home Assistant answered and refused: a phone that is gone, an
                    # action renamed. Said where the admin looks, not only logged.
                    self._note_phone(
                        "degraded", f"An alert could not be sent to {call.notify_service}: "
                        f"{getattr(result, 'error', None) or result.code}")
                return
            if self._notify_pending.get(key) is call:
                del self._notify_pending[key]
            if call.action == "create":
                self._notified[key] = call.notify_service
            else:
                self._notified.pop(key, None)
            log.info(
                "alert_notified", rule=rule_id, entity=entity_id,
                action=call.action, service=call.notify_service,
            )
            self._note_phone("ok", f"Alerts reach {call.notify_service}.")
        finally:
            self._notify_in_flight.discard(key)
