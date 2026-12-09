"""Board templates: kitchen, bedroom, bedside, living room, office, hallway, kids' room,
guest — starting points.

A window board is a pick from what Home Assistant says a room has
(core/window_plan.py). A template is a way of picking, not a board: which
*kinds* of tile lead, in what order, which scenes, and a few of the window's
own settings (what the resting screen shows, the morning brief, when it is
night). Applied to a room, it chooses from that room's candidates, so the
kitchen template on a kitchen with a timer and no blinds gives the timer and
no blinds. Nothing here names an entity, a camera or a room of any house.

Every choice stays editable afterwards on the room's **Window** page; a
template only decides where the admin starts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from homeframe.models.dashboard import MAX_TILES

MAX_SCENES = 6


@dataclass(frozen=True)
class BoardTemplate:
    id: str
    name: str
    description: str
    #: Candidate kinds in the order they lead: the part of a candidate's key
    #: before the colon (window_plan.py) — lights, blinds, garage, speaker, tv,
    #: climate, fan, timer, camera.
    tiles: tuple[str, ...]
    #: Scene words in the order they are offered ("Relax", "Nightlight"…).
    scenes: tuple[str, ...]
    #: The window's own settings this template sets (window.js documents them).
    settings: dict[str, Any] = field(default_factory=dict)
    #: The states of the house's sleep entity that mean night here, when not the default.
    night_states: tuple[str, ...] | None = None
    #: Words in a room's name that suggest this template.
    words: tuple[str, ...] = ()
    #: An installed shared board's arrangement, by role (packages/schema.py
    #: `SharedArrange` as JSON), and the role of each of `tiles`, in step with
    #: it. A room's window made from the template starts arranged (#200).
    arrange: dict[str, Any] | None = None
    roles: tuple[str, ...] = ()

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "description": self.description}


TEMPLATES: tuple[BoardTemplate, ...] = (
    BoardTemplate(
        id="kitchen",
        name="Kitchen",
        description=(
            "Timers and music first, the lights, and the morning brief: the day, the weather, "
            "who leaves when."
        ),
        tiles=("timer", "lights", "speaker", "blinds", "climate", "camera"),
        scenes=("bright", "energize", "concentrate", "relax", "dimmed"),
        settings={
            "rest": "photo",
            "glance": "full",
            "morning": {"from": "05:00", "until": "10:00"},
        },
        words=("kitchen", "dining", "breakfast", "pantry"),
    ),
    BoardTemplate(
        id="bedroom",
        name="Bedroom",
        description=(
            "Lights, blinds and the fan; warm and dark from when the house is getting ready "
            "for bed."
        ),
        tiles=("lights", "blinds", "fan", "climate", "speaker", "tv"),
        scenes=("relax", "read", "nightlight", "dimmed"),
        settings={"rest": "dark", "menu_hide": ["recipes", "meals", "shopping", "chores"]},
        night_states=("drowsy", "asleep"),
        words=("bedroom", "master", "primary", "suite"),
    ),
    BoardTemplate(
        id="bedside",
        name="Bedside",
        description=(
            "A bedside clock: the time large, the next alarm under it, the bedroom's lights "
            "and blinds; deep red and dim at night."
        ),
        tiles=("lights", "blinds", "fan", "climate", "speaker", "tv"),
        scenes=("relax", "read", "nightlight", "dimmed"),
        # The face is the window's bedside glance (frontend pages/window-bedside.js),
        # resting dark: a lit photo beside a bed is the thing a bedside clock is not.
        settings={
            "face": "bedside",
            "rest": "dark",
            "menu_hide": ["recipes", "meals", "shopping", "chores"],
        },
        night_states=("drowsy", "asleep"),
        # No words: a bedroom's name suggests the bedroom board, and choosing the
        # clock for the screen beside the bed is the household's call, not a guess.
    ),
    BoardTemplate(
        id="living",
        name="Living room",
        description=(
            "The TV and the music first, the lights and blinds; while something plays the "
            "screen becomes what is playing, with the TV's remote beside it."
        ),
        tiles=("tv", "speaker", "lights", "blinds", "climate", "fan", "camera"),
        scenes=("relax", "movie", "bright", "dimmed", "read"),
        settings={"rest": "photo", "menu_hide": ["recipes", "meals"]},
        words=("living", "lounge", "family room", "sitting", "tv room", "media room", "great room"),
    ),
    BoardTemplate(
        id="office",
        name="Office",
        description=(
            "A desk: the lights, the TV and speaker, the cameras and the day ahead; "
            "the kitchen's lists stay in the kitchen."
        ),
        tiles=("lights", "camera", "tv", "speaker", "climate"),
        scenes=("bright", "focus", "relax", "dimmed"),
        settings={"rest": "dark", "menu_hide": ["recipes", "meals", "shopping", "chores"]},
        words=("office", "study", "desk", "den", "workroom"),
    ),
    BoardTemplate(
        id="hallway",
        name="Hallway",
        description=(
            "For passing by: the lights, the door's camera, the doors and the next few hours "
            "at a glance."
        ),
        tiles=("lights", "camera", "garage", "climate", "blinds"),
        scenes=("bright", "dimmed", "nightlight"),
        settings={"rest": "clock", "glance": "full", "menu_hide": ["recipes", "meals"]},
        words=("hall", "entry", "entrance", "foyer", "landing", "mudroom", "corridor", "stair"),
    ),
    BoardTemplate(
        id="kids",
        name="Kids' room",
        description="Simple: the lights, the fan and music, a nightlight scene, and dark early.",
        tiles=("lights", "fan", "speaker", "blinds"),
        scenes=("nightlight", "relax", "read", "bright"),
        # Chores stay: a kid's own list is the point of having them.
        settings={"rest": "dark", "menu_hide": ["recipes", "meals", "shopping"]},
        night_states=("drowsy", "asleep"),
        words=("kid", "child", "nursery", "playroom", "play room"),
    ),
    BoardTemplate(
        id="guest",
        name="Guest room",
        description=(
            "What a visitor needs and nothing else: the lights, blinds, heating and a speaker."
        ),
        tiles=("lights", "blinds", "climate", "fan", "speaker", "tv"),
        scenes=("relax", "read", "bright"),
        settings={"rest": "photo", "menu_hide": ["recipes", "meals", "shopping", "chores"]},
        words=("guest", "spare", "visitor"),
    ),
)

BY_ID = {template.id: template for template in TEMPLATES}


def get(template_id: str | None) -> BoardTemplate | None:
    return BY_ID.get(template_id or "")


def suggest(room_name: str, room_id: str = "") -> str | None:
    """The template a room's name suggests, or None ("Kids' room" → kids)."""
    text = f"{room_name} {room_id}".lower().replace("_", " ").replace("-", " ")
    # Kids' and guest rooms are bedrooms too: the more particular word wins.
    for template_id in ("kids", "guest", "kitchen", "living", "hallway", "bedroom"):
        template = BY_ID[template_id]
        if any(re.search(rf"\b{re.escape(word)}", text) for word in template.words):
            return template_id
    return None


#: A template's kind and the candidate kinds that answer it: a room's speaker is its
#: Music Assistant player, else any other player in the room (window_plan.py `player`).
KIND_ALIASES = {"speaker": ("speaker", "player")}


def _kind(candidate: dict[str, Any]) -> str:
    return str(candidate["key"]).split(":", 1)[0]


def pick(
    template: BoardTemplate, candidates: list[dict[str, Any]], scenes: list[dict[str, Any]]
) -> dict[str, Any]:
    """The room's tiles and scenes as this template would choose them.

    Of each kind, the candidates the planner would offer by default (the
    room's own speaker, not every speaker in the house; the room's camera,
    not every camera); in the template's order; at most six.
    """
    tiles: list[dict[str, Any]] = []
    for kind in template.tiles:
        for candidate in candidates:
            if _kind(candidate) in KIND_ALIASES.get(kind, (kind,)) and candidate.get(
                "default", True
            ):
                tiles.append({"key": candidate["key"], "label": candidate["label"]})
    chosen: list[str] = []
    for word in template.scenes:
        for scene in scenes:
            label = re.sub(r"[^a-z]", "", str(scene.get("label", "")).lower())
            if word in label and scene["entity"] not in chosen:
                chosen.append(scene["entity"])
    return {"tiles": tiles[:MAX_TILES], "scenes": chosen[:MAX_SCENES]}


def apply_settings(template: BoardTemplate, config: dict[str, Any]) -> dict[str, Any]:
    """The template's own window settings, over what the generator made, and
    the job itself (`job`), so the board says what it is for afterwards."""
    out = dict(config)
    out["job"] = template.id
    for key, value in template.settings.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **value}
        else:
            out[key] = value
    if template.night_states and isinstance(out.get("night"), dict):
        out["night"] = {**out["night"], "states": list(template.night_states)}
    return out
