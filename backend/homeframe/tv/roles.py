"""The TVs' entity roles: suggestions for the editor, and the one move off guessing.

Until 2026-11-29 a TV filled the roles it had not set with guesses from
entity names (tv/defaults.py `suggested_entities`: the lock with "front" in
it, the kitchen's timer, the input_datetime with "_fed"). That suited the
house Homeframe grew up in and nobody else, so a TV is now only sent what
needs no guess (`house_entities`); the guesses are suggestions the editor
offers (GET /api/tv-hub/suggested-entities), and each built-in button says
which roles it needs (GET /api/tv-hub/tvs/{id}/buttons).

`adopt_guesses` keeps an existing install exactly as it was: once, every TV
stores the guesses it was being sent for the roles it had not set, so its
config does not change when the guessing stops.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from homeframe.auth.deps import require_admin
from homeframe.core.logging import get_logger
from homeframe.ha import vehicles
from homeframe.tv import actions, config, defaults, tvs
from homeframe.tv import store as db

log = get_logger(__name__)

router = APIRouter(prefix="/api/tv-hub", tags=["tv"], dependencies=[Depends(require_admin)])

#: Marks the move done in the config collection (one record, `{"done": true}`).
ADOPTED_RECORD = "tv_roles_adopted"


@router.get("/suggested-entities")
async def suggested() -> dict[str, Any]:
    """What Home Assistant's entity names suggest for each role (the editor's offer)."""
    return {"suggested": defaults.suggested_entities(defaults._registry)}  # noqa: SLF001


@router.get("/vehicles")
async def vehicle_list() -> dict[str, Any]:
    """The cars Home Assistant has (ha/vehicles.py), each with the TV car role it
    fills: the editor's picker when there is more than one."""
    found = vehicles.readable(defaults._registry)  # noqa: SLF001
    return {"vehicles": [car.public() for car in found]}


@router.get("/tvs/{tv_id}/buttons")
async def buttons(tv_id: str) -> dict[str, Any]:
    """Each built-in button, whether it is a household preset and what it still needs."""
    tv = tvs.get(tv_id)
    return {"buttons": actions.button_catalogue(tv["config"].get("entities") or {})}


def _legacy_timer(timers: list[str], room: str) -> str:
    """The 10-minute timer as the TV chose it before: named for the room, else the
    kitchen's, else the first."""
    return (
        next((t for t in timers if room and room in t), None)
        or next((t for t in timers if "kitchen" in t), None)
        or (timers[0] if timers else "")
    )


def adopt_guesses(registry: Any, collection: Any) -> list[str]:
    """Once, after Home Assistant's registry has loaded: store on each TV the guessed
    roles it was being sent and has not set, so nothing it shows changes. The TVs
    changed."""
    try:
        if collection.get(ADOPTED_RECORD).get("done"):
            return []
    except Exception:  # noqa: BLE001 - not done yet
        log.debug("tv_roles_not_adopted_yet")
    if registry is None or not getattr(registry, "is_synced", False):
        return []
    guessed = defaults.suggested_entities(registry)
    # What is still found without a guess (everyone in the person registry) keeps
    # following Home Assistant rather than being frozen on the TV.
    still_found = defaults.house_entities(registry)
    guessed = {role: value for role, value in guessed.items()
               if still_found.get(role) != value}
    changed: list[str] = []
    for row in db.q("select id, room, config from tvs"):
        cfg = json.loads(row["config"] or "{}")
        stored = cfg.get("entities") if isinstance(cfg.get("entities"), dict) else {}
        add = {role: value for role, value in guessed.items()
               if role not in stored and role != "quick_timer"}
        if "quick_timer" not in stored:
            timers = list(stored.get("timers") or guessed.get("timers") or [])
            timer = _legacy_timer(timers, row["room"] or "")
            if timer:
                add["quick_timer"] = timer
        if not add:
            continue
        cfg["entities"] = {**stored, **config.clean_entities(add)}
        db.x("update tvs set config = ? where id = ?", json.dumps(cfg), row["id"])
        changed.append(row["id"])
    collection.put(ADOPTED_RECORD, {"id": ADOPTED_RECORD, "done": True})
    log.info("tv_roles_adopted", tvs=changed)
    return changed
