"""Writing an entity's state into Home Assistant over its REST API.

Home Assistant's websocket has no "set this state" command; `POST /api/states/<id>`
is how an outside program (an AppDaemon app's `set_state`, here Homeframe) shows
Home Assistant something of its own. The entity lives until Home Assistant
restarts, so the writer sends it again after every reconnect.

The token is the one the connection already uses (an admin's, or the add-on's
Supervisor token through `http://supervisor/core`, which `homeassistant_api`
allows).
"""

from __future__ import annotations

from typing import Any

import httpx

from homeframe.core.logging import get_logger
from homeframe.ha.entity_ids import valid_entity_id
from homeframe.ha.urls import rest_url

log = get_logger(__name__)

TIMEOUT_SECONDS = 10.0


async def post_state(
    ha_config: Any,
    entity_id: str,
    state: Any,
    attributes: dict[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Set `entity_id` in Home Assistant; False (logged) when it cannot be."""
    if not valid_entity_id(entity_id):
        raise ValueError(f"{entity_id!r} is not an entity id")
    connection = ha_config.get() if ha_config is not None else None
    token = ha_config.get_token() if ha_config is not None else None
    if connection is None or not token:
        return False
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            response = await client.post(
                rest_url(connection.base_url, f"/api/states/{entity_id}"),
                json={"state": str(state), "attributes": attributes},
                headers={"Authorization": f"Bearer {token}"},
            )
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        # The class name only: httpx's text can carry the address.
        log.warning("ha_post_state_failed", entity_id=entity_id, error=type(exc).__name__)
        return False
    if response.status_code not in (200, 201):
        log.warning("ha_post_state_failed", entity_id=entity_id, status=response.status_code)
        return False
    return True
