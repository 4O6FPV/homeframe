"""The room's controls for a room screen, from what its wall already shows.

"Most used" is read off the room's own board: the tiles its window shows, in
the board's order (which the household arranged, or the starter board picked),
and its scenes. A room with no board gets what a starter board would pick
(core/window_plan.py `plan_room`). Either way nothing here names an entity of
its own.
"""

from __future__ import annotations

from typing import Any

from homeframe.core.window_plan import default_scenes, plan_room
from homeframe.eink.data import room_name, window_config
from homeframe.esp.config import MAX_LABEL, Climate, Controls, Light, Media, Scene, label
from homeframe.esp.store import EspStore
from homeframe.esp.text import ScreenWords, screen_text

#: More lights than this in a room are still switched by the Lights button.
MAX_LIGHTS = 12
MAX_SCENES = 6


#: Other ESPHome displays' own backlights, by the end of their entity id.
_BACKLIGHTS = ("display_backlight", "screen_backlight")


def backlights(entities: dict[str, Any], screens: list[str]) -> frozenset[str]:
    """Lights that are a display's backlight, not the room's (#286): "Lights"
    must not switch the screen itself off. `screens` are the names of this
    house's small touchscreens, which is what Home Assistant calls their
    devices; one installed since then says `config` itself."""
    names = {name.casefold() for name in screens if name}
    return frozenset(
        entity_id for entity_id, entity in entities.items()
        if entity_id.startswith("light.") and entity.platform == "esphome" and (
            entity.entity_category in ("config", "diagnostic")
            or (entity.device_name or "").casefold() in names
            or entity_id.endswith(_BACKLIGHTS)
            # Our configs name it "Backlight", and ESPHome's id for it keeps that
            # through a rename, when the entity id and device name do not.
            or (getattr(entity, "unique_id", "") or "").casefold().endswith("-light-backlight")
        )
    )


def _friendly(states: dict, entity_id: str) -> str:
    name = ((states.get(entity_id) or {}).get("attributes") or {}).get("friendly_name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    words = entity_id.split(".", 1)[-1].replace("_", " ")
    return words[:1].upper() + words[1:]


def _short(name: str, room: str) -> str:
    """"Kitchen ceiling" in the kitchen is "Ceiling"."""
    if room and name.lower().startswith(room.lower() + " ") and len(name) > len(room) + 1:
        rest = name[len(room):].strip()
        return rest[:1].upper() + rest[1:]
    return name


def _number(value: Any, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return number if number == number and abs(number) < 1000 else fallback


def climate_of(entity_id: str, name: str, states: dict,
               words: ScreenWords | None = None) -> Climate:
    attrs = (states.get(entity_id) or {}).get("attributes") or {}
    low = _number(attrs.get("min_temp"), 7.0)
    high = _number(attrs.get("max_temp"), 35.0)
    # A thermostat in Fahrenheit steps by whole degrees; Home Assistant says
    # the step when the device has one.
    step = _number(attrs.get("target_temp_step"), 1.0 if high > 45 else 0.5)
    if not 0.1 <= step <= 5:
        step = 0.5
    if high <= low:
        low, high = 7.0, 35.0
    heat = (words or ScreenWords()).heat
    return Climate(entity_id, label(name, heat), step=step, low=low, high=high)


def from_config(config: dict[str, Any], states: dict, room: str,
                words: ScreenWords | None = None,
                skip: frozenset[str] = frozenset()) -> Controls:
    """The controls in a window widget's config (its tiles and scenes), less
    the lights in `skip`; a name the screen cannot draw becomes "Light 1" in
    the screen's language."""
    words = words or ScreenWords()
    lights: list[Light] = []
    climate: Climate | None = None
    media: Media | None = None
    for tile in config.get("tiles") or []:
        if not isinstance(tile, dict):
            continue
        kind = tile.get("kind")
        entities = [e for e in (tile.get("entities") or [tile.get("entity")])
                    if isinstance(e, str)]
        title = str(tile.get("label") or "").strip()
        if kind == "light":
            for entity_id in entities:
                if entity_id in skip:
                    continue
                if entity_id.startswith("light.") and all(x.entity != entity_id for x in lights):
                    name = _short(_friendly(states, entity_id), room)
                    plain = words.light.format(number=len(lights) + 1)
                    lights.append(Light(entity_id, label(name, plain)))
        elif kind == "climate" and climate is None and entities:
            if entities[0].startswith("climate."):
                climate = climate_of(entities[0], title or words.heat, states, words)
        elif kind == "media" and media is None and entities:
            if entities[0].startswith("media_player."):
                media = Media(entities[0], label(title, words.music))
    scenes: list[Scene] = []
    for scene in config.get("scenes") or []:
        entity_id = scene.get("entity") if isinstance(scene, dict) else scene
        if not isinstance(entity_id, str) or not entity_id.startswith("scene."):
            continue
        said = (scene.get("label") if isinstance(scene, dict) else None) or _short(
            _friendly(states, entity_id), room)
        plain = words.scene.format(number=len(scenes) + 1)
        scenes.append(Scene(entity_id, label(str(said), plain)))
    return Controls(lights=tuple(lights[:MAX_LIGHTS]), scenes=tuple(scenes[:MAX_SCENES]),
                    climate=climate, media=media)


def controls_for(ctx, room_id: str | None, board_id: str | None, states: dict,
                 words: ScreenWords | None = None) -> Controls:
    """The room's controls now: its board's, else what a starter board would pick."""
    if not room_id:
        return Controls()
    room = room_name(ctx, room_id)
    skip = backlights(ctx.registry.snapshot.entities,
                      [screen_text(s.name, 64) for s in EspStore(ctx.store).list()])
    if not board_id:
        placed = ctx.panels.get_room(room_id)
        board_id = placed.board_id if placed else None
    config = window_config(ctx, board_id)
    if config is not None:
        return from_config(config, states, room, words, skip)
    area = ctx.registry.get_area(room_id)
    if area is None:
        return Controls()
    plan = plan_room(
        area_id=room_id, area_name=room,
        area_entities=ctx.registry.entities_in_area(room_id), states=states,
        frigate_cameras=[], tv_rooms=set(),
        registry=dict(ctx.registry.snapshot.entities),
        panel_rooms={p.room_id for p in ctx.panels.list() if p.room_id},
    )
    tiles = [c.tile() for c in plan["_objects"] if c.default]
    chosen = set(plan["default_scenes"] or default_scenes(plan["scenes"]))
    scenes = [s for s in plan["scenes"] if s["entity"] in chosen]
    return from_config({"tiles": tiles, "scenes": scenes}, states, room, words, skip)


__all__ = ["MAX_LABEL", "backlights", "climate_of", "controls_for", "from_config"]
