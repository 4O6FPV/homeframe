"""The builder preview's connection — a panel over an explicit entity list."""

from __future__ import annotations

from fastapi import WebSocket

from homeframe.api.panel_ws.connection import PanelConnection
from homeframe.core.context import AppContext


class PreviewConnection(PanelConnection):
    """A PanelConnection over an explicit entity list rather than a dashboard.

    Subclassing rather than parameterising keeps the panel path — the one a
    kiosk uses — free of a mode flag it would have to be trusted to get right.
    """

    def __init__(
        self,
        websocket: WebSocket,
        ctx: AppContext,
        entity_ids: set[str],
        caller: str,
    ) -> None:
        super().__init__(websocket, ctx, dashboard=None, page_id=None, caller=caller)
        self._entity_ids = entity_ids

    def _resolved_tier(self, profile) -> str:
        """What this panel can render, machine first and screen second."""
        panel = self._ctx.panels.get(self._panel_id) if self._panel_id else None
        own = getattr(panel, "performance_tier", "auto") if panel else "auto"
        return own if own != "auto" else profile.resolved_tier

    async def _send_hello(self) -> None:
        await self._send(
            {
                "type": "hello",
                "preview": True,
                "ha_connected": self._ctx.house_answering,
                # "standalone": no Home Assistant; the screen leaves out what needs it.
                "mode": self._ctx.mode(),
            }
        )
        await self._send(
            {"type": "states", "states": self._ctx.states.get_many(self._entity_ids)}
        )
