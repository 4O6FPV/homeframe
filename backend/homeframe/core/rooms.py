"""Rooms are Home Assistant's areas (plan Phase 6: one room source).

Rooms used to be typed into the admin by hand, and only the kitchen ever was —
so the desk and the living-room tablet sat in no room at all, and every
room-aimed alert and camera skipped them. Home Assistant already knows the
house's areas, the voice assistant already reads them, and the TVs and the HA
contracts already speak in their ids (office, living_room, bedroom).

So each HA area is a room here, by the same id, kept in step on every connect
and every registry change. Only the name is HA's: a room's occupancy sensors
are this server's own setting and are never touched. A room HA no longer has
is kept (a panel may still sit in it) and named in the log.
"""

from __future__ import annotations

import re
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.models.panel import ID_PATTERN, Room

log = get_logger(__name__)


def sync_rooms_from_areas(
    panels: Any, registry: Any, skip: frozenset[str] = frozenset()
) -> list[str]:
    """Upsert a room per HA area; returns the ids created or renamed.

    `skip` is the areas somebody chose not to have as rooms (the guided
    setup's Rooms step): left alone, neither created nor renamed.
    """
    snapshot = registry.snapshot
    if not snapshot.is_synced:
        return []
    have = {room.id: room for room in panels.list_rooms()}
    changed = []
    for area_id, area in snapshot.areas.items():
        if area_id in skip:
            continue
        if not re.fullmatch(ID_PATTERN, area_id):
            log.warning("room_area_id_unusable", area_id=area_id)
            continue
        room = have.get(area_id)
        if room is None:
            panels.save_room(Room(id=area_id, name=area.name))
            changed.append(area_id)
        elif room.name != area.name:
            room.name = area.name
            panels.save_room(room)
            changed.append(area_id)
    orphans = sorted(set(have) - set(snapshot.areas) - skip)
    if changed or orphans:
        log.info("rooms_synced_from_areas", changed=changed, not_in_home_assistant=orphans)
    return changed
