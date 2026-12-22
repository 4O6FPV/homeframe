"""What a connected assistant may do, and what it asks a person for (#239;
docs/AUTOMATION-API.md, "Asking for more").

An assistant (an API key, or one that signed in with OAuth) holds scopes. An
admin can change them in place (api/assistant_access.py), give one more for a
while, and take one back, all at once and without a new sign-in. And the
assistant can ask:

- **for more access** (`request_access`): the scopes it lacks, why, and for
  how long it thinks it needs them;
- **for a new rule** (`propose_rule`, the `rules` scope): a rule as the rules
  editor would save it, of the kinds that only show things;
- **for a copy of a board** (`propose_board_copy`, the `boards` scope).

Each is a request that waits for an adult in the admin. Nothing an assistant
can call approves one, changes a scope, saves a rule or makes a board: the
only ways in are an admin's own session (api/assistant_access.py). An answer
the assistant gets says it is waiting for a person.

A phone's or a TV's own layout of a board, and a tile shown twice, are board
proposals (automation/board_drafts.py), reviewed in the board editor.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from homeframe.automation import scopes as catalog
from homeframe.automation.core import ActionError, Caller, action
from homeframe.automation.scopes import ANYONE, BOARDS, RULES
from homeframe.core.logging import get_logger
from homeframe.core.ratelimit import RateLimiter
from homeframe.models.api_token import AUTOMATION_SCOPE, INTEGRATION_SCOPE
from homeframe.models.dashboard import PresenceWhen
from homeframe.models.rules import Condition, ContextRule, QuietHours, RuleAction, Scope, Trigger

log = get_logger(__name__)

COLLECTION = "assistant_requests"
#: Requests waiting from one assistant, and in all.
PER_OWNER = 5
MAX_WAITING = 100
#: Requests one assistant may make in ten minutes.
REQUESTS_PER_WINDOW = 10
_limiter = RateLimiter(max_events=REQUESTS_PER_WINDOW, window_seconds=600.0)
#: The longest an adult can give a scope for, in hours (a week). Longer is
#: "until taken back", which the admin chooses on purpose.
MAX_HOURS = 168
REASON_LENGTH = 200

KINDS = ("access", "rule", "board_copy")

#: What a proposed rule may do: show things on the house's screens. Never call
#: a Home Assistant service, never a button that would, never a widget of its
#: own, never the camera rules (their scripts and phones are the house's own).
RULE_ACTIONS = frozenset({
    "toast", "wake_screen", "switch_dashboard", "switch_page", "dismiss_overlay",
    "set_screensaver", "house_alert", "note", "morning_brief",
})
RULE_TRIGGERS = frozenset({"entity_state", "event", "time", "presence", "occupancy"})


# --- who is asking ----------------------------------------------------------------------


@dataclass(frozen=True)
class Owner:
    """An automation key or a connected assistant, as one thing to give access to."""

    kind: Literal["key", "assistant"]
    id: str
    name: str
    scopes: tuple[str, ...]
    temporary: dict[str, float]

    def live_temporary(self, now: float | None = None) -> dict[str, float]:
        at = time.time() if now is None else now
        return {s: u for s, u in self.temporary.items() if u > at}

    def holds(self) -> frozenset[str]:
        return frozenset(self.scopes) | frozenset(self.live_temporary())


def owner_of(ctx: Any, owner_id: str) -> Owner | None:
    """The key or the connected assistant `owner_id` is; None for anything
    else (Home Assistant's integration token included)."""
    if not re.fullmatch(r"[a-f0-9]{12}", owner_id or ""):
        return None
    token = ctx.api_tokens.get(owner_id)
    if token is not None:
        if token.scope != AUTOMATION_SCOPE:
            return None
        return Owner("key", token.id, token.name, tuple(token.scopes), dict(token.temporary))
    oauth = getattr(ctx, "oauth", None)
    grant = oauth.grants.get(owner_id) if oauth is not None else None
    if grant is None:
        return None
    return Owner("assistant", grant.id, grant.name, tuple(grant.scopes), dict(grant.temporary))


def set_access(
    ctx: Any,
    owner: Owner,
    *,
    scopes: list[str] | None = None,
    temporary: dict[str, float] | None = None,
    name: str | None = None,
) -> Owner:
    """Change what `owner` may do, now. Scopes are checked against the catalog
    (never Home Assistant's own), and a scope it holds for good is not also
    kept as a temporary one."""
    if scopes is not None:
        scopes = catalog.clean(scopes)
    if temporary is not None:
        catalog.clean(list(temporary))
        now = time.time()
        held = set(scopes if scopes is not None else owner.scopes)
        temporary = {s: u for s, u in temporary.items() if u > now and s not in held}
    elif scopes is not None:
        temporary = {s: u for s, u in owner.live_temporary().items() if s not in set(scopes)}
    if owner.kind == "key":
        token = ctx.api_tokens.get(owner.id)
        if token is None:
            raise LookupError(owner.id)
        update: dict[str, Any] = {}
        if name is not None:
            update["name"] = name
        if scopes is not None:
            update["scopes"] = scopes
        if temporary is not None:
            update["temporary"] = temporary
        ctx.api_tokens.save(token.model_copy(update=update))
    else:
        if ctx.oauth.grants.change(owner.id, name=name, scopes=scopes, temporary=temporary) is None:
            raise LookupError(owner.id)
    changed = owner_of(ctx, owner.id)
    if changed is None:
        raise LookupError(owner.id)
    return changed


# --- the requests -----------------------------------------------------------------------


class Requests:
    """The requests waiting for a person, one record each. A decision removes
    it: the audit trail keeps what was decided."""

    def __init__(self, ctx: Any) -> None:
        self._col = ctx.store.collection(COLLECTION, revisions=False)
        self._lock = threading.Lock()

    def list(self) -> list[dict[str, Any]]:
        records = [r for r in self._col.list_all() if r.get("kind") in KINDS]
        return sorted(records, key=lambda r: str(r.get("created_at") or ""))

    def get(self, request_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[a-f0-9]{16}", request_id or ""):
            return None
        try:
            return self._col.get(request_id)
        except Exception:  # noqa: BLE001 - not there, or unreadable: the same to a caller
            return None

    def of(self, owner_id: str) -> list[dict[str, Any]]:
        return [r for r in self.list() if r.get("owner_id") == owner_id]

    def add(self, record: dict[str, Any], *, replace_kind: bool = False) -> dict[str, Any]:
        with self._lock:
            mine = self.of(record["owner_id"])
            if replace_kind:
                for old in mine:
                    if old["kind"] == record["kind"]:
                        self._col.delete(old["id"])
                mine = [r for r in mine if r["kind"] != record["kind"]]
            if len(mine) >= PER_OWNER:
                raise ActionError(
                    f"{PER_OWNER} requests from this assistant are already waiting for a "
                    "person. Wait for an answer, or withdraw one (withdraw_request).",
                    status=409,
                )
            if len(self.list()) >= MAX_WAITING:
                raise ActionError("Too many requests are waiting; try again later.", status=409)
            self._col.put(record["id"], record)
            return record

    def remove(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            found = self.get(request_id)
            if found is not None:
                self._col.delete(request_id)
            return found

    def forget_owner(self, owner_id: str) -> None:
        """An assistant is gone: what it asked for goes with it."""
        for record in self.of(owner_id):
            self.remove(record["id"])


def requests_of(ctx: Any) -> Requests:
    held = getattr(ctx, "_assistant_requests", None)
    if held is None:
        held = Requests(ctx)
        ctx._assistant_requests = held  # noqa: SLF001
    return held


def _owner(ctx: Any, caller: Caller) -> Owner:
    if caller.token.scope == INTEGRATION_SCOPE:
        raise ActionError("Home Assistant's own connection does not ask for access.", status=403)
    owner = owner_of(ctx, caller.token.id)
    if owner is None:
        raise ActionError("This key is no longer connected.", status=403)
    return owner


def _new(ctx: Any, caller: Caller, owner: Owner, kind: str, reason: str,
         payload: dict[str, Any], *, replace_kind: bool = False) -> dict[str, Any]:
    if not _limiter.check(caller.token.id):
        raise ActionError("Too many requests from this key; wait a few minutes.", status=429)
    request = caller.request
    client = str(request.headers.get("user-agent") or "") if request is not None else ""
    record = {
        "id": secrets.token_hex(8),
        "kind": kind,
        "owner_id": owner.id,
        "owner_kind": owner.kind,
        "owner_name": owner.name,
        "via": caller.via,
        "client": client[:80],
        "reason": " ".join(reason.split())[:REASON_LENGTH],
        "created_at": datetime.now(UTC).isoformat(),
        **payload,
    }
    return requests_of(ctx).add(record, replace_kind=replace_kind)


def _waiting_view(record: dict[str, Any]) -> dict[str, Any]:
    out = {"id": record["id"], "kind": record["kind"], "reason": record.get("reason", ""),
           "asked_at": record.get("created_at"),
           "status": "waiting for an adult to approve it in the Homeframe admin"}
    for key in ("scopes", "hours", "board", "name"):
        if key in record:
            out[key] = record[key]
    if record["kind"] == "rule":
        out["rule"] = record.get("rule", {}).get("name")
    return out


_WAITS = """Nothing changes until an adult approves it in the Homeframe admin; they may say
no. Tell the person you are helping that it is waiting for them."""


# --- what it holds, and asking for more -----------------------------------------------


class NoBody(BaseModel):
    pass


@action(
    "get_my_access", scope=ANYONE, model=NoBody, title="Read this assistant's access",
    description="""What this assistant may do now: its scopes, any given for a while and
    when they end, the scopes it could ask for, and its requests still waiting for a person.
    Read it before request_access.""",
    write=False,
)
async def my_access(ctx: Any, body: NoBody, caller: Caller) -> dict[str, Any]:
    owner = _owner(ctx, caller)
    held = owner.holds()
    return {
        "scopes": [s.id for s in catalog.SCOPES if s.id in set(owner.scopes)],
        "for_a_while": [
            {"scope": s, "until": datetime.fromtimestamp(u, UTC).isoformat()}
            for s, u in sorted(owner.live_temporary().items(), key=lambda i: i[1])
        ],
        "could_ask_for": [
            {"scope": s.id, "what": s.hint} for s in catalog.SCOPES if s.id not in held
        ],
        "waiting": [_waiting_view(r) for r in requests_of(ctx).of(owner.id)],
    }


class AccessBody(BaseModel):
    scopes: list[str] = Field(min_length=1, max_length=8,
                              description="The scopes wanted (get_my_access `could_ask_for`).")
    reason: str = Field(min_length=3, max_length=REASON_LENGTH,
                        description="One sentence an adult reads: what it is for.")
    hours: int | None = Field(default=None, ge=1, le=MAX_HOURS,
                              description="How long it is needed, in hours; left out: the "
                              "adult decides. Ask for the least that will do.")


@action(
    "request_access", scope=ANYONE, model=AccessBody, title="Ask for more access",
    description=f"""Ask an adult for scopes this assistant does not have, with a reason and,
    best, how many hours it needs them. One access request at a time: a new one replaces the
    one waiting. {_WAITS}""",
    said="asked for more access", idempotent=True,
)
async def request_access(ctx: Any, body: AccessBody, caller: Caller) -> dict[str, Any]:
    owner = _owner(ctx, caller)
    try:
        wanted = catalog.clean(body.scopes)
    except ValueError as exc:
        raise ActionError(
            f"{exc}. The scopes: {', '.join(s.id for s in catalog.SCOPES)}."
        ) from exc
    missing = [s for s in wanted if s not in owner.holds()]
    if not missing:
        return {"ok": True, "status": "This assistant already has all of those.", "request": None}
    payload: dict[str, Any] = {"scopes": missing}
    if body.hours is not None:
        payload["hours"] = body.hours
    record = _new(ctx, caller, owner, "access", body.reason, payload, replace_kind=True)
    return {"ok": True, "request": _waiting_view(record)}


class WithdrawBody(BaseModel):
    request: str = Field(min_length=1, max_length=32,
                         description="The request's id (get_my_access `waiting`).")


@action(
    "withdraw_request", scope=ANYONE, model=WithdrawBody, title="Withdraw a request",
    description="""Take back one of this assistant's requests still waiting for a person:
    access, a rule or a board copy.""",
    said="withdrew a request", idempotent=True,
)
async def withdraw(ctx: Any, body: WithdrawBody, caller: Caller) -> dict[str, Any]:
    owner = _owner(ctx, caller)
    store = requests_of(ctx)
    found = store.get(body.request.strip())
    if found is None or found.get("owner_id") != owner.id:
        return {"ok": True, "withdrawn": False}
    store.remove(found["id"])
    return {"ok": True, "withdrawn": True}


# --- proposals beyond a board's tiles -----------------------------------------------


def rule_refusal(rule: ContextRule) -> str | None:
    """Why an assistant may not propose `rule`, or None."""
    if rule.trigger.type not in RULE_TRIGGERS or rule.camera is not None:
        return "Camera rules are made by a person in the admin."
    if rule.action.type not in RULE_ACTIONS:
        return (f"A proposed rule may only show things: {', '.join(sorted(RULE_ACTIONS))}. "
                f"Not {rule.action.type}.")
    if rule.action.service or rule.action.service_data or rule.action.widget:
        return "A proposed rule cannot call a service or carry a widget."
    return None


def presence_conditions(when: PresenceWhen | None) -> list[Condition]:
    """A board's "who is home" selectors (`PresenceWhen`, #75) as the rule's
    own conditions, so a proposal says it the way a board's audience table does
    and the rules engine needs nothing new: each person in `persons_home` must
    be home, each in `persons_away` must not be. What a rule has no viewer or
    network for (`viewer`, `viewer_home`, `network`) and what needs the whole
    household counted (`household`) is refused in words."""
    if when is None:
        return []
    if when.viewer is not None or when.viewer_home is not None or when.network is not None:
        raise ActionError(
            "A rule has no viewer or network side: name the people who must be home or away.",
        )
    if when.household is not None:
        raise ActionError(
            "Name the people who must be home or away (persons_home, persons_away); a rule "
            "cannot count the whole household.",
        )
    if when.is_empty:
        return []
    out = [Condition(type="entity_state", entity_id=p, state="home") for p in when.persons_home]
    out += [Condition(type="entity_state", entity_id=p, state_not="home")
            for p in when.persons_away]
    return out


class RuleBody(BaseModel):
    name: str = Field(min_length=1, max_length=128, description="The rule's name.")
    trigger: Trigger = Field(description="When it fires: entity_state, event, time, presence "
                             "or occupancy.")
    conditions: list[Condition] = Field(default_factory=list, max_length=16)
    presence: PresenceWhen | None = Field(
        default=None,
        description="Only while these people are home (persons_home) or away (persons_away), "
        "as a board's presence rules say it: person entities (person.name). Added to the "
        "conditions; a person reviews it.")
    action: RuleAction = Field(description="What it does: " + ", ".join(sorted(RULE_ACTIONS)))
    scope: Scope = Field(default_factory=Scope, description="Which screens: global, room, "
                         "occupied-room or panel.")
    quiet_hours: QuietHours | None = None
    cooldown: float = Field(default=5.0, ge=0, le=86400)
    reason: str = Field(min_length=3, max_length=REASON_LENGTH,
                        description="One sentence an adult reads: why this rule.")


def _rule_of(body: RuleBody | dict[str, Any], rule_id: str) -> ContextRule:
    record = body.model_dump(mode="json", by_alias=True) if isinstance(body, BaseModel) else body
    presence = record.pop("presence", None) if isinstance(record, dict) else None
    record = {k: v for k, v in record.items() if k != "reason"}
    if presence is not None:
        # Stored as plain conditions: the review and the rules editor read the
        # same rule, whoever wrote it.
        try:
            gate = PresenceWhen.model_validate(presence)
        except ValidationError as exc:
            raise ActionError(str(exc.errors()[0].get("msg", "not valid"))) from exc
        extra = [c.model_dump(mode="json") for c in presence_conditions(gate)]
        record = {**record, "conditions": [*(record.get("conditions") or []), *extra]}
    try:
        return ContextRule.model_validate({**record, "id": rule_id})
    except ValidationError as exc:
        raise ActionError(str(exc.errors()[0].get("msg", "not valid"))) from exc


@action(
    "propose_rule", scope=RULES, model=RuleBody, title="Propose a rule",
    description=f"""Propose a new rule for the house's screens: when something happens
    (an entity's state, an event, a time, someone home, a room in use), show a message or an
    alert, leave a note, wake the screens or switch a board. Rules that call services,
    buttons and camera rules are made by a person. {_WAITS}""",
    said="proposed a rule", target=lambda b: b.name,
)
async def propose_rule(ctx: Any, body: RuleBody, caller: Caller) -> dict[str, Any]:
    owner = _owner(ctx, caller)
    rule = _rule_of(body, "proposed")
    refusal = rule_refusal(rule)
    if refusal:
        raise ActionError(refusal, status=403)
    if rule.action.type == "switch_dashboard" and not (
        ctx.dashboards.get_draft(rule.action.dashboard_id or "")
    ):
        raise ActionError("There is no board with that id (get_boards).", status=404)
    record = rule.to_record()
    record.pop("id", None)
    made = _new(ctx, caller, owner, "rule", body.reason, {"rule": record})
    return {"ok": True, "request": _waiting_view(made)}


class CopyBody(BaseModel):
    board: str = Field(min_length=1, max_length=128, description="The board's id or name.")
    name: str = Field(default="", max_length=128,
                      description="The copy's name; empty: the board's, with (copy).")
    reason: str = Field(min_length=3, max_length=REASON_LENGTH,
                        description="One sentence an adult reads: what the copy is for.")


@action(
    "propose_board_copy", scope=BOARDS, model=CopyBody, title="Propose a copy of a board",
    description=f"""Propose a copy of a board: a variant to try, or one for another screen.
    The copy is not published and no screen shows it until a person does. Then propose
    changes to the copy's tiles as to any board. {_WAITS}""",
    said="proposed a copy of a board", target=lambda b: b.board,
)
async def propose_copy(ctx: Any, body: CopyBody, caller: Caller) -> dict[str, Any]:
    from homeframe.automation.boards import find_board

    owner = _owner(ctx, caller)
    board = find_board(ctx, body.board)
    payload = {"board": board.id, "board_name": board.name, "name": " ".join(body.name.split())}
    made = _new(ctx, caller, owner, "board_copy", body.reason, payload)
    return {"ok": True, "request": _waiting_view(made)}


# --- an adult's decision (api/assistant_access.py) -------------------------------------


class Refused(Exception):
    """A decision that cannot be carried out, in words for the admin."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def grant_scopes(ctx: Any, owner: Owner, wanted: list[str], hours: int | None) -> Owner:
    """Give `owner` the scopes `wanted`: for `hours`, or until taken back."""
    if hours is None:
        return set_access(ctx, owner, scopes=[*owner.scopes, *wanted])
    until = time.time() + hours * 3600
    temporary = owner.live_temporary()
    for scope in wanted:
        if scope not in owner.scopes:
            temporary[scope] = max(temporary.get(scope, 0.0), until)
    return set_access(ctx, owner, temporary=temporary)


def take_back(ctx: Any, owner: Owner, scope: str) -> Owner:
    """`owner` stops holding `scope`, for good or for a while: now."""
    temporary = {s: u for s, u in owner.live_temporary().items() if s != scope}
    return set_access(
        ctx, owner, scopes=[s for s in owner.scopes if s != scope], temporary=temporary
    )


def _free_rule_id(ctx: Any, name: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "rule"
    if not stem[0].isalnum():
        stem = "rule-" + stem
    for n in range(1, 100):
        candidate = stem if n == 1 else f"{stem}-{n}"
        if ctx.rules.get(candidate) is None:
            return candidate
    return f"{stem}-{secrets.token_hex(3)}"


async def approve(
    ctx: Any, record: dict[str, Any], *, scopes: list[str] | None = None,
    hours: int | None = None,
) -> dict[str, Any]:
    """Carry out what a request asked for, as the admin approved it: the
    scopes asked or fewer, never more. Returns what was done, for the trail."""
    owner = owner_of(ctx, str(record.get("owner_id") or ""))
    if owner is None:
        raise Refused("That assistant is no longer connected.", status=404)
    kind = record["kind"]
    if kind == "access":
        asked = list(record.get("scopes") or [])
        chosen = asked if scopes is None else [s for s in asked if s in set(scopes)]
        if scopes is not None and set(scopes) - set(asked):
            raise Refused("Only what the assistant asked for can be approved here.")
        if not chosen:
            raise Refused("Tick at least one, or turn the request down.")
        try:
            catalog.clean(chosen)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        grant_scopes(ctx, owner, chosen, hours)
        return {"name": owner.name, "scopes": chosen, "hours": hours}
    if kind == "rule":
        from fastapi import HTTPException

        from homeframe.api.dashboards import require_window_board

        rule = _rule_of(dict(record.get("rule") or {}),
                        _free_rule_id(ctx, str(record.get("rule", {}).get("name") or "rule")))
        refusal = rule_refusal(rule)
        if refusal:
            raise Refused(refusal, status=403)
        if rule.action.type == "switch_dashboard":
            try:
                require_window_board(ctx, rule.action.dashboard_id)
            except HTTPException as exc:
                raise Refused(str(exc.detail)) from exc
        ctx.rules.save(rule)
        await ctx.reload_rules()
        return {"name": owner.name, "rule": rule.id, "rule_name": rule.name}
    if kind == "board_copy":
        from homeframe.api.arrange import copy_board

        board = ctx.dashboards.get_draft(str(record.get("board") or ""))
        if board is None:
            raise Refused("That board is gone.", status=404)
        try:
            made = copy_board(ctx, board, record.get("name") or None)
        except Exception as exc:  # noqa: BLE001 - "too many copies" and the like, in words
            raise Refused(str(getattr(exc, "detail", exc)), status=409) from exc
        return {"name": owner.name, "board": made.id, "board_name": made.name}
    raise Refused("Not a request Homeframe knows.", status=404)


def view(ctx: Any, record: dict[str, Any]) -> dict[str, Any]:
    """A request as the admin sees it: never a token, never a raw id on its own."""
    out: dict[str, Any] = {
        "id": record["id"],
        "kind": record["kind"],
        "owner_id": record.get("owner_id"),
        "owner_kind": record.get("owner_kind"),
        "name": record.get("owner_name", ""),
        "via": record.get("via", ""),
        "reason": record.get("reason", ""),
        "created_at": record.get("created_at"),
    }
    owner = owner_of(ctx, str(record.get("owner_id") or ""))
    if owner is not None:
        out["name"] = owner.name
        out["holds"] = sorted(owner.holds())
    if record["kind"] == "access":
        out["scopes"] = list(record.get("scopes") or [])
        out["hours"] = record.get("hours")
    elif record["kind"] == "rule":
        rule = dict(record.get("rule") or {})
        out["rule"] = rule
        names: dict[str, str] = {}
        action_part = rule.get("action") or {}
        board = ctx.dashboards.get_draft(str(action_part.get("dashboard_id") or "")) \
            if action_part.get("dashboard_id") else None
        if board is not None:
            names["board"] = board.name
        scope = rule.get("scope") or {}
        if scope.get("room_id"):
            room = next((r for r in ctx.panels.list_rooms() if r.id == scope["room_id"]), None)
            if room is not None:
                names["room"] = room.name
        if scope.get("panel_id"):
            panel = ctx.panels.get(scope["panel_id"])
            if panel is not None:
                names["panel"] = panel.name
        # Who the conditions name, as the household calls them (never an id).
        wanted = {c.get("entity_id") for c in rule.get("conditions") or []
                  if str(c.get("entity_id") or "").startswith("person.")}
        if wanted:
            try:
                from homeframe.messages import world

                friendly = dict(world.household(ctx))
            except Exception:  # noqa: BLE001 - no registry yet: the records' own names
                friendly = {}
            people = {
                p.entity_id: p.display_name or friendly.get(p.entity_id)
                or p.entity_id.split(".", 1)[-1].replace("_", " ").title()
                for p in ctx.people.list() if p.entity_id in wanted
            }
            if people:
                names["people"] = people
        out["names"] = names
    elif record["kind"] == "board_copy":
        board = ctx.dashboards.get_draft(str(record.get("board") or ""))
        out["board_name"] = board.name if board is not None else record.get("board_name", "")
        out["copy_name"] = record.get("name") or ""
    return out
