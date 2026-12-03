"""Alert rules — CRUD for the admin, and the live list for a panel.

`GET /api/alerts/live` is `require_viewer` because panels read it; everything
that writes is admin-only.

Panels are also *pushed* the live list over their socket, so this endpoint is
the cold-start path rather than a poll. A panel that had to poll for alerts
would learn about a smoke alarm on its next tick, which is the one alert where
that is not acceptable.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from homeframe.alerts.house import HouseActionError
from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha import picked
from homeframe.models.alert import (
    ALERT_ID_PATTERN,
    NOTIFY_SERVICE_PATTERN,
    PERSISTENT_NOTIFICATION,
    AlertRule,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

_ID_RE = re.compile(ALERT_ID_PATTERN)


class AlertRuleRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    severity: str = Field(default="warning", pattern="^(info|warning|critical)$")
    entity_ids: list[str] = Field(default_factory=list, max_length=200)
    domain: str = Field(default="", max_length=32)
    device_classes: list[str] = Field(default_factory=list, max_length=16)
    exclude: list[str] = Field(default_factory=list, max_length=32)
    states: list[str] = Field(min_length=1, max_length=8)
    delay_seconds: int = Field(default=0, ge=0, le=86_400)
    text: str = Field(default="{name}", max_length=120)
    notify: bool = False
    notify_service: str = Field(
        default=PERSISTENT_NOTIFICATION, pattern=NOTIFY_SERVICE_PATTERN, max_length=64
    )


@router.get("")
def list_rules(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    return {"alerts": [rule.model_dump() for rule in ctx.alerts.list()]}


@router.get("/live")
def live_alerts(
    ctx: AppContext = Depends(get_context),
    _user: User = Depends(require_viewer),
) -> dict:
    """What is wrong right now, worst first.

    The cold-start path for a panel. The socket pushes changes, because a
    panel that learned about a smoke alarm on its next poll would be a panel
    with a poll interval standing between somebody and a fire.
    """
    # Through the watcher rather than over every state we hold: it knows
    # which entities the rules actually resolved to, and it is the same
    # evaluation the panels were pushed — so this endpoint and the socket can
    # never disagree about what is wrong.
    return {"alerts": ctx.alert_watcher.current()}


@router.post("/house/{key}/dismiss")
async def dismiss_house_alert(
    key: str,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    """Dismiss one of Home Assistant's alerts from a screen: it clears on every
    panel, TV and phone at once (alerts/house.py `dismiss`)."""
    if not await ctx.house.dismiss(key[:120], caller=f"user:{user.id}"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such alert")
    return {"ok": True}


@router.post("/house/{key}/action")
async def run_house_alert_action(
    key: str,
    ctx: AppContext = Depends(get_context),
    user: User = Depends(require_viewer),
) -> dict:
    """Run a Home Assistant alert's action button (its script), then clear the
    alert everywhere as Dismiss does (alerts/house.py `run_action`). A repeat
    tap within 30 s answers `already: true` and runs nothing."""
    try:
        who = f"user:{user.id}" if isinstance(user, User) else f"panel:{user.id}"
        return await ctx.house.run_action(key[:120], caller=who)
    except HouseActionError as exc:
        raise HTTPException(exc.status, exc.message) from exc


@router.put("/{rule_id}")
async def save_rule(
    rule_id: str,
    payload: AlertRuleRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    if not _ID_RE.match(rule_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid alert id")

    rule = AlertRule(id=rule_id, **payload.model_dump())
    # The phone it pushes to must be one Home Assistant has: a notify action
    # that does not exist failed at every alert, in a log line nobody read.
    if rule.notify and rule.notify_service.startswith("notify."):
        try:
            await picked.require(ctx, [rule.notify_service])
        except picked.Missing as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    ctx.alerts.save(rule)
    # The rule changed, so every timer it was keeping is about a question
    # nobody asked any more. Keeping them would let a shortened delay fire
    # instantly on a start time from the old rule.
    ctx.alert_engine.forget()
    log.info("alert_rule_saved", rule_id=rule_id, enabled=rule.enabled)
    return rule.model_dump()


@router.delete("/{rule_id}")
def delete_rule(
    rule_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    if not ctx.alerts.delete(rule_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such alert")
    ctx.alert_engine.forget()
    return {"deleted": rule_id}
