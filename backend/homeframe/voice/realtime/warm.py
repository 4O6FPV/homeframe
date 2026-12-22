"""Realtime connections opened ahead, one per screen (#241).

Opening a provider's connection takes about two seconds (the TLS and
WebSocket handshake, then its session set up), and a screen's first answer
used to wait for it. So while realtime voice is on, the server keeps one
connection ready for each listed wall screen that could hear a wake word
now, and the screen's session (api/voice_realtime.py) takes it:

- **Only when it can be used.** Realtime on, a key stored, the provider not
  failing (screens.py), the screen listed, its satellite handing the wake
  word over (`voice.realtime` in its report), its page connected, and its
  screen awake (`screen_state` "on" or the screensaver; not "off" and not
  unknown). Anything else, and the connection is closed within a tick.
- **A connection is used once.** A conversation never inherits another's:
  the screen's session takes it, and a fresh one is opened after the
  conversation ends.
- **Renewed before the provider's limits** (`catalog.Provider.warm_s`), and
  opened again quietly when the provider closed it: a failure here is retried
  after a while and never sends the screen to Home Assistant (the session
  opens its own connection then, as before, and that one decides).
- **What it costs.** OpenAI bills the tokens of what is heard and said, not
  the time a session is open, and nothing is sent on a warm connection but
  its setup. Gemini Live is not kept warm (catalog.py says why): its screens
  open the connection at the wake word.

Kept in memory only, like the provider's health.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.voice.realtime import providers as realtime_providers
from homeframe.voice.realtime.catalog import provider as catalog_provider
from homeframe.voice.realtime.settings import RealtimeSettings, settings_of

log = get_logger(__name__)

#: How often the pool looks at what should be open.
TICK_S = 5.0
#: After a failed open, wait this long, doubling up to RETRY_MAX_S.
RETRY_S = 15.0
RETRY_MAX_S = 600.0
#: A screen's report says it is awake in these.
AWAKE = ("on", "screensaver")


@dataclass
class Warm:
    provider: Any
    signature: str
    opened: float


def signature(settings: RealtimeSettings, key: str, setup: dict[str, Any]) -> str:
    """What a warm connection was opened with: a change to any of it (the
    provider, model, voice, key, the screen's name or room) retires it. The
    key is held only as a digest."""
    text = "|".join((settings.provider, settings.chosen_model(), str(setup.get("voice")),
                     str(setup.get("instructions")), hashlib.sha256(key.encode()).hexdigest()))
    return hashlib.sha256(text.encode()).hexdigest()


class WarmPool:
    def __init__(self, ctx: Any, *, clock: Callable[[], float] = time.monotonic,
                 make: Callable[..., Any] | None = None) -> None:
        self._ctx = ctx
        self._clock = clock
        self._make = make
        self._warm: dict[str, Warm] = {}
        #: Screens in a conversation now: nothing is opened for them meanwhile.
        self._busy: set[str] = set()
        self._opening: dict[str, asyncio.Task] = {}
        #: panel id -> (when to try again, the wait after that)
        self._retry: dict[str, tuple[float, float]] = {}

    # --- what should be open ---------------------------------------------------------

    def _awake(self, panel: Any) -> bool:
        if getattr(panel, "screen_state", None) not in AWAKE:
            return False
        directives = getattr(self._ctx, "directives", None)
        if directives is None or not directives.has_browser(panel.id):
            return False
        status = (getattr(self._ctx, "av", {}) or {}).get(panel.id, {}).get("voice") or {}
        return isinstance(status, dict) and status.get("realtime") is True

    def wanted(self) -> dict[str, tuple[Any, RealtimeSettings, str, dict[str, Any], str]]:
        """Each screen that should have a warm connection now, with what to
        open it with."""
        from homeframe.voice.realtime import screens
        from homeframe.voice.realtime.session import setup_for

        store = settings_of(self._ctx)
        settings = store.get()
        found = catalog_provider(settings.provider)
        if not settings.enabled or found is None or found.warm_s <= 0:
            return {}
        key = store.key(settings.provider)
        if not key or screens.health_of(self._ctx).failing(settings.provider) is not None:
            return {}
        out = {}
        for panel_id in settings.screens:
            panel = self._ctx.panels.get(panel_id)
            if panel is None or not screens.uses_realtime(self._ctx, panel) \
                    or not self._awake(panel):
                continue
            setup = setup_for(panel, settings)
            out[panel_id] = (panel, settings, key, setup, signature(settings, key, setup))
        return out

    # --- the screen's session ----------------------------------------------------------

    def take(self, panel: Any, settings: RealtimeSettings, key: str) -> Any | None:
        """The screen's warm connection when it is still good for these
        settings (the session then skips opening one); None otherwise. The
        screen is busy until `release`."""
        from homeframe.voice.realtime.session import setup_for

        self._busy.add(panel.id)
        held = self._warm.pop(panel.id, None)
        if held is None:
            return None
        if not getattr(held.provider, "alive", False) \
                or held.signature != signature(settings, key, setup_for(panel, settings)):
            self._close_later(held.provider)
            return None
        log.info("realtime_voice_warm_used", panel=panel.id,
                 age_s=round(self._clock() - held.opened))
        return held.provider

    def release(self, panel_id: str) -> None:
        """The conversation ended: a fresh connection now."""
        self._busy.discard(panel_id)
        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop().create_task(self.tick())  # noqa: RUF006 - the loop's own work

    # --- the loop ------------------------------------------------------------------------

    async def tick(self) -> None:
        try:
            wanted = self.wanted()
        except Exception:  # noqa: BLE001 - a store being written: next tick
            log.warning("realtime_voice_warm_tick_failed")
            return
        now = self._clock()
        for panel_id, held in list(self._warm.items()):
            spec = wanted.get(panel_id)
            limit = self._limit()
            stale = spec is None or held.signature != spec[4] or not getattr(
                held.provider, "alive", False) or now - held.opened >= limit
            if stale:
                del self._warm[panel_id]
                self._close_later(held.provider)
                if spec is not None and not getattr(held.provider, "alive", False) \
                        and now - held.opened < limit:
                    log.info("realtime_voice_warm_dropped", panel=panel_id)
        for panel_id, spec in wanted.items():
            if panel_id in self._warm or panel_id in self._busy or panel_id in self._opening:
                continue
            when, _wait = self._retry.get(panel_id, (0.0, RETRY_S))
            if now < when:
                continue
            self._opening[panel_id] = asyncio.create_task(self._open(panel_id, spec))
        for panel_id in list(self._retry):
            if panel_id not in wanted:
                self._retry.pop(panel_id, None)

    def _limit(self) -> float:
        found = catalog_provider(settings_of(self._ctx).get().provider)
        return found.warm_s if found is not None and found.warm_s > 0 else 0.0

    async def _open(self, panel_id: str, spec: tuple) -> None:
        _panel, settings, key, setup, sig = spec
        provider = None
        try:
            make = self._make or realtime_providers.make_provider
            provider = make(settings.provider, key, settings.chosen_model())
            await provider.open(**setup)
        except asyncio.CancelledError:
            if provider is not None:
                self._close_later(provider)
            raise
        except Exception as exc:  # noqa: BLE001 - quiet: the wake word opens its own
            _when, wait = self._retry.get(panel_id, (0.0, RETRY_S))
            self._retry[panel_id] = (self._clock() + wait, min(RETRY_MAX_S, wait * 2))
            log.info("realtime_voice_warm_failed", panel=panel_id, kind=type(exc).__name__,
                     retry_s=round(wait))
            if provider is not None:
                self._close_later(provider)
            return
        finally:
            self._opening.pop(panel_id, None)
        self._retry.pop(panel_id, None)
        if panel_id in self._busy or panel_id in self._warm:
            # A conversation started (it opened its own) or one is there.
            self._close_later(provider)
            return
        self._warm[panel_id] = Warm(provider, sig, self._clock())
        log.info("realtime_voice_warm_ready", panel=panel_id)

    def _close_later(self, provider: Any) -> None:
        async def close() -> None:
            with contextlib.suppress(Exception):
                await provider.close()

        try:
            asyncio.get_running_loop().create_task(close())  # noqa: RUF006 - closing, nothing to wait for
        except RuntimeError:
            pass

    async def close(self) -> None:
        for task in list(self._opening.values()):
            task.cancel()
        for held in self._warm.values():
            with contextlib.suppress(Exception):
                await held.provider.close()
        self._warm.clear()

    @property
    def held(self) -> list[str]:
        return sorted(self._warm)


def pool_of(ctx: Any) -> WarmPool:
    held = getattr(ctx, "_realtime_warm", None)
    if held is None:
        held = WarmPool(ctx)
        ctx._realtime_warm = held  # noqa: SLF001
    return held


async def run(ctx: Any) -> None:
    """The server's background task (app.py): a look every `TICK_S`."""
    pool = pool_of(ctx)
    try:
        while True:
            await pool.tick()
            await asyncio.sleep(TICK_S)
    finally:
        await pool.close()
