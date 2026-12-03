"""Context rule API — FR-R-7.

Admin-only authoring, persisted, and reloaded into the running engine on every
change so a rule takes effect without a restart.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe.api.dashboards import require_window_board
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.ha import picked
from homeframe.models.rules import ContextRule

log = get_logger(__name__)

router = APIRouter(prefix="/api/rules", tags=["rules"])


@router.get("")
def list_rules(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    rules = ctx.rules.list()
    # Each camera rule's readiness ("Needs MQTT (Frigate events)"): the same for
    # every one of them, since they share Frigate's path, but said per rule so
    # the list can badge the rule that will never fire.
    camera = ctx.camera_rules.status() if any(r.trigger.type == "frigate" for r in rules) else None
    return {
        "rules": [rule.to_record() for rule in rules],
        "statuses": {r.id: camera for r in rules if r.trigger.type == "frigate" and camera},
    }


@router.get("/status")
def engine_status(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """What the engine is actually doing — the admin equivalent of a trace.

    `recent` is its latest decisions with their reasons (rules/history.py),
    every rule's, newest first.
    """
    return {
        "rules_loaded": len(ctx.rules.list()),
        "fired": ctx.engine.fired_count,
        "suppressed": ctx.engine.suppressed_count,
        "connected_panels": sorted(ctx.directives.connected_panels),
        "recent": ctx.engine.history.recent(limit=8),
    }


@router.get("/{rule_id}")
def get_rule(
    rule_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    rule = ctx.rules.get(rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    return rule.to_record()


@router.get("/{rule_id}/history")
def rule_history(
    rule_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """One rule's latest decisions — what it did, or why it held back."""
    if ctx.rules.get(rule_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    return {"history": ctx.engine.history.recent(rule_id, limit=30)}


@router.put("/{rule_id}")
async def save_rule(
    rule_id: str,
    rule: ContextRule,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    if rule.id != rule_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Rule id must match the URL"
        )
    if rule.action.type == "switch_dashboard":
        require_window_board(ctx, rule.action.dashboard_id)
    await _require_picked(ctx, rule)
    saved = ctx.rules.save(rule)
    # Reload immediately: a rule you just saved should work, not work after the
    # next restart.
    await ctx.reload_rules()
    ctx.audit.record(actor=admin.id, action="rule.save", target=rule_id, request=request)
    return saved.to_record()


async def _require_picked(ctx: AppContext, rule: ContextRule) -> None:
    """A camera rule's announcement script, phone, pause entity and AI provider must
    be ones Home Assistant has (ha/picked.py); refused with what is missing."""
    watch = rule.camera
    if watch is None:
        return
    try:
        await picked.require(ctx, [watch.announce_script, watch.notify_service, watch.pause_while])
    except picked.Missing as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if watch.verify == "ai" and await picked.llm_vision_provider_missing(ctx, watch.ai_provider):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "LLM Vision has no provider with that id. Pick one of LLM Vision's providers "
            "(Settings → Devices & services → LLM Vision in Home Assistant).")


@router.delete("/{rule_id}")
async def delete_rule(
    rule_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    if ctx.rules.get(rule_id) is None:
        # 200 on a rule that was never there makes a typo look like a
        # successful delete, and the operator goes on believing the rule they
        # meant to remove is gone.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    from homeframe.storage.trash import trash_of

    rule = ctx.rules.get(rule_id)
    kept = trash_of(ctx).keep("rule", rule_id, getattr(rule, "name", None) or rule_id, by=admin.id)
    ctx.rules.delete(rule_id)
    ctx.engine.history.forget(rule_id)
    await ctx.reload_rules()
    ctx.audit.record(actor=admin.id, action="rule.delete", target=rule_id, request=request)
    return {"ok": True, "undo": kept["id"] if kept else None}


@router.post("/{rule_id}/test")
def test_rule(
    rule_id: str,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Fire a rule by hand so an author can see where it lands.

    Bypasses the trigger but *not* the conditions, cooldown, or quiet hours —
    testing a rule should show you the behavior you will actually get,
    including the reasons it might not fire.
    """
    rule = ctx.rules.get(rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    if rule.trigger.type == "frigate":
        # The camera rule's own: its gates are Frigate's and a check's, which a
        # hand-fired test has nothing to give, so it keeps only the targeting.
        return ctx.camera_rules.test(rule)
    delivered = ctx.engine.fire(rule)
    return {"ok": True, "panels_reached": delivered}
