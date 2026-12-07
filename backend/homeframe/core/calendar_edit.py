"""Adding, changing and deleting calendar events from a screen — through Home Assistant only.

The screens read calendars through `calendar.get_events`; writing goes back the
same way it would from Home Assistant's own calendar page:

- a new event is the `calendar.create_event` service;
- a change or a delete is the websocket's `calendar/event/update` and
  `calendar/event/delete`, which take the event's `uid` (and its
  `recurrence_id`, for one occurrence of a repeating event). Those have no
  service.

Two gates, both judged here so the read and the writes agree:

- **What the calendar can do.** A calendar entity says so in its
  `supported_features` bits (`CalendarEntityFeature`): a holiday or sports
  feed is read-only and offers nothing, a local or CalDAV calendar may take all
  three. Nothing is offered that the calendar would refuse.
- **Who is asking.** A signed-in person (a phone) is unscoped, the way their
  socket is for every other control. A wall's device token is worth its own
  boards (security-1): it may change a calendar only when that calendar is on a
  board it is showing *and* that board says walls may (`Dashboard.calendar_edits`,
  off unless turned on). The chrome's every-calendar read is for showing, never
  for writing.

Repeating events (#129). A new repeating event is the websocket's
`calendar/event/create` with an `rrule` (the service takes no rule), checked
first by core/calendar_repeat.py. A change or a delete of one occurrence
passes its `recurrence_id` alone ("this event"); with `recurrence_range`
THISANDFUTURE it is that occurrence and every later one ("this and
following"), which Home Assistant's local calendar and Google both do. A
delete with no `recurrence_id` is the whole series ("all events"). There is
no "change all events": an update replaces the event, and the series' first
start is not something a screen holding one occurrence knows.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeframe.auth.users import User
from homeframe.core import calendar_repeat
from homeframe.models.dashboard import ENTITY_ID_RE, Dashboard, collect_entity_ids

# `homeassistant.components.calendar.CalendarEntityFeature`.
CREATE_EVENT = 1
DELETE_EVENT = 2
UPDATE_EVENT = 4

VERBS = {"create": CREATE_EVENT, "update": UPDATE_EVENT, "delete": DELETE_EVENT}

# Longer than any plan a wall is for; a stray year-long block is a slip.
MAX_SPAN = timedelta(days=366)


class EventInvalid(ValueError):
    """The event as sent cannot be an event (bad times, end before start)."""


def supported(state: dict[str, Any] | None) -> set[str]:
    """The verbs a calendar's `supported_features` allows."""
    try:
        bits = int(((state or {}).get("attributes") or {}).get("supported_features") or 0)
    except (TypeError, ValueError):
        bits = 0
    return {verb for verb, bit in VERBS.items() if bits & bit}


def board_calendars(dashboard: Dashboard | None) -> set[str]:
    """The calendars a board names: its tiles' and resting screen's, and a
    window's own `calendars` (a bare list there, which the generic collector
    does not read as entities)."""
    if dashboard is None:
        return set()
    found = {e for e in collect_entity_ids(dashboard) if e.startswith("calendar.")}
    for page in dashboard.pages:
        for widget in page.widgets:
            if widget.type != "window":
                continue
            value = (widget.config or {}).get("calendars")
            if isinstance(value, dict):
                value = value.get("entities") or ([value["entity"]] if value.get("entity") else [])
            for entity_id in value if isinstance(value, list) else []:
                if isinstance(entity_id, str) and entity_id.startswith("calendar.") \
                        and ENTITY_ID_RE.match(entity_id):
                    found.add(entity_id)
    return found


def panel_calendars(ctx: Any, panel: Any) -> set[str]:
    """Calendars a wall may change: on a board it is showing that lets walls edit.

    The same boards `entity_scope` reads — the one presence chooses for the
    panel and the one it reports showing now.
    """
    boards = {
        ctx.presence.choose_for_panel(panel).entry_id,
        ctx.presence.currently_shown().get(panel.id),
    }
    found: set[str] = set()
    for board_id in boards:
        if not board_id:
            continue
        dashboard = ctx.dashboards.get_published(board_id)
        if dashboard is not None and dashboard.calendar_edits:
            found |= board_calendars(dashboard)
    return found


def allowed(ctx: Any, principal: Any, entity_id: str, *, scope: set[str] | None = None) -> bool:
    """Whether this caller may change this calendar at all (features aside).

    A signed-in user is anyone with an account on the house; a panel is its
    boards. `scope` lets a caller judging many calendars resolve the boards once.
    """
    if isinstance(principal, User):
        return True
    if scope is None:
        scope = panel_calendars(ctx, principal)
    return entity_id in scope


def rights(ctx: Any, principal: Any, entity_ids: list[str]) -> dict[str, list[str]]:
    """What the caller may do to each calendar: `{entity_id: ["create", ...]}`,
    only those with something. What the calendar sheet offers is exactly this."""
    scope = None if isinstance(principal, User) else panel_calendars(ctx, principal)
    out: dict[str, list[str]] = {}
    for entity_id in entity_ids:
        if not allowed(ctx, principal, entity_id, scope=scope):
            continue
        verbs = supported(ctx.states.get(entity_id))
        if verbs:
            out[entity_id] = sorted(verbs)
    return out


def timespan(all_day: bool, start: str, end: str) -> tuple[str, str]:
    """The event's start and end as Home Assistant takes them.

    All day: two dates, the end exclusive (a one-day event ends the next day),
    as HA stores them. Timed: two datetimes that say their offset — a bare
    time would be read in the HA host's zone, which need not be the screen's.
    """
    try:
        if all_day:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
        else:
            first = datetime.fromisoformat(start.replace("Z", "+00:00"))
            last = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EventInvalid(f"Not a {'date' if all_day else 'time'}: {exc}") from None
    if not all_day and (first.tzinfo is None or last.tzinfo is None):
        raise EventInvalid("Times need their UTC offset")
    if last <= first:
        raise EventInvalid("The event must end after it starts")
    if last - first > MAX_SPAN:
        raise EventInvalid("An event can be a year long at most")
    return first.isoformat(), last.isoformat()


def _rule(rrule: str | None, all_day: bool) -> str | None:
    if not rrule:
        return None
    try:
        return calendar_repeat.clean_rule(rrule, all_day=all_day)
    except calendar_repeat.RuleInvalid as exc:
        raise EventInvalid(str(exc)) from None


def _range(recurrence_id: str | None, recurrence_range: str | None) -> str | None:
    if not recurrence_range:
        return None
    if recurrence_range != calendar_repeat.THIS_AND_FUTURE:
        raise EventInvalid("A change is to this event, or this and the following ones")
    if not recurrence_id:
        raise EventInvalid("Only an event that repeats has following ones")
    return recurrence_range


def create_command(
    *, entity_id: str, summary: str, all_day: bool, start: str, end: str, rrule: str,
    description: str = "", location: str = "",
) -> dict[str, Any]:
    """`calendar/event/create`'s fields: a new event that repeats."""
    first, last = timespan(all_day, start, end)
    event: dict[str, Any] = {"summary": summary.strip(), "dtstart": first, "dtend": last,
                             "rrule": _rule(rrule, all_day)}
    if description.strip():
        event["description"] = description.strip()
    if location.strip():
        event["location"] = location.strip()
    return {"entity_id": entity_id, "event": event}


def create_data(
    *, summary: str, all_day: bool, start: str, end: str,
    description: str = "", location: str = "",
) -> dict[str, Any]:
    """`calendar.create_event`'s service data."""
    first, last = timespan(all_day, start, end)
    data: dict[str, Any] = {"summary": summary.strip()}
    if all_day:
        data["start_date"], data["end_date"] = first, last
    else:
        data["start_date_time"], data["end_date_time"] = first, last
    # Left out when empty: the service has no use for an empty location.
    if description.strip():
        data["description"] = description.strip()
    if location.strip():
        data["location"] = location.strip()
    return data


def update_payload(
    *, entity_id: str, uid: str, recurrence_id: str | None, summary: str, all_day: bool,
    start: str, end: str, description: str = "", location: str = "",
    rrule: str | None = None, recurrence_range: str | None = None,
) -> dict[str, Any]:
    """`calendar/event/update`'s fields. The description and location are
    always sent, empty included: an update replaces the event, and a cleared
    field is meant to clear.

    A rule goes with a single event (it starts repeating) or with "this and
    following" (the rest of the series repeats another way); one occurrence
    on its own cannot repeat. No rule leaves the series' rule as it is."""
    first, last = timespan(all_day, start, end)
    span = _range(recurrence_id, recurrence_range)
    rule = _rule(rrule, all_day)
    if rule and recurrence_id and not span:
        raise EventInvalid(
            "One occurrence cannot repeat on its own: change this and the following ones"
        )
    payload: dict[str, Any] = {
        "entity_id": entity_id,
        "uid": uid,
        "event": {
            "summary": summary.strip(),
            "dtstart": first,
            "dtend": last,
            "description": description.strip(),
            "location": location.strip(),
        },
    }
    if rule:
        payload["event"]["rrule"] = rule
    if recurrence_id:
        payload["recurrence_id"] = recurrence_id
    if span:
        payload["recurrence_range"] = span
    return payload


def delete_payload(
    *, entity_id: str, uid: str, recurrence_id: str | None, recurrence_range: str | None = None,
) -> dict[str, Any]:
    """`calendar/event/delete`'s fields: this occurrence (its `recurrence_id`),
    this and the following ones (with THISANDFUTURE), or, with no
    `recurrence_id`, the event and every repeat of it."""
    payload: dict[str, Any] = {"entity_id": entity_id, "uid": uid}
    span = _range(recurrence_id, recurrence_range)
    if recurrence_id:
        payload["recurrence_id"] = recurrence_id
    if span:
        payload["recurrence_range"] = span
    return payload


def from_rest(event: dict[str, Any]) -> dict[str, Any]:
    """An event from HA's REST calendar read, in `calendar.get_events`' shape.

    The service's events carry no `uid`, so a calendar that can be edited is
    read through `/api/calendars/<entity_id>` instead, whose events do. Its
    start and end are `{"dateTime": …}` or `{"date": …}`; flattened to the
    strings the rest of the screens already read.
    """

    def when(value: Any) -> Any:
        if isinstance(value, dict):
            return value.get("dateTime") or value.get("date")
        return value

    out: dict[str, Any] = {"start": when(event.get("start")), "end": when(event.get("end"))}
    for key in ("summary", "description", "location", "uid", "recurrence_id", "rrule"):
        if event.get(key) not in (None, ""):
            out[key] = event[key]
    return out
