"""The household inbox's settings, for the admin (inbox/settings.py).

  GET  /api/inbox-settings            the settings (a key or a password only as "one is stored")
  PUT  /api/inbox-settings            save them
  GET  /api/inbox-settings/choices    AI Task entities, calendars, lists: what the forms offer
  POST /api/inbox-settings/test       read a short made-up note with the chosen reader
  POST /api/inbox-settings/test-email sign in to the mailbox once
  GET  /api/inbox-settings/telegram   the bot's name and state, who is linked, who could be
  POST /api/inbox-settings/telegram/code         a one-time link code for one person
  DELETE /api/inbox-settings/telegram/links/{user} unlink someone
  POST /api/inbox-settings/test-telegram         ask Telegram who the bot is
  GET  /api/inbox-settings/telegram/me           for anyone signed in: whether the house
                                                 has a bot, its name, whether they are linked
  POST /api/inbox-settings/telegram/me/code      a link code for themselves only
  GET/POST/DELETE /api/inbox-settings/signal/...  the same for Signal (inbox/signal_bot.py),
                                                 and POST /test-signal

Its own prefix, not under /api/inbox/: there `{id}` routes would take "settings".
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator

from homeframe.auth.deps import current_user, get_context, require_admin, require_csrf
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.inbox.settings import TOKEN_PATTERN, InboxSettings, settings_of

log = get_logger(__name__)
router = APIRouter(prefix="/api/inbox-settings", tags=["inbox"])

#: What the Test button reads: made up, so nothing of the house is sent.
SAMPLE = ("Soccer practice every Tuesday at 5:30 PM at the community field, "
          "starting next week. Bring shin guards and a water bottle.")


class SettingsBody(InboxSettings):
    #: None keeps the stored key or password; "" forgets it.
    openai_key: str | None = Field(default=None, max_length=500)
    imap_password: str | None = Field(default=None, max_length=500)
    telegram_token: str | None = Field(default=None, max_length=100)

    @field_validator("telegram_token")
    @classmethod
    def _token(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if value and not re.fullmatch(TOKEN_PATTERN, value):
            raise ValueError("That is not a bot token. BotFather gives one like "
                             "123456789:AA… (numbers, a colon, then letters).")
        return value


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
    chosen = InboxSettings.model_validate(body.model_dump(
        exclude={"openai_key", "imap_password", "telegram_token"}))
    store = settings_of(ctx)
    before = store.get()
    store.save(chosen, openai_key=body.openai_key, imap_password=body.imap_password,
               telegram_token=body.telegram_token)
    if body.telegram_token is not None or chosen.telegram != before.telegram:
        from homeframe.inbox.telegram import bot_of

        bot_of(ctx).settings_changed(token_changed=body.telegram_token is not None)
    if chosen.signal != before.signal:
        from homeframe.inbox import signal_bot

        signal_bot.bot_of(ctx).settings_changed()
    if chosen.wall_approvals != before.wall_approvals:
        # The Features list says what the house uses (features/gates.py).
        from homeframe.features.gates import switch_on_use
        from homeframe.inbox.settings import WALL_FEATURE

        switch_on_use(ctx, WALL_FEATURE, chosen.wall_approvals)
    ctx.audit.record(
        actor=f"user:{admin.id}", action="inbox.settings", request=request,
        detail={"provider": chosen.provider, "was": before.provider,
                "retention_days": chosen.retention_days, "email": chosen.email.enabled,
                "wall_approvals": chosen.wall_approvals,
                "telegram": chosen.telegram.enabled, "signal": chosen.signal.enabled},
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


# --- Telegram (inbox/telegram.py) ----------------------------------------------


def _signed_in(user: User | None) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    return user


@router.get("/telegram/me")
def my_telegram(
    ctx: AppContext = Depends(get_context), user: User | None = Depends(current_user)
) -> dict[str, Any]:
    """Someone's own Account page: nothing about anyone else, never the token."""
    from homeframe.inbox.telegram import bot_of

    me = _signed_in(user)
    store = settings_of(ctx)
    on = store.get().telegram.enabled and bool(store.telegram_token())
    bot = bot_of(ctx)
    return {
        "enabled": on,
        "bot": str(bot.state().get("bot") or "") if on else "",
        "linked": on and any(p["user"] == me.id for p in bot.linked()),
    }


@router.post("/telegram/me/code")
def my_telegram_code(
    request: Request, ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user), _csrf: None = Depends(require_csrf),
) -> dict[str, Any]:
    from homeframe.inbox.telegram import bot_of

    me = _signed_in(user)
    made = bot_of(ctx).make_code(me.id)
    ctx.audit.record(actor=f"user:{me.id}", action="inbox.telegram_code", target=me.id,
                     request=request)
    return made


@router.get("/telegram")
def telegram_state(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.inbox.telegram import bot_of

    bot = bot_of(ctx)
    state = bot.state()
    people = []
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is not None:
            people.append({"id": user.id, "name": user.name or user.id})
    return {
        "bot": str(state.get("bot") or ""),
        "error": str(state.get("error") or ""),
        "linked": bot.linked(),
        "people": sorted(people, key=lambda p: p["name"].casefold()),
    }


class CodeBody(BaseModel):
    user: str = Field(min_length=1, max_length=128)


@router.post("/telegram/code")
def telegram_code(
    body: CodeBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    from homeframe.inbox.telegram import bot_of

    made = bot_of(ctx).make_code(body.user)
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.telegram_code", target=body.user,
                     request=request)
    return made


@router.delete("/telegram/links/{user_id}")
def telegram_unlink(
    user_id: str, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    from homeframe.inbox.telegram import bot_of

    gone = bot_of(ctx).unlink(user_id)
    if gone:
        ctx.audit.record(actor=f"user:{admin.id}", action="inbox.telegram_unlink",
                         target=user_id, request=request)
    return {"ok": gone}


@router.post("/test-telegram")
async def test_telegram(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.inbox.telegram import check

    return {"ok": True, "message": await check(ctx)}


# --- Signal (inbox/signal_bot.py): the same links and codes as Telegram ---------


def _signal_on(ctx: AppContext) -> bool:
    signal = settings_of(ctx).get().signal
    return signal.enabled and bool(signal.url and signal.number)


@router.get("/signal/me")
def my_signal(
    ctx: AppContext = Depends(get_context), user: User | None = Depends(current_user)
) -> dict[str, Any]:
    """Someone's own Account page: the household's number, and whether they are linked."""
    from homeframe.inbox.signal_bot import bot_of

    me = _signed_in(user)
    on = _signal_on(ctx)
    return {
        "enabled": on,
        "bot": settings_of(ctx).get().signal.number if on else "",
        "linked": on and any(p["user"] == me.id for p in bot_of(ctx).linked()),
    }


@router.post("/signal/me/code")
def my_signal_code(
    request: Request, ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user), _csrf: None = Depends(require_csrf),
) -> dict[str, Any]:
    from homeframe.inbox.signal_bot import bot_of

    me = _signed_in(user)
    made = bot_of(ctx).make_code(me.id)
    ctx.audit.record(actor=f"user:{me.id}", action="inbox.signal_code", target=me.id,
                     request=request)
    return made


@router.get("/signal")
def signal_state(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.inbox.signal_bot import bot_of

    bot = bot_of(ctx)
    people = []
    for user_id in ctx.users.list_ids():
        user = ctx.users.get(user_id)
        if user is not None:
            people.append({"id": user.id, "name": user.name or user.id})
    return {
        "bot": settings_of(ctx).get().signal.number,
        "error": str(bot.state().get("error") or ""),
        "linked": bot.linked(),
        "people": sorted(people, key=lambda p: p["name"].casefold()),
    }


@router.post("/signal/code")
def signal_code(
    body: CodeBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    from homeframe.inbox.signal_bot import bot_of

    made = bot_of(ctx).make_code(body.user)
    ctx.audit.record(actor=f"user:{admin.id}", action="inbox.signal_code", target=body.user,
                     request=request)
    return made


@router.delete("/signal/links/{user_id}")
def signal_unlink(
    user_id: str, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    from homeframe.inbox.signal_bot import bot_of

    gone = bot_of(ctx).unlink(user_id)
    if gone:
        ctx.audit.record(actor=f"user:{admin.id}", action="inbox.signal_unlink",
                         target=user_id, request=request)
    return {"ok": gone}


@router.post("/test-signal")
async def test_signal(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    from homeframe.inbox.signal_bot import check

    return {"ok": True, "message": await check(ctx)}
