"""Report a problem (Settings → System). Admin only.

  POST /api/problem-report            {what}: the redacted report, the exact
                                      file text a download holds, and a GitHub
                                      issue link with a short summary
  GET  /api/problem-report/settings   the words always hidden, and whether
                                      crash summaries are sent (and can be)
  PUT  /api/problem-report/settings   {extra_words, send_crash_summaries}

Nothing here sends anything: the admin downloads the file or opens the issue
link in the owner's own browser. Crash summaries go only to a DSN a
self-hoster set (system/crashes.py), and only when switched on here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.system import crashes, report

router = APIRouter(prefix="/api/problem-report", tags=["problem-report"])


class Ask(BaseModel):
    what: str = Field(default="", max_length=2000)


class Settings(BaseModel):
    extra_words: list[str] = Field(default_factory=list, max_length=200)
    send_crash_summaries: bool = False


def _public(ctx: AppContext) -> dict[str, Any]:
    saved = crashes.settings(ctx)
    return {
        "extra_words": saved.extra_words,
        "send_crash_summaries": saved.send_crash_summaries and crashes.dsn() is not None,
        "crash_summaries_available": crashes.dsn() is not None,
    }


@router.post("")
def build(
    body: Ask,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    return report.build(ctx, request, what=body.what)


@router.get("/settings")
def get_settings(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return _public(ctx)


@router.put("/settings")
def put_settings(
    body: Settings,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    if body.send_crash_summaries and crashes.dsn() is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "There is nowhere to send crash summaries: HOMEFRAME_CRASH_REPORT_DSN is not set.",
        )
    words = sorted({w.strip()[:64] for w in body.extra_words if w.strip()})
    saved = crashes.save_settings(
        ctx,
        crashes.ReportSettings(extra_words=words, send_crash_summaries=body.send_crash_summaries),
    )
    ctx.audit.record(
        actor=admin.id,
        action="problem_report.settings",
        detail={"send_crash_summaries": saved.send_crash_summaries, "words": len(words)},
        request=request,
    )
    return _public(ctx)
