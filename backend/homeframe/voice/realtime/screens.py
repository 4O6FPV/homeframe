"""Which wall screens hand their wake word to realtime voice (#241), and
when they go back to Home Assistant's pipeline.

A wall screen (a Pi or a PC with Homeframe's agent) hears its wake word on
the device, as always. When realtime voice is on, the screen is on the list
and a key is stored, the agent is told `realtime` in its `voice` settings:
the satellite then hands the wake word to the page instead of starting Home
Assistant's pipeline, and the page opens `/api/voice/realtime/session`
(frontend runtime/realtime-voice.js).

**Falling back.** The session's socket refuses a screen that should not have
it (off, not listed, no key) or a provider that just failed, and the server
then tells the agent `voice_handback`: the satellite starts Home Assistant's
pipeline for the same request, as if a button were pressed. A provider that
refused or broke off is "failing" for `FALLBACK_S`: every wake word in that
time goes to Home Assistant at once, without asking the provider again, and
the admin says so with the reason. The Test button, or a save, tries again.

Kept in memory only: a restarted server asks the provider afresh.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.voice.realtime.settings import settings_of

log = get_logger(__name__)

#: How long a provider that failed is left alone.
FALLBACK_S = 600.0


@dataclass
class Failure:
    provider: str
    why: str
    at: float
    #: The wall-clock time, for the admin.
    when: str


class Health:
    """The last failure of each provider, in memory."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._failed: dict[str, Failure] = {}

    def failed(self, provider: str, why: str) -> None:
        self._failed[provider] = Failure(
            provider, str(why or "")[:160], self._clock(),
            datetime.now(UTC).isoformat(timespec="seconds"))
        log.info("realtime_voice_fallback", provider=provider)

    def ok(self, provider: str | None = None) -> None:
        if provider is None:
            self._failed.clear()
        else:
            self._failed.pop(provider, None)

    def failing(self, provider: str) -> Failure | None:
        found = self._failed.get(provider)
        if found is None:
            return None
        if self._clock() - found.at > FALLBACK_S:
            self._failed.pop(provider, None)
            return None
        return found


def health_of(ctx: Any) -> Health:
    held = getattr(ctx, "_realtime_health", None)
    if held is None:
        held = Health()
        ctx._realtime_health = held  # noqa: SLF001
    return held


def _is_wall(panel: Any) -> bool:
    from homeframe.panels.av import is_wall

    return is_wall(panel)


def uses_realtime(ctx: Any, panel: Any) -> bool:
    """Whether this screen's agent hands its wake word to realtime voice.

    A provider failing for a while does not change it: the session refuses
    quickly and the agent hands back, so the screen needs no new settings
    when the provider is back."""
    if not _is_wall(panel):
        return False
    try:
        store = settings_of(ctx)
        settings = store.get()
        return bool(settings.enabled and panel.id in settings.screens
                    and store.key(settings.provider))
    except Exception:  # noqa: BLE001 - no settings to read: the usual voice
        return False


def follow_up(ctx: Any) -> str:
    """The house's follow-up setting (settings.py `follow_up`)."""
    try:
        return settings_of(ctx).get().follow_up
    except Exception:  # noqa: BLE001 - no settings to read: the default
        return "asked"


def fallback(ctx: Any) -> dict[str, Any] | None:
    """What the admin shows while listed screens use Home Assistant's
    pipeline instead: `no_key`, or `failing` with when and the reason."""
    store = settings_of(ctx)
    settings = store.get()
    if not settings.enabled or not settings.screens:
        return None
    if not store.key(settings.provider):
        return {"why": "no_key"}
    failure = health_of(ctx).failing(settings.provider)
    if failure is not None:
        return {"why": "failing", "at": failure.when, "detail": failure.why}
    return None


def hand_back(ctx: Any, panel: Any) -> None:
    """Tell a wall's agent: this wake word goes to Home Assistant."""
    if _is_wall(panel):
        ctx.directives.send(panel.id, {"type": "voice_handback"})


def tell_screens(ctx: Any, panel_ids: Iterable[str]) -> None:
    """The listed screens' agents get their voice settings again (the
    `realtime` flag in them changed)."""
    from homeframe.panels.av import agent_voice

    for panel_id in dict.fromkeys(panel_ids):
        panel = ctx.panels.get(panel_id)
        if panel is None or not _is_wall(panel):
            continue
        try:
            ctx.directives.send(panel_id, {"type": "voice",
                                           "settings": agent_voice(ctx, panel)})
        except Exception:  # noqa: BLE001 - a screen away now reads its config later
            log.warning("realtime_voice_tell_failed", panel=panel_id)
