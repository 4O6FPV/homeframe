"""Scoped voice for Kid and Guest tablets (#68, Homeframe's docs/PERMISSIONS.md "Voice").

Assist acts as Home Assistant's own user: a wake word on a kid's tablet could
unlock the front door. So a Kid or Guest tablet's satellite runs through an
Assist pipeline this integration keeps, "Homeframe scoped voice", whose
conversation agent is the integration's scoped agent (conversation.py):

1. The agent recognizes what was said with Home Assistant's own sentence
   matcher (the built-in agent's `async_recognize_intents` from Home Assistant
   2026.12, `async_recognize_intent` before) and works out which entities each
   recognized intent would act on (`intent.async_match_targets`, as the intent
   handlers do). Since 2026.12 the matcher can give more than one reading, in
   the order the built-in agent tries them (a name somewhere else than the
   sentence points: the area reading first, the name as a fallback).
2. It asks Homeframe (`/voice/check`) whether this screen may, once for each
   reading the built-in agent could act on: allowed only when every one is. Homeframe holds
   the profiles, the allow-lists and the hard rule (never locks, the alarm,
   garage doors or doors), and writes every refusal in its audit trail.
3. Allowed: the words go to Home Assistant's built-in agent, which recognizes
   them the same way and acts. Refused: a calm answer ("That needs a grown-up").
   Not understood, or Homeframe out of reach: nothing runs.

`ScopedVoiceManager` keeps the routing: on every poll it asks Homeframe which
tablets need the scoped assistant, makes the pipeline when one does (a copy of
the preferred pipeline's speech-to-text, text-to-speech and language, with the
scoped agent and "prefer local intents" off), points those tablets' pipeline
selects at it, puts back what was chosen before when a tablet no longer needs it,
and reports back. Homeframe keeps a Kid or Guest tablet's wake word off until
the report says its satellite runs through the scoped pipeline.

Nothing here is hand-edited in Home Assistant: the pipeline and the selects are
the ones Settings → Voice assistants shows, and an admin can see and change
them (a changed one is put back, and the tablet's voice is off until it is).
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
import logging
import re
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    intent,
)
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store

from .api import HomeframeClient, HomeframeError

_LOGGER = logging.getLogger(__name__)

PIPELINE_NAME = "Homeframe scoped voice"
HOME_ASSISTANT_AGENT = "conversation.home_assistant"
OPTION_PREFERRED = "preferred"

#: What the person hears when nothing could be checked.
NOT_UNDERSTOOD = "Sorry, I didn't understand that."
NO_CHECK = "I can't check that right now."
#: Intents whose slots name no entity (a timer's "name" is the timer's own).
NO_TARGETS: frozenset[str] = frozenset({
    "HassStartTimer", "HassCancelTimer", "HassCancelAllTimers", "HassIncreaseTimer",
    "HassDecreaseTimer", "HassPauseTimer", "HassUnpauseTimer", "HassTimerStatus",
    "HassGetCurrentTime", "HassGetCurrentDate", "HassNevermind", "HassBroadcast",
    "HomeframeRequestMedia", "HomeframeSendMessage",
    # Homeframe finds their cameras, screens, lists and people itself, and
    # checks where they reach when they run (#131, intent.py).
    "HomeframeShowCamera", "HomeframeShowOnScreen", "HomeframeAddToList", "HomeframeWhatsOn",
    "HomeframeClearScreen",
    # Never through the scoped agent: Homeframe refuses it there (#239).
    "HomeframeGrantAccess",
})
#: Set while the scoped agent hands a request on to the built-in agent, so an
#: intent of ours that runs then tells Homeframe it came through the scoped
#: pipeline (#131): a satellite Homeframe can't place is held to the strictest
#: defaults there too.
SCOPED_REQUEST: ContextVar[bool] = ContextVar("homeframe_scoped_request", default=False)
#: The start of a voice message ("tell Sam ...", "let Sam know ...", "remind
#: Sam to ..."): the scoped agent asks Homeframe (`/voice/message`), which says
#: whether it was one, so no sentence file is needed on a Kid or Guest tablet.
MESSAGE_START = re.compile(
    r"^(?:(?:hey|ok|okay|please)[\s,]+)*(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:tell|let|send|write|leave|message|text|remind|ask)\s+\S",
    re.IGNORECASE,
)
#: "Add <song> to the queue": heard by the scoped agent itself, so no sentence
#: file needs copying into Home Assistant.
QUEUE_SONG = re.compile(
    r"^(?:please\s+)?(?:add|queue(?:\s+up)?|put)\s+(?P<song>.+?)\s+"
    r"(?:to|on|in|onto)\s+(?:the\s+)?(?:queue|music|playlist)\s*[.!?]?$",
    re.IGNORECASE,
)


class ScopedVoiceUnavailable(Exception):
    """Home Assistant changed under us: the scoped agent can't check anything."""


# --- the agent's half --------------------------------------------------------


@dataclass
class Heard:
    """What the built-in agent's matcher made of the words."""

    intent: str
    slots: dict[str, Any]
    targets: list[str]


async def async_recognize(hass: HomeAssistant, user_input: Any) -> list[Any]:
    """Home Assistant's own recognition of `user_input`, without acting on it:
    the readings the built-in agent would try, in its order (none, one, or from
    2026.12 more than one)."""
    try:
        from homeassistant.components.conversation.agent_manager import async_get_agent
    except ImportError as err:  # pragma: no cover - a Home Assistant without it
        raise ScopedVoiceUnavailable("no conversation agent manager") from err
    agent = async_get_agent(hass, HOME_ASSISTANT_AGENT)
    # Home Assistant 2026.12 and later: every reading, in the order to try them.
    recognize_all = getattr(agent, "async_recognize_intents", None)
    if recognize_all is not None:
        return list(await recognize_all(user_input) or [])
    # Up to 2026.11: the one best reading, or None.
    recognize = getattr(agent, "async_recognize_intent", None)
    if recognize is None:
        raise ScopedVoiceUnavailable("the built-in agent can't recognize without acting")
    result = await recognize(user_input)
    return [] if result is None else [result]


def satellite_area(hass: HomeAssistant, satellite_id: str | None,
                   device_id: str | None) -> str | None:
    """The satellite's area, as the built-in agent finds it."""
    if satellite_id and (entry := er.async_get(hass).async_get(satellite_id)) is not None:
        if entry.area_id:
            return entry.area_id
        device_id = entry.device_id or device_id
    if device_id and (device := dr.async_get(hass).async_get(device_id)) is not None:
        return device.area_id
    return None


def heard_from(hass: HomeAssistant, results: Any, area_id: str | None) -> list[Heard] | None:
    """Each reading the built-in agent could act on: its intent and the entities
    it would act on, once each. None when nothing matched cleanly (an unmatched
    name, no intent at all).

    The built-in agent acts on the first reading that finds its targets, so any
    of them can be the one that runs: all are checked, not a guess at which."""
    if results is None:
        results = []
    elif not isinstance(results, (list, tuple)):
        results = [results]
    if not results or any(getattr(r, "unmatched_entities", None) for r in results):
        return None
    heard: list[Heard] = []
    for result in results:
        name = str(result.intent.name)
        slots = {
            entity.name: {"value": entity.value, "text": entity.text or entity.value}
            for entity in result.entities_list
        }
        if area_id is not None:
            slots["preferred_area_id"] = {"value": area_id}
        targets = [] if name in NO_TARGETS else resolve_targets(hass, name, slots)
        if not any(h.intent == name and h.targets == targets for h in heard):
            heard.append(Heard(intent=name, slots=slots, targets=targets))
    return heard


def _handler(hass: HomeAssistant, intent_type: str) -> Any:
    return next((h for h in intent.async_get(hass) if h.intent_type == intent_type), None)


def resolve_targets(hass: HomeAssistant, intent_type: str, slots: dict[str, Any]) -> list[str]:
    """The entities this intent would act on, matched as Home Assistant's intent
    handlers match them (exposed to Assist, by name, area, floor, domain and
    device class). At least what the handler would reach: a handler that narrows
    further only reaches fewer."""
    handler = _handler(hass, intent_type)

    def value(key: str) -> Any:
        return (slots.get(key) or {}).get("value")

    name = value("name")
    if name == "all":
        name = None
    domains: set[str] | None = getattr(handler, "required_domains", None)
    if value("domain"):
        raw = value("domain")
        domains = set(raw if isinstance(raw, (list, set, tuple)) else [raw])
    device_classes = None
    if value("device_class"):
        raw = value("device_class")
        device_classes = set(raw if isinstance(raw, (list, set, tuple)) else [raw])
    constraints = intent.MatchTargetsConstraints(
        name=name,
        area_name=value("area"),
        floor_name=value("floor"),
        domains=domains,
        device_classes=device_classes,
        assistant="conversation",
    )
    if not constraints.has_constraints:
        return []
    preferences = intent.MatchTargetsPreferences(
        area_id=value("preferred_area_id"), floor_id=value("preferred_floor_id"))
    result = intent.async_match_targets(hass, constraints, preferences)
    if not result.is_match:
        return []
    return sorted({state.entity_id for state in result.states})


# --- the routing --------------------------------------------------------------


@dataclass
class Tablet:
    """A Homeframe tablet's satellite in Home Assistant."""

    panel: str
    esphome: str
    scope: str | None
    device_id: str | None = None
    satellite: str | None = None
    select: str | None = None


class Pipelines:
    """The Assist pipeline calls, in one place (and one seam for the tests)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    def available(self) -> bool:
        return "assist_pipeline" in self.hass.config.components

    def find(self, name: str) -> Any:
        from homeassistant.components import assist_pipeline

        return next((p for p in assist_pipeline.async_get_pipelines(self.hass)
                     if p.name == name), None)

    def count(self, name: str) -> int:
        from homeassistant.components import assist_pipeline

        return sum(1 for p in assist_pipeline.async_get_pipelines(self.hass) if p.name == name)

    async def create(self, name: str, agent: str) -> Any:
        """A copy of the preferred pipeline's voice, with `agent`."""
        from homeassistant.components import assist_pipeline

        preferred = assist_pipeline.async_get_pipeline(self.hass)
        if not preferred.stt_engine or not preferred.tts_engine:
            raise HomeframeError(
                "The preferred Assist pipeline has no speech-to-text or text-to-speech")
        made = await assist_pipeline.async_create_default_pipeline(
            self.hass, preferred.stt_engine, preferred.tts_engine, name)
        if made is None:
            raise HomeframeError("Home Assistant could not make the scoped pipeline")
        await self.configure(made, agent, preferred)
        return self.find(name)

    async def configure(self, pipeline: Any, agent: str, like: Any = None) -> None:
        from homeassistant.components import assist_pipeline

        copied: dict[str, Any] = {}
        if like is not None:
            copied = {key: getattr(like, key) for key in (
                "language", "stt_engine", "stt_language", "tts_engine", "tts_language",
                "tts_voice", "wake_word_entity", "wake_word_id")}
        await assist_pipeline.async_update_pipeline(
            self.hass, pipeline, conversation_engine=agent, conversation_language="*",
            prefer_local_intents=False, **copied)


class ScopedVoiceManager:
    """Points Kid and Guest tablets' satellites at the scoped pipeline, and tells
    Homeframe how that went."""

    def __init__(self, hass: HomeAssistant, entry_id: str, client: HomeframeClient,
                 agent_entity_id: Callable[[], str | None],
                 pipelines: Pipelines | None = None) -> None:
        self.hass = hass
        self.client = client
        self._agent = agent_entity_id
        self.pipelines = pipelines or Pipelines(hass)
        self._store: Store[dict[str, str]] = Store(hass, 1, f"homeframe.scoped_voice.{entry_id}")
        #: select entity -> the option it had before the scoped pipeline.
        self._before: dict[str, str] | None = None
        self.tablets: dict[str, Tablet] = {}
        self._last_report: dict[str, Any] | None = None
        self._unsub: Callable[[], None] | None = None
        self._watched: frozenset[str] = frozenset()
        self._supported = True

    # --- lookups the agent uses --------------------------------------------

    def tablet_for(self, satellite_id: str | None, device_id: str | None) -> Tablet | None:
        for tablet in self.tablets.values():
            if (satellite_id and tablet.satellite == satellite_id) or (
                    device_id and tablet.device_id == device_id):
                return tablet
        return None

    # --- the sync --------------------------------------------------------------

    async def async_sync(self) -> None:
        """Ask, apply, report. Quietly nothing on a Homeframe without scoped voice.
        Never raises: a failed sync leaves the tablets as Homeframe last heard,
        and Homeframe keeps a Kid or Guest tablet's voice off until it hears."""
        if not self._supported:
            return
        try:
            await self._sync()
        except Exception:  # noqa: BLE001 - a background job; the next poll tries again
            _LOGGER.exception("Scoped voice sync failed")

    async def _sync(self) -> None:
        try:
            answer = await self.client.voice_report({"query": True})
        except HomeframeError as err:
            if "404" in str(err) or "Not Found" in str(err):
                self._supported = False
            _LOGGER.debug("Homeframe has no scoped voice: %s", err)
            return
        self.tablets = {
            str(row["panel"]): Tablet(panel=str(row["panel"]),
                                      esphome=str(row.get("esphome") or ""),
                                      scope=row.get("scope") or None)
            for row in answer.get("screens") or []
            if isinstance(row, dict) and row.get("panel")
        }
        report = await self._apply()
        if report != self._last_report:
            try:
                await self.client.voice_report(report)
                self._last_report = report
            except HomeframeError as err:
                _LOGGER.warning("Could not tell Homeframe how the tablets' voice is routed: %s",
                                err)
        self._watch()

    async def _apply(self) -> dict[str, Any]:
        if self._before is None:
            self._before = dict(await self._store.async_load() or {})
        for tablet in self.tablets.values():
            self._find(tablet)
        agent = self._agent()
        problem: str | None = None
        pipeline = None
        wanted = [t for t in self.tablets.values() if t.scope]
        if agent is None:
            problem = "The scoped agent is not loaded"
        elif not self.pipelines.available():
            problem = "Home Assistant's Assist pipelines are not set up"
        else:
            try:
                pipeline = self.pipelines.find(PIPELINE_NAME)
                if self.pipelines.count(PIPELINE_NAME) > 1:
                    problem = f"More than one Assist pipeline is called {PIPELINE_NAME}"
                elif pipeline is None and wanted:
                    pipeline = await self.pipelines.create(PIPELINE_NAME, agent)
                elif pipeline is not None and (
                        pipeline.conversation_engine != agent or pipeline.prefer_local_intents):
                    # Changed by hand: the scoped agent is the whole point of it.
                    await self.pipelines.configure(pipeline, agent)
                    pipeline = self.pipelines.find(PIPELINE_NAME)
            except HomeframeError as err:
                problem = str(err)
            except Exception as err:  # noqa: BLE001 - Home Assistant's own failure
                _LOGGER.exception("Could not set up the scoped voice pipeline")
                problem = f"Could not set up the scoped pipeline: {err}"
        ours_ok = (problem is None and pipeline is not None
                   and pipeline.conversation_engine == agent
                   and not pipeline.prefer_local_intents)
        screens: dict[str, dict[str, Any]] = {}
        for tablet in self.tablets.values():
            screens[tablet.panel] = await self._route(tablet, ours_ok)
        await self._store.async_save(self._before)
        return {
            "ready": ours_ok or (problem is None and not wanted),
            "problem": problem,
            "agent": agent,
            "pipeline": PIPELINE_NAME if pipeline is not None else None,
            "screens": screens,
        }

    async def _route(self, tablet: Tablet, ours_ok: bool) -> dict[str, Any]:
        out: dict[str, Any] = {"routed": False, "satellite": tablet.satellite,
                               "select": tablet.select}
        if tablet.select is None:
            if tablet.scope:
                out["problem"] = (f"No voice satellite called {tablet.esphome} in Home "
                                  "Assistant's ESPHome integration")
            return out
        before = self._before if self._before is not None else {}
        state = self.hass.states.get(tablet.select)
        current = state.state if state is not None else None
        if tablet.scope and ours_ok:
            if current != PIPELINE_NAME:
                if current and tablet.select not in before:
                    before[tablet.select] = current
                await self._select(tablet.select, PIPELINE_NAME)
                state = self.hass.states.get(tablet.select)
                current = state.state if state is not None else None
            out["routed"] = current == PIPELINE_NAME
        elif not tablet.scope and tablet.select in before:
            # No longer a Kid or Guest screen: put back what was chosen.
            if current == PIPELINE_NAME:
                await self._select(tablet.select, before[tablet.select] or OPTION_PREFERRED)
            before.pop(tablet.select, None)
        return out

    async def _select(self, entity_id: str, option: str) -> None:
        try:
            await self.hass.services.async_call(
                "select", "select_option", {"entity_id": entity_id, "option": option},
                blocking=True)
        except Exception:  # noqa: BLE001 - reported as not routed
            _LOGGER.warning("Could not set %s to %s", entity_id, option)

    def _find(self, tablet: Tablet) -> None:
        """The tablet's ESPHome device, its assist satellite and its pipeline select."""
        devices = dr.async_get(self.hass)
        entities = er.async_get(self.hass)
        device = None
        for entry in self.hass.config_entries.async_entries("esphome"):
            if str(entry.data.get("device_name") or "").lower() == tablet.esphome:
                found = dr.async_entries_for_config_entry(devices, entry.entry_id)
                device = found[0] if found else None
                break
        if device is None:
            tablet.device_id = tablet.satellite = tablet.select = None
            return
        tablet.device_id = device.id
        tablet.satellite = tablet.select = None
        for item in er.async_entries_for_device(entities, device.id):
            if item.domain == "assist_satellite":
                tablet.satellite = item.entity_id
            elif item.domain == "select" and item.unique_id.endswith("-pipeline"):
                tablet.select = item.entity_id

    def _watch(self) -> None:
        """A select changed by hand while it should be scoped: sync again at once."""
        wanted = frozenset(t.select for t in self.tablets.values() if t.select and t.scope)
        if wanted == self._watched:
            return
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self._watched = wanted
        if wanted:
            @callback
            def changed(event: Event) -> None:
                new = event.data.get("new_state")
                if new is None or new.state != PIPELINE_NAME:
                    self.hass.async_create_task(self.async_sync())

            self._unsub = async_track_state_change_event(self.hass, list(wanted), changed)

    @callback
    def async_stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

