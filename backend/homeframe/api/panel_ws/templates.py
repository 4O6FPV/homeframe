"""Template subscriptions over the panel socket — FR-HA-7."""

from __future__ import annotations

from typing import Any

from homeframe.ha.templates import TemplateError


class TemplateMixin:
    """`PanelConnection`'s template widgets: subscribe, release, re-render.

    Mixed into `PanelConnection`, which owns every attribute used here.
    """

    async def _handle_subscribe_template(self, message: dict[str, Any]) -> None:
        """FR-HA-7: a template widget subscribes and gets re-renders on change.

        The template must already appear in the dashboard this panel is showing.
        A template runs Jinja inside HA with access to all state, so a panel
        must not be able to supply an arbitrary one — that would turn a
        compromised kiosk into a read-anything oracle.
        """
        widget_id = str(message.get("widget_id") or "")
        template = message.get("template")

        if not isinstance(template, str) or not self._template_is_declared(template):
            await self._send(
                {
                    "type": "template_result",
                    "widget_id": widget_id,
                    "error": "Template is not part of this dashboard",
                }
            )
            return

        try:
            key = await self._ctx.templates.acquire(template)
        except TemplateError as exc:
            await self._send(
                {"type": "template_result", "widget_id": widget_id, "error": str(exc)}
            )
            return

        self._templates.setdefault(key, set()).add(widget_id)

        # Send whatever is already rendered so a second tile showing the same
        # template paints immediately rather than waiting for the next change.
        result, error = self._ctx.templates.current(key)
        if result is not None or error is not None:
            await self._send(
                {
                    "type": "template_result",
                    "widget_id": widget_id,
                    "result": result,
                    "error": error,
                }
            )

    async def _handle_unsubscribe_template(self, message: dict[str, Any]) -> None:
        widget_id = str(message.get("widget_id") or "")
        for key, widgets in list(self._templates.items()):
            if widget_id in widgets:
                widgets.discard(widget_id)
                if not widgets:
                    del self._templates[key]
                    await self._ctx.templates.release(key)

    def _template_is_declared(self, template: str) -> bool:
        """True when this template appears in the dashboard being shown."""
        if self._dashboard is None:
            return False
        for page in self._dashboard.pages:
            if self._page_id is not None and page.id != self._page_id:
                continue
            for widget in page.widgets:
                if widget.config.get("template") == template:
                    return True
        return False

    def _on_template_result(self, key: str, result: str | None, error: str | None) -> None:
        widgets = self._templates.get(key)
        if not widgets:
            return
        for widget_id in widgets:
            self._pending_directives.append(
                {
                    "type": "template_result",
                    "widget_id": widget_id,
                    "result": result,
                    "error": error,
                }
            )
        self._wake.set()
