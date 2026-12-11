"""The household inbox's settings, for the admin (inbox/settings.py).

  GET  /api/inbox-settings            the settings (a key or a password only as "one is stored")
  PUT  /api/inbox-settings            save them
  GET  /api/inbox-settings/choices    AI Task entities, calendars, lists: what the forms offer
  POST /api/inbox-settings/test       read a short made-up note with the chosen reader
  POST /api/inbox-settings/test-email sign in to the mailbox once

Its own prefix, not under /api/inbox/: there `{id}` routes would take "settings".
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.inbox.settings import InboxSettings, settings_of

log = get_logger(__name__)
router = APIRouter(prefix="/api/inbox-settings", tags=["inbox"])

#: What the Test button reads: made up, so nothing of the house is sent.
SAMPLE = ("Soccer practice every Tuesday at 5:30 PM at the community field, "
          "starting next week. Bring shin guards and a water bottle.")


class SettingsBody(InboxSettings):
    #: None keeps the stored key or password; "" forgets it.
    openai_key: str | None = Field(default=None, max_length=500)
    imap_password: str | None = Field(default=None, max_length=500)


@router.get("")
def get_settings(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return settings_of(ctx).to_public()


@router.put("")
def put_settings(
    body: SettingsBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    chosen = InboxSettings.model_validate(body.model_dump(exclude={"openai_key",
                                                                   "imap_password"}))
    store = settings_of(ctx)
    before = store.get()
    store.save(chosen, openai_key=body.openai_key, imap_password=body.imap_password)
    if chosen.wall_approvals != before.wall_approvals:
        # The Features list says what the house uses (features/gates.py).
        from homeframe.features.gates import switch_on_use
        from homeframe.inbox.settings import WALL_FEATURE

        switch_on_use(ctx, WALL_FEATURE, chosen.wall_approvals)
    ctx.audit.record(
        actor=f"user:{admin.id}", action="inbox.settings", request=request,
        detail={"provider": chosen.provider, "was": before.provider,
                "retention_days": chosen.retention_days, "email": chosen.email.enabled,
                "wall_approvals": chosen.wall_approvals},
    )
    return store.to_public()


@router.get("/choices")
async def choices(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.inbox.household import gather
    from homeframe.panels import quick

    house = await gather(ctx, settings_of(ctx).get().default_calendar)
    ai = [{"id": e.entity_id, "name": e.name or e.entity_id}
          for e in quick._entities(ctx, "ai_task")]  # noqa: SLF001
    return {
        "ai_tasks": ai,
        "calendars": [{"id": i, "name": n} for i, n in house.calendars],
        "lists": [{"id": i, "name": n} for i, n in house.lists],
        "meals": house.meals,
        "people": [{"id": m.id, "name": m.name, "kid": m.kid} for m in house.members],
        "zone": house.zone,
        "ha": bool(getattr(ctx, "ha", None) and ctx.ha.is_connected),
    }


@router.post("/test")
async def test_reader(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    """Read SAMPLE with the saved reader; what it proposed, or why it could not."""
    from homeframe.inbox import prompt, proposals
    from homeframe.inbox.household import gather
    from homeframe.inbox.readers import Document, ReadFailed
    from homeframe.inbox.service import reader_for

    reader = reader_for(ctx)
    if reader is None:
        raise Invalid("Choose who reads the inbox, and save, first.")
    house = await gather(ctx, settings_of(ctx).get().default_calendar)
    try:
        answer = await reader.read(Document(prompt.instructions(house, text=SAMPLE)))
        _, found = proposals.build(answer, house)
    except ReadFailed as exc:
        # ReadFailed carries words written for people (inbox/readers.py).
        return {"ok": False, "message": exc.args[0] if exc.args else "It could not be read."}
    except ValueError:
        # An answer in the wrong shape: say so plainly, and keep the detail in the log.
        log.warning("inbox_test_answer_unreadable", exc_info=True)
        return {"ok": False, "message": "The AI answered, but not in a form Homeframe could read."}
    titles = [f"{p['title']}{' (' + p['repeat'] + ')' if p.get('repeat') else ''}"
              for p in found]
    return {"ok": True, "message": "It read the test note: " + ("; ".join(titles) or
                                                               "nothing to add.")}


@router.post("/test-email")
async def test_email(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.inbox.email import check

    return {"ok": True, "message": await check(ctx)}
