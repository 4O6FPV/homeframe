"""Realtime connections opened ahead for the screens (#241, voice/realtime/warm.py):
only while one could be used, used once, renewed, retried quietly, and never
for a provider that is not kept warm."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.voice.realtime import screens, warm
from homeframe.voice.realtime.settings import RealtimeSettings


class FakeProvider:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.opened = False
        self.closed = False
        self.setup: dict[str, Any] = {}

    async def open(self, **setup: Any) -> None:
        if self.fail:
            raise RuntimeError("refused")
        self.setup = setup
        self.opened = True

    @property
    def alive(self) -> bool:
        return self.opened and not self.closed

    async def close(self) -> None:
        self.closed = True


class Store:
    def __init__(self, settings: RealtimeSettings, key: str = "k-1") -> None:
        self.settings = settings
        self.keys = {settings.provider: key}

    def get(self) -> RealtimeSettings:
        return self.settings

    def key(self, provider: str) -> str:
        return self.keys.get(provider, "")


class Directives:
    def __init__(self) -> None:
        self.browsers = {"kitchen"}

    def has_browser(self, panel_id: str) -> bool:
        return panel_id in self.browsers

    def send(self, *_a: Any) -> bool:
        return True


class Panels:
    def __init__(self, panels: dict[str, Any]) -> None:
        self.panels = panels

    def get(self, panel_id: str) -> Any:
        return self.panels.get(panel_id)


def _ctx(monkeypatch, *, provider: str = "openai", state: str = "on",
         hands_over: bool = True) -> SimpleNamespace:
    kitchen = SimpleNamespace(id="kitchen", name="Kitchen", room_id="kitchen",
                              screen_state=state, platform="pi")
    settings = RealtimeSettings(enabled=True, provider=provider, screens=["kitchen"])  # type: ignore[arg-type]
    store = Store(settings)
    ctx = SimpleNamespace(panels=Panels({"kitchen": kitchen}), directives=Directives(),
                          av={"kitchen": {"voice": {"realtime": hands_over}}})
    monkeypatch.setattr(warm, "settings_of", lambda _ctx: store)
    monkeypatch.setattr(screens, "settings_of", lambda _ctx: store)
    monkeypatch.setattr(screens, "_is_wall", lambda _panel: True)
    ctx.store_ = store
    return ctx


class Maker:
    def __init__(self) -> None:
        self.made: list[FakeProvider] = []
        self.fail = False

    def __call__(self, provider_id: str, key: str, model: str) -> FakeProvider:
        made = FakeProvider(fail=self.fail)
        self.made.append(made)
        return made


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def _settle(pool: warm.WarmPool) -> None:
    await pool.tick()
    for _ in range(5):
        await asyncio.sleep(0)


def _pool(ctx: Any) -> tuple[warm.WarmPool, Maker, Clock]:
    maker, clock = Maker(), Clock()
    return warm.WarmPool(ctx, clock=clock, make=maker), maker, clock


def test_a_listed_awake_screen_gets_one_connection_used_once(monkeypatch) -> None:
    ctx = _ctx(monkeypatch)

    async def run() -> None:
        pool, maker, _clock = _pool(ctx)
        await _settle(pool)
        await _settle(pool)
        assert pool.held == ["kitchen"] and len(maker.made) == 1
        assert "Kitchen" in maker.made[0].setup["instructions"]
        panel = ctx.panels.get("kitchen")
        taken = pool.take(panel, ctx.store_.settings, "k-1")
        assert taken is maker.made[0]
        # In a conversation: nothing more is opened for it.
        await _settle(pool)
        assert pool.held == [] and len(maker.made) == 1
        # A second wake word in the same breath gets none (the session opens its own).
        assert pool.take(panel, ctx.store_.settings, "k-1") is None
        pool.release("kitchen")
        await _settle(pool)
        assert pool.held == ["kitchen"] and len(maker.made) == 2
        assert not maker.made[1].closed

    asyncio.run(run())


@pytest.mark.parametrize("why", ["off", "asleep", "no_browser", "no_hand_over", "not_listed",
                                 "no_key", "failing"])
def test_nothing_is_held_when_it_could_not_be_used(monkeypatch, why: str) -> None:
    ctx = _ctx(monkeypatch, state="off" if why == "asleep" else "on",
               hands_over=why != "no_hand_over")

    async def run() -> None:
        pool, maker, _clock = _pool(ctx)
        await _settle(pool)
        if why in ("asleep", "no_hand_over"):
            assert pool.held == [] and maker.made == []
            return
        assert pool.held == ["kitchen"]
        if why == "off":
            ctx.store_.settings = ctx.store_.settings.model_copy(update={"enabled": False})
        elif why == "no_browser":
            ctx.directives.browsers.clear()
        elif why == "not_listed":
            ctx.store_.settings = ctx.store_.settings.model_copy(update={"screens": []})
        elif why == "no_key":
            ctx.store_.keys.clear()
        elif why == "failing":
            screens.health_of(ctx).failed("openai", "down")
        await _settle(pool)
        assert pool.held == []
        assert all(p.closed for p in maker.made)

    asyncio.run(run())


def test_renewed_before_the_limit_and_retired_when_settings_change(monkeypatch) -> None:
    ctx = _ctx(monkeypatch)

    async def run() -> None:
        pool, maker, clock = _pool(ctx)
        await _settle(pool)
        first = maker.made[0]
        clock.now += 599
        await _settle(pool)
        assert not first.closed
        clock.now += 2
        await _settle(pool)
        await _settle(pool)
        assert first.closed and pool.held == ["kitchen"] and len(maker.made) == 2
        # Another voice: the one held was opened with the old one.
        ctx.store_.settings = ctx.store_.settings.model_copy(update={"voice": "cedar"})
        panel = ctx.panels.get("kitchen")
        assert pool.take(panel, ctx.store_.settings, "k-1") is None
        await asyncio.sleep(0)
        assert maker.made[1].closed
        pool.release("kitchen")
        await _settle(pool)
        assert maker.made[-1].setup["voice"] == "cedar"

    asyncio.run(run())


def test_a_dropped_connection_is_opened_again_and_failures_wait(monkeypatch) -> None:
    ctx = _ctx(monkeypatch)

    async def run() -> None:
        pool, maker, clock = _pool(ctx)
        await _settle(pool)
        maker.made[0].closed = True  # the provider closed it
        panel = ctx.panels.get("kitchen")
        assert pool.take(panel, ctx.store_.settings, "k-1") is None
        pool.release("kitchen")
        maker.fail = True
        await _settle(pool)
        assert pool.held == []
        tries = len(maker.made)
        await _settle(pool)
        assert len(maker.made) == tries  # waiting before the next try
        # Quietly: the provider is not marked failing, the screens keep realtime.
        assert screens.health_of(ctx).failing("openai") is None
        maker.fail = False
        clock.now += warm.RETRY_S + 1
        await _settle(pool)
        await _settle(pool)
        assert pool.held == ["kitchen"]

    asyncio.run(run())


def test_gemini_is_not_kept_warm(monkeypatch) -> None:
    ctx = _ctx(monkeypatch, provider="gemini")

    async def run() -> None:
        pool, maker, _clock = _pool(ctx)
        await _settle(pool)
        assert pool.held == [] and maker.made == []

    asyncio.run(run())
