"""The TV socket registry (tv/pubsub.py): who is online, and when a TV went offline."""

from __future__ import annotations

import asyncio

from homeframe.tv.pubsub import Hub


class FakeSocket:
    def __init__(self) -> None:
        self.closed = False

    async def close(self, code: int = 1000) -> None:
        self.closed = True

    async def send_json(self, message) -> None:  # noqa: ANN001 - test double
        pass


def test_an_old_socket_closing_after_the_new_one_opened_is_not_an_outage() -> None:
    # 2026-11-01: an app update opens the new socket before the old one closes; the late
    # close was logged as a disconnect and the overnight report called the TV offline.
    async def go() -> None:
        hub = Hub()
        old, new = FakeSocket(), FakeSocket()
        await hub.attach("office", old)
        await hub.attach("office", new)
        assert await hub.detach("office", old) is False
        assert hub.online("office")
        assert await hub.detach("office", new) is True
        assert not hub.online("office")

    asyncio.run(go())
