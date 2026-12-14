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
- **Due dates, priorities and sub-tasks come along** (#239), read-only, where
  the service has them: Todoist all three, CalDAV all three (DUE, PRIORITY,
  RELATED-TO), Microsoft To Do a due date and its importance (its checklist
  steps are not tasks and stay there). Every screen that shows the list shows
  them; a field the service lacks is simply not there. Changing them is done
  in the service's own app.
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
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx

from homeframe.core.logging import get_logger
from homeframe.standalone import accounts, caldav, ics
from homeframe.standalone.model import ListItem, LocalList, StandaloneConfig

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


class Backend(Protocol):
    async def lists(self) -> list[RemoteList]: ...

    async def open_tasks(self, list_id: str) -> list[RemoteTask]: ...

    async def add(self, list_id: str, summary: str) -> str: ...

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None,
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
) -> Any:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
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
    if status >= 300:
        raise TaskError(f"{service} answered {status}.", code="unreachable")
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

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        if not self._token:
            raise TaskError("Todoist is not connected.", code="denied")
        return await _json(
            method, TODOIST + path, self._token, body, service=self.name,
            transport=self._transport,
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

    async def add(self, list_id: str, summary: str) -> str:
        made = await self._call("POST", "/tasks", {"content": summary, "project_id": list_id})
        task_id = str((made or {}).get("id") or "")
        if not task_id:
            raise TaskError("Todoist's answer could not be read.", code="unreadable")
        return task_id

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None,
    ) -> None:
        where = f"/tasks/{quote(task_id, safe='')}"
        if summary is not None:
            await self._call("POST", where, {"content": summary})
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

    async def add(self, list_id: str, summary: str) -> str:
        made = await self._call("POST", self._list(list_id), {"title": summary})
        task_id = str((made or {}).get("id") or "")
        if not task_id:
            raise TaskError("Microsoft To Do's answer could not be read.", code="unreadable")
        return task_id

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None,
    ) -> None:
        change: dict[str, Any] = {}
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

    async def add(self, list_id: str, summary: str) -> str:
        return await caldav.add_todo(
            await self._known(list_id), *self._me, summary, transport=self._transport
        )

    async def update(
        self, list_id: str, task_id: str, *, summary: str | None = None,
        done: bool | None = None,
    ) -> None:
        await caldav.change_todo(
            await self._known(list_id), *self._me, task_id, summary=summary, done=done,
            transport=self._transport,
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
    sync = hub._list_sync.get(local_list.id) or {}
    now = hub._now()
    if sync.get("error_at") and now - sync["error_at"] < RETRY_SECONDS:
        return False
    return now - (sync.get("at") or 0.0) >= SYNC_SECONDS


async def sync(hub: Any, list_id: str) -> LocalList | None:
    """Read the service's open tasks into the list, and send up what it does
    not have yet (module docstring). A failure is kept for the status and the
    list stays as it was."""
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
            remote = await service.open_tasks(local_list.remote_id)
            pending = [
                (item.uid, item.summary, item.status == "completed")
                for item in local_list.items
                if not item.remote_id
            ]
            # Sent up first, so the copy below already knows their ids.
            sent: dict[str, str] = {}
            for uid, summary, done in pending:
                sent[uid] = await service.add(local_list.remote_id, summary)
                if done:
                    await service.update(local_list.remote_id, sent[uid], done=True)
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
                 *, by: str = "") -> LocalList:
    """One of the `todo.*` services on a linked list: the service first, then
    Homeframe's copy. Raises TaskError when the service refuses: nothing has
    changed then."""
    from homeframe.standalone.hub import _find  # noqa: PLC0415 - the hub imports this module

    list_id = local_list.id
    async with _lock(hub, list_id):
        current = hub.config().list_(list_id)
        if current is None:
            raise TaskError("That list is gone.", code="not_found")
        service = backend_of(hub, current)
        remote_ids: dict[str, str] = {}
        try:
            if service_name == "add_item":
                summary = str(data.get("item") or "").strip()[:255]
                if summary and len(current.items) < MAX_ITEMS:
                    remote_ids["new"] = await service.add(current.remote_id, summary)
            elif service_name == "update_item":
                item = _find(current, data.get("item"))
                task_id = item.remote_id
                if not task_id:
                    # Added before the list was linked, not yet sent up.
                    task_id = await service.add(current.remote_id, item.summary)
                    remote_ids[item.uid] = task_id
                rename = str(data.get("rename") or "").strip()[:255] or None
                status = data.get("status")
                done = (status == "completed") if status in ("needs_action", "completed") else None
                if rename is not None or done is not None:
                    await service.update(current.remote_id, task_id, summary=rename, done=done)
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
            raise
        changed = hub.change_list(list_id, service_name, data, by=by, remote_ids=remote_ids)
        return changed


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
