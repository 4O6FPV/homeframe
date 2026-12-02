"""Fully Kiosk Browser behind the common adapter interface.

A Fully tablet keeps its own kind (`fully`) and its own driver (fully/bridge.py),
which grew around real tablets and is not touched by adoption. This adapter
puts the same REST client (fully/client.py) behind the interface the other
kiosk apps share, so the admin's "Add a kiosk app" can test any of them the
same way, and so the five apps are described and checked as one family.
"""

from __future__ import annotations

from homeframe.fully.client import (
    FullyClient,
    FullyError,
    app_version,
    battery_level,
    fully_to_percent,
    is_plugged_in,
    percent_to_fully,
    screen_is_on,
)
from homeframe.kiosk.adapter import KioskAdapter, KioskError, KioskStatus
from homeframe.kiosk.apps import APPS


class FullyAdapter(KioskAdapter):
    def __init__(self, client: FullyClient) -> None:
        super().__init__(APPS["fully"])
        self._client = client

    async def status(self) -> KioskStatus:
        try:
            info = await self._client.device_info()
        except FullyError as exc:
            return KioskStatus(online=False, reason=str(exc))
        current = info.get("currentPageUrl") or info.get("currentPage")
        return KioskStatus(
            online=True,
            app_version=app_version(info),
            battery_level=battery_level(info),
            charging=is_plugged_in(info),
            screen_on=screen_is_on(info),
            brightness=fully_to_percent(info.get("screenBrightness")),
            current_url=current if isinstance(current, str) and current else None,
            device_name=info.get("deviceName"),
        )

    async def _do(self, call) -> None:
        try:
            await call
        except FullyError as exc:
            raise KioskError(str(exc)) from None

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        if durable:
            await self._do(self._client.set_start_url(url))
            await self._do(self._client.load_start_url())
        else:
            await self._do(self._client.load_url(url))

    async def screen(self, on: bool) -> None:
        await self._do(self._client.screen_on() if on else self._client.screen_off())

    async def brightness(self, percent: int) -> None:
        await self._do(self._client.set_screen_brightness(percent_to_fully(percent)))

    async def reload(self) -> None:
        await self._do(self._client.load_start_url())
