"""The trip countdown (trips/).

  GET  /api/trips/next     any screen: `{"trip": {"text": "Vietnam in 4 days", ...}}`,
                           or `{"trip": null}` with no trip within the horizon
  GET  /api/trips          the admin: the trips within the horizon, each with
                           its computed name and the name the screens say
  POST /api/trips/refresh  the admin: read the travel calendars now, then as GET

The settings are the house's appearance (`trip_calendars`, `trip_horizon_days`,
`trip_names`); a save there reads the calendars again (api/appearance.py).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from homeframe.auth.deps import get_context, require_admin, require_viewer
from homeframe.core.context import AppContext
from homeframe.trips import model
from homeframe.trips.service import TripService, trips_of

router = APIRouter(prefix="/api/trips", tags=["trips"])


@router.get("/next")
async def next_trip(
    ctx: AppContext = Depends(get_context),
    _viewer: Any = Depends(require_viewer),
) -> dict[str, Any]:
    return {"trip": await trips_of(ctx).next()}


def _listing(service: TripService) -> dict[str, Any]:
    def row(trip: model.Trip) -> dict[str, Any]:
        return {
            "key": trip.key,
            "name": trip.name,
            "computed": trip.computed,
            "first_day": trip.first_day.isoformat(),
            "last_day": trip.last_day.isoformat(),
            "days": trip.days,
            "events": [piece.title for piece in trip.pieces],
        }

    current = service.current()
    return {
        "trips": [row(trip) for trip in service.upcoming()],
        "countdown": current["text"] if current else None,
        "error": service.error,
    }


@router.get("")
async def list_trips(
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    service = trips_of(ctx)
    await service.ensure_fresh()
    return _listing(service)


@router.post("/refresh")
async def refresh_trips(
    ctx: AppContext = Depends(get_context),
    _admin: Any = Depends(require_admin),
) -> dict[str, Any]:
    service = trips_of(ctx)
    await service.refresh()
    return _listing(service)
