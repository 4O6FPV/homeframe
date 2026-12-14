"""The Integrations page (docs/INTEGRATIONS.md, #132).

- GET  /api/integrations              every service: set up or not, its state and
                                      since when, the problem, the version and
                                      whether it is tested, what it powers.
- POST /api/integrations/{id}/test    a live check of one, now.

Read-only apart from Test; nothing here polls (integrations/services.py). No
answer carries a key, a token or a password: a problem's words are cleaned
(integrations/model.py `clean`) and an address is its host alone.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from homeframe.api import status as status_api
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.integrations import ALL, BY_ID, compat
from homeframe.integrations.model import (
    MEMORY_COLLECTION,
    IntegrationStatus,
    Memory,
    Problem,
)
from homeframe.integrations.powers import Facts, powers
from homeframe.integrations.services import Integration

log = get_logger(__name__)

router = APIRouter(prefix="/api/integrations", tags=["integrations"])

#: A Test that has not answered by then is a "didn't answer".
TEST_SECONDS = 30.0


def memory_of(request: Request) -> Memory:
    memory = getattr(request.app.state, "integrations_memory", None)
    if memory is None:
        # Kept on disk: "since" and the last version heard outlive a restart.
        ctx = getattr(request.app.state, "ctx", None)
        store = getattr(ctx, "store", None)
        memory = Memory(
            collection=store.collection(MEMORY_COLLECTION) if store is not None else None
        )
        request.app.state.integrations_memory = memory
    return memory


def _status(integration: Integration, ctx: AppContext, memory: Memory) -> IntegrationStatus:
    try:
        return integration.integration_status(ctx, memory)
    except Exception as exc:  # noqa: BLE001 - one service must not blank the page
        log.warning("integration_status_failed", integration=integration.id,
                    error=type(exc).__name__)
        return IntegrationStatus("unknown")


def entry(integration: Integration, status: IntegrationStatus, facts: Facts) -> dict[str, Any]:
    set_up = status.state != "off"
    lines, screens = powers(integration.id, facts) if set_up else ([], 0)
    version = status.version[:40]
    out: dict[str, Any] = {
        "id": integration.id,
        "name": integration.name,
        "credential": integration.credential,
        "fix": integration.fix,
        "help": integration.help,
        "live": integration.live,
        "set_up": set_up,
        "state": status.state,
        "since": status.since,
        "checked_at": status.checked_at,
        "problem": status.problem.public() if status.problem else None,
        "host": status.host,
        "version": version,
        "compat": compat.verdict(integration.id, version or None),
        "failing": status.failing,
        "total": status.total,
        "powers": lines,
        "screens": screens,
    }
    if isinstance(status.extra.get("delivery"), dict):
        # ntfy: when a notification last went out, and when one last did not;
        # and the same for each person's own (by name, never their topic).
        out["delivery"] = {
            "last_ok": status.extra["delivery"].get("last_ok"),
            "last_failed": status.extra["delivery"].get("last_failed"),
            "people": list(status.extra["delivery"].get("people") or []),
        }
    if status.extra.get("provider"):
        out["provider"] = str(status.extra["provider"])
    return out


def listing(request: Request, ctx: AppContext) -> dict[str, Any]:
    memory = memory_of(request)
    facts = Facts(ctx, status_api.screens(request, ctx))
    out = [entry(i, _status(i, ctx, memory), facts) for i in ALL]
    return {
        "integrations": out,
        # Home's banner: broken, and a screen relies on it.
        "broken_on_screens": [e["id"] for e in out if e["state"] == "problem" and e["screens"]],
    }


@router.get("")
def read_integrations(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return listing(request, ctx)


@router.post("/{integration_id}/test")
async def test_integration(
    integration_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    integration = BY_ID.get(integration_id)
    if integration is None:
        raise HTTPException(404, "No such integration")
    memory = memory_of(request)
    try:
        status = await asyncio.wait_for(integration.check(ctx, memory), TEST_SECONDS)
    except TimeoutError:
        memory.checked(integration.id, IntegrationStatus("problem", Problem("timeout")))
        status = _status(integration, ctx, memory)
        if status.state != "problem":
            status = status.with_(state="problem", problem=Problem("timeout"))
    facts = Facts(ctx, status_api.screens(request, ctx))
    return {"integration": entry(integration, status, facts)}
