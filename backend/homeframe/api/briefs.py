"""Morning briefs as objects (brief/briefs.py, ADMIN-UX-PLAN §16.1). Admin only.

  GET    /api/briefs                 every brief
  POST   /api/briefs                 a new one ({name, people}), in shadow mode
  GET    /api/briefs/{id}
  PUT    /api/briefs/{id}            the whole brief, with the revision it was loaded at
  DELETE /api/briefs/{id}
  GET    /api/briefs/{id}/preview    the words it would say now (?person=), and
                                     whether it would run now and why not
  GET    /api/briefs/{id}/shadow     what it would have done, beside Home
                                     Assistant's own briefs, newest first
  GET    /api/briefs/import          what the house's Home Assistant automations
                                     describe (read only, nothing saved), and
                                     the sensors they read for each person
  POST   /api/briefs/import          save those not already here, and fill each
                                     person's empty brief sensors (travel time,
                                     sleep) with the ones Home Assistant uses

Every brief is in shadow mode: Homeframe decides and logs, and Home Assistant
keeps speaking. A brief sent with `mode: live` is refused with 409 until a
week of shadow decisions has matched Home Assistant's.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, ValidationError

from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.brief import decide, import_ha, words
from homeframe.brief.briefs import Brief, briefs_of, default_brief
from homeframe.brief.service import BriefService
from homeframe.brief.shadow import shadow_of
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.storage.json_store import Edit

log = get_logger(__name__)

router = APIRouter(prefix="/api/briefs", tags=["briefs"])

LIVE_REFUSED = (
    "Briefs stay in shadow mode for now: Homeframe speaks only after a week of its "
    "shadow log matches Home Assistant's own briefs."
)
# Home Assistant's brief and Homeframe's decision within this of each other match.
MATCH_MINUTES = 15
# The comparison reads this many most recent mornings: the week of §16.1.
SUMMARY_DAYS = 7


class NewBrief(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    people: list[str] = Field(default_factory=list, max_length=16)


_PLAIN = {
    "this trigger needs the sensor it watches": "Pick a sensor for each start.",
    "a time trigger needs a time": "Give each timed start a time.",
    "the window has to end after it starts": "The morning has to end after it starts.",
}


def _plain(error: ValidationError) -> str:
    """The first problem, in words a person can act on."""
    first = error.errors()[0]
    message = str(first.get("msg", "")).removeprefix("Value error, ")
    if message in _PLAIN:
        return _PLAIN[message]
    if "valid Home Assistant entity id" in message or "is not a time" in message:
        return message[:1].upper() + message[1:] + "."
    return "Something in the brief is not right. Check each part and save again."


def _audit(ctx: AppContext, admin: User, action: str, brief: Brief, request: Request) -> None:
    """In the audit trail in its own words (Activity reads them), not as a request line."""
    ctx.audit.record(
        actor=admin.id, action=action, target=brief.id, detail={"name": brief.name}, request=request
    )


def _public(brief: Brief) -> dict[str, Any]:
    return brief.model_dump(mode="json")


def _get(ctx: AppContext, brief_id: str) -> Brief:
    brief = briefs_of(ctx).get(brief_id)
    if brief is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such brief.")
    return brief


def _new_id(ctx: AppContext, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "brief"
    store, candidate, n = briefs_of(ctx), base, 2
    while store.get(candidate) is not None:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


async def _changed(ctx: AppContext) -> None:
    try:
        await shadow_of(ctx).refresh()
    except Exception:  # noqa: BLE001 - the edit is saved; the runner re-reads on reconnect
        log.exception("brief_shadow_refresh_failed")


@router.get("")
async def list_briefs(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return {"briefs": [_public(b) for b in briefs_of(ctx).list()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_brief(
    body: NewBrief,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    try:
        brief = default_brief(_new_id(ctx, body.name), body.name, people=body.people)
    except ValidationError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Those people are not people in Home Assistant."
        ) from error
    saved = briefs_of(ctx).save(brief, edit=Edit())
    await _changed(ctx)
    log.info("brief_created", brief=saved.id)
    _audit(ctx, _admin, "brief.create", saved, request)
    return {"brief": _public(saved)}


@router.get("/import")
async def import_preview(
    ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    briefs, sensors = await import_ha.read_home_assistant(ctx)
    return {"found": [_public(b) for b in briefs], "people": sensors}


@router.post("/import")
async def import_briefs(
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    store = briefs_of(ctx)
    added, kept = [], []
    briefs, sensors = await import_ha.read_home_assistant(ctx)
    for brief in briefs:
        if store.get(brief.id) is not None:
            kept.append(brief.id)
            continue
        added.append(_public(store.save(brief, edit=Edit())))
    # A person's travel time and sleep are theirs, not a brief's: filled even
    # for a brief already here, and only where the admin has picked none.
    people = import_ha.fill_person_sensors(ctx, sensors)
    await _changed(ctx)
    log.info("brief_imported", added=[b["id"] for b in added], kept=kept)
    ctx.audit.record(
        actor=_admin.id,
        action="brief.import",
        detail={"count": len(added), "sensors": sum(len(p["set"]) for p in people)},
        request=request,
    )
    return {"added": added, "kept": kept, "people": people}


@router.get("/{brief_id}")
async def get_brief(
    brief_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    return {"brief": _public(_get(ctx, brief_id))}


@router.put("/{brief_id}")
async def save_brief(
    brief_id: str,
    body: dict[str, Any],
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    current = _get(ctx, brief_id)
    if body.get("mode") not in (None, "shadow"):
        raise HTTPException(status.HTTP_409_CONFLICT, LIVE_REFUSED)
    try:
        brief = Brief.model_validate(
            {
                **body,
                "id": brief_id,
                "source": body.get("source", current.source and current.source.model_dump()),
            }
        )
    except ValidationError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, _plain(error)) from error
    saved = briefs_of(ctx).save(brief, edit=Edit(expected=body.get("revision")))
    await _changed(ctx)
    _audit(ctx, _admin, "brief.save", saved, request)
    return {"brief": _public(saved)}


@router.delete("/{brief_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_brief(
    brief_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> Response:
    gone = _get(ctx, brief_id)
    briefs_of(ctx).delete(brief_id)
    shadow_of(ctx).forget(brief_id)
    await _changed(ctx)
    log.info("brief_deleted", brief=brief_id)
    _audit(ctx, _admin, "brief.delete", gone, request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{brief_id}/preview")
async def preview(
    brief_id: str,
    person: str | None = None,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict[str, Any]:
    brief = _get(ctx, brief_id)
    who = person if person in brief.people else (brief.people[0] if brief.people else None)
    service = BriefService(ctx)
    assembled = await (service.for_person(who) if who else service.for_house())
    said = brief.said()
    now = datetime.now().astimezone()
    runner = shadow_of(ctx)
    name = runner.name_of(who) if who else "whoever is up"
    ok, reason = decide.decide(
        brief,
        who or "person.whoever",
        now,
        ctx.states.get,
        done_today=runner.done_today(brief.id, who or "", now),
        name=name,
    )
    sentence = f"Right now it would brief {name}." if ok else f"Right now it would not: {reason}."
    return {
        "person": who,
        "voice": brief.speaks.voice,
        "words": {"full": words.full(assembled, said), "short": words.short(assembled, said)},
        "facts": words.facts(assembled, said),
        "now": {"would": ok, "reason": reason, "sentence": sentence},
    }


def _summary(entries: list[dict[str, Any]]) -> dict[str, int]:
    """Over the last SUMMARY_DAYS dates in the log: the mornings (a date and a
    person) either side briefed, and those both briefed within MATCH_MINUTES
    of each other. A Home Assistant brief for nobody in particular counts for
    everyone that date."""
    seen: dict[tuple[str, str], dict[str, list[int]]] = {}
    for entry in entries:
        if entry.get("kind") == "homeframe" and not entry.get("would"):
            continue
        try:
            at = int(datetime.fromisoformat(entry["at"]).timestamp())
        except (KeyError, ValueError):
            continue
        key = (entry.get("date") or "", entry.get("person") or "")
        seen.setdefault(key, {}).setdefault(entry.get("kind", ""), []).append(at)
    days = sorted({date for date, _ in seen}, reverse=True)[:SUMMARY_DAYS]
    mornings = matched = 0
    for (date, person), kinds in seen.items():
        if date not in days:
            continue
        if not person and any(d == date and p for d, p in seen):
            continue  # merged into that date's people, below
        ha = list(kinds.get("home_assistant", []))
        if person:
            ha += seen.get((date, ""), {}).get("home_assistant", [])
        mornings += 1
        if any(abs(a - b) <= MATCH_MINUTES * 60 for a in kinds.get("homeframe", []) for b in ha):
            matched += 1
    return {"mornings": mornings, "matched": matched}


@router.get("/{brief_id}/shadow")
async def shadow(
    brief_id: str, ctx: AppContext = Depends(get_context), _admin: User = Depends(require_admin)
) -> dict[str, Any]:
    _get(ctx, brief_id)
    entries = shadow_of(ctx).log(brief_id)
    return {"entries": list(reversed(entries)), "summary": _summary(entries)}
