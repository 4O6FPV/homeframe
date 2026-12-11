"""The household report (#239; system/household_report.py). Admin only.

  GET    /api/household-report            the switch, what is kept, and the
                                          last 7 and 30 days: screens, uptime
                                          and recoveries, updates, features
  PUT    /api/household-report            {enabled}: the `household_report`
                                          feature's switch (off by default)
  DELETE /api/household-report/data       delete every day that was kept
  GET    /api/household-report/download   ?format=json|csv: the same summary
                                          as a file's text, no screen named

Nothing here sends anything anywhere: the report is counted on this server,
kept on this server and read from this server. The download is handed to the
owner's own browser, and what they do with the file is their choice.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from homeframe.api.features import gates_of
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.features import registry
from homeframe.system import household_report as hr

router = APIRouter(prefix="/api/household-report", tags=["household-report"])


class Switch(BaseModel):
    enabled: bool


def _features(request: Request, ctx: AppContext) -> list[dict[str, Any]]:
    gates = gates_of(request, ctx)
    return [
        {
            "id": f.id,
            "name": f.name,
            "enabled": gates.enabled(f),
            "help_article": f.help_article,
        }
        for f in registry.load().features.values()
        if f.id != hr.FEATURE_ID
    ]


def _summary(request: Request, ctx: AppContext) -> dict[str, Any]:
    return hr.summary(ctx.household_report, hr.screens_now(ctx), _features(request, ctx))


@router.get("")
def read(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return _summary(request, ctx)


@router.put("")
def switch(
    body: Switch,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    reg = registry.load()
    feature = reg.feature(hr.FEATURE_ID)
    gates = gates_of(request, ctx)
    gates.migrate(ctx, reg)
    if not body.enabled:
        # What was counted since the last look is kept, then the counting stops.
        ctx.household_report.flush()
    gates.set(feature, body.enabled)
    ctx.audit.record(
        actor=admin.id,
        action="feature.switched",
        target=hr.FEATURE_ID,
        detail={"enabled": body.enabled},
        request=request,
    )
    return _summary(request, ctx)


@router.delete("/data")
def delete_data(
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    removed = ctx.household_report.delete_all()
    ctx.audit.record(
        actor=admin.id,
        action="household_report.delete",
        detail={"days": removed},
        request=request,
    )
    return _summary(request, ctx)


@router.get("/download")
def download(
    request: Request,
    format: Literal["json", "csv"] = "json",  # noqa: A002 - the query's name
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    found = _summary(request, ctx)
    text = hr.as_csv(found) if format == "csv" else hr.as_json(found)
    return {"file_name": f"homeframe-household-report.{format}", "file_text": text}


@router.post("/demo-sample")
def demo_sample(
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """A made-up month for the demo house (demo/seed.py). Only a demo has a
    seed key (core/demo.py); on any other server there is no such route."""
    if not ctx.settings.demo_seed_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    report = ctx.household_report
    keys = [s.key for s in hr.screens_now(ctx)]
    days = hr.sample_days(hr._today(), keys)  # noqa: SLF001
    for day in days:
        report.put_day(day)
    return {"days": len(days)}
