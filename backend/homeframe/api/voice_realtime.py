"""Realtime voice, for the admin and for the screens (#241, voice/realtime/).

  GET  /api/voice/realtime          the settings (a key only as "one is stored"),
                                    which AI does what (catalog.py), the screens to pick
  PUT  /api/voice/realtime          save them (an adult's "may reach locks" is kept with
                                    who and when)
  POST /api/voice/realtime/test     one made-up typed question to the chosen provider:
                                    how long until its voice started, and what it said
  WS   /api/voice/realtime/session  a screen's conversation (session.py says the frames)
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin, ws_origin_allowed
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.voice.realtime import providers as realtime_providers
from homeframe.voice.realtime import screens as realtime_screens
from homeframe.voice.realtime.catalog import PROVIDERS
from homeframe.voice.realtime.settings import RealtimeSettings, grant, settings_of
from homeframe.voice.realtime.warm import pool_of

log = get_logger(__name__)
router = APIRouter(prefix="/api/voice/realtime", tags=["voice"])

#: The Test button's question: made up, so nothing of the house is sent.
SAMPLE = "In one short sentence, what is a good name for a goldfish?"


class SettingsBody(BaseModel):
    enabled: bool = False
    provider: str = Field(default="openai", pattern=r"^(openai|gemini)$")
    model: str = Field(default="", max_length=80)
    voice: str = Field(default="", max_length=40)
    screens: list[str] = Field(default_factory=list, max_length=64)
    follow_up: str = Field(default="asked", pattern=r"^(asked|always)$")
    #: An adult's explicit yes to locks, the garage and the alarm.
    allow_sensitive: bool = False
    #: None keeps the stored key; "" forgets it.
    keys: dict[str, str | None] = Field(default_factory=dict)


def _screens(ctx: AppContext) -> list[dict[str, Any]]:
    """The screens that can use it: wall screens with Homeframe's agent. A
    tablet's app has no realtime side yet and keeps Home Assistant's."""
    from homeframe.panels.av import is_wall

    try:
        panels = ctx.panels.list()
    except Exception:  # noqa: BLE001 - no screens store: nothing to pick
        return []
    return [_screen(ctx, p) for p in panels if is_wall(p)]


def _screen(ctx: AppContext, panel: Any) -> dict[str, Any]:
    """A screen to pick, with whether its voice assistant is on (realtime
    starts at its wake word) and whether it hands the wake word over now
    (None: it has not said; False: its satellite has no hand-over yet)."""
    from homeframe.panels.android import voice_settings

    try:
        voice_on = bool(voice_settings(panel, ctx).get("enabled"))
    except Exception:  # noqa: BLE001 - a record of another shape: not on
        voice_on = False
    status = (getattr(ctx, "av", {}) or {}).get(panel.id, {}).get("voice") or {}
    handing = status.get("realtime") if isinstance(status, dict) else None
    return {"id": panel.id, "name": panel.name, "kind": panel.platform,
            "voice_on": voice_on, "hands_over": handing}


def _is_kid(ctx: AppContext, user: User) -> bool:
    from homeframe.voice.scoped import _person_record

    record = _person_record(ctx, user.person_entity_id) if user.person_entity_id else None
    return bool(getattr(record, "kid", False))


def _public(ctx: AppContext) -> dict[str, Any]:
    return {**settings_of(ctx).to_public(),
            "providers": [p.public() for p in PROVIDERS],
            "screen_choices": _screens(ctx),
            "fallback": realtime_screens.fallback(ctx),
            # The screens with a connection opened ahead now (warm.py).
            "warm": pool_of(ctx).held}


@router.get("")
def get_settings(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return _public(ctx)


@router.put("")
def put_settings(
    body: SettingsBody, request: Request, ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    store = settings_of(ctx)
    before = store.get()
    known = {s["id"] for s in _screens(ctx)}
    screens = [s for s in dict.fromkeys(body.screens) if s in known]
    sensitive = before.sensitive
    if body.allow_sensitive and sensitive is None:
        if _is_kid(ctx, admin):
            raise HTTPException(status_code=403, detail="Only an adult can allow this.")
        sensitive = grant(admin.id)
    elif not body.allow_sensitive:
        sensitive = None
    try:
        chosen = RealtimeSettings(enabled=body.enabled, provider=body.provider,  # type: ignore[arg-type]
                                  model=body.model.strip(), voice=body.voice.strip(),
                                  screens=screens, follow_up=body.follow_up,  # type: ignore[arg-type]
                                  sensitive=sensitive)
    except ValueError as exc:
        raise Invalid("That model or voice name is not one we can use.") from exc
    keys = {name: (value.strip() if isinstance(value, str) else None)
            for name, value in body.keys.items() if name in ("openai", "gemini")}
    store.save(chosen, keys=keys)
    # A new key or provider is tried again at the next wake word.
    realtime_screens.health_of(ctx).ok()
    # Each screen whose `realtime` may have changed hears it now; every wall
    # when the follow-up setting changed (Home Assistant's pipeline uses it too).
    walls = [s["id"] for s in _screens(ctx)] if before.follow_up != chosen.follow_up else []
    realtime_screens.tell_screens(ctx, [*before.screens, *chosen.screens, *walls])
    ctx.audit.record(
        actor=f"user:{admin.id}", action="voice.realtime", request=request,
        detail={"enabled": chosen.enabled, "provider": chosen.provider,
                "screens": len(chosen.screens), "follow_up": chosen.follow_up,
                "sensitive": chosen.sensitive is not None,
                "sensitive_was": before.sensitive is not None,
                "keys_changed": sorted(k for k, v in keys.items() if v is not None)},
    )
    return _public(ctx)


@router.post("/test")
async def test_provider(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    store = settings_of(ctx)
    settings = store.get()
    key = store.key(settings.provider)
    if not key:
        raise Invalid("Add the provider's key, and save, first.")
    provider = realtime_providers.make_provider(settings.provider, key,
                                                settings.chosen_model())
    started = time.monotonic()
    first: float | None = None
    said = ""
    try:
        await provider.open(instructions="You are a friendly home assistant. Be brief.",
                            tools=(), voice=settings.chosen_voice())
        sent = time.monotonic()
        await provider.send_text(SAMPLE)

        async def listen() -> None:
            nonlocal first, said
            async for event in provider.events():
                if event.kind == "audio" and first is None:
                    first = time.monotonic() - sent
                elif event.kind == "transcript_out":
                    said = event.text
                elif event.kind == "error":
                    raise realtime_providers.ProviderError(event.text)
                if event.kind == "turn_done":
                    return

        await asyncio.wait_for(listen(), timeout=20)
    except (realtime_providers.ProviderError, TimeoutError, OSError) as exc:
        log.info("realtime_voice_test_failed", provider=settings.provider,
                 kind=type(exc).__name__)
        realtime_screens.health_of(ctx).failed(settings.provider, _failure(exc))
        return {"ok": False, "message": _failure(exc)}
    except Exception as exc:  # noqa: BLE001 - a refused key looks like a closed socket
        log.info("realtime_voice_test_failed", provider=settings.provider,
                 kind=type(exc).__name__)
        realtime_screens.health_of(ctx).failed(settings.provider, "The provider refused.")
        return {"ok": False, "message": "The provider refused. Check the key and the model."}
    finally:
        await provider.close()
    if first is None:
        return {"ok": False, "message": "It answered without a voice."}
    realtime_screens.health_of(ctx).ok(settings.provider)
    return {"ok": True, "first_audio_s": round(first, 2),
            "connect_s": round(sent - started, 2), "said": said[:300],
            "message": f"It started talking after {first:.1f} s: “{said[:200]}”"}


def _failure(exc: Exception) -> str:
    """What the admin is told: the provider's own words, never an exception's
    text (an OSError's names addresses and files on this server)."""
    if isinstance(exc, TimeoutError):
        return "The provider did not answer in time."
    if isinstance(exc, realtime_providers.ProviderError) and exc.said:
        return f"The provider refused: {exc.said}"
    if isinstance(exc, OSError):
        return "Couldn't reach the provider."
    return "The provider refused."


# --- a screen's conversation -----------------------------------------------------------


@router.websocket("/session")
async def session(websocket: WebSocket) -> None:
    """A wall screen's conversation, opened by its page after the wake word.

    Refused, with the agent told to hand the request to Home Assistant's
    pipeline (screens.py): a screen not listed or realtime off (4403), no
    key (4409), a provider that failed in the last minutes (4503) or that
    fails to open now (4502)."""
    ctx: AppContext = websocket.app.state.ctx
    if not ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return
    from homeframe.api.panels import authenticate_panel_async

    panel = await authenticate_panel_async(websocket, ctx)
    if panel is None:
        await websocket.close(code=4401)
        return
    store = settings_of(ctx)
    settings = store.get()
    health = realtime_screens.health_of(ctx)

    async def refuse(code: int) -> None:
        realtime_screens.hand_back(ctx, panel)
        await websocket.close(code=code)

    if not settings.enabled or panel.id not in settings.screens:
        await refuse(4403)
        return
    key = store.key(settings.provider)
    if not key:
        await refuse(4409)
        return
    if health.failing(settings.provider) is not None:
        await refuse(4503)
        return
    from homeframe.voice.realtime.session import RealtimeSession
    # A connection opened ahead for this screen (warm.py) saves the
    # provider's handshake; else one is opened now.
    warm = pool_of(ctx)
    provider = warm.take(panel, settings, key)
    ready = provider is not None
    if provider is None:
        provider = realtime_providers.make_provider(settings.provider, key,
                                                    settings.chosen_model())
    talk = RealtimeSession(ctx, panel, provider, settings)
    try:
        await _session(websocket, ctx, panel, talk, settings, ready=ready, refuse=refuse)
    finally:
        warm.release(panel.id)


async def _session(websocket: WebSocket, ctx: AppContext, panel: Any, talk: Any,
                   settings: RealtimeSettings, *, ready: bool, refuse: Any) -> None:
    health = realtime_screens.health_of(ctx)
    if not ready:
        try:
            await talk.open()
        except Exception as exc:  # noqa: BLE001 - said to the screen, never the key
            log.info("realtime_voice_open_failed", panel=panel.id, kind=type(exc).__name__)
            health.failed(settings.provider, _failure(exc) if isinstance(
                exc, (realtime_providers.ProviderError, TimeoutError)) else "The provider refused.")
            await talk.close()
            await refuse(4502)
            return
    await websocket.accept()
    log.info("realtime_voice_started", panel=panel.id, provider=settings.provider, warm=ready)
    # The house's follow-up setting, the same the wall's agent has for Home
    # Assistant's pipeline (runtime/realtime-voice.js).
    await websocket.send_text(json.dumps({"type": "hello", "follow_up": settings.follow_up}))

    async def send(item: bytes | dict[str, Any]) -> None:
        if isinstance(item, bytes):
            await websocket.send_bytes(item)
        else:
            await websocket.send_text(json.dumps(item))

    async def receive() -> None:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return
            frame = message.get("bytes")
            if frame is None:
                frame = message.get("text")
            if not await talk.take(frame):
                return

    pump = asyncio.create_task(talk.pump(send))
    listen = asyncio.create_task(receive())
    try:
        await asyncio.wait({pump, listen}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (pump, listen):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await talk.close()
        if talk.handed_back:
            realtime_screens.hand_back(ctx, panel)
        elif talk.failed is not None:
            # The provider broke off: the next wake words go to Home
            # Assistant for a while, and this one too when nothing was said.
            # A connection opened ahead that turns out dead before answering
            # says nothing about the provider now: this request alone goes
            # to Home Assistant, and the next wake word opens afresh.
            if not (ready and not talk.answered):
                health.failed(settings.provider, talk.failed)
            if not talk.answered:
                realtime_screens.hand_back(ctx, panel)
        with contextlib.suppress(Exception):
            await websocket.close()
        log.info("realtime_voice_ended", panel=panel.id)
