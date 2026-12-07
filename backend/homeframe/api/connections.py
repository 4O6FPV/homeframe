"""Bring your own services: the accounts a household already has (#138).

Homeframe is where the home comes together, not where a family has to move its
life to. These connect what it already uses, with or without Home Assistant:

  GET    /api/connections                        each connection's health, in one list
  POST   /api/connections/dav                    Apple iCloud, Nextcloud or any CalDAV account
  PUT    /api/connections/dav/{id}               a new app password
  DELETE /api/connections/dav/{id}               disconnect: forget it and its calendars
  GET    /api/connections/dav/{id}/collections   its calendars and task lists to pick from
  POST   /api/connections/dav/{id}/calendars     add one of its calendars
  PUT    /api/connections/todoist                connect Todoist with an API token
  DELETE /api/connections/todoist                disconnect: its lists stay, unlinked
  GET    /api/connections/tasks/{source}/lists   a task manager's lists to pick from
  POST   /api/connections/tasks/link             keep a Homeframe list with one of them
  DELETE /api/connections/tasks/link/{list_id}   stop: the list stays, with its items
  POST   /api/connections/tasks/sync/{list_id}   read it from the service now
  PUT    /api/connections/paperless              connect Paperless-ngx: address, token, tags
  DELETE /api/connections/paperless
  POST   /api/connections/paperless/pull         look for documents with the inbox tag now
  PUT    /api/connections/dav/{id}/folder        Nextcloud: the folder inbox documents go to
  GET    /api/connections/documents              where an inbox item can be stored
  POST   /api/connections/documents/{item_id}    store an inbox item there, and mark it done

Every answer that changes something is the same shape as `/api/standalone`
(the admin's one state for calendars and lists). App passwords and tokens go
to the encrypted secret store and never come back: not in an answer, not in
the audit trail, not in a log line.
"""

from __future__ import annotations

import time
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.api.standalone import _public
from homeframe.auth.deps import get_context, require_admin
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.inbox.decide import admin_decider
from homeframe.panels.inbox import inbox_of
from homeframe.panels.inbox import public as inbox_public
from homeframe.standalone import caldav, health, ics, paperless, tasks
from homeframe.standalone.model import (
    PALETTE,
    CalendarSource,
    DavAccount,
    LocalList,
    PaperlessLink,
    StandaloneConfig,
    TodoistLink,
    slug,
)
from homeframe.storage.json_store import RecordNotFound

router = APIRouter(prefix="/api/connections", tags=["connections"])

MAX_DAV_ACCOUNTS = 10
MAX_CALENDARS = 30


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


def _feed_error(exc: ics.FeedError) -> HTTPException:
    # The words alone: the admin shows a refusal's detail as it is.
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


@router.get("")
async def connections(
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Every connected service and how it is doing (standalone/health.py)."""
    return {"connections": [item.public() for item in health.connections(ctx)]}


# --- CalDAV accounts: Apple iCloud, Nextcloud, any other server -----------------------


class DavBody(BaseModel):
    provider: Literal["icloud", "nextcloud", "caldav"] = "caldav"
    #: Not asked for iCloud (its address is always the same).
    url: str = Field(default="", max_length=2048)
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=400)


class DavPassword(BaseModel):
    password: str = Field(min_length=1, max_length=400)


def _dav_or_404(ctx: AppContext, account_id: str) -> DavAccount:
    account = ctx.local.config().dav_account(account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account")
    return account


def _collections(ctx: AppContext, account: DavAccount, found: list[caldav.Collection]) -> dict:
    config = ctx.local.config()
    calendars = {
        ctx.local.store.calendar_url(c.id): c.id
        for c in config.calendars
        if c.account == account.id
    }
    lists = {item.remote_id: item.id for item in config.lists if item.account == account.id}
    return {
        "calendars": [
            {**c.public(), "added": c.url in calendars, "id": calendars.get(c.url, "")}
            for c in found
            if c.events
        ],
        "lists": [
            {**c.public(), "added": c.url in lists, "id": lists.get(c.url, "")}
            for c in found
            if c.tasks
        ],
    }


@router.post("/dav")
async def connect_dav(
    body: DavBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Sign in with a user name and an app password, and find the calendars.

    Nothing is kept unless the server answers with them: a wrong password or
    address is said here, not found out later on an empty screen."""
    server = caldav.server_url(body.provider, body.url)
    if not ics.valid_url(server):
        raise _unprocessable("That is not a web address.")
    username = body.username.strip()
    config = ctx.local.config()
    if len(config.dav_accounts) >= MAX_DAV_ACCOUNTS:
        raise _unprocessable(f"{MAX_DAV_ACCOUNTS} accounts at most.")
    if any(a.server == server and a.username == username for a in config.dav_accounts):
        raise HTTPException(status.HTTP_409_CONFLICT, "That account is already connected.")
    try:
        found = await caldav.discover(
            server, username, body.password, transport=ctx.local._transport
        )
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    chosen: dict[str, str] = {}

    def add(config: StandaloneConfig) -> None:
        chosen["id"] = slug(f"{body.provider} dav", {a.id for a in config.dav_accounts})
        config.dav_accounts.append(
            DavAccount(
                id=chosen["id"],
                provider=body.provider,
                label=username,
                server=server,
                username=username,
                connected_at=time.time(),
            )
        )
        ctx.local.store.set_dav_password(chosen["id"], body.password)

    ctx.local.store.update(add)
    account = _dav_or_404(ctx, chosen["id"])
    ctx.local._dav_found[account.id] = (time.time(), found)
    ctx.audit.record(
        actor=admin.id, action="connections.dav.connect", request=request,
        detail={"id": account.id, "provider": body.provider},
    )
    return {
        "standalone": _public(ctx),
        "account": account.id,
        **_collections(ctx, account, found),
    }


@router.put("/dav/{account_id}")
async def change_dav_password(
    account_id: str,
    body: DavPassword,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """A new app password (the old one was revoked, or the Apple ID's password
    changed, which ends every app password)."""
    account = _dav_or_404(ctx, account_id)
    try:
        found = await caldav.discover(
            account.server, account.username, body.password, transport=ctx.local._transport
        )
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    ctx.local.store.set_dav_password(account.id, body.password)
    ctx.local.forget_dav(account.id)
    ctx.local._dav_found[account.id] = (time.time(), found)
    for source in ctx.local.config().calendars:
        if source.account == account.id:
            ctx.local.forget_feed(source.id)
    ctx.audit.record(
        actor=admin.id, action="connections.dav.password", request=request,
        detail={"id": account.id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.delete("/dav/{account_id}")
async def disconnect_dav(
    account_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _dav_or_404(ctx, account_id)
    removed: list[str] = []

    def apply(config: StandaloneConfig) -> None:
        removed.extend(c.id for c in config.calendars if c.account == account.id)
        config.calendars = [c for c in config.calendars if c.account != account.id]
        # Its task lists stay, with the items they had: only the link goes.
        _unlink(config, source="caldav", account=account.id)
        config.dav_accounts = [a for a in config.dav_accounts if a.id != account.id]

    ctx.local.store.update(apply)
    ctx.local.store.forget_dav(account.id)
    ctx.local.forget_dav(account.id)
    for calendar_id in removed:
        ctx.local.store.forget_calendar(calendar_id)
        ctx.local.forget_feed(calendar_id)
    ctx.audit.record(
        actor=admin.id, action="connections.dav.disconnect", request=request,
        detail={"id": account.id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.get("/dav/{account_id}/collections")
async def dav_collections(
    account_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _dav_or_404(ctx, account_id)
    try:
        found = await ctx.local.dav_collections(account)
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    return _collections(ctx, account, found)


class DavCalendarBody(BaseModel):
    #: One of the addresses the account's own list gave: nothing else is read
    #: with its password.
    url: str = Field(min_length=1, max_length=2048)
    name: str = Field(default="", max_length=60)
    colour: str | None = None
    person: str = Field(default="", max_length=64)
    refresh_minutes: int = 15
    #: Events can be added and changed from Homeframe (when the account may).
    writable: bool = True


@router.post("/dav/{account_id}/calendars")
async def add_dav_calendar(
    account_id: str,
    body: DavCalendarBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _dav_or_404(ctx, account_id)
    try:
        found = await ctx.local.dav_collections(account)
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    remote = next((c for c in found if c.url == body.url and c.events), None)
    if remote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That calendar is not in the account.")
    config = ctx.local.config()
    if any(
        c.account == account.id and ctx.local.store.calendar_url(c.id) == remote.url
        for c in config.calendars
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "That calendar is already added.")
    if len(config.calendars) >= MAX_CALENDARS:
        raise _unprocessable(f"That is a lot of calendars: {MAX_CALENDARS} at most.")
    name = (body.name or remote.name or "Calendar").strip()[:60]
    whose = ctx.people.get(body.person) if body.person else None
    colour = (
        body.colour
        or (whose.colour if whose is not None else None)
        or remote.colour
        or PALETTE[len(config.calendars) % len(PALETTE)]
    )
    try:
        source = CalendarSource(
            id="new", name=name, kind="caldav", colour=colour, person=body.person,
            refresh_minutes=body.refresh_minutes, username=account.username,
            account=account.id, writable=body.writable and remote.writable,
        )
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc

    def add(config: StandaloneConfig) -> None:
        new_id = slug(name, {c.id for c in config.calendars})
        config.calendars.append(source.model_copy(update={"id": new_id}))
        ctx.local.store.set_calendar_url(new_id, remote.url)

    ctx.local.store.update(add)
    ctx.audit.record(
        actor=admin.id, action="standalone.calendar.add", request=request,
        detail={"kind": "caldav", "account": account.id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


# --- task managers: Todoist, Microsoft To Do, CalDAV task lists (standalone/tasks.py) ------

MAX_LISTS = 20
TaskSource = Literal["todoist", "microsoft_todo", "caldav"]


class TodoistBody(BaseModel):
    token: str = Field(min_length=8, max_length=200)


@router.put("/todoist")
async def connect_todoist(
    body: TodoistBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """Keep the token only if Todoist answers to it."""
    token = body.token.strip()
    try:
        found = await tasks.Todoist(token, ctx.local._transport).lists()
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    ctx.local.store.set_service_token("todoist", token)

    def apply(config: StandaloneConfig) -> None:
        config.todoist = TodoistLink(connected_at=time.time())

    ctx.local.store.update(apply)
    ctx.local.service_errors.pop("todoist", None)
    ctx.local.service_checked["todoist"] = time.time()
    ctx.audit.record(
        actor=admin.id, action="connections.todoist.connect", request=request, detail={}
    )
    ctx.local.poke()
    return {"standalone": _public(ctx), "lists": _task_lists(ctx, "todoist", "", found)}


def _unlink(config: StandaloneConfig, *, source: str, account: str = "") -> list[str]:
    """Every list kept with `source` (and `account`) becomes Homeframe's alone,
    with the items it has; their ids."""
    done: list[str] = []
    for item in config.lists:
        if item.source == source and (not account or item.account == account):
            item.source, item.account, item.remote_id, item.synced_at = "", "", "", 0.0
            for entry in item.items:
                entry.remote_id = ""
            done.append(item.id)
    return done


@router.delete("/todoist")
async def disconnect_todoist(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    unlinked: list[str] = []

    def apply(config: StandaloneConfig) -> None:
        unlinked.extend(_unlink(config, source="todoist"))
        config.todoist = None

    ctx.local.store.update(apply)
    ctx.local.store.forget_service("todoist")
    ctx.local.service_errors.pop("todoist", None)
    ctx.local.service_checked.pop("todoist", None)
    for list_id in unlinked:
        ctx.local.forget_list_sync(list_id)
    ctx.audit.record(
        actor=admin.id, action="connections.todoist.disconnect", request=request, detail={}
    )
    await ctx.local.sources_changed()
    return _public(ctx)


def _task_lists(
    ctx: AppContext, source: str, account: str, found: list[tasks.RemoteList]
) -> list[dict[str, Any]]:
    linked = {
        item.remote_id: item.id
        for item in ctx.local.config().lists
        if item.source == source and item.account == account
    }
    return [
        {
            **remote.public(),
            "linked": linked.get(remote.id, ""),
            # Home Assistant already has this list through its own integration:
            # use that one on the boards, and nothing shows twice.
            "in_home_assistant": tasks.ha_twin(ctx, source, remote.name),
        }
        for remote in found
    ]


@router.get("/tasks/{source}/lists")
async def task_lists(
    source: TaskSource,
    account: str = "",
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    try:
        found = await tasks.backend(ctx.local, source, account).lists()
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    return {"lists": _task_lists(ctx, source, account, found)}


class LinkBody(BaseModel):
    source: TaskSource
    #: Microsoft To Do: the signed-in account; CalDAV: the account. Not for Todoist.
    account: str = Field(default="", max_length=40)
    remote_id: str = Field(min_length=1, max_length=2048)
    #: A Homeframe list to keep with it (its items are sent up); empty makes a new one.
    list_id: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=60)
    kind: Literal["shopping", "todo"] = "todo"
    #: Link it although Home Assistant already has the same list.
    anyway: bool = False


@router.post("/tasks/link")
async def link_list(
    body: LinkBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    try:
        found = await tasks.backend(ctx.local, body.source, body.account).lists()
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    remote = next((item for item in found if item.id == body.remote_id), None)
    if remote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That list is not in the account.")
    config = ctx.local.config()
    if any(
        item.source == body.source and item.account == body.account
        and item.remote_id == remote.id
        for item in config.lists
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "That list is already linked.")
    twin = tasks.ha_twin(ctx, body.source, remote.name)
    if twin and not body.anyway:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Home Assistant already has this list as {twin}. Use that one on your boards, "
            "or link it here anyway.",
        )
    if body.list_id:
        existing = config.list_(body.list_id)
        if existing is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such list")
        if existing.source:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "That list is already kept somewhere else."
            )
    elif len(config.lists) >= MAX_LISTS:
        raise _unprocessable(f"{MAX_LISTS} lists at most.")
    chosen: dict[str, str] = {}

    def apply(config: StandaloneConfig) -> None:
        target = config.list_(body.list_id) if body.list_id else None
        if target is None:
            name = (body.name or remote.name or "List").strip()[:60]
            target = LocalList(
                id=slug(name, {item.id for item in config.lists}), name=name, kind=body.kind
            )
            config.lists.append(target)
        target.source, target.account, target.remote_id = body.source, body.account, remote.id
        chosen["id"] = target.id

    ctx.local.store.update(apply)
    ctx.audit.record(
        actor=admin.id, action="connections.tasks.link", request=request,
        detail={"list": chosen["id"], "source": body.source},
    )
    await ctx.local.sources_changed()
    # The first sync now: what is there comes down, what was here goes up.
    await tasks.sync(ctx.local, chosen["id"])
    return _public(ctx)


def _linked_or_404(ctx: AppContext, list_id: str) -> LocalList:
    found = ctx.local.config().list_(list_id)
    if found is None or not found.source:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such linked list")
    return found


@router.delete("/tasks/link/{list_id}")
async def unlink_list(
    list_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    _linked_or_404(ctx, list_id)

    def apply(config: StandaloneConfig) -> None:
        target = config.list_(list_id)
        if target is not None:
            target.source, target.account, target.remote_id, target.synced_at = "", "", "", 0.0
            for entry in target.items:
                entry.remote_id = ""

    ctx.local.store.update(apply)
    ctx.local.forget_list_sync(list_id)
    ctx.audit.record(
        actor=admin.id, action="connections.tasks.unlink", request=request,
        detail={"list": list_id},
    )
    await ctx.local.sources_changed()
    return _public(ctx)


@router.post("/tasks/sync/{list_id}")
async def sync_list(
    list_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    _linked_or_404(ctx, list_id)
    ctx.local._list_sync.pop(list_id, None)
    await tasks.sync(ctx.local, list_id)
    return _public(ctx)


# --- documents: Paperless-ngx and a Nextcloud folder, beside the household inbox ----------


class PaperlessBody(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    #: None keeps the stored one (the form never shows it back).
    token: str | None = Field(default=None, max_length=400)
    tags: list[str] = Field(default_factory=list, max_length=10)
    inbox_tag: str = Field(default="", max_length=60)


def _same_host(one: str, other: str) -> bool:
    try:
        a, b = httpx.URL(one), httpx.URL(other)
    except (httpx.InvalidURL, ValueError):
        return False
    return (a.scheme, a.host, a.port) == (b.scheme, b.host, b.port)


@router.put("/paperless")
async def connect_paperless(
    body: PaperlessBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    url = paperless.base_url(body.url)
    existing = ctx.local.config().paperless
    token = (body.token or "").strip()
    if not token:
        if existing is None or not _same_host(existing.url, url):
            # The stored token is never sent to a server it was not typed for.
            raise _unprocessable("Enter the API token for that address.")
        token = ctx.local.store.service_token("paperless")
    try:
        await paperless.check(url, token, transport=ctx.local._transport)
    except ics.FeedError as exc:
        raise _feed_error(exc) from exc
    try:
        link = PaperlessLink(
            url=url, tags=body.tags, inbox_tag=body.inbox_tag.strip(),
            connected_at=existing.connected_at if existing else time.time(),
            seen=existing.seen if existing and _same_host(existing.url, url) else [],
        )
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    ctx.local.store.set_service_token("paperless", token)

    def apply(config: StandaloneConfig) -> None:
        config.paperless = link

    ctx.local.store.update(apply)
    ctx.local.service_errors.pop("paperless", None)
    ctx.local.service_checked["paperless"] = time.time()
    ctx.local.service_pulled.pop("paperless", None)
    ctx.audit.record(
        actor=admin.id, action="connections.paperless.connect", request=request, detail={}
    )
    ctx.local.poke()
    return _public(ctx)


@router.delete("/paperless")
async def disconnect_paperless(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    def apply(config: StandaloneConfig) -> None:
        config.paperless = None

    ctx.local.store.update(apply)
    ctx.local.store.forget_service("paperless")
    for kept in (ctx.local.service_errors, ctx.local.service_checked, ctx.local.service_pulled):
        kept.pop("paperless", None)
    ctx.audit.record(
        actor=admin.id, action="connections.paperless.disconnect", request=request, detail={}
    )
    return _public(ctx)


@router.post("/paperless/pull")
async def pull_paperless(
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    if ctx.local.config().paperless is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paperless-ngx is not connected.")
    brought = await paperless.pull(ctx, force=True)
    error = ctx.local.service_errors.get("paperless", "")
    if error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error)
    return {"brought": brought}


class FolderBody(BaseModel):
    #: "" stops storing documents in this Nextcloud.
    folder: str = Field(default="", max_length=300)


@router.put("/dav/{account_id}/folder")
async def set_dav_folder(
    account_id: str,
    body: FolderBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    account = _dav_or_404(ctx, account_id)
    if account.provider != "nextcloud":
        raise _unprocessable("Documents can be stored in a Nextcloud account only.")
    folder = body.folder.strip().strip("/")
    if folder and not caldav.valid_folder(folder):
        raise _unprocessable("That is not a folder name.")

    def apply(config: StandaloneConfig) -> None:
        found = config.dav_account(account_id)
        if found is not None:
            found.folder = folder

    ctx.local.store.update(apply)
    ctx.audit.record(
        actor=admin.id, action="connections.dav.folder", request=request,
        detail={"id": account.id},
    )
    return _public(ctx)


def _destinations(ctx: AppContext) -> list[dict[str, str]]:
    config = ctx.local.config()
    out: list[dict[str, str]] = []
    if config.paperless is not None:
        out.append({"service": "paperless", "account": "", "name": "Paperless-ngx",
                    "where": ics.redact_url(config.paperless.url)})
    for account in config.dav_accounts:
        if account.provider == "nextcloud" and account.folder:
            out.append({"service": "nextcloud", "account": account.id, "name": "Nextcloud",
                        "where": account.folder})
    return out


@router.get("/documents")
async def document_destinations(
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    return {"destinations": _destinations(ctx)}


class StoreBody(BaseModel):
    service: Literal["paperless", "nextcloud"]
    #: Nextcloud: which account.
    account: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=120)
    #: Paperless-ngx: tags for this document, besides the household's own.
    tags: list[str] = Field(default_factory=list, max_length=10)


@router.post("/documents/{item_id}")
async def store_document(
    item_id: str,
    body: StoreBody,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    """An inbox item the admin has looked at, stored where the household keeps
    its papers, and marked done. The file stays in the inbox until deleted."""
    inbox = inbox_of(ctx)
    try:
        path, record = inbox.file(item_id)
    except RecordNotFound:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That item is no longer in the inbox."
        ) from None
    # Only the original can be stored: a pasted text has none, and the
    # retention setting deletes it after a while (store it before then).
    if not record.get("ext"):
        raise _unprocessable("A pasted text has no file to store.")
    if path is None or not path.exists():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "That item's file was deleted (the inbox retention setting).",
        )
    try:
        if body.service == "paperless":
            stored = await paperless.store_item(
                ctx, item_id, title=body.title, tags=body.tags, by=admin_decider(admin).name
            )
        else:
            account = _dav_or_404(ctx, body.account)
            if account.provider != "nextcloud" or not account.folder:
                raise _unprocessable("Name a folder for that Nextcloud first.")
            name = (body.title or str(record.get("name") or "") or f"inbox-{record['id']}")
            if not name.lower().endswith(f".{record['ext']}"):
                name = f"{name}.{record['ext']}"
            kept = await caldav.put_file(
                account.server, account.username, ctx.local.store.dav_password(account.id),
                account.folder, name, path.read_bytes(),
                content_type=str(record["content_type"]), transport=ctx.local._transport,
            )
            stored = inbox.filed(
                item_id, {"service": "nextcloud", "at": time.time(), "name": kept},
                by=admin_decider(admin).name,
            )
    except ics.FeedError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    except Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    ctx.audit.record(
        actor=admin.id, action="connections.documents.store", request=request,
        detail={"item": item_id, "service": body.service},
    )
    return inbox_public(stored)
