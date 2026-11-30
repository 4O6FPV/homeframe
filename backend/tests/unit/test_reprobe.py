"""Connections are asked again on a clock; `verified` and the status follow (core/reprobe.py)."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.core import reprobe
from homeframe.core.dependency_status import StatusBoard


class Store:
    """A connection store holding a base URL and `verified`, as Frigate's and Overseerr's do."""

    def __init__(self, verified: bool) -> None:
        self.connection = SimpleNamespace(base_url="http://nvr.example", verified=verified)
        self.is_configured = True

    def get(self):
        return self.connection

    def save(self, base_url, *, verified=False, **_):
        self.connection = SimpleNamespace(base_url=base_url, verified=verified)


class Client:
    def __init__(self, ok: bool) -> None:
        self.ok = ok

    async def test_connection(self):
        return {"ok": True} if self.ok else {"ok": False, "error": "Could not reach it"}


def ctx(frigate_ok: bool, verified: bool) -> SimpleNamespace:
    return SimpleNamespace(
        status=StatusBoard(),
        frigate_config=Store(verified), frigate=Client(frigate_ok),
        overseerr_config=Store(True), overseerr=Client(True),
        immich_config=SimpleNamespace(to_public=lambda: {"configured": False}),
        music_config=SimpleNamespace(get=lambda: None),
    )


async def test_a_frigate_that_died_after_its_save_reads_unverified_and_degraded():
    c = ctx(frigate_ok=False, verified=True)
    assert await reprobe.probe_all(c) == {"frigate": False, "overseerr": True}
    assert c.frigate_config.get().verified is False
    found = c.status.get("frigate")
    assert found.state == "degraded" and "Could not reach it" in found.message
    assert c.status.get("overseerr").state == "ok"


async def test_one_that_came_back_reads_verified_again():
    c = ctx(frigate_ok=True, verified=False)
    await reprobe.probe_all(c)
    assert c.frigate_config.get().verified is True
    assert c.status.get("frigate").state == "ok"


async def test_a_probe_that_raises_does_not_end_the_round(monkeypatch):
    async def boom(_ctx):
        raise RuntimeError("bug")

    monkeypatch.setitem(reprobe.PROBES, "frigate", boom)
    assert await reprobe.probe_all(ctx(True, True)) == {"overseerr": True}
