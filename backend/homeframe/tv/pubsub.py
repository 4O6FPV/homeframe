"""The TVs' live connections (ported from the Homeframe hub): TVs connect out, never in.

Each TV opens one WebSocket to the hub (tv_api.py) and keeps it open. The hub
pushes config changes, commands and notes over it; the TV sends heartbeats
(its current IP, app version, what's on screen). A TV that changes IP just
reconnects from the new address: it's known by device id, never by IP.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import WebSocket

from homeframe.core.logging import get_logger

log = get_logger(__name__)


# Chips a TV can hold at once, as far as the server remembers them.
MAX_CHIPS = 64


def chip_key(data: dict[str, Any]) -> str:
    """A chip's key as the TV derives it (Alerts.kt): its `key`, else kind-title."""
    key = str(data.get("key") or "")
    return key or f"{data.get('kind') or 'info'}-{data.get('title') or ''}"


class Hub:
    def __init__(self) -> None:
        self.sockets: dict[str, WebSocket] = {}
        self.lock = asyncio.Lock()
        # Each TV's alert chips as they were sent to it (tv id -> key -> the
        # `show_alert` data): a chip's buttons are run by the server from
        # here (tv/alert_actions.py), so a TV can only ever run what it was
        # offered, never a service of its own choosing.
        self.chips: dict[str, dict[str, dict[str, Any]]] = {}
        # Run for each TV before a broadcast command reaches it (tv/server.py:
        # a fresh config, with this morning's brief, before `show_morning`).
        self.before_command: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None
        # Run for each TV a broadcast command was for, sent or not (tv/acks.py waits for
        # the TV's answer to it).
        self.after_command: Callable[[str, dict[str, Any], bool], None] | None = None
        # Each message as this TV may use it (tv/access.py `shape_command`: a Kid
        # or Guest TV's alert chips without the buttons it may not press, #66).
        self.shape: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None

    async def attach(self, tv_id: str, ws: WebSocket) -> None:
        async with self.lock:
            old = self.sockets.get(tv_id)
            self.sockets[tv_id] = ws
        if old is not None and old is not ws:
            try:
                await old.close(code=4000)  # a stale connection from the old address
            except Exception:  # noqa: BLE001 - it is already gone
                log.debug("tv_stale_socket_close_failed", tv=tv_id)
        log.info("tv_connected", tv=tv_id)

    async def detach(self, tv_id: str, ws: WebSocket) -> bool:
        """Forget `ws`; True when that took the TV offline. False when the TV already has a
        newer socket (an app update or reconnect opens the new one before the old one closes),
        so the TV never went offline (2026-11-01: that late close was logged as a disconnect
        and the overnight report showed two connected TVs as offline for 8 hours)."""
        async with self.lock:
            current = self.sockets.get(tv_id) is ws
            if current:
                del self.sockets[tv_id]
        log.info("tv_disconnected", tv=tv_id, replaced=not current)
        return current

    async def drop(self, tv_id: str) -> None:
        """Close a TV's socket (it was deleted: its token no longer opens one)."""
        async with self.lock:
            ws = self.sockets.pop(tv_id, None)
        if ws is not None:
            try:
                await ws.close(code=4001)
            except Exception:  # noqa: BLE001 - it is already gone
                log.debug("tv_drop_close_failed", tv=tv_id)

    def online(self, tv_id: str) -> bool:
        return tv_id in self.sockets

    async def send(self, tv_id: str, message: dict[str, Any]) -> bool:
        ws = self.sockets.get(tv_id)
        if ws is None:
            return False
        if self.shape is not None:
            try:
                message = self.shape(tv_id, message)
            except Exception:  # noqa: BLE001 - the message goes as it was
                log.exception("tv_shape_failed", tv=tv_id)
        try:
            await ws.send_json({**message, "sent": time.time()})
            self._note(tv_id, message)
            return True
        except Exception as exc:  # noqa: BLE001 - the TV will reconnect
            log.warning("tv_send_failed", tv=tv_id, error=str(exc))
            return False

    def _note(self, tv_id: str, message: dict[str, Any]) -> None:
        """Keep the alert chips a TV now holds (`show_alert` in, `clear_alert` out)."""
        if message.get("type") != "command":
            return
        data = message.get("data") or {}
        if not isinstance(data, dict):
            return
        action = message.get("action")
        key = chip_key(data)
        held = self.chips.setdefault(tv_id, {})
        if action == "show_alert":
            held.pop(key, None)
            held[key] = data
            while len(held) > MAX_CHIPS:  # oldest first: a chip nobody ever cleared
                held.pop(next(iter(held)))
        elif action == "clear_alert":
            held.pop(key, None)

    def chip(self, tv_id: str, key: str) -> dict[str, Any] | None:
        """The chip `key` as this TV was sent it, if it still holds it."""
        return self.chips.get(tv_id, {}).get(key)

    def forget_chip(self, tv_id: str, key: str) -> None:
        self.chips.get(tv_id, {}).pop(key, None)

    async def broadcast(self, message: dict[str, Any], rooms: list[str] | None = None) -> list[str]:
        from homeframe.tv import store as db

        sent = []
        for row in db.q("select id, room from tvs"):
            if rooms and "all" not in rooms and row["room"] not in rooms and row["id"] not in rooms:
                continue
            if self.before_command is not None and message.get("type") == "command":
                try:
                    await self.before_command(row["id"], message)
                except Exception:  # noqa: BLE001 - the command goes regardless
                    log.exception(
                        "tv_before_command_failed", tv=row["id"], action=message.get("action")
                    )
            delivered = await self.send(row["id"], message)
            if delivered:
                sent.append(row["id"])
            if self.after_command is not None and message.get("type") == "command":
                try:
                    self.after_command(row["id"], message, delivered)
                except Exception:  # noqa: BLE001 - the command went regardless
                    log.exception(
                        "tv_after_command_failed", tv=row["id"], action=message.get("action")
                    )
        return sent


hub = Hub()
