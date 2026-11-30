"""Server-side template rendering — FR-HA-7, FR-SEC-6.

HA's `render_template` is a *subscription*, not a request: you send a template
once and HA re-renders it whenever any entity it referenced changes. That is
exactly the behaviour FR-HA-7 wants ("re-renders on change") and it means
templates fit the same reference-counted, fan-out shape as entity state — two
panels showing the same template cost one upstream subscription.

Sanitisation deserves a precise statement, because "sanitize the output" can
mean two different things and only one of them is correct here.

The template output is **not HTML** and is never treated as such. The runtime
inserts it with `textContent` (see `core/dom.js`), so a `<script>` in the result
is displayed as the literal text `<script>`, not parsed. Attempting to *strip*
tags server-side would be worse: it would silently corrupt legitimate output
like `{{ states('sensor.x') }} < 20` and would create the impression that the
string is safe to inject as HTML somewhere later. So what happens here is
bounding, not scrubbing — length caps and control-character removal — and the
no-HTML guarantee lives at the point of insertion where it can actually hold.

Templates are also an injection surface *into HA*: a
template runs Jinja inside Home Assistant with access to all state. That is a
capability the dashboard author already has, but it is why authoring is
admin-only and why panels can only subscribe to templates that are already
stored in a published dashboard.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.client import HAClient
from homeframe.ha.errors import HAError

log = get_logger(__name__)

# A dashboard template is a label or a small computed value. Anything longer is
# logic that belongs in an HA template sensor (§5.3 says exactly this).
MAX_TEMPLATE_LENGTH = 4096
# What a rendered result may be before we consider it a mistake rather than a
# label. Generous enough for a multi-line markdown block.
MAX_RESULT_LENGTH = 16 * 1024

TemplateListener = Callable[[str, str | None, str | None], None]
"""(template_hash, result, error)"""


def template_key(template: str) -> str:
    """Templates are keyed by content so identical templates share one
    subscription, which is what makes six tiles showing the same clock cost
    one upstream render."""
    return hashlib.sha256(template.encode()).hexdigest()[:32]


def sanitize_result(value: Any) -> str:
    """Bound a rendered result. Deliberately does not strip markup — see the
    module docstring for why that would be the wrong kind of safety."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)

    # Control characters other than tab/newline have no place in a rendered
    # label and can confuse terminals and log readers downstream.
    text = "".join(
        char for char in text if char in "\t\n" or (ord(char) >= 32 and ord(char) != 127)
    )
    if len(text) > MAX_RESULT_LENGTH:
        text = text[:MAX_RESULT_LENGTH] + "… (truncated)"
    return text


class TemplateError(Exception):
    """A template could not be subscribed or was rejected before sending."""


class TemplateStore:
    """Reference-counted `render_template` subscriptions."""

    def __init__(self, client: HAClient) -> None:
        self._client = client
        # key → {template, subscription_key, refcount, result, error}
        self._entries: dict[str, dict[str, Any]] = {}
        self._listeners: list[TemplateListener] = []
        self._lock = asyncio.Lock()

    # --- listeners ---------------------------------------------------------

    def listen(self, listener: TemplateListener) -> Callable[[], None]:
        self._listeners.append(listener)

        def unlisten() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unlisten

    def _emit(self, key: str, result: str | None, error: str | None) -> None:
        for listener in list(self._listeners):
            try:
                listener(key, result, error)
            except Exception:  # noqa: BLE001 - one bad panel must not stall the rest
                log.exception("template_listener_failed")

    # --- reads -------------------------------------------------------------

    def current(self, key: str) -> tuple[str | None, str | None]:
        entry = self._entries.get(key)
        return (entry.get("result"), entry.get("error")) if entry else (None, None)

    @property
    def active_count(self) -> int:
        return len(self._entries)

    # --- subscription ------------------------------------------------------

    async def acquire(self, template: str) -> str:
        """Subscribe (or join an existing subscription). Returns its key."""
        if not isinstance(template, str) or not template.strip():
            raise TemplateError("Template must be a non-empty string")
        if len(template) > MAX_TEMPLATE_LENGTH:
            raise TemplateError(
                f"Template must be at most {MAX_TEMPLATE_LENGTH} characters"
            )

        key = template_key(template)
        async with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                entry["refcount"] += 1
                return key

            entry = {
                "template": template,
                "subscription_key": None,
                "refcount": 1,
                "result": None,
                "error": None,
            }
            self._entries[key] = entry

        if self._client.is_connected:
            await self._activate(key)
        return key

    async def release(self, key: str) -> None:
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return
            entry["refcount"] -= 1
            if entry["refcount"] > 0:
                return
            self._entries.pop(key, None)
            subscription = entry.get("subscription_key")

        if subscription is not None:
            try:
                await self._client.unsubscribe(subscription)
            except HAError as exc:
                log.warning("template_unsubscribe_failed", error=str(exc))

    async def _activate(self, key: str) -> None:
        entry = self._entries.get(key)
        if entry is None or entry.get("subscription_key") is not None:
            return

        def on_event(event: dict[str, Any]) -> None:
            self._on_template_event(key, event)

        try:
            subscription = await self._client.subscribe(
                on_event,
                command_type="render_template",
                template=entry["template"],
                # Ask HA to report errors as events rather than failing the
                # subscription: a template with a typo should show its error on
                # the panel, not silently render nothing forever.
                report_errors=True,
            )
        except HAError as exc:
            entry["error"] = str(exc)
            self._emit(key, None, entry["error"])
            log.warning("template_subscribe_failed", error=str(exc))
            return

        entry["subscription_key"] = subscription

    def _on_template_event(self, key: str, event: dict[str, Any]) -> None:
        entry = self._entries.get(key)
        if entry is None:
            return

        if "error" in event:
            entry["error"] = sanitize_result(event.get("error"))
            entry["result"] = None
            self._emit(key, None, entry["error"])
            return

        entry["result"] = sanitize_result(event.get("result"))
        entry["error"] = None
        self._emit(key, entry["result"], None)

    async def on_ha_connected(self) -> None:
        """Re-establish every template subscription after an HA restart.

        The client has already re-issued the old key on the new connection by
        the time this runs. A fresh subscribe is still wanted — it is what
        delivers the first render — but the re-issued one must then be
        dropped, or every restart leaves a second live `render_template`
        per template and each change reaches the panels twice. If the fresh
        subscribe fails, the re-issued one is kept as the single live one.
        """
        for key, entry in list(self._entries.items()):
            old = entry.get("subscription_key")
            entry["subscription_key"] = None
            await self._activate(key)
            if entry.get("subscription_key") is None:
                entry["subscription_key"] = old
                log.warning("template_resubscribe_kept_old", key=key)
            elif old is not None:
                # `unsubscribe` pops the entry and only sends
                # `unsubscribe_events` when it holds a live id, so a re-issue
                # that never landed is simply forgotten.
                try:
                    await self._client.unsubscribe(old)
                except HAError as exc:
                    log.warning("template_unsubscribe_failed", error=str(exc))
