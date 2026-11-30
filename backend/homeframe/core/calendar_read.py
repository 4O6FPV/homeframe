"""Reading events from Home Assistant's calendars, for the server's own use.

`calendar.get_events` with a response, flattened into one list with each event
tagged by the calendar it came from (`"calendar": "calendar.family"`). The
morning brief (brief/service.py) and the trip countdown (trips/service.py)
read through here. Raises what Home Assistant raises: each caller decides what
a calendar that will not answer means for it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any


async def get_events(
    ha: Any, calendars: list[str], start: datetime, end: datetime
) -> list[dict[str, Any]]:
    if not calendars:
        return []
    result = await ha.send_command(
        "call_service",
        domain="calendar",
        service="get_events",
        target={"entity_id": calendars},
        service_data={"start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
        return_response=True,
    )
    response = (result or {}).get("response", {}) if isinstance(result, dict) else {}
    events: list[dict[str, Any]] = []
    for calendar, payload in (response or {}).items():
        for event in (payload or {}).get("events", []):
            if isinstance(event, dict):
                events.append({**event, "calendar": calendar})
    return events
