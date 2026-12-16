"""Service-call proxy — FR-HA-4, FR-SEC-5, FR-SEC-7.

Every control a panel offers funnels through here, which makes it the right
place for the three things §8 asks for:

- **Rate limiting per panel**, so a wedged kiosk in a reboot loop or a stuck
  touchscreen cannot spam Home Assistant.
- **Audit logging** of who called what and when.
- **Server-side PIN verification** for sensitive actions (FR-SEC-5): the PIN is
  checked here and its hash never leaves the server, so a tampered dashboard
  JSON cannot grant itself an unlock.

Domain/service names are validated rather than passed through: they are
interpolated into an HA command, and accepting arbitrary strings would let a
malformed dashboard aim at anything HA exposes.

A short deny-list sits in front of every caller, admin sessions included: the
services that run code on the HA host or take the house down are not controls
a wall panel offers, and a device token — or an admin cookie carried by a
rebound page — must not be able to reach them through the proxy at all. The
per-board scope (which entities a panel may aim at) is the socket's business,
`PanelConnection._permits`; this file only knows what is never allowed.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.auth.passwords import verify_password
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.ha.client import HAClient
from homeframe.ha.errors import HACommandError, HAError, HANotConnected
from homeframe.models.dashboard import _add_entity_refs

log = get_logger(__name__)

# Words for a person at a screen, never the client's own ("Cannot send
# 'call_service': not connected to HA" reached the toasts). The exception is
# logged as it was.
OFFLINE_WORDS = "Home Assistant isn't answering. Try again in a moment"
NO_ANSWER_WORDS = "No answer from Home Assistant. It may still happen"


_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# Bounded so one call cannot carry an unreasonable payload upstream.
MAX_SERVICE_DATA_KEYS = 64
MAX_TARGET_ENTITIES = 128

# Never proxied, whoever asks. `shell_command` and `python_script` run code on
# the HA host; `hassio` manages the supervisor; the `homeassistant` verbs below
# restart or stop the house or reload its config. None is a control a board
# offers, so refusing them here costs nothing on the glass and removes the one
# path by which a stolen device token was more than "the panel it came from".
DENIED_DOMAINS = frozenset({"shell_command", "python_script", "hassio"})
DENIED_HOMEASSISTANT_SERVICES = frozenset({"restart", "stop", "set_location", "check_config"})

# The websocket commands `ServiceCaller.command` relays: controls Home Assistant
# offers as a command rather than a service. Nothing else goes that way.
# `calendar/event/create` is how a repeating event is added: the service
# `calendar.create_event` has no repeat rule (the household inbox's "every
# Tuesday", inbox/decide.py).
ALLOWED_COMMANDS = frozenset({
    "calendar/event/create", "calendar/event/update", "calendar/event/delete",
})

# Keys under which a service's *data* names entities, as opposed to its
# target. `media_player.join` takes the rooms joining as `group_members`;
# the legacy call shape put `entity_id` in data rather than in `target`.
# Bounded to named keys rather than "any dotted string", because
# `media_content_id` and friends carry dotted values that are not entities.
_DATA_ENTITY_KEYS = frozenset({"entity_id", "entity_ids", "entities", "group_members"})
_MAX_DATA_DEPTH = 8


def service_denied(domain: str, service: str) -> bool:
    """True for a service no caller may reach through the proxy."""
    if domain in DENIED_DOMAINS:
        return True
    if domain == "homeassistant":
        return service in DENIED_HOMEASSISTANT_SERVICES or service.startswith("reload")
    return False


def entity_refs(service_data: Any, target: Any) -> set[str]:
    """Every entity a call aims at — its target, and the entity-carrying keys
    of its data. The set the scope check (`PanelConnection._permits`) judges."""
    refs: set[str] = set()
    _add_entity_refs(target, refs)
    _collect_data_refs(service_data, refs, 0)
    return refs


def _collect_data_refs(value: Any, into: set[str], depth: int) -> None:
    if depth > _MAX_DATA_DEPTH:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _DATA_ENTITY_KEYS:
                _add_entity_refs(item, into)
            else:
                _collect_data_refs(item, into, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _collect_data_refs(item, into, depth + 1)


class ServiceCallError(Exception):
    """A service call was refused before it reached Home Assistant."""

    def __init__(self, message: str, *, code: str = "invalid_request") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class NotPermitted(ServiceCallError):
    """The caller's profile does not allow this (docs/PERMISSIONS.md). `reason`
    is what the glass says: ask_adult, not_here, media_time, ended."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message, code="not_permitted")
        self.reason = reason


#: Targets that name no entity: Homeframe cannot tell what they would reach.
_OTHER_TARGETS = ("area_id", "device_id", "floor_id", "label_id")


def other_targets(service_data: Any, target: Any) -> bool:
    """Whether a call aims at an area, a device, a floor, a label or `all`."""
    for holder in (target, service_data):
        if not isinstance(holder, dict):
            continue
        if any(holder.get(key) for key in _OTHER_TARGETS):
            return True
        ids = holder.get("entity_id")
        if ids == "all" or (isinstance(ids, list) and "all" in ids):
            return True
    return False


#: `gate(caller, domain, service, refs, other_targets)`: None to go ahead, else
#: a refusal with `.words` and `.reason` (permissions/service.py).
Gate = Callable[[str, str, str, set[str], bool], Any]
#: `witness(caller, domain, service, refs, pin_checked=, pin_user=, ok=)`: told
#: of every call that ran (and every wrong PIN), so a guarded one from a shared
#: screen is written down with who it was (#150, permissions/service.py). It
#: never gets the PIN itself.
Witness = Callable[..., Any]


class PinRequired(ServiceCallError):
    def __init__(self) -> None:
        super().__init__("This action requires a PIN", code="pin_required")


@dataclass
class ServiceCallResult:
    ok: bool
    error: str | None = None
    code: str | None = None


class ServiceCaller:
    def __init__(
        self,
        client: HAClient,
        *,
        max_calls: int = 60,
        window_seconds: float = 60.0,
    ) -> None:
        self._client = client
        self._limiter = RateLimiter(max_events=max_calls, window_seconds=window_seconds)
        # Who may do what (docs/PERMISSIONS.md), set by the context once the
        # permissions exist. Here, at the one funnel every control passes, so a
        # refusal does not depend on which screen, sheet or route asked.
        self.gate: Gate | None = None
        # Who used a guarded control from a shared screen (#150), set beside it.
        self.witness: Witness | None = None

    def _tell(self, caller: str, domain: str, service: str, service_data: Any, target: Any,
              *, pin_checked: bool, pin_user: str | None, ok: bool) -> None:
        """Tell the witness; the audit trail is never worth a failed call."""
        if self.witness is None:
            return
        try:
            self.witness(caller, domain, service, entity_refs(service_data, target),
                         pin_checked=pin_checked, pin_user=pin_user if pin_checked else None,
                         ok=ok)
        except Exception:  # noqa: BLE001
            log.exception("service_call_witness_failed", caller=caller)

    def check(
        self, caller: str, domain: str, service: str, service_data: Any, target: Any
    ) -> None:
        """Raise `NotPermitted` when the caller's profile refuses this call.

        For the few paths that reach Home Assistant without `call` (the TV's
        calls that wait for an answer): the same check, said once.
        """
        if self.gate is None:
            return
        refusal = self.gate(
            caller, domain, service, entity_refs(service_data, target),
            other_targets(service_data, target),
        )
        if refusal is not None:
            raise NotPermitted(refusal.words, refusal.reason)

    def _validate(self, domain: str, service: str, service_data: dict, target: dict) -> None:
        if not _NAME_RE.match(domain or ""):
            raise ServiceCallError(f"Invalid service domain: {domain!r}")
        if not _NAME_RE.match(service or ""):
            raise ServiceCallError(f"Invalid service name: {service!r}")
        if service_denied(domain, service):
            raise ServiceCallError(
                f"{domain}.{service} is never called from a panel", code="not_allowed"
            )
        if not isinstance(service_data, dict) or not isinstance(target, dict):
            raise ServiceCallError("service_data and target must be objects")
        if len(service_data) > MAX_SERVICE_DATA_KEYS:
            raise ServiceCallError("service_data has too many keys")

        entity_ids = target.get("entity_id")
        if isinstance(entity_ids, list) and len(entity_ids) > MAX_TARGET_ENTITIES:
            raise ServiceCallError("target lists too many entities")

    async def call(
        self,
        domain: str,
        service: str,
        *,
        service_data: dict[str, Any] | None = None,
        target: dict[str, Any] | None = None,
        caller: str = "unknown",
        pin: str | None = None,
        pin_hash: str | None = None,
        pin_user: str | None = None,
        pin_owner: Callable[[str], str | None] | None = None,
    ) -> ServiceCallResult:
        """`pin_user` is the account `pin_hash` belongs to: only ever written
        to the audit trail, and only when that PIN was typed and was right.

        `pin_owner` is the other way to guard a call (#239): it answers whose
        PIN this is (an account id) or None, so a wall can tell adults apart
        by their own PINs. Whoever it names is the `pin_user` written down."""
        service_data = service_data or {}
        target = target or {}
        self._validate(domain, service, service_data, target)
        self.check(caller, domain, service, service_data, target)

        # The limiter first, so a wrong PIN is a spent attempt: with the order
        # the other way round, a PIN-guarded action could be guessed at without
        # ever touching the per-caller ceiling, because a refused PIN returned
        # before the attempt was counted.
        if not self._limiter.check(caller):
            log.warning("service_call_rate_limited", caller=caller, domain=domain,
                        service=service)
            raise ServiceCallError(
                "Too many service calls; slow down", code="rate_limited"
            )

        if pin_owner is not None:
            # Argon2 once per adult with a PIN: off the event loop.
            who = await asyncio.to_thread(pin_owner, pin) if pin else None
            if who is None:
                log.warning("service_call_pin_rejected", caller=caller,
                            domain=domain, service=service)
                if pin:
                    self._tell(caller, domain, service, service_data, target,
                               pin_checked=True, pin_user=None, ok=False)
                raise PinRequired()
            pin_user = who
        elif pin_hash is not None:
            # FR-SEC-5: verified server-side, so a doctored dashboard that
            # simply omits the prompt still cannot fire the action.
            if not pin or not verify_password(pin_hash, pin):
                log.warning("service_call_pin_rejected", caller=caller,
                            domain=domain, service=service)
                if pin:
                    # A wrong PIN (not the first, PIN-less ask) is written down.
                    self._tell(caller, domain, service, service_data, target,
                               pin_checked=True, pin_user=None, ok=False)
                raise PinRequired()

        try:
            await self._client.send_command(
                "call_service",
                domain=domain,
                service=service,
                service_data=service_data,
                target=target,
            )
        except HANotConnected:
            log.warning("service_call_offline", caller=caller, domain=domain, service=service)
            return ServiceCallResult(ok=False, error=OFFLINE_WORDS, code="not_connected")
        except HACommandError as exc:
            # HA refused it (unknown service, bad args). The panel reverts its
            # optimistic update and shows the message (FR-HA-4).
            log.warning("service_call_rejected", caller=caller, domain=domain,
                        service=service, error=exc.message)
            return ServiceCallResult(ok=False, error=exc.message, code=exc.code)
        except HAError as exc:
            log.warning("service_call_failed", caller=caller, domain=domain,
                        service=service, error=str(exc))
            return ServiceCallResult(ok=False, error=NO_ANSWER_WORDS, code="ha_error")

        # The audit trail FR-SEC-7 asks for: who / what / when (timestamp is
        # added by the log processor).
        log.info(
            "service_called",
            caller=caller,
            domain=domain,
            service=service,
            target=target,
        )
        self._tell(caller, domain, service, service_data, target,
                   pin_checked=pin_hash is not None or pin_owner is not None,
                   pin_user=pin_user, ok=True)
        return ServiceCallResult(ok=True)

    async def command(
        self, command_type: str, *, caller: str = "unknown", **payload: Any
    ) -> ServiceCallResult:
        """A websocket command that is a control but has no service.

        Changing or deleting a calendar event is only `calendar/event/update`
        and `calendar/event/delete` (core/calendar_edit.py). Through here so
        they get what a service call gets — the per-caller limiter and the
        audit line — and only those named in `ALLOWED_COMMANDS`: this is not a
        way to send HA anything else.
        """
        if command_type not in ALLOWED_COMMANDS:
            raise ServiceCallError(
                f"{command_type!r} is not sent from a screen", code="not_allowed"
            )
        # A calendar command is a calendar service by another road.
        verb = {"create": "create_event", "delete": "delete_event"}.get(
            command_type.rsplit("/", 1)[-1], "update_event"
        )
        self.check(caller, "calendar", verb, {}, {"entity_id": payload.get("entity_id")})
        if not self._limiter.check(caller):
            log.warning("command_rate_limited", caller=caller, command=command_type)
            raise ServiceCallError("Too many service calls; slow down", code="rate_limited")
        try:
            await self._client.send_command(command_type, **payload)
        except HANotConnected:
            log.warning("command_offline", caller=caller, command=command_type)
            return ServiceCallResult(ok=False, error=OFFLINE_WORDS, code="not_connected")
        except HACommandError as exc:
            log.warning("command_rejected", caller=caller, command=command_type,
                        error=exc.message)
            return ServiceCallResult(ok=False, error=exc.message, code=exc.code)
        except HAError as exc:
            log.warning("command_failed", caller=caller, command=command_type, error=str(exc))
            return ServiceCallResult(ok=False, error=NO_ANSWER_WORDS, code="ha_error")
        log.info("command_sent", caller=caller, command=command_type,
                 entity_id=payload.get("entity_id"))
        return ServiceCallResult(ok=True)
