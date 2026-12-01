"""Bring a house's morning brief in from its Home Assistant automations (§16.1
migration, step 1). Read only: Homeframe asks Home Assistant for the
automations' configuration and never changes, disables or deletes one.

Two shapes are recognized, by what the automation does rather than by any
house's names:

- **A spoken brief** (it asks a conversation agent, or speaks through a TTS
  or announce script): one Brief per person it serves. A person is a trigger's
  `who` variable or a person's id inside an entity id (`sensor.alex_room`).
  Templates written for everyone (`'binary_sensor.' ~ who ~ '_present'`) are
  read once per person with their id put in.
- **A TV's morning screen** (it sends Homeframe's `show_morning`): one Brief
  for whoever is up, on that room's TV, for the minutes it asks.

From each it takes the window, the workday rule, the triggers, the never-when
guards (vacation, guests, away, asleep), the on/off switch it follows, the
"last briefed" helper (so the shadow log can set Home Assistant's own briefs
beside Homeframe's decisions) and where it speaks. What it cannot express
(a one-off line, a delay) is left behind, and the automation keeps running.

The sensors a brief reads for one person (their drive time, how long they
slept) are not the brief's but the person's (`Person.brief`), so they are read
on their own (`person_sensors`): from every morning-brief automation, the
"good morning" voice one included, a sensor of the right kind that names one
person, in its id (`sensor.alex_work_travel_time`) or its name ("Alex - Work
Travel Time"). Saving them (`fill_person_sensors`) only fills a field the
admin has left empty.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from homeframe.brief.briefs import Brief, Guard, RoomSensor, Source, Trigger, default_brief
from homeframe.core.logging import get_logger
from homeframe.models.person import Person, person_id_for
from homeframe.storage.json_store import Edit

log = get_logger(__name__)

_ENTITY = re.compile(r"\b([a-z_]+\.[a-z0-9_]+)\b")
_WHO = re.compile(r"'\s*~\s*who\s*(~\s*')?")
_WHO_JINJA = re.compile(r"\{\{\s*who\s*\}\}")
_SPEAKS = (
    "conversation.process",
    "tts.",
    "script.announce",
    "assist_satellite.announce",
    "notify.",
)
_DOMAINS = ("sensor", "binary_sensor", "input_boolean", "input_datetime", "person", "input_select")


def candidates(names: Mapping[str, str]) -> list[str]:
    """Automations whose name says they are a morning brief."""
    out = []
    for entity_id, name in sorted(names.items()):
        text = (name or "").lower()
        if "morning" in text and re.search(r"\bbrief", text):
            out.append(entity_id)
    return out


def sensor_sources(names: Mapping[str, str]) -> list[str]:
    """Automations whose sensors a brief reads: the morning briefs and a
    "good morning" one (the voice command that says the brief)."""
    out = set(candidates(names))
    for entity_id, name in names.items():
        if "good morning" in (name or "").lower():
            out.add(entity_id)
    return sorted(out)


def _for_person(text: str, slug: str) -> str:
    """A template written for everyone, read for one person."""
    text = _WHO.sub(lambda m: slug if m.group(1) else f"{slug}'", text)
    return _WHO_JINJA.sub(slug, text)


def _hhmm(value: Any) -> str | None:
    match = re.match(r"^(\d{1,2}):(\d{2})", str(value or ""))
    return f"{int(match.group(1)):02d}:{match.group(2)}" if match else None


def _seconds(value: Any) -> int:
    if isinstance(value, dict):
        return (
            int(value.get("hours", 0)) * 3600
            + int(value.get("minutes", 0)) * 60
            + int(value.get("seconds", 0))
        )
    parts = [int(p) for p in re.findall(r"\d+", str(value or ""))]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] if parts else 0


def _states(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    return [str(v) for v in values][:8]


def _walk(node: Any) -> Iterable[Any]:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _text(node: Any) -> str:
    return " ".join(str(n) for n in _walk(node) if isinstance(n, str))


def _list(config: Mapping[str, Any], *keys: str) -> list[Any]:
    for key in keys:
        value = config.get(key)
        if value:
            return value if isinstance(value, list) else [value]
    return []


def _who_of(trigger: Mapping[str, Any], people: Mapping[str, str]) -> str | None:
    who = (trigger.get("variables") or {}).get("who")
    if who in people:
        return who
    entity = str(trigger.get("entity_id") or "")
    return next(
        (slug for slug in people if re.search(rf"(^|[._]){re.escape(slug)}(_|$)", entity)), None
    )


def _kind(trigger: Mapping[str, Any]) -> str:
    entity = str(trigger.get("entity_id") or "")
    before = " ".join(_states(trigger.get("from"))).lower()
    after = " ".join(_states(trigger.get("to"))).lower()
    if "sleep" in entity and "awake" in after:
        return "awake"
    if "bedroom" in before:
        return "left_bedroom"
    if "charg" in entity or "parked" in entity:
        return "off_charger"
    return "first_motion"


def _trigger(raw: Mapping[str, Any], *, on_days: str = "any") -> Trigger | None:
    platform = raw.get("trigger") or raw.get("platform")
    try:
        if platform == "time":
            at = _hhmm(raw.get("at"))
            return Trigger(kind="time", at=at, on_days=on_days) if at else None
        if platform == "state" and isinstance(raw.get("entity_id"), str):
            return Trigger(
                kind=_kind(raw),
                entity=raw["entity_id"],
                from_states=_states(raw.get("from")),
                to_states=_states(raw.get("to")),
                hold_s=min(_seconds(raw.get("for")), 3600),
                on_days=on_days,
            )
    except ValueError:
        return None
    return None


def _window(config: Mapping[str, Any]) -> tuple[str, str] | None:
    for node in _walk(_list(config, "conditions", "condition")):
        if isinstance(node, dict) and node.get("condition") == "time":
            start, end = _hhmm(node.get("after")), _hhmm(node.get("before"))
            if start and end and end > start:
                return start, end
    return None


def _guards(text: str, slug: str | None) -> tuple[list[Guard], str | None, str | None]:
    """The never-when guards, the switch it follows and its last-briefed helper,
    from a condition's text (already read for this person)."""
    guards: dict[str, str] = {}
    follow = done = None
    for entity in dict.fromkeys(_ENTITY.findall(text)):
        domain, name = entity.split(".", 1)
        if domain not in _DOMAINS:
            continue
        if "vacation" in name:
            guards.setdefault("vacation", entity)
        elif "guest" in name:
            guards.setdefault("guests", entity)
        elif name.endswith("_present") or "anyone_home" in name or domain == "person":
            guards.setdefault("away", entity)
        elif "sleep" in name and domain in ("sensor", "input_select"):
            guards.setdefault("asleep", entity)
        elif domain == "input_boolean" and "brief" in name and (slug is None or slug in name):
            follow = entity
        elif domain == "input_datetime" and "brief" in name and (slug is None or slug in name):
            done = entity
    return [Guard(kind=k, entity=e) for k, e in guards.items()], follow, done


def _workday(text: str, slug: str) -> tuple[str, str | None]:
    """(days, workday entity) for this person, from a condition's text."""
    clauses = re.split(r"\)\s*or\s*\(", text)
    mine = [c for c in clauses if re.search(rf"who\s*==\s*'{re.escape(slug)}'", c)] or clauses
    for clause in mine:
        entity = next((e for e in _ENTITY.findall(clause) if "work" in e), None)
        if entity:
            return "workdays", entity
        if re.search(r"weekday\(\)\s*<\s*5", clause):
            return "workdays", None
    return "every_day", None


def _rooms_in(text: str, rooms: Mapping[str, str]) -> list[str]:
    for match in re.finditer(r"in\s*\[([^\]]+)\]", text):
        named = re.findall(r"'([a-z0-9_ ]+)'", match.group(1))
        found = [rooms[n.replace(" ", "_")] for n in named if n.replace(" ", "_") in rooms]
        if found:
            return found
    return []


def _default_room(text: str, slug: str, rooms: Mapping[str, str]) -> str | None:
    for yes, who, no in re.findall(
        r"'([a-z0-9_]+)'\s+if\s+who\s*==\s*'([a-z0-9_]+)'\s+else\s+'([a-z0-9_]+)'", text
    ):
        room = yes if who == slug else no
        if room in rooms:
            return rooms[room]
    return None


_ALIAS_MAP = re.compile(r"\{%-?\s*set\s+(\w+)\s*=\s*\{([^}]*)\}\s*-?%\}")
_PAIR = re.compile(r"""['"]([a-z0-9_ ]+)['"]\s*:\s*['"]([a-z0-9_ ]+)['"]""")
_STATES = re.compile(r"states\(\s*'((?:sensor|input_select)\.[a-z0-9_]+)'\s*\)")
_UNLESS = re.compile(
    r"''\s*if\s+is_state\(\s*'([a-z_]+\.[a-z0-9_]+)'\s*,\s*'on'\s*\)\s*else\s+"
    r"states\(\s*'([a-z_]+\.[a-z0-9_]+)'\s*\)"
)


def _room_templates(actions: Any) -> list[str]:
    """The templates that pick where it speaks: a `variables` entry named for
    a room (`speak_room`)."""
    return [
        value
        for node in _walk(actions)
        if isinstance(node, dict) and isinstance(node.get("variables"), dict)
        for key, value in node["variables"].items()
        if "room" in str(key).lower() and isinstance(value, str)
    ]


def _speak_for(template: str, rooms: Mapping[str, str]) -> dict[str, str]:
    """A room without a speaker and the room it speaks in, from a lookup the
    template applies (`{% set alias = {'living_room': 'kitchen'} %} ... alias.get(r, r)`).
    A target Homeframe has no room for is left behind."""
    out: dict[str, str] = {}
    for name, body in _ALIAS_MAP.findall(template):
        if f"{name}.get(" not in template:
            continue
        for source, target in _PAIR.findall(body):
            source, target = (v.strip().replace(" ", "_") for v in (source, target))
            if target in rooms and source != target:
                out[rooms.get(source, source)] = rooms[target]
    return out


def _room_from(template: str) -> list[RoomSensor]:
    """The sensors it reads for where the person is, in the order it reads them."""
    unless = {sensor: switch for switch, sensor in _UNLESS.findall(template)}
    out: list[RoomSensor] = []
    for entity in dict.fromkeys(_STATES.findall(template)):
        try:
            out.append(RoomSensor(entity=entity, unless=unless.get(entity)))
        except ValueError:
            continue
    return out[:4]


def _done_in_actions(actions: Any, slug: str | None) -> str | None:
    """The helper the automation sets when it has briefed (a "last briefed"
    time, or a "brief is on" switch it turns on)."""
    for node in _walk(actions):
        if not (
            isinstance(node, dict)
            and node.get("action") in ("input_datetime.set_datetime", "input_boolean.turn_on")
        ):
            continue
        target = _text(node.get("target") or node.get("data") or {})
        if slug:
            target = _WHO_JINJA.sub(slug, target)
        entity = next(
            (e for e in _ENTITY.findall(target) if "brief" in e and (slug is None or slug in e)),
            None,
        )
        if entity:
            return entity
    return None


def _source(automation: str, config: Mapping[str, Any], done: str | None) -> Source:
    return Source(
        automation=automation,
        name=str(config.get("alias") or "")[:255] or None,
        done_entity=done,
        imported_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def _spoken(
    config: Mapping[str, Any], automation: str, people: Mapping[str, str], rooms: Mapping[str, str]
) -> list[Brief]:
    triggers = _list(config, "triggers", "trigger")
    conditions = _text(_list(config, "conditions", "condition"))
    actions = _list(config, "actions", "action")
    actions_text = _text(actions)
    window = _window(config)
    once = "today_at" in conditions or "last" in conditions
    agent = "conversation.process" in actions_text
    out = []
    for slug, entity in people.items():
        mine = [t for t in triggers if isinstance(t, dict) and _who_of(t, people) == slug]
        if not mine:
            continue
        name = slug.replace("_", " ").title()
        brief = default_brief(
            f"{slug.replace('_', '-')}-mornings", f"{name}'s mornings", people=[entity]
        )
        brief.when.triggers = [t for t in (_trigger(raw) for raw in mine) if t]
        if window:
            brief.when.start, brief.when.end = window
        theirs = _for_person(conditions, slug)
        guards, follow, done = _guards(theirs, slug)
        brief.when.never_when = guards
        brief.when.follow_entity = follow
        brief.when.days, brief.when.workday_entity = _workday(theirs, slug)
        brief.when.once_a_day = once
        brief.speaks.on = True
        brief.speaks.voice = "short" if agent else "full"
        spoken = _for_person(actions_text, slug)
        brief.where.speakers = True
        brief.where.speaker_rooms = _rooms_in(spoken, rooms)
        brief.where.default_room = _default_room(spoken, slug, rooms)
        templates = _room_templates(actions)
        for template in templates:
            mine_room = _for_person(template, slug)
            brief.where.speak_for = brief.where.speak_for or _speak_for(mine_room, rooms)
            brief.where.room_from = brief.where.room_from or _room_from(mine_room)
        if templates and not brief.where.room_from:
            log.info("brief_import_room_rule_unread", automation=automation, person=slug)
        done = done or _done_in_actions(actions, slug)
        brief.source = _source(automation, config, done)
        out.append(Brief.model_validate(brief.model_dump()))
    return out


def _trigger_days(config: Mapping[str, Any]) -> dict[str, str]:
    """Trigger id → workdays | days_off, from `or` branches that pair a trigger
    with a workday sensor's state."""
    out: dict[str, str] = {}
    for node in _walk(_list(config, "conditions", "condition")):
        if not (isinstance(node, dict) and isinstance(node.get("and"), list)):
            continue
        ids = [
            c.get("id")
            for c in node["and"]
            if isinstance(c, dict) and c.get("condition") == "trigger"
        ]
        day = next(
            (
                c
                for c in node["and"]
                if isinstance(c, dict)
                and c.get("condition") == "state"
                and "work" in str(c.get("entity_id") or "")
            ),
            None,
        )
        if ids and day is not None:
            for trigger_id in ids:
                out[str(trigger_id)] = (
                    "workdays" if str(day.get("state")) in ("on", "true") else "days_off"
                )
    return out


def _tv(config: Mapping[str, Any], automation: str, rooms: Mapping[str, str]) -> list[Brief]:
    command = next(
        (
            n
            for n in _walk(_list(config, "actions", "action"))
            if isinstance(n, dict) and n.get("action") == "show_morning"
        ),
        None,
    )
    if command is None:
        return []
    room = rooms.get(str(command.get("room") or ""))
    minutes = (command.get("data") or {}).get("minutes")
    room_name = str(command.get("room") or "").replace("_", " ").title()
    brief = default_brief(
        f"{(command.get('room') or 'tv').replace('_', '-')}-tv-mornings",
        f"{room_name} TV mornings" if room_name else "TV mornings",
    )
    days = _trigger_days(config)
    brief.when.triggers = [
        t
        for t in (
            _trigger(raw, on_days=days.get(str(raw.get("id")), "any"))
            for raw in _list(config, "triggers", "trigger")
            if isinstance(raw, dict)
        )
        if t
    ]
    window = _window(config)
    if window:
        brief.when.start, brief.when.end = window
    conditions = _list(config, "conditions", "condition")
    workday = next(
        (
            n.get("entity_id")
            for n in _walk(conditions)
            if isinstance(n, dict)
            and n.get("condition") == "state"
            and "work" in str(n.get("entity_id") or "")
        ),
        None,
    )
    brief.when.days = "every_day"
    brief.when.workday_entity = workday
    brief.when.once_a_day = True
    guards, follow, _done = _guards(_text(conditions), None)
    brief.when.never_when = guards
    # A switch it follows is one a condition wants on; one it wants off is its
    # own "already showing" flag, which it turns on when it has run.
    wanted_on = {
        n.get("entity_id")
        for n in _walk(conditions)
        if isinstance(n, dict) and n.get("condition") == "state" and n.get("state") == "on"
    }
    brief.when.follow_entity = follow if follow in wanted_on else None
    brief.where.screens = True
    brief.where.screen_rooms = [room] if room else []
    if isinstance(minutes, int) and 5 <= minutes <= 480:
        brief.where.tv_minutes = minutes
    brief.source = _source(
        automation, config, _done_in_actions(_list(config, "actions", "action"), None)
    )
    return [Brief.model_validate(brief.model_dump())]


def parse(
    config: Mapping[str, Any], automation: str, people: Mapping[str, str], rooms: Mapping[str, str]
) -> list[Brief]:
    """The Briefs one automation's configuration describes; none when it is not a brief."""
    actions = _text(_list(config, "actions", "action"))
    try:
        if "show_morning" in actions:
            return _tv(config, automation, rooms)
        if any(token in actions for token in _SPEAKS):
            return _spoken(config, automation, people, rooms)
    except ValueError as error:
        log.info("brief_import_unreadable", automation=automation, error=str(error))
    return []


# --- the person's own sensors (Person.brief) ------------------------------------

# The `Person.brief` fields the import may fill, in the order it reads them.
PERSON_SENSORS = ("travel_time", "sleep_duration")
_TIME_UNITS = frozenset({"min", "h", "s", "ms", "d"})
_SLEEP_STAGE = re.compile(r"(rem|deep|core|light|awake)_sleep|sleep_(rem|deep|core|light|stage)")
_NOT_TRAVEL = ("leave_by", "until_leave", "arrival")


def sensor_role(entity: str, state: Mapping[str, Any] | None) -> str | None:
    """`travel_time` or `sleep_duration` when the sensor is one the person's
    brief reads; None otherwise. A sensor Home Assistant does not have is none."""
    if not entity.startswith("sensor.") or not state:
        return None
    attrs = state.get("attributes") or {}
    unit = attrs.get("unit_of_measurement")
    timed = attrs.get("device_class") == "duration" or unit in _TIME_UNITS
    if unit and unit not in _TIME_UNITS:
        return None  # a distance, a time of day: not minutes or hours
    object_id = entity.split(".", 1)[1]
    text = f"{object_id} {str(attrs.get('friendly_name') or '').lower().replace(' ', '_')}"
    if any(word in object_id for word in _NOT_TRAVEL):
        return None
    if (
        "travel_time" in text
        or "commute" in text
        or "drive_time" in text
        or (timed and attrs.get("origin") and attrs.get("destination"))
    ):
        return "travel_time"
    if ("sleep" in text or "slept" in text) and not _SLEEP_STAGE.search(text):
        if timed or "duration" in text:
            return "sleep_duration"
    return None


def _owners(entity: str, state: Mapping[str, Any] | None, names: Mapping[str, str]) -> list[str]:
    """The people (slugs) a sensor names: in its id (`alex_`, `alexs_`,
    `alex_s_`) or its friendly name ("Alex - Work", "Alex's phone")."""
    object_id = entity.split(".", 1)[1]
    friendly = str(((state or {}).get("attributes") or {}).get("friendly_name") or "")
    out = []
    for slug, name in names.items():
        in_id = re.search(rf"(^|_){re.escape(slug)}(_?s)?(_|$)", object_id)
        words = [w for w in {slug.replace("_", " "), name} if w]
        in_name = any(
            re.search(rf"(?<![\w]){re.escape(w)}(['’]?s)?(?![\w])", friendly, re.IGNORECASE)
            for w in words
        )
        if in_id or in_name:
            out.append(slug)
    return out


def person_sensors(
    configs: Mapping[str, Mapping[str, Any]],
    people: Mapping[str, str],
    names: Mapping[str, str],
    state_of: Any,
) -> dict[str, dict[str, str]]:
    """Person entity → {field: sensor}: the sensors the house's brief
    automations read for each person. A sensor that names nobody, or more than
    one person, is left for the admin to pick; of two for the same person, the
    first the automations read is taken."""
    out: dict[str, dict[str, str]] = {}
    for automation in sorted(configs):
        text = _text(configs[automation])
        for slug, person in people.items():
            for entity in dict.fromkeys(_ENTITY.findall(_for_person(text, slug))):
                state = state_of(entity)
                role = sensor_role(entity, state)
                if role is None or _owners(entity, state, names) != [slug]:
                    continue
                out.setdefault(person, {}).setdefault(role, entity)
    return out


def fill_person_sensors(ctx: Any, found: Mapping[str, Mapping[str, str]]) -> list[dict[str, Any]]:
    """Save the sensors found into each person's brief, only where the field is
    empty: one the admin picked is never replaced. Per person: what was set and
    what was kept (the admin's own pick, beside the one Home Assistant uses)."""
    report = []
    for entity_id, sensors in sorted(found.items()):
        person_id = person_id_for(entity_id)
        record = ctx.people.get(person_id) or Person(id=person_id, entity_id=entity_id)
        added: dict[str, str] = {}
        kept: dict[str, str] = {}
        for field in PERSON_SENSORS:
            entity = sensors.get(field)
            if not entity:
                continue
            current = getattr(record.brief, field)
            if current is None:
                setattr(record.brief, field, entity)
                added[field] = entity
            elif current != entity:
                kept[field] = current
        if added:
            try:
                ctx.people.save(record, edit=Edit())
            except Exception as error:  # noqa: BLE001 - one person unsaved, not the import
                log.info("brief_import_person_unsaved", person=entity_id, error=str(error))
                added = {}
        report.append({"person": entity_id, "set": added, "kept": kept, "found": dict(sensors)})
    log.info("brief_import_person_sensors", people=[(r["person"], r["set"]) for r in report])
    return report


def _names(ctx: Any, people: Mapping[str, str]) -> dict[str, str]:
    """Slug → the person's name, as Home Assistant or the admin calls them."""
    out = {slug: slug.replace("_", " ") for slug in people}
    for slug, entity in people.items():
        state = _state_of(ctx)(entity) or {}
        name = (state.get("attributes") or {}).get("friendly_name")
        if name:
            out[slug] = str(name)
    try:
        for person in ctx.people.list():
            slug = person.entity_id.split(".", 1)[-1]
            if slug in out and person.display_name:
                out[slug] = person.display_name
    except Exception as error:  # noqa: BLE001 - no people store: Home Assistant's names
        log.debug("brief_import_no_names", error=str(error))
    return out


def _state_of(ctx: Any) -> Any:
    states = getattr(ctx, "states", None)
    if states is None:
        return lambda _entity: None
    return states.get


def people_and_rooms(ctx: Any) -> tuple[dict[str, str], dict[str, str]]:
    """Person ids (`alex` for person.alex) and room ids by id and by name."""
    people: dict[str, str] = {}
    registry = getattr(ctx, "registry", None)
    entities = registry.snapshot.entities if registry is not None else {}
    for entity_id, info in entities.items():
        if info.domain == "person" and not info.disabled:
            people[entity_id.split(".", 1)[1]] = entity_id
    try:
        for person in ctx.people.list():
            if person.entity_id.startswith("person."):
                people.setdefault(person.entity_id.split(".", 1)[1], person.entity_id)
    except Exception as error:  # noqa: BLE001 - no people store is the registry's people
        log.debug("brief_import_no_people", error=str(error))
    rooms: dict[str, str] = {}
    try:
        for room in ctx.panels.list_rooms():
            rooms[room.id] = room.id
            rooms.setdefault(re.sub(r"[^a-z0-9]+", "_", room.name.lower()).strip("_"), room.id)
    except Exception as error:  # noqa: BLE001 - no rooms: nothing to speak in by name
        log.debug("brief_import_no_rooms", error=str(error))
    return people, rooms


async def read_home_assistant(ctx: Any) -> tuple[list[Brief], dict[str, dict[str, str]]]:
    """Every Brief the house's morning-brief automations describe, and the
    sensors they read for each person (`person_sensors`). Nothing is saved."""
    registry = getattr(ctx, "registry", None)
    if registry is None:
        return [], {}
    names = {
        entity_id: info.name
        for entity_id, info in registry.snapshot.entities.items()
        if info.domain == "automation"
    }
    people, rooms = people_and_rooms(ctx)
    briefs = set(candidates(names))
    configs: dict[str, dict[str, Any]] = {}
    out: list[Brief] = []
    for automation in sensor_sources(names):
        try:
            result = await ctx.ha.send_command("automation/config", entity_id=automation)
        except Exception as error:  # noqa: BLE001 - one unreadable automation, not the import
            log.info("brief_import_read_failed", automation=automation, error=str(error))
            continue
        config = (result or {}).get("config") if isinstance(result, dict) else None
        if not isinstance(config, dict):
            continue
        configs[automation] = config
        if automation in briefs:
            out.extend(parse(config, automation, people, rooms))
    sensors = person_sensors(configs, people, _names(ctx, people), _state_of(ctx))
    log.info("brief_import_found", briefs=[b.id for b in out], sensors=sensors)
    return out, sensors


async def from_home_assistant(ctx: Any) -> list[Brief]:
    """Every Brief the house's morning-brief automations describe (not saved)."""
    briefs, _sensors = await read_home_assistant(ctx)
    return briefs
