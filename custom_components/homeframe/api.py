"""A small async client for Homeframe's integration API (/api/integration/v1)."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from .const import API_PATH

TIMEOUT = aiohttp.ClientTimeout(total=10)


class HomeframeError(Exception):
    """Homeframe refused the request (a bad value, an unknown camera...)."""


class HomeframeConnectionError(HomeframeError):
    """Homeframe could not be reached, or failed."""


class HomeframeAuthError(HomeframeError):
    """The API token was refused: revoked, mistyped or never made."""


def normalize_url(url: str) -> str:
    """`host:8080`, `http://host:8080/` and `http://host:8080/admin` all mean the server."""
    url = url.strip()
    if "://" not in url:
        url = f"http://{url}"
    url = url.rstrip("/")
    if url.endswith("/admin"):
        url = url[: -len("/admin")]
    return url


class HomeframeClient:
    """Speaks to one Homeframe server with one API token."""

    def __init__(self, session: aiohttp.ClientSession, url: str, token: str) -> None:
        self._session = session
        self.url = normalize_url(url)
        self._token = token

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            async with self._session.request(
                method,
                f"{self.url}{API_PATH}{path}",
                json=body,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=TIMEOUT,
            ) as response:
                if response.status in (401, 403):
                    raise HomeframeAuthError("The Homeframe API token was refused")
                if response.status >= 500 or response.status == 429:
                    raise HomeframeConnectionError(f"Homeframe answered {response.status}")
                payload = await response.json(content_type=None)
                if response.status >= 400:
                    raise HomeframeError(_detail(payload) or f"Homeframe answered {response.status}")
                if not isinstance(payload, dict):
                    raise HomeframeConnectionError("Homeframe sent something unexpected")
                return payload
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise HomeframeConnectionError(str(err) or type(err).__name__) from err

    async def info(self) -> dict[str, Any]:
        return await self._request("GET", "/info")

    async def screens(self) -> dict[str, Any]:
        return await self._request("GET", "/screens")

    async def alert(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/alert", payload)

    async def display(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/display", payload)

    async def announce(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/announce", payload)

    async def note(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/note", payload)

    async def notify_person(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/notify_person", payload)

    async def tv_command(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/tv_command", payload)

    async def request_media(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/request_media", payload)

    async def frame(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/frame", payload)

    # A wall screen's own video (media_player.py): a YouTube link, pause, stop, volume.
    async def screen_watch(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/screen_watch", payload)

    # Kid and Guest tablets' scoped voice (#68, scoped_voice.py).
    async def voice_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/voice/report", payload)

    async def voice_check(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/voice/check", payload)

    async def voice_queue_song(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/voice/queue_song", payload)

    # "Tell Sam dinner's ready" (#70): the intent, the scoped agent, notify_person.
    async def voice_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/voice/message", payload)

    # Household actions by voice (#131): a camera or a view on a screen, an item
    # on a Homeframe list, today's calendar. Homeframe checks each one.
    async def voice_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/voice/action", payload)


def _detail(payload: Any) -> str | None:
    """FastAPI's error body: a string, or a list of validation errors."""
    if not isinstance(payload, dict):
        return None
    detail = payload.get("detail")
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict) and isinstance(detail.get("error"), str):
        # A refusal with its reason: {"error": "YouTube is off for this screen", "code": ...}.
        return detail["error"]
    if isinstance(detail, list):
        parts = []
        for item in detail:
            if isinstance(item, dict):
                where = ".".join(str(p) for p in item.get("loc", [])[1:])
                parts.append(f"{where}: {item.get('msg')}" if where else str(item.get("msg")))
        return "; ".join(parts) or None
    return None
