"""The browser's own heartbeat report, sanitized before anything keeps it."""

from __future__ import annotations

from typing import Any

from homeframe.models.panel import utcnow_iso


def browser_report(shown: dict[str, Any]) -> dict[str, Any]:
    """The page's own account of itself, kept to known fields and types.

    Untrusted input from any holder of a panel token, so nothing is stored as
    sent: strings are clipped, numbers bounded, unknown keys dropped.
    """

    def text(value: Any, limit: int = 64) -> str | None:
        return value[:limit] if isinstance(value, str) else None

    def number(value: Any, high: float) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return max(0.0, min(float(value), high))

    viewport = shown.get("viewport") if isinstance(shown.get("viewport"), dict) else {}
    return {
        "screensaver": text(shown.get("screensaver"), 32),
        "face": text(shown.get("face"), 32),
        "dashboard_id": text(shown.get("dashboard_id")),
        "page_id": text(shown.get("page_id")),
        "dashboard_version": number(shown.get("dashboard_version"), 1_000_000),
        "render_errors": number(shown.get("render_errors"), 1_000_000),
        # The last failure in the page's words: a rollback with no cause to
        # find was all three walls' story on 2026-10-28.
        "render_error": text(shown.get("render_error"), 600),
        # Layers whose DOM did not match their model at the page's idle check
        # (frontend core/layer.js): a page left half on the glass, a sheet left inert.
        "layer_violations": number(shown.get("layer_violations"), 1_000_000),
        "layer_violation": text(shown.get("layer_violation"), 300),
        "active": shown.get("active") if isinstance(shown.get("active"), bool) else None,
        "idle_ms": number(shown.get("idle_ms"), 86_400_000),
        "viewport": {
            "w": number(viewport.get("w"), 10_000),
            "h": number(viewport.get("h"), 10_000),
            "dpr": number(viewport.get("dpr"), 8),
        },
        "reported_at": utcnow_iso(),
    }
