"""A custom tile's manifest (#42, docs/CUSTOM-TILES.md): what the tile is, the
API it was written for, and everything it asks for.

A tile cannot name entities: it does not know the house. It declares *slots*
("a light", "a temperature sensor"), each with the kinds of entity that fit
and the actions it wants on it. An admin binds each slot to a real entity when
placing the tile on a board, and approves the actions (grants.py). Nothing a
manifest says gives a tile anything by itself.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

SCHEMA = "homeframe-tile/v1"
#: The tile API versions this server's screens speak (frame.py, assets/worker.js).
#: Version 1 gave a tile a page of its own and never shipped; 2 runs it in a
#: worker and draws its card from a tree. A
#: manifest names the one it was written for; anything else is refused at
#: install with a sentence, never run and hoped for.
API_VERSIONS = (2,)
MAX_MANIFEST_BYTES = 16 * 1024
MAX_SLOTS = 8
MAX_ACTIONS_PER_SLOT = 6
MAX_ATTRIBUTES_PER_SLOT = 12

ID_PATTERN = r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$"
SLOT_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"
VERSION_PATTERN = r"^\d{1,4}\.\d{1,4}\.\d{1,4}$"
#: A language tag a manifest's translations are keyed by: `ar`, `pt-BR`, `zh-Hant`.
LOCALE_PATTERN = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}$")
MAX_TRANSLATIONS = 40
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

#: What a custom tile may ever switch, in v1: `domain -> services`. The service
#: must belong to the domain of the entity it is aimed at, so no generic
#: `homeassistant.toggle` (it would reach a lock), and no scripts, scenes or
#: automations (they can do anything). Locks, alarm panels and covers that are
#: garage doors, gates or doors are refused whatever a manifest says
#: (grants.py asks permissions/policy.py `is_sensitive`).
ACTIONS: dict[str, frozenset[str]] = {
    "light": frozenset({"turn_on", "turn_off", "toggle"}),
    "switch": frozenset({"turn_on", "turn_off", "toggle"}),
    "input_boolean": frozenset({"turn_on", "turn_off", "toggle"}),
    "fan": frozenset({"turn_on", "turn_off", "toggle", "set_percentage"}),
    "cover": frozenset({"open_cover", "close_cover", "stop_cover", "set_cover_position"}),
    "climate": frozenset({"set_temperature", "set_hvac_mode"}),
    "media_player": frozenset(
        {"media_play", "media_pause", "media_play_pause", "media_next_track",
         "media_previous_track", "volume_set", "volume_mute"}
    ),
    "input_number": frozenset({"set_value"}),
    "number": frozenset({"set_value"}),
    "input_select": frozenset({"select_option"}),
    "select": frozenset({"select_option"}),
    "input_button": frozenset({"press"}),
    "button": frozenset({"press"}),
    "timer": frozenset({"start", "pause", "cancel", "finish"}),
    "counter": frozenset({"increment", "decrement", "reset"}),
}

#: What a call may carry beside its entity: `action -> {key: kind}`. A key not
#: here is refused, so a tile can never smuggle a second `entity_id`, an
#: `area_id` or a template through a service's data.
DATA: dict[str, dict[str, str]] = {
    "light.turn_on": {"brightness_pct": "number", "color_temp_kelvin": "number"},
    "fan.set_percentage": {"percentage": "number"},
    "cover.set_cover_position": {"position": "number"},
    "climate.set_temperature": {"temperature": "number"},
    "climate.set_hvac_mode": {"hvac_mode": "string"},
    "media_player.volume_set": {"volume_level": "number"},
    "media_player.volume_mute": {"is_volume_muted": "boolean"},
    "input_number.set_value": {"value": "number"},
    "number.set_value": {"value": "number"},
    "input_select.select_option": {"option": "string"},
    "select.select_option": {"option": "string"},
    "timer.start": {"duration": "string"},
}
MAX_DATA_STRING = 64

#: The domains a slot may read. A tile is shown a state, never a camera
#: picture, a person's whereabouts or a calendar's events in v1.
READABLE = frozenset(
    {*ACTIONS, "sensor", "binary_sensor", "weather", "sun", "input_text", "input_datetime"}
)


#: Attributes no tile is shown, whatever its manifest lists: the ones that name
#: other entities of the house (a group's members), carry an address with a
#: token in it (a player's picture), or say where someone is. A tile knows its
#: entities by its own slot names and is never told an entity id.
WITHHELD_ATTRIBUTES = frozenset({
    "entity_id", "group_members", "device_trackers", "persons", "user_id",
    "entity_picture", "entity_picture_local", "access_token",
    "latitude", "longitude", "gps_accuracy", "location",
})

#: Characters that change how the text around them is read: the ones that
#: reorder it (an admin reviewing "what this tile asks for" must see the words
#: in the order they were written) and line breaks.
_REORDERING = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _plain_text(value: str) -> str:
    for char in value:
        if char in _REORDERING or unicodedata.category(char) in ("Cc", "Zl", "Zp"):
            raise ValueError(
                "This text has a character that hides or reorders what is shown "
                f"(U+{ord(char):04X}); a tile's words must be plain text"
            )
    return value


class ManifestError(ValueError):
    """The manifest is refused; the message is for the admin."""


class Slot(BaseModel):
    """One entity the tile asks for: what fits it, what it reads of it, and
    what it wants to do to it."""

    model_config = ConfigDict(extra="forbid")

    slot: str = Field(pattern=SLOT_PATTERN)
    label: str = Field(min_length=1, max_length=60)
    domains: list[str] = Field(min_length=1, max_length=8)
    # Attributes of the state the tile is shown, beside the state itself, its
    # name and its unit. Anything not listed is never sent.
    attributes: list[str] = Field(default_factory=list, max_length=MAX_ATTRIBUTES_PER_SLOT)
    # `domain.service`, each one of ACTIONS and of this slot's domains.
    actions: list[str] = Field(default_factory=list, max_length=MAX_ACTIONS_PER_SLOT)
    # A tile draws without it (the slot may be left unbound).
    optional: bool = False

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return _plain_text(value)

    @field_validator("domains")
    @classmethod
    def _domains(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for domain in value:
            if domain not in READABLE:
                raise ValueError(
                    f"A custom tile cannot read {domain!r} entities "
                    f"(it can read: {', '.join(sorted(READABLE))})"
                )
            if domain not in out:
                out.append(domain)
        return out

    @field_validator("attributes")
    @classmethod
    def _attributes(cls, value: list[str]) -> list[str]:
        for name in value:
            if not _NAME.fullmatch(name) or len(name) > 40:
                raise ValueError(f"Not an attribute name: {name!r}")
            if name in WITHHELD_ATTRIBUTES:
                raise ValueError(
                    f"A custom tile is never shown the attribute {name!r}: it names other "
                    "things in the house, holds an address with a key in it, or says "
                    "where someone is"
                )
        return list(dict.fromkeys(value))

    @field_validator("actions")
    @classmethod
    def _actions(cls, value: list[str]) -> list[str]:
        for action in value:
            domain, _, service = action.partition(".")
            if service not in ACTIONS.get(domain, ()):
                raise ValueError(
                    f"A custom tile cannot call {action!r}. Locks, garage doors, alarms, "
                    "scripts and scenes are not available to custom tiles."
                )
        return list(dict.fromkeys(value))


class Words(BaseModel):
    """A manifest's own words in one more language (#269): what the admin reads
    when it speaks that language. Anything left out stays as the manifest says it."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=40)
    description: str | None = Field(default=None, max_length=280)
    # slot -> its label in this language
    labels: dict[str, str] = Field(default_factory=dict, max_length=MAX_SLOTS)

    @field_validator("name", "description")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return None if value is None else _plain_text(value)

    @field_validator("labels")
    @classmethod
    def _labels(cls, value: dict[str, str]) -> dict[str, str]:
        for label in value.values():
            if not 1 <= len(label) <= 60:
                raise ValueError("A label must be 1 to 60 characters")
            _plain_text(label)
        return value


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # `schema` is the file's word; the attribute cannot shadow BaseModel's.
    schema_: Literal["homeframe-tile/v1"] = Field(alias="schema")
    id: str = Field(pattern=ID_PATTERN, min_length=3, max_length=40)
    name: str = Field(min_length=1, max_length=40)
    version: str = Field(pattern=VERSION_PATTERN)
    # The tile API the code was written for (API_VERSIONS).
    api: int = Field(ge=1, strict=True)
    description: str = Field(default="", max_length=280)
    author: str = Field(default="", max_length=80)
    license: str = Field(default="", max_length=40)
    entities: list[Slot] = Field(default_factory=list, max_length=MAX_SLOTS)
    # language tag -> the manifest's words in it (Words); English is the fields above.
    translations: dict[str, Words] = Field(default_factory=dict, max_length=MAX_TRANSLATIONS)

    @field_validator("name", "description", "author", "license")
    @classmethod
    def _text(cls, value: str) -> str:
        return _plain_text(value)

    @field_validator("api")
    @classmethod
    def _api(cls, value: int) -> int:
        if value not in API_VERSIONS:
            newest = max(API_VERSIONS)
            raise ValueError(
                f"This tile was written for tile API {value}; this Homeframe speaks "
                f"{', '.join(str(v) for v in API_VERSIONS)}. "
                + ("Update Homeframe to use it." if value > newest
                   else "Ask its author for a newer version.")
            )
        return value

    @field_validator("entities")
    @classmethod
    def _slots(cls, value: list[Slot]) -> list[Slot]:
        seen: set[str] = set()
        for slot in value:
            if slot.slot in seen:
                raise ValueError(f"Two entities are called {slot.slot!r}")
            seen.add(slot.slot)
            for action in slot.actions:
                if action.partition(".")[0] not in slot.domains:
                    raise ValueError(
                        f"{slot.slot!r} asks for {action!r}, which is not a service of "
                        f"its own kind of entity ({', '.join(slot.domains)})"
                    )
        return value

    @field_validator("translations")
    @classmethod
    def _translations(cls, value: dict[str, Words]) -> dict[str, Words]:
        for tag in value:
            if not LOCALE_PATTERN.fullmatch(tag):
                raise ValueError(f"Not a language tag: {tag!r} (say it as `ar` or `pt-BR`)")
        return value

    @model_validator(mode="after")
    def _labels_name_slots(self) -> Manifest:
        slots = {s.slot for s in self.entities}
        for tag, words in self.translations.items():
            for slot in words.labels:
                if slot not in slots:
                    raise ValueError(
                        f"translations.{tag} names {slot!r}, which is not one of its entities"
                    )
        return self

    def slot(self, name: str) -> Slot | None:
        return next((s for s in self.entities if s.slot == name), None)

    def to_json(self) -> dict[str, Any]:
        out = self.model_dump(mode="json", by_alias=True, exclude={"translations"})
        out["translations"] = {
            tag: words.model_dump(mode="json", exclude_none=True)
            for tag, words in self.translations.items()
        }
        return out


def _sentence(error: ValidationError) -> str:
    first = error.errors()[0]
    where = ".".join(str(part) for part in first.get("loc", ()))
    message = str(first.get("msg", "is not valid")).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


def parse(raw: bytes | str | dict[str, Any]) -> Manifest:
    """The manifest, checked; ManifestError says what is wrong in one sentence."""
    if isinstance(raw, bytes | str):
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ManifestError("manifest.json is bigger than 16 KB.")
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            # RecursionError: brackets nested thousands deep, to take the reader down.
            raise ManifestError("manifest.json is not JSON.") from exc
    if not isinstance(raw, dict):
        raise ManifestError("manifest.json must be an object.")
    if raw.get("schema") != SCHEMA:
        raise ManifestError(f'manifest.json must say "schema": "{SCHEMA}".')
    try:
        return Manifest.model_validate(raw)
    except ValidationError as exc:
        raise ManifestError(f"manifest.json: {_sentence(exc)}") from exc
