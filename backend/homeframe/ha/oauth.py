"""Sign in with Home Assistant (ADMIN-UX-PLAN §7.1, §15.1): HA's own OAuth2.

Home Assistant's authorization-code flow (developers.home-assistant.io,
"Authentication API"): the browser goes to `<ha>/auth/authorize` with
`client_id` (this server's own URL: HA's IndieAuth rule is that the redirect
must be on the client id's host) and comes back to our callback with a code,
which the server exchanges at `<ha>/auth/token` for a 30-minute access token
and a refresh token. The refresh token is kept, encrypted, like a long-lived
token; the access token lives only in memory and is renewed before it runs
out, and every renewal is handed to the Home Assistant client so its next
reconnect signs in with a fresh one (`HAClient.configure` is safe while
running and does not reconnect by itself).

Nothing here replaces the long-lived token: a house that saved one keeps it
(`via == "token"`), and the token stays the fallback in the admin.
"""

from __future__ import annotations

import asyncio
import secrets as pysecrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from homeframe.core.logging import get_logger

log = get_logger(__name__)

HA_REFRESH_TOKEN = "ha.refresh_token"  # noqa: S105 - a secret-store key name
# Renew this long before the access token runs out.
RENEW_EARLY_SECONDS = 300
# A pending sign-in is good for this long (somebody typing a password into HA).
PENDING_SECONDS = 600


@dataclass(frozen=True)
class Tokens:
    access_token: str
    expires_in: float
    refresh_token: str | None = None


class OAuthError(RuntimeError):
    """Home Assistant refused the code or the refresh token, in its words."""


def client_id_for(origin: str) -> str:
    """This server, as Home Assistant's client id: its origin with a slash."""
    return origin.rstrip("/") + "/"


def redirect_uri_for(origin: str) -> str:
    return origin.rstrip("/") + "/api/setup/ha/oauth/callback"


def authorize_url(base_url: str, *, client_id: str, redirect_uri: str, state: str) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return f"{base_url.rstrip('/')}/auth/authorize?{query}"


async def _token_call(base_url: str, data: dict[str, str], timeout: float) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{base_url.rstrip('/')}/auth/token", data=data)
    if response.status_code != 200:
        try:
            said = response.json().get("error_description") or response.json().get("error")
        except ValueError:
            said = None
        raise OAuthError(said or f"Home Assistant answered {response.status_code}")
    return response.json()


async def exchange_code(base_url: str, code: str, *, client_id: str, timeout: float) -> Tokens:
    body = await _token_call(
        base_url,
        {"grant_type": "authorization_code", "code": code, "client_id": client_id},
        timeout,
    )
    return Tokens(
        access_token=body["access_token"],
        expires_in=float(body.get("expires_in", 1800)),
        refresh_token=body.get("refresh_token"),
    )


async def refresh(base_url: str, refresh_token: str, *, client_id: str, timeout: float) -> Tokens:
    body = await _token_call(
        base_url,
        {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id},
        timeout,
    )
    return Tokens(access_token=body["access_token"], expires_in=float(body.get("expires_in", 1800)))


class PendingSignIns:
    """The state handed to Home Assistant, so a callback is only ever one we
    started (and for the address we started it for)."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple[str, str, str, float]] = {}

    def start(self, base_url: str, origin: str, back: str) -> str:
        """`back` is the admin page to come back to (a hash we wrote, never the caller's URL)."""
        now = time.monotonic()
        self._pending = {k: v for k, v in self._pending.items() if v[3] > now}
        state = pysecrets.token_urlsafe(24)
        self._pending[state] = (base_url, origin, back, now + PENDING_SECONDS)
        return state

    def take(self, state: str) -> tuple[str, str, str] | None:
        found = self._pending.pop(state, None)
        if found is None or found[3] < time.monotonic():
            return None
        return found[0], found[1], found[2]


class AccessTokens:
    """The current access token, in memory only, kept fresh by one task."""

    def __init__(self) -> None:
        self.token: str | None = None
        self.expires_at = 0.0
        self.renew_early = float(RENEW_EARLY_SECONDS)
        self._task: asyncio.Task[None] | None = None

    def set(self, tokens: Tokens) -> None:
        self.token = tokens.access_token
        self.expires_at = time.monotonic() + tokens.expires_in
        # Early enough to ride out a Home Assistant restart, never so early
        # that a short-lived token makes this a tight loop.
        self.renew_early = min(RENEW_EARLY_SECONDS, tokens.expires_in / 2)

    def clear(self) -> None:
        self.token = None
        self.expires_at = 0.0
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def renew(self, ctx: Any) -> bool:
        """Renew now from the stored refresh token; hand the result to the client,
        and make sure the client is running: a first renewal that failed at
        startup (Home Assistant still booting) or an expired token that ended the
        client's loop (auth failed) must recover on their own, not at the next
        restart."""
        connection = ctx.ha_config.get()
        refresh_token = ctx.secrets.get(HA_REFRESH_TOKEN)
        client_id = ctx.ha_config.oauth_client_id
        if connection is None or not refresh_token or not client_id:
            return False
        try:
            tokens = await refresh(
                connection.base_url,
                refresh_token,
                client_id=client_id,
                timeout=ctx.settings.ha_request_timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - any failure is retried by the loop
            log.warning("ha_oauth_refresh_failed", error=str(exc))
            return False
        self.set(tokens)
        ctx.ha.configure(connection.base_url, tokens.access_token)
        await ctx.ha.start()  # a no-op while it is running
        return True

    def keep_fresh(self, ctx: Any) -> None:
        """Start the one renewal loop, if it is not running."""
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.get_running_loop().create_task(self._loop(ctx))

    async def _loop(self, ctx: Any) -> None:
        backoff = 30.0
        while True:
            wait = max(self.expires_at - time.monotonic() - self.renew_early, 0.0)
            await asyncio.sleep(wait)
            if await self.renew(ctx):
                backoff = 30.0
            else:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 600.0)


# One per process, beside the one Home Assistant client.
ACCESS = AccessTokens()
PENDING = PendingSignIns()
