"""Task managers a household already uses, two-way with Homeframe's lists (#138).

A Homeframe list (`todo.homeframe_<id>`, standalone/hub.py) can be **linked**
to a list kept somewhere else:

- a **Todoist** project (an API token),
- a **Microsoft To Do** list (the Microsoft sign-in the calendars use, with
  the tasks permission added: standalone/accounts.py),
- a **CalDAV** task list (Nextcloud Tasks and the like: standalone/caldav.py).

The list stays an ordinary Homeframe list to every screen, phone, voice
command and the morning brief: they read Homeframe's own copy, which is there
when the service is not. What linking adds:

- **Every change goes there first.** Adding, ticking, renaming or removing an
  item on a linked list changes it in the service, then in Homeframe's copy.
  If the service refuses or cannot be reached, nothing changes and the screen
  says so: the two never drift apart silently.
- **What changed there comes here.** Every few minutes (`SYNC_SECONDS`), and
  when someone asks, the service's open tasks are read: new ones are added,
  renamed ones renamed, reopened ones reopened. A task that is no longer open
  there (ticked off or deleted in the other app) is shown ticked off here, and
  tidied away a week later like any ticked item.
- **Due dates, priorities and sub-tasks go both ways** (#239), in each
  service's own fields: Todoist all three (`due`, `priority` 4..1,
  `parent_id`), CalDAV all three (DUE, PRIORITY 1/5/9, RELATED-TO), Microsoft
  To Do a due date (the day: To Do keeps no time) and its importance (high or
  low: it has no middle; its checklist steps are not tasks and stay there).
  What a service cannot keep is refused in words when asked for, never
  dropped quietly (`FIELDS`, `PRIORITIES`). Asked for with Home Assistant's
  own `due_date` / `due_datetime` and Homeframe's `priority` and `parent`.
- **A change the service cannot take now waits** (`QueuedChange`). When it is
  down (or asks Homeframe to slow down), the change is made in Homeframe's copy
  at once, marked "waiting to sync", kept with the list (a restart does not
  lose it) and sent in order when it answers again, tried again with a
  back-off (`BACKOFF_FIRST` doubling to `BACKOFF_MAX`). Nothing is sent twice:
  a task Homeframe adds carries its own key where the service has one (CalDAV:
  the UID), and an add tried again first looks for the task an earlier try may
  have made. While changes wait, the service's copy is not read over them.
  A refusal (a sign-in, a task that is gone) is said at once as before.
- **What was here first goes there.** Linking a list that already has items
  sends them up at the first sync; nothing is lost and nothing is doubled
  (an item is matched by the id the service gave it, never by its words).

One lock per list covers a sync and a change, so an item added on the wall
while a sync is reading is never mistaken for one the service dropped.

Tokens are in the encrypted secret store. Every request goes through
`ics.fetch_api` (internet only, every hop checked, a token never sent on to
another host) or, for CalDAV, `caldav` (which may reach the home network).

Home Assistant's own to-do integrations keep working as they always have: a
Todoist project Home Assistant already has is a `todo.*` entity the screens
can use directly. `ha_twin` finds that entity, so the admin offers it instead
of linking the same list twice.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx

from homeframe.core.logging import get_logger
from homeframe.standalone import accounts, caldav, ics
from homeframe.standalone.model import ListItem, LocalList, QueuedChange, StandaloneConfig

log = get_logger(__name__)

TODOIST = "https://api.todoist.com/api/v1"
GRAPH = accounts.GRAPH
#: A linked list is read from its service this often.
SYNC_SECONDS = 300.0
#: A sync that failed is not tried again for this long.
RETRY_SECONDS = 60.0
MAX_ITEMS = 500
MAX_PAGES = 10

#: The Home Assistant integrations that bring the same lists in as `todo.*`.
HA_PLATFORMS: dict[str, tuple[str, ...]] = {
    "todoist": ("todoist",),
    "microsoft_todo": ("o365", "ms365_todo", "microsoft_todo"),
    "caldav": ("caldav",),
}


class TaskError(ics.FeedError):
    """A task manager refused or could not be reached; `code` says why:
    denied (the token or sign-in), not_found, rate_limited, unreachable,
    unreadable."""


@dataclass(frozen=True)
class RemoteList:
    id: str
    name: str

    def public(self) -> dict[str, Any]:
        return {"remote_id": self.id, "name": self.name}


@dataclass(frozen=True)
class RemoteTask:
    id: str
    summary: str
    #: "YYYY-MM-DD", or an ISO date and time; "" when it has none.
    due: str = ""
    #: "high", "medium", "low", or "" (none, or the service's normal).
    priority: str = ""
    #: The service's id of the task this is a sub-task of.
    parent: str = ""


#: Todoist's priority (4 is its "p1", 1 its plain default) as a word.
TODOIST_PRIORITY = {4: "high", 3: "medium", 2: "low"}
#: Microsoft To Do's importance as a word; "normal" is no priority.
MS_IMPORTANCE = {"high": "high", "low": "low"}


def _due_text(value: Any) -> str:
    """A due date as the service wrote it, kept only if it reads as one."""
    text = str(value or "").strip()[:40]
    if len(text) < 10 or not text[:4].isdigit() or text[4] != "-" or text[7] != "-":
        return ""
    return text


#: The details each kind of list can keep ("": a list of Homeframe's own).
FIELDS: dict[str, frozenset[str]] = {
    "": frozenset({"due", "priority", "parent"}),
    "todoist": frozenset({"due", "priority", "parent"}),
    "microsoft_todo": frozenset({"due", "priority"}),
    "caldav": frozenset({"due", "priority", "parent"}),
}
#: The priorities each keeps (To Do's importance is high, normal or low).
PRIORITIES: dict[str, tuple[str, ...]] = {"microsoft_todo": ("high", "low")}
ALL_PRIORITIES = ("high", "medium", "low")
#: Failures that mean "not now": the change waits and is tried again.
TRANSIENT = frozenset({"unreachable", "rate_limited"})
#: The first wait after a failed try, doubling up to the longest.
BACKOFF_FIRST = 30.0
BACKOFF_MAX = 3600.0
#: Changes a list keeps waiting; past that one is refused, never dropped.
QUEUE_MAX = 200


def priorities(source: str) -> tuple[str, ...]:
    return PRIORITIES.get(source, ALL_PRIORITIES)


def backoff(attempts: int) -> float:
    return min(BACKOFF_FIRST * 2 ** max(attempts - 1, 0), BACKOFF_MAX)


class Backend(Protocol):
    async def lists(self) -> list[RemoteList]: ...

    async def open_tasks(self, list_id: str) -> list[RemoteTask]: ...

    async def add(
        self, list_id: str, summary: str, *, due: str = "", priority: str = "",
        parent: str = "", key: str = "",
    ) -> str: ...

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None, due: str | None = None, priority: str | None = None,
        parent: str | None = None,
    ) -> None: ...

    async def delete(self, list_id: str, task_id: str) -> None: ...


# --- JSON over the guarded fetch -------------------------------------------------------


async def _json(
    method: str,
    url: str,
    token: str,
    body: dict[str, Any] | None = None,
    *,
    service: str,
    transport: httpx.AsyncBaseTransport | None = None,
    key: str = "",
) -> Any:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if key:
        # Todoist handles a request with the same id once.
        headers["X-Request-Id"] = key
    content = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        content = json.dumps(body).encode()
    status, raw = await ics.fetch_api(
        method, url, headers=headers, content=content, transport=transport
    )
    if status in (401, 403):
        raise TaskError(
            f"{service} refused the sign-in. Connect it again.", code="denied"
        )
    if status == 404:
        raise TaskError(f"That is no longer in {service}.", code="not_found")
    if status == 429:
        raise TaskError(f"{service} asked Homeframe to slow down.", code="rate_limited")
    if status >= 500:
        raise TaskError(f"{service} answered {status}.", code="unreachable")
    if status >= 300:
        # The service read the request and turned it down: trying again won't help.
        raise TaskError(f"{service} would not take that ({status}).", code="refused")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise TaskError(f"{service}'s answer could not be read.", code="unreadable") from exc


# --- Todoist ---------------------------------------------------------------------------


class Todoist:
    """Todoist's API with a personal token (Settings, Integrations, Developer)."""

    name = "Todoist"

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._token = token
        self._transport = transport

    async def _call(
        self, method: str, path: str, body: dict[str, Any] | None = None, key: str = ""
    ) -> Any:
        if not self._token:
            raise TaskError("Todoist is not connected.", code="denied")
        return await _json(
            method, TODOIST + path, self._token, body, service=self.name,
            transport=self._transport, key=key,
        )

    async def _pages(self, path: str, query: dict[str, str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor = ""
        for _ in range(MAX_PAGES):
            params = {**query, "limit": "200", **({"cursor": cursor} if cursor else {})}
            answer = await self._call("GET", f"{path}?{urlencode(params)}")
            # The API answers {"results": [...], "next_cursor": ...}; a bare
            # list (its older shape) is read too.
            page = answer.get("results") if isinstance(answer, dict) else answer
            out.extend(item for item in page or [] if isinstance(item, dict))
            cursor = str(answer.get("next_cursor") or "") if isinstance(answer, dict) else ""
            if not cursor:
                break
        return out

    async def lists(self) -> list[RemoteList]:
        return [
            RemoteList(str(p.get("id") or ""), str(p.get("name") or "Project")[:80])
            for p in await self._pages("/projects", {})
            if p.get("id") and not p.get("is_archived")
        ]

    async def open_tasks(self, list_id: str) -> list[RemoteTask]:
        return [
            self._task(t)
            for t in await self._pages("/tasks", {"project_id": list_id})
            if t.get("id") and not (t.get("checked") or t.get("is_completed"))
        ]

    @staticmethod
    def _task(t: dict[str, Any]) -> RemoteTask:
        due = t.get("due") if isinstance(t.get("due"), dict) else {}
        try:
            priority = TODOIST_PRIORITY.get(int(t.get("priority") or 1), "")
        except (TypeError, ValueError):
            priority = ""
        return RemoteTask(
            str(t.get("id") or ""), str(t.get("content") or "").strip()[:255],
            due=_due_text(due.get("datetime") or due.get("date")),
            priority=priority, parent=str(t.get("parent_id") or "")[:512],
        )

    @staticmethod
    def _due(due: str) -> dict[str, Any]:
        if not due:
            return {"due_string": "no date"}
        return {"due_date": due} if len(due) == 10 else {"due_datetime": due}

    @staticmethod
    def _priority(priority: str) -> int:
        return {word: number for number, word in TODOIST_PRIORITY.items()}.get(priority, 1)

    async def add(
        self, list_id: str, summary: str, *, due: str = "", priority: str = "",
        parent: str = "", key: str = "",
    ) -> str:
        body: dict[str, Any] = {"content": summary, "project_id": list_id}
        if due:
            body.update(self._due(due))
        if priority:
            body["priority"] = self._priority(priority)
        if parent:
            body["parent_id"] = parent
        made = await self._call("POST", "/tasks", body, key=key)
        task_id = str((made or {}).get("id") or "")
        if not task_id:
            raise TaskError("Todoist's answer could not be read.", code="unreadable")
        return task_id

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None, due: str | None = None, priority: str | None = None,
        parent: str | None = None,
    ) -> None:
        where = f"/tasks/{quote(task_id, safe='')}"
        change: dict[str, Any] = {}
        if summary is not None:
            change["content"] = summary
        if due is not None:
            change.update(self._due(due))
        if priority is not None:
            change["priority"] = self._priority(priority)
        if change:
            await self._call("POST", where, change)
        if parent is not None:
            # A task changes parent by moving: under another, or back to the project.
            await self._call("POST", where + "/move",
                             {"parent_id": parent} if parent else {"project_id": list_id})
        if done is not None:
            await self._call("POST", where + ("/close" if done else "/reopen"))

    async def delete(self, list_id: str, task_id: str) -> None:
        await self._call("DELETE", f"/tasks/{quote(task_id, safe='')}")


# --- Microsoft To Do --------------------------------------------------------------------


class MicrosoftToDo:
    """Microsoft To Do through Graph, with the account's own access token
    (asked for on each call, so a token renewed meanwhile is the one used)."""

    name = "Microsoft To Do"

    def __init__(self, token: Any, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._token = token  # an async callable answering the access token
        self._transport = transport

    async def _call(self, method: str, url: str, body: dict[str, Any] | None = None) -> Any:
        try:
            token = await self._token()
        except accounts.AccountError as exc:
            raise TaskError(str(exc), code="denied") from exc
        return await _json(
            method, url, token, body, service=self.name, transport=self._transport
        )

    async def _pages(self, url: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        following: str | None = url
        for _ in range(MAX_PAGES):
            if not following:
                break
            answer = await self._call("GET", following) or {}
            out.extend(item for item in answer.get("value") or [] if isinstance(item, dict))
            following = accounts._graph_next(answer.get("@odata.nextLink"))
        return out

    @staticmethod
    def _list(list_id: str) -> str:
        return f"{GRAPH}/me/todo/lists/{quote(list_id, safe='')}/tasks"

    async def lists(self) -> list[RemoteList]:
        return [
            RemoteList(str(item.get("id") or ""), str(item.get("displayName") or "List")[:80])
            for item in await self._pages(f"{GRAPH}/me/todo/lists?$top=100")
            if item.get("id")
        ]

    async def open_tasks(self, list_id: str) -> list[RemoteTask]:
        query = urlencode({"$filter": "status ne 'completed'", "$top": "100"})
        return [
            self._task(t)
            for t in await self._pages(f"{self._list(list_id)}?{query}")
            if t.get("id") and t.get("status") != "completed"
        ]

    @staticmethod
    def _task(t: dict[str, Any]) -> RemoteTask:
        # To Do keeps a due date as midnight of the day: the day is what it means.
        due = t.get("dueDateTime") if isinstance(t.get("dueDateTime"), dict) else {}
        return RemoteTask(
            str(t.get("id") or ""), str(t.get("title") or "").strip()[:255],
            due=_due_text(due.get("dateTime"))[:10],
            priority=MS_IMPORTANCE.get(str(t.get("importance") or ""), ""),
        )

    @staticmethod
    def _details(due: str | None, priority: str | None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if due is not None:
            # The day only: To Do keeps a due date as that day's midnight.
            out["dueDateTime"] = (
                {"dateTime": f"{due[:10]}T00:00:00", "timeZone": "UTC"} if due else None
            )
        if priority is not None:
            out["importance"] = priority if priority in ("high", "low") else "normal"
        return out

    async def add(
        self, list_id: str, summary: str, *, due: str = "", priority: str = "",
        parent: str = "", key: str = "",
    ) -> str:
        body = {"title": summary, **self._details(due or None, priority or None)}
        made = await self._call("POST", self._list(list_id), body)
        task_id = str((made or {}).get("id") or "")
        if not task_id:
            raise TaskError("Microsoft To Do's answer could not be read.", code="unreadable")
        return task_id

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None, due: str | None = None, priority: str | None = None,
        parent: str | None = None,
    ) -> None:
        change: dict[str, Any] = self._details(due, priority)
        if summary is not None:
            change["title"] = summary
        if done is not None:
            change["status"] = "completed" if done else "notStarted"
        if change:
            await self._call(
                "PATCH", f"{self._list(list_id)}/{quote(task_id, safe='')}", change
            )

    async def delete(self, list_id: str, task_id: str) -> None:
        await self._call("DELETE", f"{self._list(list_id)}/{quote(task_id, safe='')}")


# --- CalDAV task lists (Nextcloud Tasks) ---------------------------------------------------


class DavTasks:
    """A CalDAV account's task lists; a list's id is its collection address."""

    name = "The CalDAV server"

    def __init__(
        self, username: str, password: str, collections: Any,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._me = (username, password)
        self._collections = collections  # an async callable: the account's collections
        self._transport = transport

    async def _known(self, list_id: str) -> str:
        """`list_id` only if it is one of the account's own task lists: the app
        password is sent nowhere else."""
        if not any(c.url == list_id and c.tasks for c in await self._collections()):
            raise TaskError("That list is no longer in the account.", code="not_found")
        return list_id

    async def lists(self) -> list[RemoteList]:
        return [RemoteList(c.url, c.name) for c in await self._collections() if c.tasks]

    async def open_tasks(self, list_id: str) -> list[RemoteTask]:
        found = await caldav.fetch_todos(
            await self._known(list_id), *self._me, transport=self._transport
        )
        return [
            RemoteTask(t.uid, t.summary, due=_due_text(t.due), priority=t.priority,
                       parent=t.parent)
            for t in found if not t.done
        ]

    async def add(
        self, list_id: str, summary: str, *, due: str = "", priority: str = "",
        parent: str = "", key: str = "",
    ) -> str:
        return await caldav.add_todo(
            await self._known(list_id), *self._me, summary, uid=key, due=due,
            priority=priority, parent=parent, transport=self._transport,
        )

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None, due: str | None = None, priority: str | None = None,
        parent: str | None = None,
    ) -> None:
        await caldav.change_todo(
            await self._known(list_id), *self._me, task_id, summary=summary, done=done,
            due=due, priority=priority, parent=parent, transport=self._transport,
        )

    async def delete(self, list_id: str, task_id: str) -> None:
        await caldav.delete_todo(
            await self._known(list_id), *self._me, task_id, transport=self._transport
        )


# --- which backend a list is kept with ------------------------------------------------------


def backend(hub: Any, source: str, account_id: str = "") -> Backend:
    """The service behind `source` (and, for Microsoft To Do and CalDAV, the
    account). Raises TaskError("denied") when it is not connected."""
    config: StandaloneConfig = hub.config()
    if source == "todoist":
        return Todoist(hub.store.service_token("todoist"), hub._transport)
    if source == "microsoft_todo":
        account = config.account(account_id)
        if account is None or account.provider != "microsoft" or not account.tasks:
            raise TaskError(
                "Sign in to Microsoft with To Do lists allowed.", code="denied"
            )

        async def token() -> str:
            return await hub.access_token(account)

        return MicrosoftToDo(token, hub._transport)
    if source == "caldav":
        dav = config.dav_account(account_id)
        if dav is None:
            raise TaskError("That account is no longer connected.", code="denied")

        async def collections() -> list[caldav.Collection]:
            return await hub.dav_collections(dav)

        return DavTasks(dav.username, hub.store.dav_password(dav.id), collections, hub._transport)
    raise TaskError("Unknown task manager.", code="not_found")


def backend_of(hub: Any, local_list: LocalList) -> Backend:
    return backend(hub, local_list.source, local_list.account)


# --- keeping a linked list and its service the same ------------------------------------------


def _lock(hub: Any, list_id: str) -> asyncio.Lock:
    return hub._list_locks.setdefault(list_id, asyncio.Lock())


def _note(hub: Any, local_list: LocalList, exc: ics.FeedError | None) -> None:
    sync = hub._list_sync.setdefault(local_list.id, {})
    if exc is None:
        sync.update(at=hub._now(), error="", code="", error_at=0.0)
        hub.service_errors.pop(local_list.source, None)
        hub.service_checked[local_list.source] = hub._now()
    else:
        sync.update(error=str(exc), code=exc.code, error_at=hub._now())
        if exc.code == "denied":
            # The token or sign-in: every list of that service is affected.
            hub.service_errors[local_list.source] = str(exc)
        log.info("list_sync_failed", list=local_list.id, source=local_list.source,
                 code=exc.code)


def due(hub: Any, local_list: LocalList) -> bool:
    if not local_list.source:
        return False
    now = hub._now()
    if local_list.queue:
        # Changes are waiting: tried again when their back-off is over.
        return local_list.queue[0].next_at <= now
    sync = hub._list_sync.get(local_list.id) or {}
    if sync.get("error_at") and now - sync["error_at"] < RETRY_SECONDS:
        return False
    return now - (sync.get("at") or 0.0) >= SYNC_SECONDS


# --- a task's details, as asked for --------------------------------------------------------


SERVICE_NAMES = {"todoist": "Todoist", "microsoft_todo": "Microsoft To Do",
                 "caldav": "This CalDAV list"}
_FIELD_WORDS = {"due": "due dates", "priority": "priorities", "parent": "sub-tasks"}


def _due_asked(data: dict[str, Any], zone: tzinfo) -> str:
    """Home Assistant's `due_date` ("YYYY-MM-DD") or `due_datetime` (an ISO
    time; one with no offset is the house's time) as kept; "" clears."""
    day, time = data.get("due_date"), data.get("due_datetime")
    if day and time:
        raise ValueError("Give a due date or a due time, not both.")
    if day:
        text = str(day).strip()
        try:
            return date.fromisoformat(text).isoformat() if len(text) == 10 else _bad_due()
        except ValueError:
            return _bad_due()
    if time:
        try:
            parsed = datetime.fromisoformat(str(time).strip().replace("Z", "+00:00"))
        except ValueError:
            return _bad_due()
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=zone)
        return parsed.replace(microsecond=0).isoformat()
    return ""


def _bad_due() -> str:
    raise ValueError("A due date is written 2026-12-20, a due time 2026-12-20T09:00:00.")


def asked(local_list: LocalList, service_name: str, data: dict[str, Any],
          zone: tzinfo = UTC) -> dict[str, str]:
    """The details a `todo.add_item` / `update_item` asks for (#239), checked:
    `due`, `priority`, and `parent` (the parent's uid here). Only what was
    asked for is in the answer; "" clears it. A value that will not do is a
    ValueError; a detail this kind of list cannot keep a TaskError
    ("not_supported"), said in words, never dropped quietly."""
    from homeframe.standalone.hub import _find  # noqa: PLC0415 - the hub imports this module

    if service_name not in ("add_item", "update_item"):
        return {}
    out: dict[str, str] = {}
    if "due_date" in data or "due_datetime" in data:
        out["due"] = _due_asked(data, zone)
    if "priority" in data:
        priority = str(data.get("priority") or "").strip().lower()
        if priority and priority not in ALL_PRIORITIES:
            raise ValueError("A priority is high, medium or low.")
        out["priority"] = priority
    if "parent" in data:
        ref = data.get("parent")
        if ref in (None, ""):
            out["parent"] = ""
        else:
            parent = _find(local_list, ref)
            if service_name == "update_item" and parent.uid == _find(
                local_list, data.get("item")
            ).uid:
                raise ValueError("A task cannot be its own sub-task.")
            out["parent"] = parent.uid
    source = local_list.source
    name = SERVICE_NAMES.get(source, "This list")
    for key in out:
        if key not in FIELDS.get(source, FIELDS[""]):
            raise TaskError(f"{name} has no {_FIELD_WORDS[key]}.", code="not_supported")
    if out.get("priority") and out["priority"] not in priorities(source):
        raise TaskError(f"{name} marks a task {' or '.join(priorities(source))} only.",
                        code="not_supported")
    if source == "microsoft_todo" and len(out.get("due", "")) > 10:
        raise TaskError("Microsoft To Do keeps a due day, not a time.", code="not_supported")
    return out


def _remote_parent(local_list: LocalList, ref: str) -> str:
    """A parent as the service knows it: an item here (its uid) by the id the
    service gave it; anything else is that id already."""
    if not ref:
        return ""
    item = next((i for i in local_list.items if i.uid == ref), None)
    return item.remote_id if item is not None else ref


# --- keeping a linked list and its service the same ------------------------------------------


async def sync(hub: Any, list_id: str) -> LocalList | None:
    """Send what is waiting, then read the service's open tasks into the list
    and send up what it does not have yet (module docstring). A failure is
    kept for the status and the list stays as it was."""
    local_list = hub.config().list_(list_id)
    if local_list is None or not local_list.source:
        return local_list
    async with _lock(hub, list_id):
        # Read again under the lock: a change may have finished meanwhile.
        local_list = hub.config().list_(list_id)
        if local_list is None or not local_list.source:
            return local_list
        try:
            service = backend_of(hub, local_list)
            if local_list.queue:
                if not await _flush(hub, list_id, service):
                    # Still waiting: the service's copy is not read over them.
                    return hub.config().list_(list_id)
                local_list = hub.config().list_(list_id)
                if local_list is None:
                    return None
            remote = await service.open_tasks(local_list.remote_id)
            pending = [item for item in local_list.items if not item.remote_id]
            # Sent up first, so the copy below already knows their ids.
            sent: dict[str, str] = {}
            for item in pending:
                sent[item.uid] = await service.add(
                    local_list.remote_id, item.summary, due=item.due,
                    priority=item.priority if item.priority in priorities(
                        local_list.source) else "",
                    parent=_remote_parent(local_list, item.parent)
                    if "parent" in FIELDS[local_list.source] else "",
                    key=item.uid,
                )
                if item.status == "completed":
                    await service.update(local_list.remote_id, sent[item.uid], done=True)
        except ics.FeedError as exc:
            _note(hub, local_list, exc)
            return local_list
        changed: dict[str, LocalList] = {}

        def apply(config: StandaloneConfig) -> None:
            target = config.list_(list_id)
            if target is None:
                return
            now = hub._now()
            for item in target.items:
                if not item.remote_id and item.uid in sent:
                    item.remote_id = sent[item.uid]
            open_there = {task.id: task for task in remote}
            known = {item.remote_id for item in target.items if item.remote_id}
            for item in target.items:
                if not item.remote_id or item.uid in sent:
                    continue
                task = open_there.get(item.remote_id)
                if task is None:
                    # Ticked off or deleted in the other app.
                    if item.status != "completed":
                        item.status, item.done_at = "completed", now
                    continue
                if task.summary:
                    item.summary = task.summary
                item.due, item.priority, item.parent = task.due, task.priority, task.parent
                if item.status == "completed":
                    item.status, item.done_at = "needs_action", 0.0
            for task in remote:
                if task.id in known or len(target.items) >= MAX_ITEMS:
                    continue
                target.items.append(
                    ListItem(
                        uid=uuid.uuid4().hex[:12], summary=task.summary or "Task",
                        added=now, remote_id=task.id, due=task.due,
                        priority=task.priority, parent=task.parent,
                    )
                )
            target.synced_at = now
            changed["list"] = target

        hub.store.update(apply)
        _note(hub, local_list, None)
        if "list" in changed:
            hub._put_list_state(changed["list"])
        return changed.get("list")


async def change(hub: Any, local_list: LocalList, service_name: str, data: dict[str, Any],
                 *, by: str = "", zone: tzinfo = UTC) -> LocalList:
    """One of the `todo.*` services on a linked list: the service first, then
    Homeframe's copy. When the service is down the change is made here and
    waits for it (module docstring). Raises TaskError when the service
    refuses: nothing has changed then."""
    from homeframe.standalone.hub import _find  # noqa: PLC0415 - the hub imports this module

    list_id = local_list.id
    async with _lock(hub, list_id):
        current = hub.config().list_(list_id)
        if current is None:
            raise TaskError("That list is gone.", code="not_found")
        details = asked(current, service_name, data, zone)
        service = backend_of(hub, current)
        new_uid = uuid.uuid4().hex[:12]
        if current.queue:
            # Earlier changes still wait: this one waits behind them, so the
            # service gets them in the order they were made.
            return _wait(hub, current, service_name, data, details, new_uid, by=by)
        remote_ids: dict[str, str] = {}
        try:
            if service_name == "add_item":
                summary = str(data.get("item") or "").strip()[:255]
                if summary and len(current.items) < MAX_ITEMS:
                    remote_ids["new"] = await service.add(
                        current.remote_id, summary, due=details.get("due", ""),
                        priority=details.get("priority", ""),
                        parent=_remote_parent(current, details.get("parent", "")),
                        key=new_uid,
                    )
            elif service_name == "update_item":
                item = _find(current, data.get("item"))
                task_id = item.remote_id
                if not task_id:
                    # Added before the list was linked, not yet sent up.
                    task_id = await service.add(current.remote_id, item.summary, key=item.uid)
                    remote_ids[item.uid] = task_id
                rename = str(data.get("rename") or "").strip()[:255] or None
                status = data.get("status")
                done = (status == "completed") if status in ("needs_action", "completed") else None
                if rename is not None or done is not None or details:
                    await service.update(
                        current.remote_id, task_id, summary=rename, done=done,
                        due=details.get("due"), priority=details.get("priority"),
                        parent=_remote_parent(current, details["parent"])
                        if "parent" in details else None,
                    )
            elif service_name == "remove_item":
                names = data.get("item")
                for name in names if isinstance(names, list) else [names]:
                    item = _find(current, name)
                    if item.remote_id:
                        await service.delete(current.remote_id, item.remote_id)
            # remove_completed_items: tidied here only. They are already out of
            # the other app's open tasks, and its history is its own.
        except ics.FeedError as exc:
            _note(hub, current, exc)
            if exc.code in TRANSIENT and len(current.queue) < QUEUE_MAX:
                return _wait(hub, current, service_name, data, details, new_uid, by=by,
                             remote_ids=remote_ids, error=str(exc))
            raise
        return hub.change_list(list_id, service_name, data, by=by, remote_ids=remote_ids,
                               details=details, new_uid=new_uid)


# --- changes that wait for the service ------------------------------------------------------


def _wait(
    hub: Any, current: LocalList, service_name: str, data: dict[str, Any],
    details: dict[str, str], new_uid: str, *, by: str,
    remote_ids: dict[str, str] | None = None, error: str = "",
) -> LocalList:
    """The change made in Homeframe's copy now, and what the service is to be
    sent kept with the list, in one write: a restart between the two cannot
    lose it."""
    from homeframe.standalone.hub import _find  # noqa: PLC0415 - the hub imports this module

    now = hub._now()
    tried = bool(error)
    waiting = {q.uid for q in current.queue if q.op == "add"}

    def queued(op: str, uid: str, **fields: Any) -> QueuedChange:
        return QueuedChange(
            id=uuid.uuid4().hex[:12], op=op, uid=uid, queued_at=now,
            # The try that just failed counts: an add may have got there.
            attempts=1 if tried else 0,
            next_at=now + backoff(1) if tried else now, error=error[:300], **fields,
        )

    ops: list[QueuedChange] = []
    cancel: set[str] = set()
    if service_name == "add_item":
        ops.append(queued("add", new_uid))
    elif service_name == "update_item":
        item = _find(current, data.get("item"))
        status = data.get("status")
        fields = {
            "summary": str(data.get("rename") or "").strip()[:255] or None,
            "done": (status == "completed") if status in ("needs_action", "completed") else None,
            **{k: v for k, v in details.items()},
        }
        if any(v is not None for v in fields.values()):
            ops.append(queued("update", item.uid, **fields))
    elif service_name == "remove_item":
        names = data.get("item")
        for name in names if isinstance(names, list) else [names]:
            item = _find(current, name)
            cancel.add(item.uid)
            if item.uid not in waiting and item.remote_id:
                ops.append(queued("delete", item.uid, remote_id=item.remote_id))
    if len(current.queue) + len(ops) > QUEUE_MAX:
        raise TaskError("Too many changes are waiting for the service. Try again later.",
                        code="unreachable")
    changed = hub.change_list(current.id, service_name, data, by=by,
                              remote_ids=remote_ids or {}, details=details, new_uid=new_uid,
                              queue=ops, cancel=cancel)
    log.info("list_change_waiting", list=current.id, source=current.source,
             op=service_name, waiting=len(changed.queue))
    return changed


def enqueue(target: LocalList, ops: list[QueuedChange], cancel: set[str]) -> None:
    """Changes added to a list's queue (inside the store's write). An item
    removed before it was ever sent is not sent at all; a change to an item
    right after an earlier one waiting for it joins that one."""
    if cancel:
        target.queue = [q for q in target.queue if q.op == "delete" or q.uid not in cancel]
    for op in ops:
        last = target.queue[-1] if target.queue else None
        if op.op == "update" and last is not None and last.uid == op.uid:
            if last.op == "add":
                continue  # the add sends the item as it is when it goes
            if last.op == "update":
                for key in ("summary", "done", "due", "priority", "parent"):
                    if getattr(op, key) is not None:
                        setattr(last, key, getattr(op, key))
                continue
        target.queue.append(op)


async def _made_before(service: Backend, local_list: LocalList, item: ListItem) -> str:
    """The task an earlier try at adding `item` may have made before its
    answer was lost: an open task with the same words that no item here has."""
    known = {i.remote_id for i in local_list.items if i.remote_id}
    words = item.summary.strip().lower()
    for task in await service.open_tasks(local_list.remote_id):
        if task.id not in known and task.summary.strip().lower() == words:
            return task.id
    return ""


async def _send(service: Backend, current: LocalList, op: QueuedChange) -> str:
    """One waiting change sent; answers the id the service gave an item, if it
    gave one."""
    if op.op == "delete":
        try:
            await service.delete(current.remote_id, op.remote_id)
        except ics.FeedError as exc:
            if exc.code != "not_found":
                raise
        return ""
    item = next((i for i in current.items if i.uid == op.uid), None)
    if item is None:
        return ""  # removed here since: nothing to send
    remote_list = current.remote_id
    if not item.remote_id:
        # Sent as it is now: the add and every change made to it since.
        task_id = await _made_before(service, current, item) if op.attempts else ""
        if task_id:
            if item.due or item.priority or item.parent:
                await service.update(remote_list, task_id, due=item.due,
                                     priority=item.priority,
                                     parent=_remote_parent(current, item.parent) or None)
        else:
            task_id = await service.add(
                remote_list, item.summary, due=item.due, priority=item.priority,
                parent=_remote_parent(current, item.parent), key=item.uid,
            )
        if item.status == "completed":
            await service.update(remote_list, task_id, done=True)
        return task_id
    if op.op == "add":
        return ""  # there already
    await service.update(
        remote_list, item.remote_id, summary=op.summary, done=op.done, due=op.due,
        priority=op.priority,
        parent=_remote_parent(current, op.parent) if op.parent is not None else None,
    )
    return ""


async def _flush(hub: Any, list_id: str, service: Backend) -> bool:
    """The waiting changes sent in order, each struck off once the service has
    it. True when none is left; False when one failed (tried again after its
    back-off) or is not due yet. Called under the list's lock."""
    while True:
        current = hub.config().list_(list_id)
        if current is None or not current.queue:
            return True
        op = current.queue[0]
        now = hub._now()
        if op.next_at > now:
            return False
        try:
            task_id = await _send(service, current, op)
        except ics.FeedError as exc:
            if exc.code == "not_found" and op.op == "update":
                task_id = ""  # gone there: the next read ticks it off here
            else:
                _note(hub, current, exc)

                def failed(config: StandaloneConfig, op_id: str = op.id,
                           why: str = str(exc), now: float = now) -> None:
                    target = config.list_(list_id)
                    waiting = next((q for q in target.queue if q.id == op_id), None) if (
                        target is not None) else None
                    if waiting is not None:
                        waiting.attempts += 1
                        waiting.next_at = now + backoff(waiting.attempts)
                        waiting.error = why[:300]

                hub.store.update(failed)
                return False
        done: dict[str, LocalList] = {}

        def sent(config: StandaloneConfig, op_id: str = op.id, uid: str = op.uid,
                 task_id: str = task_id, done: dict[str, LocalList] = done) -> None:
            target = config.list_(list_id)
            if target is None:
                return
            target.queue = [q for q in target.queue if q.id != op_id]
            if task_id:
                item = next((i for i in target.items if i.uid == uid), None)
                if item is not None and not item.remote_id:
                    item.remote_id = task_id
            done["list"] = target

        hub.store.update(sent)
        if "list" in done:
            hub._put_list_state(done["list"])


def ha_twin(ctx: Any, source: str, name: str) -> str:
    """The Home Assistant `todo.*` entity that is this same list, brought in by
    Home Assistant's own integration for the service ("" when there is none)."""
    registry = getattr(ctx, "registry", None)
    if registry is None or not name.strip():
        return ""
    wanted = name.strip().lower()
    try:
        entities = registry.snapshot().entities
    except Exception:  # noqa: BLE001 - no registry yet: no twin known
        return ""
    values = entities.values() if isinstance(entities, dict) else entities
    for entity in values:
        entity_id = getattr(entity, "entity_id", "")
        if not entity_id.startswith("todo.") or entity_id.startswith("todo.homeframe_"):
            continue
        if getattr(entity, "platform", "") not in HA_PLATFORMS.get(source, ()):
            continue
        label = getattr(entity, "name", "") or getattr(entity, "original_name", "") or ""
        if str(label).strip().lower() == wanted:
            return entity_id
    return ""
