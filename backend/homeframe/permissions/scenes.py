"""Scenes and scripts an admin approved for Kid and Guest (#65), and the check
that each one stays clear of the house's locks (docs/PERMISSIONS.md,
"Approved scenes and scripts").

A Kid or Guest profile may not run scenes or scripts in general: "Movie night"
could unlock a door. An admin can approve particular ones per profile (one
list, for the screens' taps and for the scoped voice, #68). Homeframe then
reads each one's definition from Home Assistant and refuses it when anything
it would do touches a lock, the alarm, a garage door, a gate or a door, by the
same test the taps get (policy.py `is_sensitive`):

- a script: every step of its sequence, through `choose`, `if`, `repeat`,
  `parallel` and `sequence`, each service call's targets (an area, a device or
  a floor stands for every entity of that kind in it), device actions, and
  the scripts, automations and scenes it runs in turn;
- a scene: every entity it sets;
- an automation a script triggers or turns on: its actions, the same way.

What Homeframe cannot read is refused too, rather than guessed: a target or a
service named by a template, a label as a target, a blueprint script, a scene
whose entities Home Assistant does not list, a step of a kind Homeframe does
not know. Firing an event is not followed (an automation listening for it is
its own configuration, as a sentence trigger is for the voice).

A person an admin set **Never allowed** for something (#150) is held to it
inside a scene, a script or an automation too: while anyone has one, the same
walk lists everything each of them would act on (`reach`, locks included, as
an Adult may run those), and the check (policy.py) refuses that person one
that reaches what they may never use, or one that can't be read.

Checked when an admin approves one, and again whenever Home Assistant's
scripts, scenes or automations are reloaded (an edit in its editor does that),
its registries change, it reconnects, and every half hour. Until a check has
said yes, the scene or script is not allowed.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from homeframe.core.logging import get_logger
from homeframe.permissions.policy import (
    SENSITIVE_DOMAINS,
    SENSITIVE_WORDS,
    Fact,
    is_sensitive,
)

log = get_logger(__name__)

#: Words in a name, as policy.py splits them.
_TOKENS = re.compile(r"[^a-z0-9]+")

#: Why an approved scene or script is refused (the admin's `admin.permissions.scenes.why.*`).
WHY: tuple[str, ...] = (
    "sensitive",   # it touches a lock, the alarm, a garage door, a gate or a door
    "template",    # what it acts on is worked out when it runs
    "target",      # aimed at something Homeframe can't list (a label)
    "unreadable",  # a step or a definition Homeframe can't read
    "blueprint",   # a blueprint script: its steps live in the blueprint
    "missing",     # not in Home Assistant
    "offline",     # not checked yet: Home Assistant could not be asked
    "deep",        # runs more than Homeframe will follow
)
#: At most this many scripts, scenes and automations followed from one.
MAX_NODES = 64
#: A re-check waits for Home Assistant to go quiet this long (a reload is a burst).
RECHECK_DELAY_S = 3.0
#: And runs at least this often, whatever happened.
RECHECK_EVERY_S = 30 * 60.0
#: How long one check may take before it counts as "offline".
CHECK_TIMEOUT_S = 15.0

#: The step kinds that run nothing in the house.
_QUIET_STEPS = frozenset({
    "delay", "wait_template", "wait_for_trigger", "condition", "variables", "stop",
    "set_conversation_response", "event",
})
#: Keys any step may carry beside what it does.
_STEP_EXTRAS = frozenset({
    "alias", "enabled", "continue_on_error", "response_variable", "id", "metadata",
    "event_data", "event_data_template", "timeout", "continue_on_timeout", "error",
    "response", "conditions",
})
#: What a service call can be aimed at.
_TARGET_KEYS = ("entity_id", "device_id", "area_id", "floor_id", "label_id")
#: Verbs that run a script, trigger or arm an automation, or set a scene.
_RUN_VERBS = frozenset({"turn_on", "toggle", "trigger"})
_GENERIC = frozenset({"turn_on", "turn_off", "toggle"})


class Unreachable(Exception):
    """Home Assistant could not be asked."""


class Source(Protocol):
    """What the check reads from Home Assistant."""

    async def script(self, entity_id: str) -> dict[str, Any] | None: ...
    async def automation(self, entity_id: str) -> dict[str, Any] | None: ...
    async def scene(self, entity_id: str) -> list[str] | None: ...
    def fact(self, entity_id: str) -> Fact | None: ...
    def expand(self, kind: str, ident: str, domain: str | None) -> list[str] | None: ...


@dataclass(frozen=True)
class SceneCheck:
    """One approved scene or script, as last checked."""

    entity_id: str
    ok: bool
    #: Why not (WHY), None when ok.
    why: str | None = None
    #: The entity that made it refused (`lock.front_door`), when one did.
    touches: str | None = None
    #: The scripts, scenes and automations between it and that entity.
    via: tuple[str, ...] = ()
    checked_at: float = field(default_factory=time.time)

    def to_json(self, name: Callable[[str], str] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok, "why": self.why, "touches": self.touches,
                               "via": list(self.via), "checked_at": self.checked_at}
        if name is not None and self.touches:
            out["touches_name"] = name(self.touches)
        return out


class _Refused(Exception):
    def __init__(self, why: str, touches: str | None = None) -> None:
        super().__init__(why)
        self.why = why
        self.touches = touches


def _templated(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _ids(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip().lower() for part in value.split(",") if part.strip()]
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise _Refused("unreadable")
            out.extend(_ids(item))
        return out
    raise _Refused("unreadable")


def _listed(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


class _Walk:
    """One check: follows a scene or a script to everything it would touch.

    `collect` (a person's "Never allowed" reaching inside, #150): nothing is
    refused for being a lock; every entity it would act on is listed in
    `reached` instead. What can't be read is still refused."""

    def __init__(self, source: Source, *, collect: bool = False) -> None:
        self.source = source
        self.collect = collect
        self.seen: set[str] = set()
        self.path: list[str] = []
        self.reached: list[str] = []

    async def entity(self, entity_id: str, verb: str = "turn_on") -> None:
        """What running (or setting) this entity reaches."""
        domain = entity_id.partition(".")[0]
        if domain in ("script", "scene", "automation") and verb in _RUN_VERBS | {"apply"}:
            await self.node(entity_id)
            return
        if domain in ("script", "scene", "automation"):
            return  # turning one off, or reloading: nothing runs
        if self.collect:
            if entity_id not in self.reached:
                self.reached.append(entity_id)
            return
        if domain in SENSITIVE_DOMAINS or is_sensitive(entity_id, self.source.fact(entity_id)):
            raise _Refused("sensitive", entity_id)

    async def node(self, entity_id: str) -> None:
        if entity_id in self.seen:
            return
        if len(self.seen) >= MAX_NODES:
            raise _Refused("deep")
        self.seen.add(entity_id)
        if "garage" in entity_id and not self.collect:
            raise _Refused("sensitive", entity_id)
        self.path.append(entity_id)
        domain = entity_id.partition(".")[0]
        if domain == "scene":
            members = await self.source.scene(entity_id)
            if members is None:
                raise _Refused("unreadable")
            for member in members:
                await self.entity(member)
        else:
            config = await (self.source.script(entity_id) if domain == "script"
                            else self.source.automation(entity_id))
            if config is None:
                raise _Refused("missing")
            if "use_blueprint" in config:
                raise _Refused("blueprint")
            steps = config.get("sequence") if domain == "script" else (
                config.get("actions", config.get("action")))
            await self.steps(steps)
        self.path.pop()

    async def steps(self, steps: Any) -> None:
        for step in _listed(steps):
            await self.step(step)

    async def step(self, step: Any) -> None:
        if isinstance(step, str):
            return  # a template condition as shorthand: runs nothing
        if not isinstance(step, dict):
            raise _Refused("unreadable")
        if step.get("enabled") is False:
            return
        if "action" in step or "service" in step:
            await self.call(step)
        elif "scene" in step:
            ref = step["scene"]
            if _templated(ref) or not isinstance(ref, str):
                raise _Refused("template")
            await self.node(ref.strip().lower())
        elif "device_id" in step and "domain" in step:
            await self.device_action(step)
        elif "choose" in step:
            for option in _listed(step["choose"]):
                if not isinstance(option, dict):
                    raise _Refused("unreadable")
                await self.steps(option.get("sequence"))
            await self.steps(step.get("default"))
        elif "if" in step:
            await self.steps(step.get("then"))
            await self.steps(step.get("else"))
        elif "repeat" in step:
            repeat = step["repeat"]
            if not isinstance(repeat, dict):
                raise _Refused("unreadable")
            await self.steps(repeat.get("sequence"))
        elif "parallel" in step:
            for branch in _listed(step["parallel"]):
                if isinstance(branch, dict) and set(branch) <= {"sequence"} | _STEP_EXTRAS:
                    await self.steps(branch.get("sequence"))
                else:
                    await self.step(branch)
        elif "sequence" in step:
            await self.steps(step["sequence"])
        elif set(step) & _QUIET_STEPS:
            return
        else:
            raise _Refused("unreadable")

    async def device_action(self, step: dict[str, Any]) -> None:
        domain = str(step.get("domain") or "").lower()
        if domain in SENSITIVE_DOMAINS and not self.collect:
            raise _Refused("sensitive", f"{domain}.{step.get('type') or ''}".rstrip("."))
        device = step.get("device_id")
        if _templated(device) or not isinstance(device, str):
            raise _Refused("template")
        members = self.source.expand("device_id", device, domain)
        if members is None:
            raise _Refused("unreadable")
        for member in members:
            await self.entity(member, str(step.get("type") or "turn_on"))

    async def call(self, step: dict[str, Any]) -> None:
        name = step.get("action", step.get("service"))
        if not isinstance(name, str) or _templated(name) or "." not in name:
            raise _Refused("template")
        domain, _, verb = name.strip().lower().partition(".")
        targets = self.targets(step, domain)
        if (domain in SENSITIVE_DOMAINS or "garage" in name) and not self.collect:
            # Named by what it reaches when it names something (`lock.front_door`).
            raise _Refused("sensitive", targets[0] if targets else name)
        if domain == "script" and verb not in ("turn_on", "turn_off", "toggle", "reload"):
            # `script.movie_night` called as a service runs it.
            await self.node(f"script.{verb}")
        if domain == "scene" and verb in ("apply", "create"):
            data = step.get("data") or {}
            entities = data.get("entities") if isinstance(data, dict) else None
            if _templated(entities) or not isinstance(entities, (dict, list, type(None))):
                raise _Refused("template")
            for member in (list(entities) if entities else []):
                if not isinstance(member, str) or _templated(member):
                    raise _Refused("template")
                await self.entity(member.strip().lower(), "set")
        if not targets and domain not in ("script", "scene", "automation", "homeassistant"):
            # Nothing named (a notification, a webhook, a shell command): judged by its name,
            # as an opener's relay is (`rest_command.open_garage`).
            if set(_TOKENS.split(name.lower())) & SENSITIVE_WORDS and not self.collect:
                raise _Refused("sensitive", name)
        for target in targets:
            await self.entity(target, verb if domain in ("homeassistant",) or
                              target.partition(".")[0] == domain else "turn_on")

    def targets(self, step: dict[str, Any], domain: str) -> list[str]:
        """Every entity a call reaches: its target, its data's, the old top-level keys."""
        places = [step.get("target"), step.get("data"), step.get("data_template"), step]
        found: list[str] = []
        for place in places:
            if place is None:
                continue
            if _templated(place):
                raise _Refused("template")
            if not isinstance(place, dict):
                raise _Refused("unreadable")
            for key in _TARGET_KEYS:
                if key not in place:
                    continue
                value = place[key]
                if _templated(value) or (isinstance(value, list) and any(map(_templated, value))):
                    raise _Refused("template")
                ids = _ids(value)
                if key == "entity_id":
                    if "all" in ids or "none" in ids:
                        ids = [i for i in ids if i not in ("all", "none")]
                        found.extend(self._expand("all", "", domain))
                    found.extend(ids)
                elif key == "label_id":
                    raise _Refused("target")
                else:
                    for ident in ids:
                        found.extend(self._expand(key, ident, domain))
        return list(dict.fromkeys(found))

    def _expand(self, kind: str, ident: str, domain: str) -> list[str]:
        members = self.source.expand(kind, ident, None if domain == "homeassistant" else domain)
        if members is None:
            raise _Refused("target")
        return members


async def inspect(entity_id: str, source: Source) -> SceneCheck:
    """Whether this scene or script stays clear of locks, the alarm, garage
    doors, gates and doors, as far as Homeframe can read it."""
    entity_id = entity_id.strip().lower()
    walk = _Walk(source)
    try:
        await walk.node(entity_id)
    except _Refused as refused:
        return SceneCheck(entity_id, ok=False, why=refused.why, touches=refused.touches,
                          via=tuple(walk.path[1:]))
    except Unreachable:
        return SceneCheck(entity_id, ok=False, why="offline")
    return SceneCheck(entity_id, ok=True)


@dataclass(frozen=True)
class SceneReach:
    """Everything one scene, script or automation would act on, as far as
    Homeframe can read it (#150): what a person's "Never allowed" is held
    against when they run it. `ok` false: it can't be read (`why`, WHY), so
    nobody with a "Never allowed" may run it."""

    entity_id: str
    ok: bool
    entities: tuple[str, ...] = ()
    why: str | None = None
    checked_at: float = field(default_factory=time.time)


async def reach(entity_id: str, source: Source) -> SceneReach:
    """What running this scene, script or automation would act on: every
    entity, through the scripts, scenes and automations it runs in turn."""
    entity_id = entity_id.strip().lower()
    walk = _Walk(source, collect=True)
    try:
        await walk.node(entity_id)
    except _Refused as refused:
        return SceneReach(entity_id, ok=False, why=refused.why)
    except Unreachable:
        return SceneReach(entity_id, ok=False, why="offline")
    return SceneReach(entity_id, ok=True, entities=tuple(walk.reached))


# --- Home Assistant as the source ---------------------------------------------


class HaSource:
    """`Source` over Homeframe's connection to Home Assistant: the script and
    automation editors' own `script/config` and `automation/config`, a scene's
    `entity_id` attribute, and the registry for areas, devices and floors."""

    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx
        self._states: dict[str, Any] | None = None

    async def _config(self, command: str, entity_id: str) -> dict[str, Any] | None:
        ha = getattr(self._ctx, "ha", None)
        if ha is None or not ha.is_connected:
            raise Unreachable()
        try:
            result = await ha.send_command(command, entity_id=entity_id)
        except Exception as error:  # noqa: BLE001 - HAError: not found, or a dropped socket
            if not ha.is_connected:
                raise Unreachable() from error
            log.info("permissions_scene_read_failed", entity_id=entity_id, error=str(error)[:120])
            return None
        config = result.get("config") if isinstance(result, dict) else None
        return config if isinstance(config, dict) else None

    async def script(self, entity_id: str) -> dict[str, Any] | None:
        return await self._config("script/config", entity_id)

    async def automation(self, entity_id: str) -> dict[str, Any] | None:
        return await self._config("automation/config", entity_id)

    async def scene(self, entity_id: str) -> list[str] | None:
        state = None
        states = getattr(self._ctx, "states", None)
        # Only a state Home Assistant is still sending: one a screen stopped
        # watching is as it was then, not as the scene is now.
        if states is not None and entity_id in getattr(states, "subscribed_entities", ()):
            state = states.get(entity_id)
        if state is None:
            state = (await self._all_states()).get(entity_id)
        if state is None:
            return None
        members = (state.get("attributes") or {}).get("entity_id")
        if isinstance(members, str):
            members = [members]
        if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
            return None
        return [m.strip().lower() for m in members]

    async def _all_states(self) -> dict[str, Any]:
        if self._states is None:
            ha = getattr(self._ctx, "ha", None)
            if ha is None or not ha.is_connected:
                raise Unreachable()
            try:
                rows = await ha.send_command("get_states")
            except Exception as error:  # noqa: BLE001
                raise Unreachable() from error
            self._states = {row.get("entity_id"): row for row in rows or []
                            if isinstance(row, dict)}
        return self._states

    async def automations(self) -> list[str]:
        """Every automation Home Assistant has (permissions/sentences.py)."""
        return [entity_id for entity_id in await self._all_states()
                if isinstance(entity_id, str) and entity_id.startswith("automation.")]

    async def runnables(self) -> list[str]:
        """Every scene, script and automation Home Assistant has (#150)."""
        return sorted(entity_id for entity_id in await self._all_states()
                      if isinstance(entity_id, str)
                      and entity_id.partition(".")[0] in RUN_DOMAINS)

    def fact(self, entity_id: str) -> Fact | None:
        permissions = getattr(self._ctx, "permissions", None)
        return permissions.facts(entity_id) if permissions is not None else None

    def expand(self, kind: str, ident: str, domain: str | None) -> list[str] | None:
        registry = getattr(self._ctx, "registry", None)
        if registry is None:
            return None
        snapshot = registry.snapshot
        if kind == "device_id" and ident not in snapshot.devices:
            return None
        if kind == "area_id" and ident not in snapshot.areas:
            return None
        if kind == "floor_id":
            areas = {a.area_id for a in snapshot.areas.values() if a.floor_id == ident}
            if not areas:
                return None
        out = []
        for info in snapshot.entities.values():
            if domain is not None and info.domain != domain:
                continue
            if kind == "device_id" and info.device_id != ident:
                continue
            if kind == "area_id" and info.area_id != ident:
                continue
            if kind == "floor_id" and info.area_id not in areas:
                continue
            out.append(info.entity_id)
        return out


# --- the approved list, kept checked -------------------------------------------


#: What runs other things: a person's "Never allowed" is looked for inside (#150).
RUN_DOMAINS: frozenset[str] = frozenset({"scene", "script", "automation"})
#: At most this many are read for it; any past that is not read, so refused.
MAX_REACH = 600
#: One not read yet is asked for again at most this often.
REACH_AGAIN_S = 60.0

#: Home Assistant's reloads that can change what a script, a scene or an automation does.
RELOADS: frozenset[tuple[str, str]] = frozenset({
    ("script", "reload"), ("scene", "reload"), ("automation", "reload"),
    ("homeassistant", "reload_all"), ("homeassistant", "reload_core_config"),
})


class SceneGuard:
    """The approved scenes and scripts, each with its last check. Only one
    whose last check said yes may run."""

    def __init__(self, ctx: Any, *, source: Callable[[], Source] | None = None) -> None:
        self._ctx = ctx
        self._source = source or (lambda: HaSource(ctx))
        self._results: dict[str, SceneCheck] = {}
        #: What each scene, script and automation reaches, while anyone has a
        #: "Never allowed" (#150); empty otherwise.
        self._reach: dict[str, SceneReach] = {}
        self._reach_at = float("-inf")
        self._task: asyncio.Task | None = None
        self._periodic: asyncio.Task | None = None
        self._watching = False

    # --- what the checks read ------------------------------------------------

    def approved(self) -> set[str]:
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is None:
            return set()
        config = permissions.get()
        return {scene for options in config.options.values() for scene in options.scenes}

    def ok(self, entity_id: str) -> bool:
        result = self._results.get(entity_id)
        return result is not None and result.ok

    def allowed(self, scenes: Iterable[str]) -> frozenset[str]:
        return frozenset(scene for scene in scenes if self.ok(scene))

    def result(self, entity_id: str) -> SceneCheck | None:
        return self._results.get(entity_id)

    def status(self) -> dict[str, dict[str, Any]]:
        """Each approved one's last check, for the admin."""
        name = self._name
        out: dict[str, dict[str, Any]] = {}
        for scene in sorted(self.approved()):
            result = self._results.get(scene)
            out[scene] = (result.to_json(name) if result is not None
                          else {"ok": False, "why": "offline", "touches": None, "via": [],
                                "checked_at": None})
            out[scene]["name"] = name(scene)
        return out

    # --- a person's "Never allowed", inside (#150) ------------------------------

    def denies(self) -> bool:
        """Whether any person has a "Never allowed" (only then is it read)."""
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is None:
            return False
        overrides = permissions.get().overrides
        return any(effect == "deny" for mine in overrides.values() for effect in mine.values())

    def inside(self, entity_id: str) -> tuple[str, ...] | None:
        """What this scene, script or automation acts on, as last read; None
        when it was not read yet or can't be read."""
        found = self._reach.get(entity_id.strip().lower())
        if found is None:
            # A new one since the last read: read them again soon (not on
            # every press of one Home Assistant does not have).
            if time.monotonic() - self._reach_at > REACH_AGAIN_S:
                self.schedule()
            return None
        return found.entities if found.ok else None

    def reach_of(self, entity_id: str) -> SceneReach | None:
        return self._reach.get(entity_id.strip().lower())

    async def read_reach(self) -> None:
        """Read what every scene, script and automation acts on, while anyone
        has a "Never allowed"; forget it otherwise."""
        self._reach_at = time.monotonic()
        if not self.denies():
            self._reach = {}
            return
        source = self._source()
        listing = getattr(source, "runnables", None)
        if listing is None:
            return
        try:
            wanted = list(await listing())[:MAX_REACH]
        except Unreachable:
            return  # Home Assistant away: the last reading stands
        out: dict[str, SceneReach] = {}
        for entity_id in wanted:
            try:
                found = await asyncio.wait_for(reach(entity_id, source), CHECK_TIMEOUT_S)
            except TimeoutError:
                found = SceneReach(entity_id, ok=False, why="offline")
            before = self._reach.get(entity_id)
            if found.why == "offline" and before is not None and before.why != "offline":
                found = before
            out[entity_id] = found
        self._reach = out

    def _name(self, entity_id: str) -> str:
        permissions = getattr(self._ctx, "permissions", None)
        fact = permissions.facts(entity_id) if permissions is not None else None
        return fact.name if fact is not None and fact.name else entity_id

    # --- checking ---------------------------------------------------------------

    async def inspect(self, scenes: Iterable[str]) -> dict[str, SceneCheck]:
        """Check these now (an admin approving them); remembered, and returned."""
        source = self._source()
        out: dict[str, SceneCheck] = {}
        for scene in sorted(set(scenes)):
            try:
                result = await asyncio.wait_for(inspect(scene, source), CHECK_TIMEOUT_S)
            except TimeoutError:
                result = SceneCheck(scene, ok=False, why="offline")
            out[scene] = result
        self._remember(out)
        return out

    async def check_all(self) -> None:
        approved = self.approved()
        for stale in set(self._results) - approved:
            self._results.pop(stale, None)
        if approved:
            await self.inspect(approved)
        # What a person's "Never allowed" is held against (#150).
        await self.read_reach()
        # The sentence automations a scoped voice would still run (#109) change
        # with the same edits: looked for again at the same times.
        sentences = self._sentences()
        if sentences is not None:
            await sentences.scan()

    def _sentences(self) -> Any:
        permissions = getattr(self._ctx, "permissions", None)
        return getattr(permissions, "sentences", None) if permissions is not None else None

    def _remember(self, results: dict[str, SceneCheck]) -> None:
        for scene, result in results.items():
            before = self._results.get(scene)
            if result.why == "offline" and before is not None and before.why != "offline":
                # Home Assistant away says nothing new about what it does.
                continue
            self._results[scene] = result
            if before is not None and before.ok and not result.ok:
                log.warning("permissions_scene_refused", scene=scene, why=result.why,
                            touches=result.touches)
                audit = getattr(self._ctx, "audit", None)
                if audit is not None:
                    with contextlib.suppress(Exception):
                        audit.record(actor="homeframe", action="permissions.scene_refused",
                                     target=scene, outcome="refused",
                                     detail={"why": result.why, "touches": result.touches,
                                             "via": list(result.via)})

    def schedule(self, *_args: Any) -> None:
        """Check them all again soon (a reload or a registry change; a burst is one check)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._task is not None and not self._task.done():
            return
        self._task = loop.create_task(self._later())

    async def _later(self) -> None:
        await asyncio.sleep(RECHECK_DELAY_S)
        try:
            await self.check_all()
        except Exception:  # noqa: BLE001 - a failed re-check leaves the last answers
            log.exception("permissions_scene_recheck_failed")

    def on_event(self, event: dict[str, Any]) -> None:
        data = (event or {}).get("data") or {}
        if (str(data.get("domain")), str(data.get("service"))) not in RELOADS:
            return
        sentences = self._sentences()
        if self.approved() or self.denies() or (sentences is not None and sentences.wanted()):
            self.schedule()

    async def start(self) -> None:
        """Watch Home Assistant for the changes that can make one unsafe."""
        if self._watching:
            return
        ha = getattr(self._ctx, "ha", None)
        if ha is not None:
            try:
                await ha.subscribe(self.on_event, event_type="call_service")
                self._watching = True
            except Exception as error:  # noqa: BLE001 - the periodic check still runs
                log.warning("permissions_scene_watch_failed", error=str(error))
        if self._periodic is None:
            self._periodic = asyncio.get_running_loop().create_task(self._every())

    async def _every(self) -> None:
        while True:
            await asyncio.sleep(RECHECK_EVERY_S)
            try:
                await self.check_all()
            except Exception:  # noqa: BLE001
                log.exception("permissions_scene_recheck_failed")

    async def stop(self) -> None:
        for task in (self._task, self._periodic):
            if task is not None:
                task.cancel()
        self._periodic = None


def scene_guard_of(ctx: Any) -> SceneGuard | None:
    permissions = getattr(ctx, "permissions", None)
    return getattr(permissions, "scenes", None) if permissions is not None else None
