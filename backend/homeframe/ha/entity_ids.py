"""What an entity id may look like — Home Assistant's own rule, held here.

One malformed id anywhere in the interest set used to poison the shared
`subscribe_entities` for every panel: Home Assistant answers `invalid_format`
for the whole command, so a `wake_on` typed as `binary_sensor.Kitchen-Presence`
took the kitchen's lights, the bedroom's thermostat and every alert off the
stream together, and each retry leaked a dead subscription entry.

The regex is HA's `valid_entity_id` verbatim: lowercase letters, digits and
single underscores on either side of one dot, never leading, trailing or
doubled. It is applied at two layers — pydantic validators on every field an
id enters through (panels, rooms, rules, alerts), and the state store's own
filter in front of the command — because a record hand-edited on disk never
passes through the first.
"""

from __future__ import annotations

import re

HA_ENTITY_ID_RE = re.compile(r"^(?!.+__)(?!_)[\da-z_]+(?<!_)\.(?!_)[\da-z_]+(?<!_)$")


def valid_entity_id(value: object) -> bool:
    return isinstance(value, str) and HA_ENTITY_ID_RE.match(value) is not None


def validate_entity_ids(values: list[str]) -> list[str]:
    """For pydantic field validators: raise naming the first bad id."""
    for value in values:
        if not valid_entity_id(value):
            raise ValueError(f"{value!r} is not a valid Home Assistant entity id")
    return values
