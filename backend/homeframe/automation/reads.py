"""The read actions (scope `read`): what an automation or an assistant may look
at before it acts. Reads are never audited; nothing changes."""

from __future__ import annotations

import time
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from homeframe.automation.core import Caller, action
from homeframe.automation.lists import find_list, list_items, lists_of
from homeframe.automation.scopes import READ
from homeframe.automation.targets import screens_listing


class Nothing(BaseModel):
    pass


@action(
    "get_screens", scope=READ, model=Nothing, title="List the screens",
    description="""Every screen (walls, tablets and TVs) with its id, room and whether it
    is online, and the house's rooms. Read this to learn the ids other actions take.""",
    write=False,
)
async def screens(ctx: Any, body: Nothing, caller: Caller) -> dict[str, Any]:
    return screens_listing(ctx)


@action(
    "get_rooms", scope=READ, model=Nothing, title="List the rooms",
    description="The house's rooms, with their ids, and the screens in each.",
    write=False,
)
async def rooms(ctx: Any, body: Nothing, caller: Caller) -> dict[str, Any]:
    listing = screens_listing(ctx)
    return {
        "rooms": [
            {**room, "screens": [s["id"] for s in listing["screens"] if s["room"] == room["id"]]}
            for room in listing["rooms"]
        ]
    }


@action(
    "get_lists", scope=READ, model=Nothing, title="List the lists",
    description="Every shopping and to-do list the screens can show, with how many items are open.",
    write=False,
)
async def lists(ctx: Any, body: Nothing, caller: Caller) -> dict[str, Any]:
    return {"lists": lists_of(ctx)}


class ListRef(BaseModel):
    list: str = Field(min_length=1, max_length=255, description="The list's id or name.")


@action(
    "get_list", scope=READ, model=ListRef, title="Read a list",
    description="One list's items, open and ticked off.",
    write=False,
)
async def list_(ctx: Any, body: ListRef, caller: Caller) -> dict[str, Any]:
    found = find_list(ctx, body.list)
    return {**found, "items": await list_items(ctx, found["id"])}


@action(
    "get_notes", scope=READ, model=Nothing, title="List the notes",
    description="The family notes on the screens now, with their ids and rooms.",
    write=False,
)
async def notes(ctx: Any, body: Nothing, caller: Caller) -> dict[str, Any]:
    import json

    from homeframe.tv import notes as tv_notes

    now = time.time()
    out = []
    for note in tv_notes.listing():
        expires = note.get("expires") or 0
        if expires and expires < now:
            continue
        try:
            note_rooms = json.loads(note.get("rooms") or "[]")
        except ValueError:
            note_rooms = []
        out.append({"id": note["id"], "text": note["text"], "rooms": note_rooms,
                    "expires": expires or None})
    return {"notes": out}


@action(
    "get_timers", scope=READ, model=Nothing, title="List the timers",
    description="The timers running, paused or gone off, with their ids and seconds left.",
    write=False,
)
async def timers(ctx: Any, body: Nothing, caller: Caller) -> dict[str, Any]:
    from homeframe.cook.service import cook_of

    state = cook_of(ctx).state()
    return {"timers": state.get("timers") or []}


@action(
    "get_countdowns", scope=READ, model=Nothing, title="List the countdowns",
    description="Every countdown, and the ones the screens show now with the days left.",
    write=False,
)
async def countdowns(ctx: Any, body: Nothing, caller: Caller) -> dict[str, Any]:
    from homeframe.standalone import countdowns as showing

    every = ctx.local.config().countdowns
    return {
        "countdowns": [c.model_dump(mode="json") for c in every],
        "showing": showing.showing(every, date.today()),
    }
