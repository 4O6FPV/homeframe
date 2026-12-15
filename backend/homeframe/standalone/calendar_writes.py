"""Adding, changing and deleting events in a Google or Microsoft calendar (#239).

A calendar read through a signed-in account (standalone/accounts.py) can be
written when the household allowed it twice: the account was signed in with
changes allowed (`CalendarAccount.writes`, the wider permission), and this
calendar was switched to writable (`CalendarSource.writable`). It then takes
the same three writes as a CalDAV calendar, through the same door
(`LocalSources.write_event`), judged by the same rules (core/calendar_edit.py:
a phone may, a wall only on a board that allows calendar edits).

Repeating events: one occurrence is changed or deleted alone, and a whole
series deleted, by the provider's ids (the read gives them: `uid` the
series, `recurrence_id` the occurrence). "This and the following ones" is
refused in words, as is a new repeat on Microsoft: done in the calendar's own
app.

A change the service cannot take now waits, the way a linked list's does
(standalone/tasks.py, the same back-off and the same limit): when the service
is down or asks to slow down, the change is kept with the calendar
(`QueuedEvent`; a restart does not lose it), the screens show it at once
marked waiting (`overlay`), and it is sent in order when the service answers
again. While changes wait, a new one waits behind them, so the service gets
them in the order they were made. A new event carries its own key, so one
tried again after a lost answer is never made twice. A refusal (the sign-in,
an event that is gone, a calendar the account may not change) is said at
once; one met later, while sending what waited, drops that change and says
so on the calendar's status.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, tzinfo
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.errors import HACommandError
from homeframe.standalone import accounts, caldav, ics, tasks
from homeframe.standalone.model import CalendarAccount, CalendarSource, QueuedEvent

log = get_logger(__name__)

#: A waiting new event's uid on the screens until the service has it.
WAITING = "homeframe-waiting-"
OPS = {
    "create": "create",
    "calendar/event/create": "create",
    "calendar/event/update": "update",
    "calendar/event/delete": "delete",
}


def account_of(hub: Any, source: CalendarSource) -> CalendarAccount | None:
    return hub.config().account(source.account) if source.by_account else None


def writes(hub: Any, source: CalendarSource) -> bool:
    """Whether Homeframe may change this account calendar."""
    account = account_of(hub, source)
    return bool(source.writable and account is not None and account.writes)


def _fields(event: dict[str, Any]) -> accounts.EventWrite:
    """The event as the screens sent it (calendar_edit's shapes), checked."""
    shaped = caldav.fields_from(event)
    rule = str(event.get("rrule") or "")
    return accounts.EventWrite(
        summary=shaped.summary, start=shaped.start, end=shaped.end,
        description=shaped.description, location=shaped.location, rrule=rule,
    )


def _kept(fields: accounts.EventWrite) -> dict[str, str]:
    """An event as a waiting change keeps it."""
    out = {"summary": fields.summary, "dtstart": fields.start.isoformat(),
           "dtend": fields.end.isoformat()}
    for key in ("description", "location", "rrule"):
        if getattr(fields, key):
            out[key] = getattr(fields, key)
    return out


def _refuse_early(provider: str, op: str, fields: accounts.EventWrite | None,
                  recurrence_id: str, span: str | None) -> None:
    """What the service would refuse anyway, said before anything is sent
    (or kept waiting): a change that could never be made never waits."""
    if span:
        accounts.not_following(span)
    if fields is None:
        return
    if fields.rrule and provider != "google":
        raise accounts.AccountError(accounts.NO_NEW_REPEAT, code=accounts.NOT_HERE)
    if fields.rrule and recurrence_id:
        raise accounts.AccountError("One occurrence cannot repeat on its own.",
                                    code=accounts.NOT_HERE)


def _lock(hub: Any, calendar_id: str) -> asyncio.Lock:
    return hub._calendar_locks.setdefault(calendar_id, asyncio.Lock())


async def write(hub: Any, source: CalendarSource, what: str, payload: dict[str, Any],
                zone: tzinfo) -> None:
    """One write from a screen (LocalSources.write_event); HACommandError when
    it is refused. Returns once it is made, or kept waiting for the service."""
    account = account_of(hub, source)
    if account is None:
        raise HACommandError("not_found", "The account this calendar is read through is gone",
                             command=what)
    op = OPS.get(what)
    if op is None:
        raise HACommandError("not_supported", "Not a calendar change", command=what)
    uid = str(payload.get("uid") or "")
    rid = str(payload.get("recurrence_id") or "")
    span = str(payload.get("recurrence_range") or "") or None
    fields = _fields(payload.get("event") or {}) if op != "delete" else None
    try:
        _refuse_early(account.provider, op, fields, rid, span)
    except accounts.AccountError as exc:
        raise HACommandError(exc.code, str(exc), command=what) from exc
    change = QueuedEvent(
        id=uuid.uuid4().hex[:12], op=op,
        uid=accounts.new_key() if op == "create" else uid,
        recurrence_id=rid, event=_kept(fields) if fields is not None else {},
        queued_at=hub._now(),
    )
    async with _lock(hub, source.id):
        current = hub.config().calendar(source.id)
        if current is None:
            raise HACommandError("not_found", "That calendar is gone", command=what)
        if uid.startswith(WAITING):
            # A new event still waiting to be sent: changed (or dropped) where it waits.
            _amend(hub, source.id, uid.removeprefix(WAITING), change)
            return
        if current.queue:
            _keep(hub, source.id, change, "")
            return
        try:
            await send(hub, account, current, change, zone)
        except ics.FeedError as exc:  # the service's refusal, or no answer at all
            if exc.code in tasks.TRANSIENT and len(current.queue) < tasks.QUEUE_MAX:
                _keep(hub, source.id, change, str(exc))
                return
            log.info("calendar_write_failed", calendar=source.id, code=exc.code)
            raise HACommandError(exc.code, str(exc), command=what) from exc


def _keep(hub: Any, calendar_id: str, change: QueuedEvent, error: str) -> None:
    """The change kept waiting (one write: a restart cannot lose it)."""
    now = hub._now()
    if error:
        # The try that just failed counts: a create may have got there.
        change.attempts, change.next_at, change.error = 1, now + tasks.backoff(1), error[:300]
    else:
        change.next_at = now
    full: list[bool] = []

    def apply(config: Any) -> None:
        target = config.calendar(calendar_id)
        if target is None:
            return
        if len(target.queue) >= tasks.QUEUE_MAX:
            full.append(True)
            return
        target.queue.append(change)

    hub.store.update(apply)
    if full:
        raise HACommandError("unreachable", "Too many changes are waiting for the calendar. "
                             "Try again later.", command="calendar")
    log.info("calendar_change_waiting", calendar=calendar_id, op=change.op)


def _amend(hub: Any, calendar_id: str, key: str, change: QueuedEvent) -> None:
    """A change to a new event that has not been sent yet: its create takes it."""

    def apply(config: Any) -> None:
        target = config.calendar(calendar_id)
        if target is None:
            return
        made = next((q for q in target.queue if q.op == "create" and q.uid == key), None)
        if made is None:
            return
        if change.op == "delete":
            target.queue = [q for q in target.queue if q is not made]
        else:
            made.event = change.event

    hub.store.update(apply)


async def _token_call(hub: Any, account: CalendarAccount, call: Any) -> Any:
    """`call(token)`, renewing the access token once when it was refused early."""
    token = await hub.access_token(account)
    try:
        return await call(token)
    except ics.FeedError as exc:
        if exc.code != "signed_out":
            raise
        hub.tokens.forget(account.id)
        return await call(await hub.access_token(account))


async def send(hub: Any, account: CalendarAccount, source: CalendarSource,
               change: QueuedEvent, zone: tzinfo) -> None:
    """One change sent to the service; AccountError when it is not taken."""
    provider, transport = account.provider, hub._transport
    fields = _fields(change.event) if change.op != "delete" else None
    rid = change.recurrence_id or None

    async def call(token: str) -> None:
        if change.op == "create":
            await accounts.create_event(provider, token, source.remote_id, fields, zone,
                                        key=change.uid, transport=transport)
        elif change.op == "update":
            await accounts.change_event(provider, token, source.remote_id, change.uid, rid,
                                        fields, zone, transport=transport)
        else:
            await accounts.delete_event(provider, token, source.remote_id, change.uid, rid,
                                        transport=transport)

    await _token_call(hub, account, call)


def due(hub: Any, source: CalendarSource) -> bool:
    return bool(source.queue) and source.queue[0].next_at <= hub._now()


async def flush(hub: Any, calendar_id: str, zone: tzinfo) -> bool:
    """The waiting changes sent in order, each struck off once the service has
    it. True when none is left. A transient failure waits for its back-off;
    a refusal drops that change and says so on the calendar's status."""
    async with _lock(hub, calendar_id):
        while True:
            source = hub.config().calendar(calendar_id)
            if source is None or not source.queue:
                return True
            account = account_of(hub, source)
            if account is None:
                return False
            change = source.queue[0]
            now = hub._now()
            if change.next_at > now:
                return False
            dropped = ""
            try:
                await send(hub, account, source, change, zone)
            except ics.FeedError as exc:
                if exc.code in tasks.TRANSIENT or exc.code == "signed_out":
                    # Not now (or until someone signs in again): tried again later.
                    _failed(hub, calendar_id, change.id, str(exc), now)
                    return False
                dropped = str(exc)
                log.info("calendar_change_dropped", calendar=calendar_id, code=exc.code)

            def sent(config: Any, change_id: str = change.id) -> None:
                target = config.calendar(calendar_id)
                if target is not None:
                    target.queue = [q for q in target.queue if q.id != change_id]

            hub.store.update(sent)
            if dropped:
                hub.calendar_dropped[calendar_id] = (
                    f"A change made while the calendar was unreachable could not be made: "
                    f"{dropped}")
            hub.read_again(calendar_id)


def _failed(hub: Any, calendar_id: str, change_id: str, why: str, now: float) -> None:
    def apply(config: Any) -> None:
        target = config.calendar(calendar_id)
        waiting = next((q for q in target.queue if q.id == change_id), None) if (
            target is not None) else None
        if waiting is not None:
            waiting.attempts += 1
            waiting.next_at = now + tasks.backoff(waiting.attempts)
            waiting.error = why[:300]

    hub.store.update(apply)


# --- what the screens see while changes wait ------------------------------------------------


def _shown(value: str, zone: tzinfo) -> str:
    """A kept start or end as the reads give them: a date, or a time in the house's zone."""
    if len(value) == 10:
        return value
    try:
        return datetime.fromisoformat(value).astimezone(zone).isoformat()
    except ValueError:
        return value


def _matches(event: dict[str, Any], change: QueuedEvent) -> bool:
    if event.get("uid") != change.uid:
        return False
    if change.recurrence_id:
        return event.get("recurrence_id") == change.recurrence_id
    # No occurrence named: a single event, or (a delete) every occurrence of it.
    return change.op == "delete" or not event.get("recurrence_id")


def _as_event(kept: dict[str, str], zone: tzinfo) -> dict[str, Any]:
    return {
        "summary": kept.get("summary") or "",
        "start": _shown(kept.get("dtstart", ""), zone),
        "end": _shown(kept.get("dtend", ""), zone),
        "description": kept.get("description", ""),
        "location": kept.get("location", ""),
        "waiting": True,
    }


def overlay(events: list[dict[str, Any]], queue: list[QueuedEvent],
            zone: tzinfo) -> list[dict[str, Any]]:
    """The calendar's events as they will be once what waits is sent: new
    ones added, changed ones changed, deleted ones gone; each marked `waiting`."""
    if not queue:
        return events
    out = [dict(event) for event in events]
    for change in queue:
        if change.op == "create":
            event = _as_event(change.event, zone)
            event["uid"] = WAITING + change.uid
            if change.event.get("rrule"):
                event["rrule"] = change.event["rrule"]
            out.append(event)
        elif change.op == "update":
            for index, event in enumerate(out):
                if _matches(event, change):
                    out[index] = {**event, **_as_event(change.event, zone)}
        else:
            out = [event for event in out if not _matches(event, change)]
    return out

