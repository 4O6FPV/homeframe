"""The actions, and the one way they are run (docs/AUTOMATION-API.md, "One action layer").

An `Action` is a name, the scope it needs, a Pydantic model for its input and
a handler. `run` is the only caller of a handler, so for every way in (Home
Assistant's integration, the HTTP API, a webhook, an AI assistant over MCP)
the same four things happen in the same order: the scope is checked, the input
validated, the handler run, and a write written to the audit trail with the
key and the way in. A refusal is written down too.

The handlers live beside this file by what they touch (screens.py, lists.py,
tv.py, boards.py, reads.py); importing `catalog` registers them all.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from homeframe.automation.scopes import ANYONE, INTEGRATION_SCOPES
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.models.api_token import INTEGRATION_SCOPE, ApiToken

log = get_logger(__name__)

#: Writes per key per minute. Home Assistant's automations and a remote's
#: volume button both fit well under it; a script stuck in a loop does not.
WRITES_PER_MINUTE = 120
#: A string in the audit trail's copy of the input is cut to this.
AUDIT_TEXT = 120
#: The ways in, as the trail and Activity name them.
VIAS = ("integration", "http", "webhook", "mcp")


class ActionError(Exception):
    """An action that cannot be done, in words for the caller; `status` is the
    HTTP status the HTTP API answers with."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Caller:
    """Who is asking: a key, and the way it came in."""

    token: ApiToken
    via: str
    request: Any = None

    @property
    def scopes(self) -> frozenset[str]:
        if self.token.scope == INTEGRATION_SCOPE:
            return INTEGRATION_SCOPES
        # Its own scopes and any an admin gave it for a while (automation/access.py).
        return self.token.effective_scopes()

    @property
    def actor(self) -> str:
        """The audit trail's actor, and the service-call limiter's key."""
        return f"apikey:{self.token.id}"


Handler = Callable[[Any, Any, Caller], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Action:
    name: str
    scope: str
    model: type[BaseModel]
    #: A few words, for an assistant's list of tools.
    title: str
    #: What it does, when to use it and what it will not do: an assistant
    #: chooses tools by this, so it is written for that reader.
    description: str
    handler: Handler
    #: False for a read: nothing changes, nothing is audited.
    write: bool = True
    #: Removes something a person made (MCP's destructiveHint).
    destructive: bool = False
    #: Doing it twice is doing it once (MCP's idempotentHint).
    idempotent: bool = False
    #: Offered to assistants as a tool. `display` is not: its four kinds are
    #: tools of their own, which an assistant picks more reliably.
    mcp: bool = True
    #: Settings → Activity's sentence after the key's name: "showed a message".
    said: str = ""
    #: What the trail's `target` is, from the input.
    target: Callable[[Any], str | None] | None = field(default=None)
    #: The trail's outcome from the result, for an action that answers rather
    #: than fails when it did nothing ("ambiguous", "not_permitted"); else "ok".
    outcome: Callable[[dict[str, Any]], str] | None = field(default=None)


ACTIONS: dict[str, Action] = {}


def action(
    name: str,
    *,
    scope: str,
    model: type[BaseModel],
    title: str,
    description: str,
    **options: Any,
) -> Callable[[Handler], Handler]:
    """Register a handler as an action."""

    def register(handler: Handler) -> Handler:
        if name in ACTIONS:
            raise ValueError(f"action {name} registered twice")
        ACTIONS[name] = Action(
            name=name, scope=scope, model=model, title=title,
            description=" ".join(description.split()), handler=handler, **options,
        )
        return handler

    return register


def allowed(caller: Caller) -> list[Action]:
    """The actions this caller's scopes allow, in the order they were made."""
    return [act for act in ACTIONS.values() if may(caller, act)]


def may(caller: Caller, act: Action) -> bool:
    """Whether `caller` may run `act`. An `ANYONE` action is every automation
    key's (asking for more is never itself a permission), never Home
    Assistant's integration token's."""
    if act.scope == ANYONE:
        return caller.token.scope != INTEGRATION_SCOPE
    return act.scope in caller.scopes


_writes = RateLimiter(max_events=WRITES_PER_MINUTE, window_seconds=60.0)
# Home Assistant's integration speaks for the whole house's automations and its
# remotes' buttons (music volume, held down), so it gets more room.
_integration_writes = RateLimiter(max_events=WRITES_PER_MINUTE * 5, window_seconds=60.0)


def integration_write_allowed(token_id: str) -> bool:
    """One more change from Home Assistant's token, on the same allowance as its
    actions (a voice message, api/integration.py, is not an action)."""
    return _integration_writes.check(token_id)


def validation_message(error: ValidationError) -> str:
    """Pydantic's errors as one line a person can act on."""
    parts = []
    for problem in error.errors()[:5]:
        where = ".".join(str(p) for p in problem.get("loc", ()) if p != "body") or "input"
        said = str(problem.get("msg", "not valid")).removeprefix("Value error, ")
        parts.append(f"{where}: {said}")
    return "; ".join(parts) or "The input is not valid."


def _summary(body: BaseModel) -> dict[str, Any]:
    def cut(value: Any) -> Any:
        if isinstance(value, str):
            return value if len(value) <= AUDIT_TEXT else value[: AUDIT_TEXT - 1] + "…"
        if isinstance(value, list):
            return [cut(item) for item in value[:16]]
        if isinstance(value, dict):
            return {k: cut(v) for k, v in list(value.items())[:16]}
        return value

    return cut(body.model_dump(mode="json", exclude_defaults=True))


def _audit(ctx: Any, act: Action, caller: Caller, body: BaseModel | None, outcome: str) -> None:
    detail: dict[str, Any] = {"via": caller.via, "key": caller.token.name}
    if body is not None:
        detail["input"] = _summary(body)
    target = None
    if body is not None and act.target is not None:
        try:
            target = act.target(body)
        except Exception:  # noqa: BLE001 - a trail line is never worth a failed action
            target = None
    ctx.audit.record(
        actor=caller.actor, action=f"automation.{act.name}", target=target,
        detail=detail, request=caller.request, outcome=outcome,
    )


def _refuse(
    ctx: Any, act: Action, caller: Caller, body: BaseModel | None, error: ActionError
) -> None:
    _audit(ctx, act, caller, body, f"refused {error.status}")
    log.info("automation_refused", action=act.name, key=caller.token.id, via=caller.via,
             status=error.status, reason=error.message)


async def run(ctx: Any, name: str, params: Any, caller: Caller) -> dict[str, Any]:
    """Run action `name` for `caller`: scope, input, handler, trail."""
    import homeframe.automation.catalog  # noqa: F401 - registers every action

    act = ACTIONS.get(name)
    if act is None:
        raise ActionError(f"There is no action called {name!r}.", status=404)
    if not may(caller, act):
        error = ActionError(
            f"This key may not {act.title.lower()}: it needs the {act.scope!r} scope. "
            "Ask for it with request_access (an adult approves it in Homeframe), or an "
            "admin can add it under Settings → API and assistants.",
            status=403,
        )
        _refuse(ctx, act, caller, None, error)
        raise error
    if isinstance(params, act.model):
        body = params
    else:
        try:
            body = act.model.model_validate(params if params is not None else {})
        except ValidationError as exc:
            raise ActionError(validation_message(exc)) from exc
    limiter = _integration_writes if caller.token.scope == INTEGRATION_SCOPE else _writes
    if act.write and not limiter.check(caller.token.id):
        error = ActionError("Too many changes from this key; wait a minute.", status=429)
        _refuse(ctx, act, caller, body, error)
        raise error
    try:
        result = await act.handler(ctx, body, caller)
    except ActionError as error:
        if act.write:
            _refuse(ctx, act, caller, body, error)
        raise
    if act.write:
        said = "ok"
        if act.outcome is not None:
            try:
                said = act.outcome(result) or "ok"
            except Exception:  # noqa: BLE001 - a trail line is never worth a failed action
                said = "ok"
        _audit(ctx, act, caller, body, said)
        log.info("automation_action", action=act.name, key=caller.token.id, via=caller.via)
    return result
