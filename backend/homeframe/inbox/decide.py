"""Approving, editing and rejecting the inbox's proposals.

Nothing the reader proposed is written until a person approves it. An approval
goes through the same doors a tap on a wall does, as that person: an event is
`calendar.create_event` (or `calendar/event/create` when it repeats, which the
service cannot say) and a list item `todo.add_item`, through the service
funnel (ha/service.py), so their permissions profile decides as it does
everywhere; a meal is Mealie's meal plan, as the wall's planner adds one.

**Who may decide what.** In the admin, an admin. On someone's own phone
(panels/quick.py): a list item if their profile may use lists, a meal unless
they are a guest, an event only if they are an adult whose profile may use the
calendar. A Kid shares into the inbox; an adult approves the calendar.

Each decision is written twice: on the item (`history`, which the admin shows)
and in the audit trail (Settings → Activity). An approval that is under way is
marked first, so a second tap (or the phone and the admin at once) writes it
once.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date
from http import HTTPStatus
from typing import Any

from homeframe.core.errors import Invalid, ServiceError
from homeframe.core.logging import get_logger
from homeframe.panels.inbox import inbox_of

log = get_logger(__name__)

EDITABLE = {
    "event": ("title", "all_day", "start", "end", "location", "calendar", "rrule", "notes"),
    "todo": ("title", "list", "due"),
    "meal": ("title", "date", "slot"),
}
WRITES = {"event": "calendar", "todo": "todo", "meal": "meal"}
TODO_ID = re.compile(r"^todo\.[a-z0-9_]{1,128}$")
CALENDAR_ID = re.compile(r"^calendar\.[a-z0-9_]{1,128}$")
RRULE = re.compile(r"^FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)(;[A-Z]+=[A-Z0-9,]+){0,4}$")
#: An approval stuck "writing" this long (a crash mid-write) may be tried again.
STUCK_S = 120


class Refused(ServiceError):
    """This person may not decide this proposal (403), said in words."""

    status = HTTPStatus.FORBIDDEN


@dataclass(frozen=True)
class Decider:
    """Who is deciding: their service caller, their name, what they may do."""

    caller: str  # "user:<id>" or "panel:<id>"
    name: str
    #: The domains they may write: "calendar", "todo", "meal".
    may: frozenset[str] = field(default_factory=lambda: frozenset(WRITES.values()))
    #: Only items they shared (a phone that may not see the whole inbox).
    only_by: str | None = None

    def refusal(self, kind: str) -> str | None:
        if WRITES[kind] in self.may:
            return None
        return {
            "event": "Your profile does not add to calendars. Ask an adult to approve it.",
            "todo": "Your profile does not add to lists.",
            "meal": "Your profile does not plan meals.",
        }[kind]


def admin_decider(user: Any) -> Decider:
    return Decider(caller=f"user:{user.id}", name=getattr(user, "name", "") or user.id)


def phone_decider(ctx: Any, panel: Any, account: Any) -> Decider:
    """What someone's own app may decide (module docstring)."""
    from homeframe.chores.household import is_adult
    from homeframe.panels import quick

    policies = quick._policies(ctx, panel)  # noqa: SLF001
    may: set[str] = set()
    if not quick._ended(policies):  # noqa: SLF001
        if quick.may(policies, "todo"):
            may.add("todo")
        if "guest" not in quick._profiles(policies):  # noqa: SLF001
            may.add("meal")
        if is_adult(ctx, account) and quick.may(policies, "calendar"):
            may.add("calendar")
    sees_all = "calendar" in may
    return Decider(caller=quick.caller(panel), name=account.name, may=frozenset(may),
                   only_by=None if sees_all else f"user:{account.id}")


def wall_decider(ctx: Any, user: Any) -> Decider:
    """An adult who typed their PIN at a wall (api/inbox_wall.py): what their
    own profile lets them add, as on their phone, and the whole inbox."""
    from homeframe.panels import quick

    who = f"user:{user.id}"
    permissions = getattr(ctx, "permissions", None)
    try:
        policies = list(permissions.policies_for(who)) if permissions is not None else []
    except Exception:  # noqa: BLE001 - a profile that cannot be read restricts nothing new
        log.exception("inbox_wall_policies_failed", user=user.id)
        policies = []
    may: set[str] = set()
    if not quick._ended(policies):  # noqa: SLF001
        if quick.may(policies, "todo"):
            may.add("todo")
        if "guest" not in quick._profiles(policies):  # noqa: SLF001
            may.add("meal")
        if quick.may(policies, "calendar"):
            may.add("calendar")
    return Decider(caller=who, name=getattr(user, "name", "") or user.id, may=frozenset(may))


def _find(record: dict[str, Any], proposal_id: str) -> dict[str, Any]:
    for proposal in record.get("proposals") or []:
        if proposal.get("id") == proposal_id:
            return proposal
    raise Invalid("That proposal is no longer there.")


def _local(value: Any) -> str:
    """An edited time without its offset ("2026-03-12T18:30", what a form has)
    is the house's wall-clock time: given the house's offset on that day."""
    from datetime import datetime

    from homeframe.inbox.household import zone_info, zone_name

    text = str(value or "")
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if moment.tzinfo is None:
        return moment.replace(tzinfo=zone_info(zone_name())).isoformat()
    return text


def _edited(proposal: dict[str, Any], edits: dict[str, Any]) -> dict[str, Any]:
    """The proposal with a person's edits, each checked."""
    from homeframe.core import calendar_edit
    from homeframe.mealie.mealplan import SLOTS

    kind = proposal["kind"]
    out = dict(proposal)
    for key in EDITABLE[kind]:
        if key in edits and edits[key] is not None:
            out[key] = edits[key]
    out["title"] = " ".join(str(out.get("title") or "").split())[:200]
    if not out["title"]:
        raise Invalid("Give it a title.")
    if kind == "event":
        out["all_day"] = bool(out.get("all_day"))
        if not out["all_day"]:
            out["start"], out["end"] = _local(out.get("start")), _local(out.get("end"))
        try:
            calendar_edit.timespan(out["all_day"], str(out.get("start") or ""),
                                   str(out.get("end") or ""))
        except calendar_edit.EventInvalid as exc:
            raise Invalid(str(exc)) from None
        if not CALENDAR_ID.match(str(out.get("calendar") or "")):
            raise Invalid("Choose a calendar that takes new events.")
        rrule = str(out.get("rrule") or "").upper().strip()
        if rrule and not RRULE.match(rrule):
            raise Invalid("That repeat is not one Homeframe can add.")
        out["rrule"] = rrule
        if not rrule:
            out["repeat"] = ""
        out["location"] = str(out.get("location") or "")[:255]
    elif kind == "todo":
        if not TODO_ID.match(str(out.get("list") or "")):
            raise Invalid("Choose a list.")
        due = str(out.get("due") or "")
        if due:
            try:
                date.fromisoformat(due)
            except ValueError:
                raise Invalid("That due date is not a date.") from None
    else:
        try:
            date.fromisoformat(str(out.get("date") or ""))
        except ValueError:
            raise Invalid("That is not a date.") from None
        if out.get("slot") not in SLOTS:
            raise Invalid("Choose breakfast, lunch, dinner or a side.")
    return out


#: `TodoListEntityFeature.SET_DUE_DATE_ON_ITEM`: a list that takes a due date.
TODO_DUE_DATE = 16


async def _takes_due_dates(ctx: Any, entity_id: str) -> bool:
    """Whether the list keeps due dates: the shopping list does not, and Home
    Assistant refuses the whole item when it is sent one anyway."""
    from homeframe.panels import quick

    state = await quick._state(ctx, entity_id)  # noqa: SLF001
    try:
        features = int(((state or {}).get("attributes") or {}).get("supported_features") or 0)
    except (TypeError, ValueError):
        return False
    return bool(features & TODO_DUE_DATE)


async def _write(ctx: Any, proposal: dict[str, Any], who: Decider) -> str:
    """Add it to the house; the entity (or day/slot) it went to."""
    from homeframe.core import calendar_edit
    from homeframe.ha.service import NotPermitted, ServiceCallError

    kind = proposal["kind"]
    try:
        if kind == "meal":
            from homeframe.mealie.client import MealieError

            config = getattr(ctx, "mealie_config", None)
            if config is None or not getattr(config, "is_configured", False):
                raise Invalid("Meal planning is not set up (Mealie, under Connections).")
            try:
                await ctx.mealie.add_mealplan(proposal["date"], proposal["slot"],
                                              title=proposal["title"])
            except MealieError as exc:
                raise RuntimeError(str(exc) or "Mealie did not answer") from None
            return f"{proposal['date']}/{proposal['slot']}"
        if kind == "todo":
            data: dict[str, Any] = {"item": proposal["title"]}
            if proposal.get("due") and await _takes_due_dates(ctx, proposal["list"]):
                data["due_date"] = proposal["due"]
            result = await ctx.services.call(
                "todo", "add_item", target={"entity_id": proposal["list"]},
                service_data=data, caller=who.caller)
            target = proposal["list"]
        elif proposal.get("rrule"):
            first, last = calendar_edit.timespan(proposal["all_day"], proposal["start"],
                                                 proposal["end"])
            event = {"summary": proposal["title"], "dtstart": first, "dtend": last,
                     "rrule": proposal["rrule"]}
            for key in ("location", "notes"):
                if proposal.get(key):
                    event["description" if key == "notes" else key] = proposal[key]
            result = await ctx.services.command(
                "calendar/event/create", caller=who.caller,
                entity_id=proposal["calendar"], event=event)
            target = proposal["calendar"]
        else:
            data = calendar_edit.create_data(
                summary=proposal["title"], all_day=proposal["all_day"],
                start=proposal["start"], end=proposal["end"],
                description=str(proposal.get("notes") or ""),
                location=str(proposal.get("location") or ""))
            result = await ctx.services.call(
                "calendar", "create_event", target={"entity_id": proposal["calendar"]},
                service_data=data, caller=who.caller)
            target = proposal["calendar"]
    except NotPermitted as exc:
        raise Refused(exc.message) from None
    except ServiceCallError as exc:
        raise RuntimeError(exc.message) from None
    except calendar_edit.EventInvalid as exc:
        raise Invalid(str(exc)) from None
    if not result.ok:
        raise RuntimeError(result.error or "Home Assistant did not add it.")
    return target


def _settle(record: dict[str, Any]) -> None:
    """An item whose every proposal is decided is done."""
    proposals = record.get("proposals") or []
    if (proposals and record.get("status") == "pending"
            and all(p.get("status") in ("approved", "rejected") for p in proposals)):
        record["status"] = "done"


def _note(record: dict[str, Any], who: Decider, what: str, proposal: dict[str, Any],
          **extra: Any) -> None:
    record.setdefault("history", []).append({
        "at": time.time(), "by": who.name, "caller": who.caller, "what": what,
        "proposal": proposal.get("id"), "kind": proposal.get("kind"),
        "title": proposal.get("title"), **extra,
    })


def _visible(record: dict[str, Any], who: Decider) -> None:
    if who.only_by is not None and record.get("by") != who.only_by:
        raise Invalid("That proposal is no longer there.")


async def approve(ctx: Any, item_id: str, proposal_id: str, who: Decider,
                  edits: dict[str, Any] | None = None, request: Any = None) -> dict[str, Any]:
    """Approve (with edits): written to the house, then marked. Returns the item."""
    store = inbox_of(ctx)
    claimed: dict[str, Any] = {}

    def claim(record: dict[str, Any]) -> None:
        _visible(record, who)
        proposal = _find(record, proposal_id)
        if proposal["status"] == "approved":
            return
        if proposal["status"] == "writing" and time.time() - proposal.get("since", 0) < STUCK_S:
            raise Invalid("That one is being added now.")
        if proposal["status"] == "rejected" and not edits:
            raise Invalid("That one was rejected. Edit it to add it after all.")
        refusal = who.refusal(proposal["kind"])
        if refusal:
            raise Refused(refusal)
        final = _edited(proposal, edits or {})
        changed = sorted(k for k in EDITABLE[proposal["kind"]]
                         if final.get(k) != proposal.get(k))
        proposal.update({"status": "writing", "since": time.time(), "error": ""})
        claimed.update(final=final, changed=changed)

    store.update(item_id, claim)
    if not claimed:
        return store.get(item_id)  # already approved: nothing written twice
    final, changed = claimed["final"], claimed["changed"]
    try:
        target = await _write(ctx, final, who)
    except Exception as exc:
        words = getattr(exc, "message", None) or str(exc) or "It could not be added."

        def failed(record: dict[str, Any]) -> None:
            proposal = _find(record, proposal_id)
            proposal.update({"status": "proposed", "error": words[:300]})
            proposal.pop("since", None)
            _note(record, who, "failed", proposal, error=words[:300])

        store.update(item_id, failed)
        ctx.audit.record(actor=who.caller, action="inbox.approve", target=item_id,
                         detail={"proposal": proposal_id, "kind": final["kind"]},
                         outcome="failed", request=request)
        raise

    def done(record: dict[str, Any]) -> None:
        proposal = _find(record, proposal_id)
        proposal.clear()
        proposal.update({**final, "status": "approved", "decided_by": who.name,
                         "decided_at": time.time(), "target": target, "edited": changed,
                         "error": ""})
        proposal.pop("since", None)
        _note(record, who, "edited and approved" if changed else "approved", proposal,
              target=target)
        _settle(record)

    record = store.update(item_id, done)
    ctx.audit.record(actor=who.caller, action="inbox.approve", target=item_id,
                     detail={"proposal": proposal_id, "kind": final["kind"], "to": target,
                             "edited": changed}, request=request)
    log.info("inbox_approved", item=item_id, proposal=proposal_id, kind=final["kind"],
             caller=who.caller)
    return record


def reject(ctx: Any, item_id: str, proposal_id: str, who: Decider,
           request: Any = None) -> dict[str, Any]:
    """Reject: nothing is written; it stays on the item, marked. Anyone who sees
    the proposal may reject it (a Kid may say no to what their own flyer said)."""
    def change(record: dict[str, Any]) -> None:
        _visible(record, who)
        proposal = _find(record, proposal_id)
        if proposal["status"] == "approved":
            raise Invalid("That one was already added. Remove it from the calendar or list.")
        if proposal["status"] == "writing":
            raise Invalid("That one is being added now.")
        proposal.update({"status": "rejected", "decided_by": who.name,
                         "decided_at": time.time(), "error": ""})
        _note(record, who, "rejected", proposal)
        _settle(record)

    record = inbox_of(ctx).update(item_id, change)
    ctx.audit.record(actor=who.caller, action="inbox.reject", target=item_id,
                     detail={"proposal": proposal_id}, request=request)
    return record
