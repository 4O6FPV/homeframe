"""Watch a publish land on the walls, and take it back if it breaks them.

Publishing used to be all-at-once and unobserved: every panel showing the
board reloaded onto it, and if a widget in the new version threw, the glass
showed "Widget failed to render" until somebody noticed and found the
rollback button.

Now each panel's own heartbeat (panel_ws.browser_report) says which version
it is showing and how many widgets have thrown since it loaded. After a
publish, the watch waits for the panels to pick the new version up (they
reload when nobody is using them, so that can take a while), then gives each
`SETTLE_SECONDS` on it. A panel whose render errors climb above what it had on
the previous version rolls the board back to that version — logged, audited
and pushed to the walls — and says why. A panel that never picks it up inside
the window (off, asleep, unplugged) is not a failure; the publish is reported
as unconfirmed.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

SETTLE_SECONDS = 300.0
# A reload waits for the panel to be idle, up to 15 minutes, before it lands.
WINDOW_SECONDS = 25 * 60.0
INTERVAL_SECONDS = 30.0


class PublishWatch:
    def __init__(
        self,
        reports: dict[str, dict[str, Any]],
        *,
        rollback: Callable[[str, int], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        settle_seconds: float = SETTLE_SECONDS,
        window_seconds: float = WINDOW_SECONDS,
        interval_seconds: float = INTERVAL_SECONDS,
    ) -> None:
        self._reports = reports
        self.rollback = rollback
        #: The per-panel history, when there is one (set by the context).
        self.events: Any = None
        self._clock = clock
        self.settle_seconds = settle_seconds
        self.window_seconds = window_seconds
        self.interval_seconds = interval_seconds
        self._tasks: dict[str, asyncio.Task] = {}
        #: The last outcome per board, for the admin.
        self.outcomes: dict[str, dict[str, Any]] = {}

    def _showing(self, dashboard_id: str) -> dict[str, dict[str, Any]]:
        return {
            panel: report
            for panel, report in self._reports.items()
            if report and report.get("dashboard_id") == dashboard_id
        }

    def baseline(self, dashboard_id: str) -> dict[str, float]:
        """Render errors each panel had on the version being replaced."""
        return {
            panel: float(report.get("render_errors") or 0)
            for panel, report in self._showing(dashboard_id).items()
        }

    def watch(
        self, dashboard_id: str, version: int, previous: int, *, baseline: dict[str, float]
    ) -> None:
        running = self._tasks.pop(dashboard_id, None)
        if running is not None:
            running.cancel()  # a newer publish supersedes the watch on the older one
        self.outcomes[dashboard_id] = {"version": version, "state": "watching"}
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (a sync caller in tests): nothing to watch with
        self._tasks[dashboard_id] = loop.create_task(
            self.run(dashboard_id, version, previous, baseline)
        )

    async def run(
        self, dashboard_id: str, version: int, previous: int, baseline: dict[str, float]
    ) -> str:
        started = self._clock()
        adopted: dict[str, float] = {}
        while self._clock() - started < self.window_seconds:
            await asyncio.sleep(self.interval_seconds)
            showing = self._showing(dashboard_id)
            for panel, report in showing.items():
                if report.get("dashboard_version") != version:
                    continue
                adopted.setdefault(panel, self._clock())
                errors = float(report.get("render_errors") or 0)
                if errors > baseline.get(panel, 0.0):
                    return self._roll_back(dashboard_id, version, previous, panel, errors)
            on_it = [p for p, r in showing.items() if r.get("dashboard_version") == version]
            if on_it and len(on_it) == len(showing) and all(
                self._clock() - adopted[p] >= self.settle_seconds for p in on_it
            ):
                log.info("publish_confirmed", dashboard_id=dashboard_id, version=version,
                         panels=sorted(on_it))
                self.outcomes[dashboard_id] = {"version": version, "state": "confirmed",
                                               "panels": sorted(on_it)}
                return "confirmed"
        log.warning("publish_unconfirmed", dashboard_id=dashboard_id, version=version,
                    adopted=sorted(adopted),
                    hint="no panel showing this board settled on it inside the window")
        self.outcomes[dashboard_id] = {"version": version, "state": "unconfirmed",
                                       "panels": sorted(adopted)}
        return "unconfirmed"

    def _roll_back(
        self, dashboard_id: str, version: int, previous: int, panel: str, errors: float
    ) -> str:
        log.error(
            "publish_rolled_back",
            dashboard_id=dashboard_id,
            version=version,
            restored=previous,
            panel=panel,
            render_errors=errors,
            hint="widgets on the new version threw on a wall; the previous version is back",
        )
        self.outcomes[dashboard_id] = {
            "version": version, "state": "rolled_back", "restored": previous,
            "panel": panel, "render_errors": errors,
        }
        if self.events is not None:
            self.events.record(panel, "publish_rolled_back", dashboard_id=dashboard_id,
                               version=version, restored=previous, render_errors=errors)
        if self.rollback is not None:
            self.rollback(dashboard_id, previous)
        return "rolled_back"
