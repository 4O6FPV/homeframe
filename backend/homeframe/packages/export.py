"""Share… : a board or a template as a `homeframe-board` document.

Private by construction, not by scrubbing: the document is *built* from
closed vocabularies — tile kinds (schema.WIDGETS), scene words
(schema.SCENE_WORDS), window settings that are enums — and the words the
sharer typed. Nothing is copied from a board's config as text, so an entity
id, a tile's label ("Emma's lamp"), a room, a person, a camera, a calendar or
an address has no way into it. What could not be said that way is counted in
`left_out`, without naming it.
"""

from __future__ import annotations

import re
from typing import Any

from homeframe.core.board_templates import BoardTemplate
from homeframe.packages import arrangement, schema

NEVER = (
    "Entity ids, or the names of your lights, speakers, cameras and other devices",
    "Rooms, people and addresses",
    "Sign-in keys, passwords and web addresses",
    "Photos of the house, and your calendars, locks and weather",
)

_REST = {"dark": "a dark screen", "photo": "a photo", "clock": "a clock"}


def plural(count: int, word: str) -> str:
    """ "1 tile", "3 tiles"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:32].strip("-")
    return out or "board"


def _roles(kinds: list[str]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    roles: dict[str, Any] = {}
    tiles: list[dict[str, str]] = []
    for kind in kinds:
        role, n = kind, 2
        while role in roles:
            role, n = f"{kind}_{n}", n + 1
        roles[role] = {"describe": schema.WIDGETS.get(kind, "A tile"), "optional": kind != "lights"}
        tiles.append({"widget": kind, "bind": role})
    return roles, tiles


def _settings(source: dict[str, Any]) -> dict[str, Any]:
    """Only what the schema's enums can say; anything else stays home."""
    out: dict[str, Any] = {}
    if source.get("rest") in ("dark", "photo", "clock"):
        out["rest"] = source["rest"]
    if source.get("glance") == "full":
        out["glance"] = "full"
    if source.get("face") == "bedside":
        out["face"] = "bedside"
    hide = [m for m in source.get("menu_hide") or [] if m in schema.MENU_ENTRIES]
    if hide:
        out["menu_hide"] = list(dict.fromkeys(hide))
    morning = source.get("morning")
    if isinstance(morning, dict):
        start, until = morning.get("from"), morning.get("until")
        hhmm = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
        if (
            isinstance(start, str)
            and isinstance(until, str)
            and hhmm.match(start)
            and hhmm.match(until)
        ):
            out["morning"] = {"from": start, "until": until}
    return out


def _doc(
    *,
    name: str,
    description: str,
    kinds: list[str],
    scenes: list[str],
    settings: dict[str, Any],
    night_states: list[str],
    device_classes: list[str],
    arrange: dict[str, Any] | None = None,
) -> dict[str, Any]:
    roles, tiles = _roles(kinds)
    return {
        "kind": schema.KIND,
        "version": schema.CURRENT_VERSION,
        "id": slug(name),
        "name": name,
        "description": description,
        "author": "",
        "license": "CC0-1.0",
        "release": "1.0.0",
        # The format's floor, not the sharer's version: the file need not say
        # what the sharer runs. Only an arrangement asks for more (`floor`).
        "min_homeframe": _floor_of(arrange),
        "device_classes": device_classes,
        "roles": roles,
        "layout": {
            "tiles": tiles,
            "scenes": [s for s in scenes if s in schema.SCENE_WORDS][: schema.MAX_SCENES],
            "settings": settings,
            "night_states": [s for s in night_states if s in ("drowsy", "asleep")],
            **({"arrange": arrange} if arrange else {}),
        },
        "previews": [],
    }


def from_template(template: BoardTemplate) -> tuple[dict[str, Any], list[str]]:
    """A built-in (or installed) template as a document. Its words are ours."""
    return (
        _doc(
            name=template.name,
            description=template.description,
            kinds=list(template.tiles)[: schema.MAX_TILES],
            scenes=list(template.scenes),
            settings=_settings(template.settings),
            night_states=list(template.night_states or ()),
            device_classes=[],
        ),
        [],
    )


def tile_kind(tile: dict[str, Any], speakers: set[str], garages: set[str]) -> str | None:
    """A window tile's kind as a shareable widget, or None for one that is
    only ever a particular thing of this house (a scene button, an entity)."""
    kind = tile.get("kind")
    entity = tile.get("entity")
    if kind == "light":
        return "lights"
    if kind == "cover":
        return "garage" if entity in garages else "blinds"
    if kind == "media":
        return "speaker" if entity in speakers and not tile.get("tv_room") else "tv"
    if kind in ("climate", "fan", "timer", "camera"):
        return str(kind)
    return None


def from_board(
    config: dict[str, Any],
    *,
    job: BoardTemplate | None,
    garages: set[str],
    arrange: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """A room's window board (its window widget's config) as a document, with
    the board's arrangement (`Dashboard.arrange`, #149) as roles."""
    speakers = set(((config.get("speakers") or {}).get("entities")) or [])
    kinds: list[str] = []
    placed: list[int] = []
    other = 0
    all_tiles = [t if isinstance(t, dict) else {} for t in config.get("tiles") or []]
    for index, tile in enumerate(all_tiles):
        kind = tile_kind(tile, speakers, garages)
        if kind is None:
            other += 1
        else:
            kinds.append(kind)
            placed.append(index)
    words: list[str] = []
    named = 0
    for scene in config.get("scenes") or []:
        label = re.sub(r"[^a-z]", "", str((scene or {}).get("label", "")).lower())
        if label in schema.SCENE_WORDS and label not in words:
            words.append(label)
        else:
            named += 1
    left_out: list[str] = []
    if other:
        left_out.append(
            f"{plural(other, 'tile')} that show{'' if other > 1 else 's'} one of your own "
            "things directly, which another home doesn't have"
        )
    if named:
        left_out.append(
            f"{plural(named, 'scene')} with {'names' if named > 1 else 'a name'} from your house"
        )
    if kinds[schema.MAX_TILES :]:
        left_out.append(f"{len(kinds) - schema.MAX_TILES} tiles past the sixth")
    night = (config.get("night") or {}).get("states") or []
    _roles_made, bound = _roles(kinds[: schema.MAX_TILES])
    shared, arranged_out = arrangement.share(
        arrange, all_tiles, {placed[i]: tile["bind"] for i, tile in enumerate(bound)}
    )
    left_out += arranged_out
    doc = _doc(
        name=f"{job.name} board" if job else "Room board",
        description=job.description if job else "",
        kinds=kinds[: schema.MAX_TILES],
        scenes=words,
        settings=_settings(config),
        night_states=[s for s in night if isinstance(s, str)],
        device_classes=[],
        arrange=shared,
    )
    return doc, left_out


def _semver(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"[0-9]+", text)[:3])


def _floor_of(arrange: dict[str, Any] | None) -> str:
    """The first Homeframe that reads a document with this arrangement."""
    if not arrange:
        return schema.FORMAT_FLOOR
    if (arrange.get("shapes") or {}).get("tablet"):
        return schema.TABLET_ARRANGE_FLOOR
    return schema.ARRANGE_FLOOR


def floor(raw: dict[str, Any]) -> dict[str, Any]:
    """The document asking for the Homeframe that reads what it carries (#200):
    with an arrangement, at least the first release that knew one; with a
    tablet's own arrangement (#240), the first that knew that. A template
    installed from a file 0.3.1 or 0.3.2 wrote is shared again with it too."""
    arrange = (raw.get("layout") or {}).get("arrange")
    if not arrange:
        return raw
    needs = _floor_of(arrange)
    has = raw.get("min_homeframe")
    if isinstance(has, str) and _semver(has) >= _semver(needs):
        return raw
    return {**raw, "min_homeframe": needs}


def _typed(doc: schema.BoardDoc) -> str:
    """ ", its description and the author's name": what else the sharer typed."""
    parts = [p for p, there in (("its description", doc.description),
                                ("the author’s name", doc.author)) if there]
    return (", " + " and ".join(parts)) if parts else ""


def privacy(doc: schema.BoardDoc, left_out: list[str], pictures: int = 0) -> dict[str, list[str]]:
    """The privacy preview: exactly what the file holds, what it never does,
    and what of this board stayed home."""
    tiles = doc.layout.tiles
    count = len(tiles)
    included = [
        "The name “" + doc.name + "”" + _typed(doc),
        f"{count} tile{'s' if count != 1 else ''}, by kind: " + ", ".join(t.widget for t in tiles),
        "Roles for the person importing it to fill with their own devices: "
        + "; ".join(doc.roles[t.bind].describe.lower() for t in tiles),
    ]
    included += arrangement.says(
        doc.layout.arrange.model_dump(mode="json", exclude_defaults=True)
        if doc.layout.arrange
        else None
    )
    if doc.layout.scenes:
        included.append("Scene words: " + ", ".join(doc.layout.scenes))
    settings = doc.layout.settings
    said = []
    if settings.rest:
        said.append(f"at rest it shows {_REST[settings.rest]}")
    if settings.morning:
        said.append(f"the morning brief from {settings.morning.start} to {settings.morning.until}")
    if settings.face == "bedside":
        said.append("the bedside clock")
    if settings.glance == "full":
        said.append("the full glance")
    if settings.menu_hide:
        said.append("its menu leaves out " + ", ".join(settings.menu_hide))
    if doc.layout.night_states:
        said.append("night from " + " or ".join(doc.layout.night_states))
    if said:
        included.append("Settings: " + "; ".join(said))
    if pictures:
        included.append(f"{pictures} preview picture{'s' if pictures != 1 else ''} with a license")
    return {"included": included, "never": list(NEVER), "left_out": left_out}
