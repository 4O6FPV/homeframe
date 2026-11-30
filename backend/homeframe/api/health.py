"""Health endpoint — NFR-8, M0 exit gate ("`docker compose up` … /healthz OK").

Deliberately unauthenticated: it is what the container healthcheck and the
compose dependency ordering poll, neither of which can hold a session. It
therefore reports *liveness and coarse readiness only* — never a hostname, a
token state beyond "configured: true/false", or anything else that would help
an unauthenticated caller (FR-SEC-3).

`/healthz` stays 200 whenever the process can serve traffic. A disconnected HA
is reported in the body but is not a 503: the panels must still be able to load
their cached dashboards while HA is down (NFR-5), so failing the healthcheck
would have the orchestrator restart us for something that is not our fault.

`build` is the bundle fingerprint (`runtime.build_id`): a digest of the served
`index.html`, which names assets that are already public under `/assets/` by
their hashed filenames — so it tells an unauthenticated caller nothing the
asset URLs did not, and it tells the admin's foot which bundle it is looking
at, which is the fact you need when a wall seems to run yesterday's build.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends

from homeframe import __version__
from homeframe.api.runtime import build_id
from homeframe.auth.deps import get_context
from homeframe.core.context import AppContext

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz(ctx: AppContext = Depends(get_context)) -> dict:
    return {
        "status": "ok",
        "version": __version__,
        # The bundle fingerprint the panels compare across reconnects. Here so
        # the admin's foot can say which build it is looking at — the fact you
        # need when a wall seems to be running yesterday's bundle.
        "build": build_id(ctx.settings),
        "setup_complete": not ctx.is_first_run,
        "ha": {
            "configured": ctx.ha_config.is_configured,
            "connected": ctx.ha.is_connected,
        },
        # Seconds since each installed TV last checked in (every 30 s, asleep or
        # not), for an external monitor's alert: a TV locked out for hours
        # otherwise goes unnoticed.
        "tvs": _tv_ages(),
        # The same for the wall panels and tablets (seconds since their agent's
        # last liveness report). The bedroom Pi was off the network for twelve
        # days in 2026-11 and only the overnight digest mentioned it.
        "panels": _panel_ages(ctx),
        # The optional dependencies that are configured and failing now, by name
        # only (`immich`, `frigate`): the reasons are the admin's, at
        # /api/status/dependencies.
        "degraded": _degraded(ctx),
    }


def _degraded(ctx: AppContext) -> list[str]:
    try:
        return sorted(key for key, state in ctx.status.states().items() if state == "degraded")
    except Exception:  # noqa: BLE001 - liveness must answer whatever a check does
        return []


def _panel_ages(ctx: AppContext) -> dict[str, int]:
    try:
        return {
            p.id: int(p.liveness_age_seconds)
            for p in ctx.panels.list()
            if p.liveness_age_seconds is not None
        }
    except Exception:  # noqa: BLE001 - no panel store (tests, first run): nothing to report
        return {}


def _tv_ages() -> dict[str, int]:
    try:
        from homeframe.tv import store

        now = time.time()
        return {
            t["id"]: int(now - t["last_seen"])
            for t in store.q("select id, last_seen from tvs where coalesce(last_seen, 0) > 0")
        }
    except Exception:  # noqa: BLE001 - no TV store (tests, first run): no TVs to report
        return {}
