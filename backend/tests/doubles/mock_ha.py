"""Scripted mock Home Assistant — the backbone of the test suite.

Implements enough of HA's WebSocket API to drive the backend deterministically:
the auth handshake, `get_states`, the three registry lists, `subscribe_events`,
`subscribe_entities`, and `call_service` — plus the failure modes the
adversarial pass needs (invalid token, mid-flight disconnect, malformed frames,
slow responses).

It also *counts connections*, which is how FR-HA-2 ("exactly one upstream HA WS
with N panels connected") is proven rather than asserted.

Protocol reference (HA WebSocket API):
    server → {"type": "auth_required", "ha_version": ...}
    client → {"type": "auth", "access_token": ...}
    server → {"type": "auth_ok"} | {"type": "auth_invalid", "message": ...}
    client → {"id": N, "type": <command>, ...}
    server → {"id": N, "type": "result", "success": true, "result": ...}
    server → {"id": N, "type": "event", "event": ...}      (subscriptions)
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

HA_VERSION = "2025.7.0"
VALID_TOKEN = "valid-long-lived-token"  # noqa: S105 - test fixture


@dataclass
class ServiceCall:
    domain: str
    service: str
    service_data: dict[str, Any]
    target: dict[str, Any]


@dataclass
class MockHAState:
    """The fake house. Mutating this drives the backend under test."""

    states: dict[str, dict[str, Any]] = field(default_factory=dict)
    entity_registry: list[dict[str, Any]] = field(default_factory=list)
    device_registry: list[dict[str, Any]] = field(default_factory=list)
    area_registry: list[dict[str, Any]] = field(default_factory=list)
    # Service-backed data: not readable from entity state, so it lives here and
    # is returned via `call_service(..., return_response=True)`.
    calendar_events: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    todo_items: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Lists whose integration cannot move an item (`todo/item/move` refused).
    todo_unmovable: set[str] = field(default_factory=set)
    forecasts: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    # Browse trees for `media_player/browse_media` (#111): keyed by
    # (entity_id, media_content_id or None for the root), valued with the node
    # HA would return — children one level deep, as HA sends them.
    browse_tree: dict[tuple[str, str | None], dict[str, Any]] = field(default_factory=dict)
    # `get_services`: domain -> {service name: description}. A script's service is its
    # YAML key, which need not match its entity id (that follows the alias).
    services: dict[str, dict[str, Any]] = field(default_factory=dict)
    # What `auth/current_user` says of the token's user.
    user_is_admin: bool = True
    # `script/config` and `automation/config` (the editors' reads): entity id ->
    # the definition as Home Assistant keeps it. Absent: `not_found`.
    script_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    automation_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    # What `ai_task.generate_data` answers (`data`): a dict, as structured
    # output gives it, or text. None: an AI Task with nothing set up answers "".
    ai_task_data: Any = None


class MockHA:
    """A fake HA WebSocket server.

    Usage:
        async with MockHA() as ha:
            client = HAClient(ha.ws_url, VALID_TOKEN)
    """

    def __init__(
        self,
        *,
        token: str = VALID_TOKEN,
        state: MockHAState | None = None,
    ) -> None:
        self.token = token
        self.state = state or build_default_state()
        self.service_calls: list[ServiceCall] = []
        # Websocket commands that change something and are not services
        # (`calendar/event/create`, `media_source/local_source/remove`), as sent.
        self.commands: list[dict[str, Any]] = []

        # Observability for the tests.
        self.total_connections = 0
        self.auth_attempts = 0
        self.commands_received: list[dict[str, Any]] = []

        # Fault injection knobs (failure injection).
        self.reject_auth = False
        self.command_delay = 0.0
        self.fail_command_types: set[str] = set()
        self.send_malformed_frame = False
        self.refuse_connections = False
        self.template_error: str | None = None
        # Real HA answers `invalid_format` to a `subscribe_entities` naming
        # an id that fails its `valid_entity_id`, and registers nothing. Off by
        # default so fixtures with shorthand ids keep working; the tests that
        # prove the store's guard turn it on.
        self.strict_entity_ids = False
        # Which entities the recorder keeps long-term statistics for. Only
        # entities with a `state_class` get them, which is a small minority —
        # so the default is "none", and a test that wants statistics says so.
        self.statistics: set[str] = set()
        # Scripted history per entity, for tests that need more than the stock
        # three points — the server-side downsampling has nothing to do at 3.
        self.history_series: dict[str, list[dict[str, Any]]] = {}
        # The energy dashboard's configuration. `None` models a house that has
        # never set it up — the *common* case — where HA answers the command
        # with an error rather than an empty document.
        self.energy_prefs: dict[str, Any] | None = None
        # Scripted world-reaction to a service call (#111 watch chain): lets a
        # test model the house responding — e.g. the Plex app appearing on the
        # Shield after the ADB deep-link fires. Runs on the mock's loop, after
        # the call has been acknowledged, exactly as real HA acks first and
        # the state change follows.
        self.on_service_call: Callable[[ServiceCall], Awaitable[None]] | None = None

        self._server: Server | None = None
        self._connections: set[ServerConnection] = set()
        # (connection, subscription_id) → the subscription's kind
        self._subscriptions: dict[tuple[ServerConnection, int], str] = {}
        # (connection, subscription_id) → the template being rendered
        self._templates: dict[tuple[ServerConnection, int], str] = {}
        self._port = 0

    # --- lifecycle ---------------------------------------------------------

    async def __aenter__(self) -> MockHA:
        await self.start()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.stop()

    async def start(self) -> None:
        self._server = await serve(self._handle, "127.0.0.1", 0)
        self._port = next(iter(self._server.sockets)).getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    @property
    def ws_url(self) -> str:
        return f"ws://127.0.0.1:{self._port}/api/websocket"

    @property
    def http_url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    @property
    def live_connections(self) -> int:
        """How many WS connections are open *right now* — the FR-HA-2 assertion."""
        return len(self._connections)

    # --- fault injection ---------------------------------------------------

    async def drop_all_connections(self) -> None:
        """Simulate HA restarting: sever every live connection."""
        for connection in list(self._connections):
            await connection.close(code=1001, reason="HA going away")
        # Let the close propagate before the caller asserts on it.
        await asyncio.sleep(0)

    # --- driving the fake house -------------------------------------------

    async def set_state(
        self,
        entity_id: str,
        state: str,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        """Change an entity and push `state_changed` to every subscriber."""
        old = self.state.states.get(entity_id)
        new = {
            "entity_id": entity_id,
            "state": state,
            "attributes": attributes if attributes is not None else (old or {}).get(
                "attributes", {}
            ),
            "last_changed": "2025-07-25T12:00:00+00:00",
            "last_updated": "2025-07-25T12:00:00+00:00",
            "context": {"id": "01", "parent_id": None, "user_id": None},
        }
        self.state.states[entity_id] = new
        await self._broadcast_state_changed(entity_id, old, new)

    async def _broadcast_state_changed(
        self, entity_id: str, old: dict | None, new: dict
    ) -> None:
        for (connection, sub_id), kind in list(self._subscriptions.items()):
            try:
                if kind == "state_changed":
                    await self._send(
                        connection,
                        {
                            "id": sub_id,
                            "type": "event",
                            "event": {
                                "event_type": "state_changed",
                                "data": {
                                    "entity_id": entity_id,
                                    "old_state": old,
                                    "new_state": new,
                                },
                            },
                        },
                    )
                elif kind == "entities":
                    # Compressed-state format used by `subscribe_entities`.
                    await self._send(
                        connection,
                        {
                            "id": sub_id,
                            "type": "event",
                            "event": {
                                "c": {
                                    entity_id: {
                                        "+": {
                                            "s": new["state"],
                                            "a": new["attributes"],
                                        }
                                    }
                                }
                            },
                        },
                    )
                elif kind == "template":
                    template = self._templates.get((connection, sub_id), "")
                    await self._send_template_result(connection, sub_id, template)
            except ConnectionClosed:
                self._subscriptions.pop((connection, sub_id), None)

    async def emit_event(self, event_type: str, data: dict | None = None) -> None:
        """Fire an arbitrary bus event — a registry change, say — to every
        `subscribe_events` subscriber for that type (or for everything)."""
        for (connection, sub_id), kind in list(self._subscriptions.items()):
            if kind not in (event_type, "*"):
                continue
            try:
                await self._send(
                    connection,
                    {
                        "id": sub_id,
                        "type": "event",
                        "event": {"event_type": event_type, "data": data or {}},
                    },
                )
            except ConnectionClosed:
                self._subscriptions.pop((connection, sub_id), None)

    # --- connection handling ----------------------------------------------

    async def _send(self, connection: ServerConnection, message: dict) -> None:
        await connection.send(json.dumps(message))

    async def _handle(self, connection: ServerConnection) -> None:
        if self.refuse_connections:
            await connection.close(code=1013, reason="try again later")
            return

        self.total_connections += 1
        self._connections.add(connection)
        try:
            await self._send(connection, {"type": "auth_required", "ha_version": HA_VERSION})

            if not await self._authenticate(connection):
                return

            async for raw in connection:
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                self.commands_received.append(message)
                await self._dispatch(connection, message)
        except ConnectionClosed:
            pass
        finally:
            self._connections.discard(connection)
            for key in [k for k in self._subscriptions if k[0] is connection]:
                self._subscriptions.pop(key, None)

    async def _authenticate(self, connection: ServerConnection) -> bool:
        try:
            raw = await connection.recv()
        except ConnectionClosed:
            return False
        self.auth_attempts += 1
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            await self._send(connection, {"type": "auth_invalid", "message": "Malformed"})
            await connection.close()
            return False

        supplied = message.get("access_token")
        if self.reject_auth or supplied != self.token:
            await self._send(
                connection,
                {"type": "auth_invalid", "message": "Invalid access token or password"},
            )
            await connection.close()
            return False

        await self._send(connection, {"type": "auth_ok", "ha_version": HA_VERSION})
        return True

    async def _dispatch(self, connection: ServerConnection, message: dict) -> None:
        msg_id = message.get("id")
        msg_type = message.get("type")

        if self.command_delay:
            await asyncio.sleep(self.command_delay)

        if self.send_malformed_frame:
            await connection.send("this is not json{{{")
            return

        if msg_type in self.fail_command_types:
            await self._result_error(connection, msg_id, "unknown_error", "Injected failure")
            return

        handler = self._handlers().get(msg_type)
        if handler is None:
            await self._result_error(
                connection, msg_id, "unknown_command", f"Unknown command {msg_type}"
            )
            return
        await handler(connection, message)

    def _handlers(
        self,
    ) -> dict[str, Callable[[ServerConnection, dict], Awaitable[None]]]:
        return {
            "ping": self._cmd_ping,
            "get_states": self._cmd_get_states,
            "get_services": self._cmd_get_services,
            "get_config": self._cmd_get_config,
            "auth/current_user": self._cmd_current_user,
            "config/entity_registry/list": self._cmd_entity_registry,
            "config/device_registry/list": self._cmd_device_registry,
            "config/area_registry/list": self._cmd_area_registry,
            "subscribe_events": self._cmd_subscribe_events,
            "subscribe_entities": self._cmd_subscribe_entities,
            "render_template": self._cmd_render_template,
            "unsubscribe_events": self._cmd_unsubscribe,
            "call_service": self._cmd_call_service,
            "history/history_during_period": self._cmd_history,
            "recorder/statistics_during_period": self._cmd_statistics,
            "logbook/get_events": self._cmd_logbook,
            "energy/get_prefs": self._cmd_energy_prefs,
            "media_player/browse_media": self._cmd_browse_media,
            "calendar/event/create": self._cmd_calendar_create,
            "media_source/local_source/remove": self._cmd_recorded,
            "calendar/event/update": self._cmd_calendar_event,
            "calendar/event/delete": self._cmd_calendar_event,
            "todo/item/move": self._cmd_todo_move,
            "script/config": self._cmd_script_config,
            "automation/config": self._cmd_automation_config,
        }

    # --- result helpers ----------------------------------------------------

    async def _result_ok(
        self, connection: ServerConnection, msg_id: Any, result: Any
    ) -> None:
        await self._send(
            connection, {"id": msg_id, "type": "result", "success": True, "result": result}
        )

    async def _result_error(
        self, connection: ServerConnection, msg_id: Any, code: str, message: str
    ) -> None:
        await self._send(
            connection,
            {
                "id": msg_id,
                "type": "result",
                "success": False,
                "error": {"code": code, "message": message},
            },
        )

    # --- commands ----------------------------------------------------------

    async def _cmd_ping(self, connection: ServerConnection, message: dict) -> None:
        await self._send(connection, {"id": message.get("id"), "type": "pong"})

    async def _cmd_get_states(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(connection, message.get("id"), list(self.state.states.values()))

    async def _cmd_current_user(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(connection, message.get("id"), {
            "id": "user-1", "name": "Homeframe", "is_owner": False,
            "is_admin": self.state.user_is_admin})

    async def _cmd_get_services(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(connection, message.get("id"), self.state.services)

    async def _cmd_get_config(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(
            connection,
            message.get("id"),
            {
                "location_name": "Mock Home",
                "version": HA_VERSION,
                "unit_system": {"temperature": "°F", "length": "mi"},
                "time_zone": "America/New_York",
                "currency": "USD",
            },
        )

    async def _cmd_entity_registry(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(connection, message.get("id"), self.state.entity_registry)

    async def _cmd_device_registry(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(connection, message.get("id"), self.state.device_registry)

    async def _cmd_area_registry(self, connection: ServerConnection, message: dict) -> None:
        await self._result_ok(connection, message.get("id"), self.state.area_registry)

    async def _cmd_subscribe_events(self, connection: ServerConnection, message: dict) -> None:
        event_type = message.get("event_type", "*")
        self._subscriptions[(connection, message["id"])] = event_type
        await self._result_ok(connection, message.get("id"), None)

    async def _cmd_subscribe_entities(
        self, connection: ServerConnection, message: dict
    ) -> None:
        msg_id = message["id"]
        requested = message.get("entity_ids")
        if self.strict_entity_ids and requested:
            from homeframe.ha.entity_ids import valid_entity_id

            bad = [entity_id for entity_id in requested if not valid_entity_id(entity_id)]
            if bad:
                await self._result_error(
                    connection, msg_id, "invalid_format", f"Invalid entity id: {bad[0]}"
                )
                return
        self._subscriptions[(connection, msg_id)] = "entities"
        await self._result_ok(connection, msg_id, None)

        selected = (
            {e: s for e, s in self.state.states.items() if e in set(requested)}
            if requested
            else dict(self.state.states)
        )
        await self._send(
            connection,
            {
                "id": msg_id,
                "type": "event",
                "event": {
                    "a": {
                        entity_id: {"s": s["state"], "a": s["attributes"]}
                        for entity_id, s in selected.items()
                    }
                },
            },
        )

    async def _cmd_render_template(self, connection: ServerConnection, message: dict) -> None:
        """A `render_template` subscription: HA answers, then re-renders on
        every change to any entity the template referenced."""
        msg_id = message["id"]
        template = message.get("template", "")
        self._templates[(connection, msg_id)] = template
        self._subscriptions[(connection, msg_id)] = "template"
        await self._result_ok(connection, msg_id, None)
        await self._send_template_result(connection, msg_id, template)

    async def _send_template_result(
        self, connection: ServerConnection, msg_id: int, template: str
    ) -> None:
        rendered, error = self.render_template(template)
        if error is not None:
            await self._send(
                connection, {"id": msg_id, "type": "event", "event": {"error": error}}
            )
        else:
            await self._send(
                connection,
                {
                    "id": msg_id,
                    "type": "event",
                    "event": {"result": rendered, "listeners": {"all": False}},
                },
            )

    def render_template(self, template: str) -> tuple[str, str | None]:
        """A deliberately tiny Jinja stand-in.

        Supports `{{ states('entity') }}` and `{{ state_attr('entity','attr') }}`,
        which is enough to exercise the subscription lifecycle and the
        sanitization path without embedding a template engine in a test double.
        """
        if self.template_error:
            return "", self.template_error

        import re as _re

        def states_sub(match: _re.Match) -> str:
            entity_id = match.group(1)
            return str(self.state.states.get(entity_id, {}).get("state", "unknown"))

        def attr_sub(match: _re.Match) -> str:
            entity_id, attribute = match.group(1), match.group(2)
            attributes = self.state.states.get(entity_id, {}).get("attributes", {})
            return str(attributes.get(attribute, ""))

        rendered = _re.sub(
            r"\{\{\s*states\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}", states_sub, template
        )
        rendered = _re.sub(
            r"\{\{\s*state_attr\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}",
            attr_sub,
            rendered,
        )
        return rendered, None

    async def _cmd_unsubscribe(self, connection: ServerConnection, message: dict) -> None:
        target = message.get("subscription")
        self._subscriptions.pop((connection, target), None)
        await self._result_ok(connection, message.get("id"), None)

    async def _cmd_history(self, connection: ServerConnection, message: dict) -> None:
        """Recorder history in HA's minimal_response shape (`s`/`lu` per point)."""
        entity_ids = message.get("entity_ids") or []
        result = {
            entity_id: self.history_series.get(entity_id)
            or [
                {"s": "off", "lu": 1721000000.0},
                {"s": "on", "lu": 1721003600.0},
                {"s": self.state.states.get(entity_id, {}).get("state", "unknown"),
                 "lu": 1721007200.0},
            ]
            for entity_id in entity_ids
            if entity_id in self.state.states or entity_id in self.history_series
        }
        await self._result_ok(connection, message.get("id"), result)

    async def _cmd_statistics(self, connection: ServerConnection, message: dict) -> None:
        """Long-term statistics in HA's shape.

        Only entities with a `state_class` get statistics, and most do not — so
        an entity that is not in `statistics` is the *common* case and has to be
        an empty answer rather than an error, which is what lets the widget fall
        back to history.
        """
        wanted = message.get("statistic_ids") or []
        result = {
            entity_id: [
                {"start": 1721000000000, "end": 1721003600000,
                 "mean": 20.0, "min": 19.0, "max": 21.0, "sum": 100.0, "change": 2.0},
                {"start": 1721003600000, "end": 1721007200000,
                 "mean": 21.5, "min": 20.0, "max": 23.0, "sum": 104.0, "change": 4.0},
                {"start": 1721007200000, "end": 1721010800000,
                 "mean": 22.0, "min": 21.0, "max": 23.5, "sum": 111.0, "change": 7.0},
            ]
            for entity_id in wanted
            if entity_id in self.statistics
        }
        await self._result_ok(connection, message.get("id"), result)

    async def _cmd_script_config(self, connection: ServerConnection, message: dict) -> None:
        await self._config_answer(connection, message, self.state.script_configs)

    async def _cmd_automation_config(self, connection: ServerConnection, message: dict) -> None:
        await self._config_answer(connection, message, self.state.automation_configs)

    async def _config_answer(self, connection: ServerConnection, message: dict,
                             configs: dict[str, dict[str, Any]]) -> None:
        config = configs.get(str(message.get("entity_id")))
        if config is None:
            await self._result_error(connection, message.get("id"), "not_found",
                                     "Entity not found")
            return
        await self._result_ok(connection, message.get("id"), {"config": config})

    async def _cmd_energy_prefs(self, connection: ServerConnection, message: dict) -> None:
        """`energy/get_prefs` — an unconfigured house is an *error* answer,
        matching real HA, which is exactly what the honest empty state is for."""
        if self.energy_prefs is None:
            await self._result_error(
                connection, message.get("id"), "not_found", "Energy preferences not found"
            )
            return
        await self._result_ok(connection, message.get("id"), self.energy_prefs)

    async def _cmd_logbook(self, connection: ServerConnection, message: dict) -> None:
        entity_ids = message.get("entity_ids") or []
        # As Home Assistant answers: a state change's entry has no `name` (the
        # live contract test, tests/integration/test_ha_live_contract.py).
        entries = [
            {
                "when": 1721003600.0,
                "state": "on",
                "entity_id": entity_id,
            }
            for entity_id in entity_ids
            if entity_id in self.state.states
        ]
        await self._result_ok(connection, message.get("id"), entries)

    async def _cmd_browse_media(self, connection: ServerConnection, message: dict) -> None:
        """`media_player/browse_media` (#111) — one level of a player's tree.

        Real HA errors when the entity does not support browsing or the content
        id is unknown, and the media center's honest empty state depends on
        that being an error rather than an empty node.
        """
        entity_id = message.get("entity_id", "")
        content_id = message.get("media_content_id")
        node = self.state.browse_tree.get((entity_id, content_id))
        if node is None:
            await self._result_error(
                connection,
                message.get("id"),
                "browse_media_failed",
                f"Media browsing is not available for {entity_id}",
            )
            return
        await self._result_ok(connection, message.get("id"), node)

    async def _cmd_calendar_create(self, connection: ServerConnection, message: dict) -> None:
        """`calendar/event/create`: HA refuses an event with no summary or a
        rule whose FREQ it does not take, and answers anything else empty."""
        event = message.get("event") or {}
        rule = str(event.get("rrule") or "")
        # Kept for the test to read, as `_cmd_recorded` does (the inbox's
        # repeating events are checked this way).
        self.commands.append({k: v for k, v in message.items() if k != "id"})
        if not event.get("summary") or (rule and "FREQ=" not in rule):
            await self._result_error(
                connection, message.get("id"), "invalid_format", "Invalid event"
            )
            return
        await self._result_ok(connection, message.get("id"), None)

    async def _cmd_calendar_event(self, connection: ServerConnection, message: dict) -> None:
        """`calendar/event/update` and `/delete`: HA answers an unknown uid with
        an error and anything else with an empty success."""
        known = {
            event.get("uid")
            for event in self.state.calendar_events.get(message.get("entity_id", ""), [])
        }
        if message.get("uid") not in known:
            await self._result_error(
                connection, message.get("id"), "failed", "Unable to find event with uid"
            )
            return
        await self._result_ok(connection, message.get("id"), None)

    async def _cmd_todo_move(self, connection: ServerConnection, message: dict) -> None:
        """`todo/item/move`: the item to just after `previous_uid` (the top
        without one), as HA's to-do lists that support moving do; a list in
        `todo_unmovable` answers as one that does not."""
        self.commands.append({k: v for k, v in message.items() if k != "id"})
        entity_id = message.get("entity_id", "")
        items = self.state.todo_items.get(entity_id, [])
        item = next((i for i in items if i.get("uid") == message.get("uid")), None)
        if entity_id in self.state.todo_unmovable or item is None:
            await self._result_error(connection, message.get("id"), "not_supported",
                                     "To-do list does not support item reordering")
            return
        items.remove(item)
        previous = message.get("previous_uid")
        place = next((n + 1 for n, i in enumerate(items) if i.get("uid") == previous), 0)
        items.insert(place, item)
        await self._result_ok(connection, message.get("id"), None)

    async def _cmd_recorded(self, connection: ServerConnection, message: dict) -> None:
        """A command HA answers with an empty success: kept for the test to read."""
        self.commands.append({k: v for k, v in message.items() if k != "id"})
        await self._result_ok(connection, message.get("id"), None)

    async def _cmd_call_service(self, connection: ServerConnection, message: dict) -> None:
        domain = message.get("domain", "")
        service = message.get("service", "")
        target = message.get("target", {}) or {}
        data = message.get("service_data", {}) or {}
        call = ServiceCall(domain=domain, service=service, service_data=data, target=target)
        self.service_calls.append(call)

        result: dict[str, Any] = {"context": {"id": "01"}}
        # Services that return data do so under `response` when the caller sets
        # `return_response` — calendars, to-do lists, and forecasts all work
        # this way rather than exposing their data as entity state.
        if message.get("return_response"):
            result["response"] = self._service_response(domain, service, target, data)
        await self._result_ok(connection, message.get("id"), result)

        if self.on_service_call is not None:
            await self.on_service_call(call)

    def _service_response(self, domain: str, service: str, target: dict, data: dict) -> dict:
        entities = target.get("entity_id") or []
        if isinstance(entities, str):
            entities = [entities]

        if domain == "calendar" and service == "get_events":
            return {
                entity_id: {"events": self.state.calendar_events.get(entity_id, [])}
                for entity_id in entities
            }
        if domain == "todo" and service == "get_items":
            return {
                entity_id: {"items": self.state.todo_items.get(entity_id, [])}
                for entity_id in entities
            }
        if domain == "ai_task" and service == "generate_data":
            return {"conversation_id": "01", "data": self.state.ai_task_data or ""}
        if domain == "weather" and service == "get_forecasts":
            kind = data.get("type", "daily")
            return {
                entity_id: {"forecast": self.state.forecasts.get((entity_id, kind), [])}
                for entity_id in entities
            }
        return {}


# --- running the mock alongside a blocking TestClient ----------------------


class ThreadedMockHA:
    """Runs a `MockHA` on its own event loop in a background thread.

    Needed whenever the test drives the app through Starlette's `TestClient`:
    that client runs the app on its *own* loop and blocks the calling thread
    for the duration of each request, so a mock sharing the test's loop would
    never get scheduled to answer — the app would sit waiting for an HA that
    cannot reply until the request it is blocking on returns.

    Async tests that talk to the client directly don't need this; use `MockHA`
    as a plain async context manager there.
    """

    def __init__(self, mock: MockHA) -> None:
        self.mock = mock
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def start(self) -> MockHA:
        self._thread = threading.Thread(target=self._run, daemon=True, name="mock-ha")
        self._thread.start()
        if not self._ready.wait(timeout=10):
            raise RuntimeError("Mock HA failed to start")
        return self.mock

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self.mock.start())
        self._ready.set()
        self._loop.run_forever()

    def call(self, coro: Awaitable[Any], timeout: float = 10.0) -> Any:
        """Run a coroutine on the mock's loop from the test thread.

        Use for driving the fake house: `threaded.call(ha.set_state(...))`.
        """
        if self._loop is None:
            raise RuntimeError("Mock HA is not running")
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def stop(self) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self.mock.stop(), self._loop).result(timeout=10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._loop.close()
        self._loop = None


@contextmanager
def threaded_mock_ha(**kwargs: Any) -> Iterator[ThreadedMockHA]:
    runner = ThreadedMockHA(MockHA(**kwargs))
    runner.start()
    try:
        yield runner
    finally:
        runner.stop()


# --- fixture data ----------------------------------------------------------


def build_default_state() -> MockHAState:
    """A small but structurally realistic house: areas, devices, entities.

    Mirrors the real instance's shape (friendly names, device_class, units, area
    membership) because that is exactly what FR-HA-5 and the entity picker need.
    """
    areas = [
        {"area_id": "kitchen", "name": "Kitchen", "floor_id": "downstairs", "aliases": []},
        {"area_id": "bedroom", "name": "Bedroom", "floor_id": "upstairs", "aliases": []},
        {"area_id": "garage", "name": "Garage", "floor_id": "downstairs", "aliases": []},
    ]
    devices = [
        {
            "id": "dev_kitchen_lights",
            "name": "Kitchen Light Controller",
            "name_by_user": None,
            "manufacturer": "Acme",
            "model": "Dimmer 3000",
            "area_id": "kitchen",
        },
        {
            "id": "dev_bedroom_sensor",
            "name": "Bedroom Multisensor",
            "name_by_user": "Sam's sensor",
            "manufacturer": "Acme",
            "model": "MS-1",
            "area_id": "bedroom",
        },
    ]

    specs = [
        # (entity_id, friendly name, device, area, device_class, unit, state, attrs)
        ("light.kitchen_main", "Kitchen Main", "dev_kitchen_lights", "kitchen", None, None,
         "on", {"brightness": 200, "color_mode": "brightness"}),
        ("light.kitchen_under_cabinet", "Under Cabinet", "dev_kitchen_lights", "kitchen",
         None, None, "off", {}),
        ("switch.kitchen_kettle", "Kettle", None, "kitchen", "outlet", None, "off", {}),
        # The real instance drives night blackout from this (FR-P-3), so the
        # screensaver tests exercise the same trigger the house does.
        ("input_boolean.sleep_state", "Sleep State", None, None, None, None, "off", {}),
        # A second switch, so a test can ask for the *resting* screen rather
        # than the black one and find out whether it actually arrives.
        ("input_boolean.rest_state", "Rest State", None, None, None, None, "off", {}),
        ("sensor.bedroom_temperature", "Bedroom Temperature", "dev_bedroom_sensor",
         "bedroom", "temperature", "°F", "68.4", {}),
        ("binary_sensor.bedroom_motion", "Bedroom Motion", "dev_bedroom_sensor", "bedroom",
         "motion", None, "off", {}),
        ("cover.garage_door", "Garage Door", None, "garage", "garage", None, "closed",
         {"current_position": 0}),
        # Every mode the thermostat widget claims to draw, not just the two a
        # furnace has. `heat_cool` mapped to an icon constant that does not
        # exist, so it rendered a blank-but-pressable fourth chip on the live
        # panel — and the gallery could not have caught it, because the fixture
        # never offered a mode whose icon might be missing.
        ("climate.hallway", "Hallway Thermostat", None, None, None, None, "heat",
         {"temperature": 70, "current_temperature": 68,
          "hvac_modes": ["off", "heat", "cool", "heat_cool", "auto", "dry", "fan_only"]}),
        ("media_player.living_room", "Living Room", None, None, None, None, "playing",
         {"volume_level": 0.4, "media_title": "Something"}),
        ("person.sam", "Sam", None, None, None, None, "home", {}),
        # A named moment for the scene row. The script it sits beside already
        # exists further down; adding a second row for the same entity id made
        # the registry one shorter than the list it was built from, which is
        # exactly the sort of quiet arithmetic the count assertions exist for.
        ("scene.movie_night", "Movie Night", None, None, None, None, "scening", {}),
        # A second person so the People screen has a household rather than one
        # row — most of what that screen gets wrong is only visible in a list.
        ("person.alex", "Alex", None, None, None, None, "not_home", {}),
        ("camera.front_door", "Front Door", None, None, None, None, "recording", {}),
        # One entity per remaining widget domain, so the gallery e2e can mount
        # every registered widget against a real state rather than an empty
        # one. A widget rendered with no state proves almost nothing: the
        # unstyled `gauge` and `map` both looked "fine" (empty) in exactly that
        # situation, and only showed their emptiness with data behind them.
        # Deliberately in no area: three tests assert exact area membership, and a
        # widget fixture has no business changing what "the kitchen contains".
        ("lock.front_door", "Front Door Lock", None, None, None, None, "locked", {}),
        ("fan.bedroom", "Bedroom Fan", None, None, None, None, "on",
         {"percentage": 66}),
        ("vacuum.downstairs", "Downstairs Vac", None, None, None, None, "docked",
         {"battery_level": 100}),
        ("todo.shopping", "Shopping", None, None, None, None, "2", {}),
        ("select.washer_mode", "Washer Mode", None, None, None, None, "eco",
         {"options": ["eco", "quick", "heavy"]}),
        ("input_select.house_mode", "House Mode", None, None, None, None, "day",
         {"options": ["day", "night", "away"]}),
        ("number.brightness_limit", "Brightness Limit", None, None, None, "%", "70",
         {"min": 0, "max": 100, "step": 1}),
        ("input_text.note", "Note", None, None, None, None, "Milk", {"max": 255}),
        ("input_datetime.alarm", "Alarm", None, None, None, None, "2025-07-26 07:30:00",
         {"has_date": True, "has_time": True}),
        ("timer.laundry", "Laundry", None, None, None, None, "active",
         {"duration": "0:45:00", "finishes_at": "2025-07-25T12:45:00+00:00"}),
        ("calendar.family", "Family", None, None, None, None, "off", {}),
        ("weather.home", "Home", None, None, None, None, "cloudy",
         {"temperature": 64, "humidity": 70, "wind_speed": 7.5,
          "temperature_unit": "°F"}),
        ("script.goodnight", "Goodnight", None, None, None, None, "off", {}),
        # Decides whether it is night for a dashboard set to `auto`, which
        # drives both the palette and the background's night variant.
        ("sun.sun", "Sun", None, None, None, None, "above_horizon",
         {"next_dawn": "2025-07-26T10:12:00+00:00",
          "next_dusk": "2025-07-26T00:48:00+00:00",
          "elevation": 42.1}),
        ("zone.home", "Home Zone", None, None, None, None, "2",
         {"latitude": 51.5, "longitude": -0.12, "radius": 100}),
    ]

    entity_registry = []
    states = {}
    for entity_id, name, device_id, area_id, device_class, unit, state, attrs in specs:
        entity_registry.append(
            {
                "entity_id": entity_id,
                "unique_id": f"uid_{entity_id}",
                "platform": entity_id.split(".")[0],
                "name": None,
                "original_name": name,
                "device_id": device_id,
                "area_id": area_id,
                "device_class": None,
                "original_device_class": device_class,
                "unit_of_measurement": unit,
                "icon": None,
                "original_icon": None,
                "disabled_by": None,
                "hidden_by": None,
                "entity_category": None,
            }
        )
        attributes = {"friendly_name": name, **attrs}
        if device_class:
            attributes["device_class"] = device_class
        if unit:
            attributes["unit_of_measurement"] = unit
        states[entity_id] = {
            "entity_id": entity_id,
            "state": state,
            "attributes": attributes,
            "last_changed": "2025-07-25T12:00:00+00:00",
            "last_updated": "2025-07-25T12:00:00+00:00",
            "context": {"id": "01", "parent_id": None, "user_id": None},
        }

    return MockHAState(
        states=states,
        entity_registry=entity_registry,
        device_registry=devices,
        area_registry=areas,
    )


# Derived, not written down. A hardcoded count means adding one fixture entity
# breaks three unrelated tests that only ever cared that the *whole* registry
# synced — which is what they should be asserting.
DEFAULT_ENTITY_COUNT = len(build_default_state().entity_registry)
DEFAULT_DEVICE_COUNT = len(build_default_state().device_registry)


# The *registry* size of a real, well-populated instance, which is what the
# entity picker searches — 2,816, of which 631 are disabled, leaving ~2,201
# with state. The registry count and the live-state count are different
# figures; do not compare one against the other.
LIVE_ENTITY_COUNT = 2816

# 1,365 of those 2,816 (48%) have no area. The fixture used to give *every* generated
# entity one, which made FR-B-8's area auto-generation and §6½'s occupied-room
# routing look far healthier against the mock than they are against a real home.
# That is the same shape of divergence that let the Frigate mock pass M2 while
# modeling a version we do not run: a fixture that is tidier than reality tests
# a system we do not have.
LIVE_UNTAGGED_RATIO = 1365 / 2816


def build_large_state(entity_count: int = LIVE_ENTITY_COUNT) -> MockHAState:
    """A house the size and *shape* of the real one — FR-HA-5 / FR-B-4 scale."""
    base = build_default_state()
    domains = ["sensor", "binary_sensor", "switch", "light", "button", "number", "select"]
    areas = [a["area_id"] for a in base.area_registry]
    untagged_per_hundred = round(LIVE_UNTAGGED_RATIO * 100)

    for index in range(entity_count - len(base.states)):
        domain = domains[index % len(domains)]
        entity_id = f"{domain}.generated_{index}"
        name = f"Generated {domain} {index}"
        # Deterministic, so a failure is reproducible rather than seed-dependent.
        area_id = None if index % 100 < untagged_per_hundred else areas[index % len(areas)]
        base.entity_registry.append(
            {
                "entity_id": entity_id,
                "unique_id": f"uid_{entity_id}",
                "platform": domain,
                "name": None,
                "original_name": name,
                "device_id": None,
                "area_id": area_id,
                "device_class": None,
                "original_device_class": None,
                "unit_of_measurement": None,
                "icon": None,
                "original_icon": None,
                "disabled_by": None,
                "hidden_by": None,
                "entity_category": None,
            }
        )
        base.states[entity_id] = {
            "entity_id": entity_id,
            "state": "on" if index % 2 else "off",
            "attributes": {"friendly_name": name},
            "last_changed": "2025-07-25T12:00:00+00:00",
            "last_updated": "2025-07-25T12:00:00+00:00",
            "context": {"id": "01", "parent_id": None, "user_id": None},
        }
    return base



# A realistic multi-area house (tests/doubles/mock_house.py), where the tests find it.
from tests.doubles.mock_house import build_house_state  # noqa: E402,F401
