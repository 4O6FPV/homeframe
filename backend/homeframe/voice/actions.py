"""Household actions by voice (#131): "show the front door camera on the kitchen
screen", "put the calendar on the living room screen", "add milk to the
shopping list", "what's on today?"; and on a TV (#241) the weather, the camera
wall and today's calendar too, with "take it off the TV" to put it away. A
wall screen or tablet opens its own calendar, weather and shopping list sheets,
and "close that" closes whatever sheet is open on it.

The Homeframe integration registers these as standard Home Assistant intents
(custom_components/homeframe/intent.py: `HomeframeShowCamera`,
`HomeframeShowOnScreen`, `HomeframeAddToList`, `HomeframeWhatsOn`, `HomeframeClearScreen`), so any
voice setup reaches them: Assist with the sentences the integration ships, an
AI agent through Home Assistant's LLM API (each intent is a tool), or a custom
agent that fires the intent. Whichever heard it, the intent lands here,
`POST /api/integration/v1/voice/action`, with the words for what and where and
the satellite it was said to, and Homeframe does the rest:

- finds the camera (Frigate's name, or what the household calls it), the
  screens (a screen by name, a room, "the TV", or the room it was said in) and
  the list or the person, by name;
- holds a Kid or Guest screen's voice to its profile (permissions/voice.py
  `check_action`): only its own room's screens, a camera only where the
  profile may see cameras, lists by the lists category. A refusal is said
  calmly and written in the audit trail, like every scoped voice refusal;
- does it through the code every other way in uses: a camera is the
  automation layer's `show_camera` action (what `homeframe.show_camera` runs),
  a list item its `add_list_item`, today's events the morning brief's
  (brief/service.py), with its rule for whose calendar a room may hear;
- answers `speech` to say, and says so when there is nothing to show
  (#241): no screen in the room, a TV that is off, a screen that isn't
  connected, an empty shopping list, a sheet the screen's board turns off or
  has nothing for ("The weather isn't set up on the kitchen screen.").

With no screen said, or only "the screen" or "the TV", the room it was said
in has it (only its main screen of that kind, when the admin marked one for a
room with several); said to no room, the
room the speaker is in, else the house's main screen (`find_screens`). A
camera said that way pops on the room's wall screen and leaves its TV alone.

`handled` false is "not Homeframe's": a list that is not a Homeframe list is
left to Home Assistant's own to-do intents.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeframe.automation import targets as screen_targets
from homeframe.automation.core import ActionError, Caller
from homeframe.automation.core import run as run_action
from homeframe.core.logging import get_logger

log = get_logger(__name__)

INTENTS: dict[str, str] = {
    "show_camera": "HomeframeShowCamera",
    "show": "HomeframeShowOnScreen",
    "add_to_list": "HomeframeAddToList",
    "whats_on": "HomeframeWhatsOn",
    "clear": "HomeframeClearScreen",
    # A grown-up giving a kid or a guest something for a while (#239, voice/grant.py).
    "grant": "HomeframeGrantAccess",
}
#: What `show` can put on a screen, as it is said back.
VIEWS: dict[str, str] = {
    "calendar": "the calendar",
    "photos": "the photos",
    "brief": "the morning brief",
    "weather": "the weather",
    "cameras": "the cameras",
    "shopping": "the shopping list",
}
#: The sheet a wall screen or tablet opens for a view: a route of its window
#: face (frontend runtime/open-request.js lists the same ones). A screen whose
#: board has no such sheet (no weather set up, the shopping list hidden) stays
#: as it is.
WALL_VIEW: dict[str, str] = {
    "calendar": "calendar",
    "weather": "weather",
    "shopping": "shopping",
}
#: The TV app's command for each view (tv/tv_api.py). A TV app with a
#: calendar page and a lists page (#241; it says so in its `pages`) opens
#: them (TV_PAGE); an older one has neither: its morning screen is where it
#: lists today's events, so "the calendar on the TV" opens that, and is said
#: so, and it has no shopping list.
TV_VIEW: dict[str, str] = {
    "photos": "start_screensaver",
    "brief": "show_morning",
    "calendar": "show_morning",
    "weather": "show_weather",
    "cameras": "show_cameras",
}
#: View -> (the page the TV app must have, its command, the command's data).
TV_PAGE: dict[str, tuple[str, str, dict[str, Any]]] = {
    "calendar": ("calendar", "show_calendar", {}),
    "shopping": ("lists", "show_lists", {"list": "shopping"}),
}
#: What takes a view off a TV: its home screen. The TV app holds it while
#: something is playing in another app, as it holds every screen change.
TV_CLEAR = "go_home"
#: The most events said aloud; the rest are counted.
SAID_EVENTS = 5

NOT_NOW = "I couldn't do that right now."

_LEAD = re.compile(r"^(?:(?:on|in|to|at|for)\s+)?(?:(?:the|my|our)\s+)?", re.IGNORECASE)
_ARTICLE = re.compile(r"^(?:the|my|our)\s+", re.IGNORECASE)
_SCREEN_KIND = re.compile(
    r"(?:^|\s+)(screens?|displays?|tablets?|panels?|walls?|frames?|tvs?|televisions?|telly)$",
    re.IGNORECASE,
)
_EVERYWHERE = frozenset({
    "everywhere", "every screen", "all screens", "all the screens", "every room", "all rooms",
    "the whole house", "whole house",
})
_CAMERA_WORD = re.compile(r"\s+(?:camera|cam|cameras)$", re.IGNORECASE)
_LIST_WORD = re.compile(r"\s+list$", re.IGNORECASE)
_ME = frozenset({"me", "myself", "i", "my"})


def clean(text: Any, *, place: bool = False) -> str:
    """Words as said, without the article in front ("the Shopping list." →
    "shopping list"); for a `place`, without its preposition either ("on the
    Kitchen screen" → "kitchen screen")."""
    said = " ".join(str(text or "").split()).strip(" .!?,").casefold()
    return (_LEAD if place else _ARTICLE).sub("", said, count=1).strip()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")


def clock(value: str | None) -> str:
    """"3 PM", "5:30 PM" from an event's start."""
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return ""
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return f"{hour} {half}" if moment.minute == 0 else f"{hour}:{moment.minute:02d} {half}"


def joined(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return f"{', '.join(parts[:-1])}, and {parts[-1]}"


def events_speech(events: list[dict[str, Any]], name: str | None) -> str:
    """Today's events as a sentence: a person's ("Sam has ...") or the house's."""
    if not events:
        return f"{name} has nothing on today." if name else "Nothing is on the calendar today."
    said = []
    for event in events[:SAID_EVENTS]:
        when = "all day" if event.get("all_day") else f"at {clock(event.get('start'))}"
        who = f" for {event['who']}" if event.get("who") else ""
        said.append(f"{event['title']} {when}{who}")
    more = len(events) - len(said)
    if more > 0:
        said.append(f"{more} more")
    if name:
        return f"{name} has {joined(said)} today."
    return f"Today: {joined(said)}."


@dataclass
class Target:
    """The screens an action reaches, and how to say them."""

    panels: list[Any] = field(default_factory=list)
    tvs: list[dict[str, Any]] = field(default_factory=list)
    name: str = ""
    #: Why not, to say, when no screen was found.
    problem: str | None = None

    @property
    def rooms(self) -> list[str | None]:
        """Each screen's room (None: in no room), for the permission check."""
        return [getattr(p, "room_id", None) or None for p in self.panels] + [
            tv.get("room") or None for tv in self.tvs]

    @property
    def ids(self) -> list[str]:
        """Screen ids as the automation layer takes them (a TV is `tv:<id>`)."""
        return [p.id for p in self.panels] + [
            f"{screen_targets.TV_SCREEN}{tv['id']}" for tv in self.tvs]


def find_screens(ctx: Any, said: str, here: str | None, near: str | None = None,
                 *, walls_first: bool = False) -> Target:
    """The screens `said` names: a screen by its name, a room ("kitchen", "the
    kitchen screen", "living room TV": its wall or tablet, its TV, or for a
    room with only a TV, the TV either way), "the TV" (the one in the room it was
    said in, else the house's only one), every screen, or, with nothing said,
    the screens of the room it was said in (`here`), or only its main screen
    when the admin marked one (#241); "the screen" or "the TV" there is its
    main screen too, when that is a screen or a TV. With nothing said and no
    room known it was said in (#241): the screens of the room the speaker is
    in (`near`, when it has one), else the house's main screen: its only wall
    screen or tablet, else its only TV; with several, which one is asked.
    `walls_first` (a camera): a room's main screen that is a TV is passed
    over, so the camera pops on the room's walls and the TV is left alone."""
    panels = list(ctx.panels.list())
    tvs = list(screen_targets.tv_rows())
    listed = list(ctx.panels.list_rooms())
    rooms = {room.id: room.name for room in listed}
    mains = {room.id: getattr(room, "main_screen", None) for room in listed}
    text = clean(said, place=True)
    if text in _EVERYWHERE:
        return Target(panels, tvs, "every screen") if panels or tvs else Target(
            problem="There are no screens yet.")

    def room_named(words: str) -> str | None:
        for room_id, name in rooms.items():
            if words in (room_id.casefold(), str(name).casefold(), room_id.replace("_", " ")):
                return room_id
        return None

    def in_room(room_id: str, kind: str | None) -> Target:
        label = str(rooms.get(room_id) or room_id.replace("_", " ")).casefold()
        mine = [] if kind == "tv" else [p for p in panels if p.room_id == room_id]
        theirs = [t for t in tvs if t.get("room") == room_id]
        if kind == "screen" and mine:
            # "The kitchen screen" is its wall or tablet; in a room whose only
            # screen is a TV, the TV is the screen.
            theirs = []
        if not mine and not theirs:
            what = "TV" if kind == "tv" else "screen"
            return Target(problem=f"There's no {what} in the {label}.")
        word = "TV" if (kind == "tv" or not mine) else "screen"
        return Target(mine, theirs, f"the {label} {word}")

    def main_of(room_id: str, kind: str | None = None) -> Target:
        """With no screen said, the room's main screen (#241) when the admin
        marked one and it is still in the room; else every screen in it.
        `kind` ("the screen", "the TV" said with no room): only a main screen
        of that kind, else every screen of it in the room."""
        found = in_room(room_id, kind)
        main = mains.get(room_id)
        if found.problem is None and main:
            for panel in found.panels:
                if panel.id == main:
                    return Target([panel], [], str(panel.name))
            for tv in [] if walls_first and found.panels else found.tvs:
                if f"{screen_targets.TV_SCREEN}{tv['id']}" == main:
                    return Target([], [tv], found.name if not found.panels else
                                  str(tv.get("name") or "the TV"))
        return found

    def named(words: str, kind: str | None) -> Target | None:
        mine = [] if kind == "tv" else [
            p for p in panels if words in (str(p.name).casefold(), p.id.casefold())]
        theirs = [] if kind == "screen" else [
            t for t in tvs if words in (str(t.get("name") or "").casefold(),
                                        str(t["id"]).casefold(), f"tv:{t['id']}".casefold())]
        if not mine and not theirs:
            return None
        first = mine[0].name if mine else theirs[0].get("name") or theirs[0]["id"]
        return Target(mine, theirs, str(first))

    if not text:
        if here is not None:
            return main_of(here)
        if near is not None and (found := main_of(near)).problem is None:
            return found
        return main_screen(panels, tvs)
    # A room by its name is every screen in it; a screen's whole name is that screen.
    if (room_id := room_named(text)) is not None:
        found = in_room(room_id, None)
        if found.problem is None:
            return found
    if (found := named(text, None)) is not None:
        return found
    match = _SCREEN_KIND.search(text)
    if match is not None:
        kind = "tv" if match.group(1).startswith(("tv", "tele", "telly")) else "screen"
        base = text[: match.start()].strip()
        if not base:
            if here is not None and in_room(here, kind).problem is None:
                return main_of(here, kind)
            if kind == "tv" and len(tvs) == 1:
                return Target([], tvs, "the TV")
            if here is not None:
                return in_room(here, kind)
            return Target(problem="Which TV?" if kind == "tv" else "Which screen?")
        if (room_id := room_named(base)) is not None:
            return in_room(room_id, kind)
        if (found := named(base, kind)) is not None:
            return found
    if (room_id := room_named(text)) is not None:
        return in_room(room_id, None)  # a room with no screens: say so
    return Target(problem=f"I couldn't find a screen called {text}.")


def main_screen(panels: list[Any], tvs: list[dict[str, Any]]) -> Target:
    """The house's main screen, for a request that came from no room (#241):
    its only wall screen or tablet, else its only TV. A photo frame shows
    photos only, so it is never the one."""
    walls = [p for p in panels if getattr(p, "frame", None) is None]
    if len(walls) == 1:
        return Target(walls, [], str(walls[0].name))
    if not walls and len(tvs) == 1:
        return Target([], tvs, "the TV")
    if not walls and not tvs:
        return Target(problem="There are no screens yet.")
    return Target(problem="Which screen?")


class VoiceActions:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx

    # --- who and where -------------------------------------------------------

    def _here(self, body: dict[str, Any]) -> str | None:
        from homeframe.voice.message import voice_messages_of

        return voice_messages_of(self._ctx)._room(body)  # noqa: SLF001

    def _near(self, body: dict[str, Any]) -> str | None:
        """The room the speaker is in (where/), when Home Assistant said who
        spoke: the next best place to show something said to no room."""
        person = str(body.get("person") or "").strip()
        where = getattr(self._ctx, "where", None)
        if not person or where is None:
            return None
        try:
            room = where.room_of(person)
        except Exception:  # noqa: BLE001 - nobody placed is no room
            return None
        return None if room in (None, "", "away") else str(room)

    def _screens(self, body: dict[str, Any], *, walls_first: bool = False) -> Target:
        """The screens the request names, or with none named, the room's."""
        said = str(body.get("screen") or "")
        here = self._here(body)
        near = self._near(body) if here is None and not said.strip() else None
        return find_screens(self._ctx, said, here, near, walls_first=walls_first)

    def _policy(self, body: dict[str, Any]) -> tuple[str | None, Any]:
        """The Kid or Guest policy this request is held to, or (None, None) for
        the house's own voice. A request that came through the scoped agent
        (`scoped`) from a satellite Homeframe can't place gets the strictest
        defaults, as `/voice/check` gives it."""
        from homeframe.voice.scoped import scoped_voice_of

        scoped = scoped_voice_of(self._ctx)
        caller, policy = scoped.screen_policy(body)
        if policy is None and body.get("scoped"):
            permissions = getattr(self._ctx, "permissions", None)
            where = body.get("satellite") or body.get("device") or "unknown"
            caller = f"satellite:{where}"
            policy = permissions.default_voice_policy("guest") if permissions else None
        if policy is not None:
            policy, _known = scoped.resolve(policy, body)
        return caller, policy

    def _cameras_allowed(self, caller: str | None, policy: Any) -> bool:
        """May this profile see the cameras at all (permissions/policy.py)?"""
        permissions = getattr(self._ctx, "permissions", None)
        if permissions is None:
            return True
        policies = []
        if caller and caller.startswith(("panel:", "tv:")):
            try:
                policies = permissions.screen_policies(caller)
            except Exception:  # noqa: BLE001 - unknown: the profile's own rule
                policies = []
        mine = [p for p in policies if p.profile == policy.profile]
        if mine:
            return all(p.cameras for p in mine)
        return policy.profile != "guest"

    def _refused(self, body: dict[str, Any], caller: str | None, policy: Any, intent: str,
                 *, rooms: list[str | None] | None = None,
                 cameras: bool = True) -> dict[str, Any] | None:
        """None when allowed; else the answer, with the refusal written down."""
        from homeframe.permissions.voice import check_action
        from homeframe.voice.scoped import _now, scoped_voice_of

        if policy is None:
            return None
        permissions = getattr(self._ctx, "permissions", None)
        facts = permissions.facts if permissions is not None else (lambda _ref: None)
        verdict = check_action(policy, intent, rooms=rooms or [], cameras=cameras,
                               facts=facts, now=_now())
        if verdict.allow:
            return None
        scoped_voice_of(self._ctx).write_down(
            caller or "satellite", verdict, intent, str(body.get("text") or intent))
        return {"handled": True, "ok": False, "speech": verdict.speech, "why": verdict.why,
                "profile": verdict.profile}

    # --- the actions ----------------------------------------------------------

    async def run(self, body: dict[str, Any], caller: Caller) -> dict[str, Any]:
        """Do `body["action"]`; answers `handled`, `ok`, `speech` and what was done."""
        action = str(body.get("action") or "")
        handler = {
            "show_camera": self._show_camera,
            "show": self._show,
            "add_to_list": self._add_to_list,
            "whats_on": self._whats_on,
            "clear": self._clear,
            "grant": self._grant,
        }[action]
        who, policy = self._policy(body)
        answer = await handler(body, caller, who, policy)
        log.info("voice_action", action=action, ok=bool(answer.get("ok")),
                 handled=bool(answer.get("handled")), scoped=policy is not None,
                 why=answer.get("why"))
        return answer

    async def _grant(self, body: dict[str, Any], caller: Caller, who: str | None,
                     policy: Any) -> dict[str, Any]:
        """"Let Sam use the TV for an hour" (#239): voice/grant.py."""
        from homeframe.voice.grant import grant_by_voice

        def refuse(asked: dict[str, Any], intent: str) -> dict[str, Any] | None:
            return self._refused(asked, who, policy, intent)

        def find_tv(words: str) -> tuple[list[dict[str, Any]], str | None]:
            target = self._screens({**body, "screen": words})
            if target.problem is not None:
                return [], target.problem
            if not target.tvs:
                return [], f"{_capital(target.name)} isn't a TV."
            return target.tvs, None

        return await grant_by_voice(self._ctx, body, caller, policy, refuse, find_tv)

    def _camera(self, said: str) -> tuple[str | None, str]:
        """(Frigate's name, what to call it) for a camera as said: its name
        (`front_door`, "front door") or what the household calls it. Without a
        camera list to check against, the words are taken as its name."""
        text = _CAMERA_WORD.sub("", clean(said)).strip()
        if not text:
            return None, ""
        known: dict[str, str] = {}
        frigate = getattr(self._ctx, "frigate", None)
        try:
            for camera in (frigate.cached_cameras() if frigate is not None else None) or []:
                known[camera.name] = camera.name.replace("_", " ")
        except Exception:  # noqa: BLE001 - no Frigate is no list to check against
            log.debug("voice_action_cameras_unread")
        try:
            names = self._ctx.frigate_config.camera_names()
        except Exception:  # noqa: BLE001
            names = {}
        for name, called in names.items():
            known[name] = called
        wanted = slug(text)
        for name, called in known.items():
            if wanted in (slug(name), slug(called)):
                return name, _CAMERA_WORD.sub("", called.casefold())
        if known:
            return None, text
        return wanted, text.replace("_", " ")

    async def _show_camera(self, body: dict[str, Any], caller: Caller, who: str | None,
                           policy: Any) -> dict[str, Any]:
        from homeframe.automation.screens import CameraBody

        intent = INTENTS["show_camera"]
        camera, called = self._camera(str(body.get("camera") or ""))
        if not called:
            return _no("Which camera?")
        target = self._screens(body, walls_first=True)
        if not str(body.get("screen") or "").strip() and target.panels and target.tvs:
            # "Show the front door camera", said in a room with a wall screen:
            # the wall pops it; the room's TV, which may be playing, is left
            # alone (named, "on the TV", it still takes it).
            target = Target(target.panels, [], target.name)
        # The permission first: a Kid's voice is not told which screens exist.
        if refused := self._refused(
                body, who, policy, intent, rooms=target.rooms,
                cameras=self._cameras_allowed(who, policy) if policy is not None else True):
            return refused
        if camera is None:
            return _no(f"I couldn't find a camera called {called}.")
        if target.problem:
            return _no(target.problem)
        awake, asleep = _awake(target.tvs)
        if asleep and not awake and not target.panels:
            return _no(_off_speech(target, asleep))
        screens = [p.id for p in target.panels] + [
            f"{screen_targets.TV_SCREEN}{tv['id']}" for tv in awake]
        try:
            result = await run_action(self._ctx, "show_camera", CameraBody(
                camera=camera, seconds=int(body.get("seconds") or 60), screens=screens,
            ), caller)
        except ActionError as exc:
            log.info("voice_action_failed", action="show_camera", reason=exc.message)
            return _no(NOT_NOW)
        reached = [*result.get("walls", []), *result.get("tvs", [])]
        if not reached:
            if asleep:
                return _no(_off_speech(target, asleep))
            return _no(f"{_capital(target.name)} isn't connected right now.")
        return {"handled": True, "ok": True, "camera": camera, "screens": reached,
                "speech": f"Okay, the {called} camera is on {target.name}."}

    async def _show(self, body: dict[str, Any], caller: Caller, who: str | None,
                    policy: Any) -> dict[str, Any]:
        intent = INTENTS["show"]
        what = str(body.get("what") or "")
        if what not in VIEWS:
            return _no("I can show the calendar, the weather, the shopping list, the cameras, "
                       "the photos or the morning brief.")
        target = self._screens(body)
        if what == "shopping" and (
                refused := self._refused(body, who, policy, INTENTS["add_to_list"])):
            # The list itself is the lists category's, as adding to it is.
            return refused
        if what == "cameras":
            # Every camera at once is held as one camera is (cameras ticked).
            refused = self._refused(
                body, who, policy, INTENTS["show_camera"], rooms=target.rooms,
                cameras=self._cameras_allowed(who, policy) if policy is not None else True)
        else:
            refused = self._refused(body, who, policy, intent, rooms=target.rooms)
        if refused:
            return refused
        if target.problem:
            return _no(target.problem)
        ctx = self._ctx
        # A room's wall has the calendar (the weather) itself; its TV is left
        # alone (`to_tv` below).
        #: Why each wall that has no such sheet has none (not set up, turned off).
        gaps = {p.id: self._wall_gap(p, what) for p in target.panels} if what in WALL_VIEW else {}
        missing = [gap for gap in gaps.values() if gap]
        shows = (len(missing) < len(target.panels) if target.panels
                 else any(tv_command(tv, what) for tv in target.tvs))
        if what == "shopping" and shows and self._shopping_empty(
                [p for p in target.panels if not gaps.get(p.id)]):
            # Nothing to show: said so, and no screen is woken for an empty sheet.
            return _no("The shopping list is empty.")
        reached: list[str] = []
        able = False
        for panel in target.panels:
            if what in WALL_VIEW:
                able = True
                if gaps.get(panel.id):
                    continue
                # Awake first: a sheet under a resting screen is seen by nobody.
                self._force(panel.id, "awake")
                if ctx.directives.send(panel.id, {"type": "open", "path": WALL_VIEW[what]}):
                    reached.append(panel.id)
            elif what == "photos":
                able = True
                if getattr(panel, "frame", None) is not None or self._force(panel.id, "photos"):
                    reached.append(panel.id)
        to_tv = not (what in WALL_VIEW and target.panels)
        if what in WALL_VIEW and missing and len(missing) == len(target.panels):
            # No wall in the room has it: the room's TV, when it can, shows it.
            to_tv = True
        asleep: list[dict[str, Any]] = []
        #: Each TV's command for this view: its page, else what it has.
        commands = {str(tv["id"]): tv_command(tv, what) for tv in target.tvs} if to_tv else {}
        if any(commands.values()):
            able = True
            awake, asleep = _awake([tv for tv in target.tvs if commands.get(str(tv["id"]))])
            for command, data in _grouped(awake, commands):
                ids = [str(tv["id"]) for tv in awake if _key(commands[str(tv["id"])])
                       == (command, data)]
                sent = await screen_targets.to_tvs(ctx, command, dict(data), ids)
                reached += [f"{screen_targets.TV_SCREEN}{tv}" for tv in sent]
        if not able:
            return _no(f"{_capital(target.name)} can't show {VIEWS[what]}.")
        if not reached:
            if missing and len(missing) == len(target.panels):
                return _no(_gap_speech(what, missing, target.name))
            if asleep:
                return _no(_off_speech(target, asleep))
            return _no(f"{_capital(target.name)} isn't connected right now.")
        ctx.audit.record(
            actor=caller.actor, action="voice.show", target=what,
            detail={"via": caller.via, "key": caller.token.name, "screens": reached},
            request=caller.request, outcome="ok",
        )
        on_tvs_only = all(screen.startswith(screen_targets.TV_SCREEN) for screen in reached)
        mornings = [tv for tv in target.tvs if (commands.get(str(tv["id"])) or ("",))[0]
                    == "show_morning"]
        if what == "calendar" and on_tvs_only and mornings:
            speech = f"Okay, today's calendar is on {target.name}."
        else:
            verb = "are" if what in ("photos", "cameras") else "is"
            speech = f"Okay, {VIEWS[what]} {verb} on {target.name}."
        return {"handled": True, "ok": True, "what": what, "screens": reached, "speech": speech}

    async def _clear(self, body: dict[str, Any], caller: Caller, who: str | None,
                     policy: Any) -> dict[str, Any]:
        """"Take it off the TV", "close that": a TV goes back to its home
        screen; a wall or tablet drops the camera or message over its board
        and closes the sheet that is open on it. With nothing open it stays as
        it is, and the answer is the same calm one."""
        said = str(body.get("screen") or "")
        target = self._screens(body)
        if refused := self._refused(body, who, policy, INTENTS["clear"], rooms=target.rooms):
            return refused
        if target.problem:
            return _no(target.problem)
        ctx = self._ctx
        reached: list[str] = []
        if target.panels:
            from homeframe.automation.screens import ClearBody

            # The automation layer's own action (what `homeframe.display` with
            # `what: clear` runs), in the trail as every other way in.
            try:
                result = await run_action(ctx, "clear_screens", ClearBody(
                    screens=[p.id for p in target.panels]), caller)
                reached += list(result.get("walls", []))
            except ActionError as exc:
                log.info("voice_action_failed", action="clear", reason=exc.message)
            # The open sheet (the calendar somebody asked for, a menu left
            # open). "Close that" with no screen named, said to a wall screen
            # or tablet itself: that screen's sheet only, not every screen's
            # in the room. The page closes what is open and ignores the rest.
            heard = None if said.strip() else self._heard_by(body)
            for panel in [p for p in target.panels if p.id == heard] or target.panels:
                if ctx.directives.send(panel.id, {"type": "close"}) and panel.id not in reached:
                    reached.append(panel.id)
        tvs: list[str] = []
        if target.tvs:
            sent = await screen_targets.to_tvs(
                ctx, TV_CLEAR, {}, [tv["id"] for tv in target.tvs])
            tvs = [f"{screen_targets.TV_SCREEN}{tv}" for tv in sent]
            reached += tvs
        if not reached:
            return _no(f"{_capital(target.name)} isn't connected right now.")
        if tvs:
            ctx.audit.record(
                actor=caller.actor, action="voice.clear", target="tv",
                detail={"via": caller.via, "key": caller.token.name, "screens": tvs},
                request=caller.request, outcome="ok",
            )
        return {"handled": True, "ok": True, "screens": reached,
                "speech": f"Okay, {target.name} is clear."}

    def _heard_by(self, body: dict[str, Any]) -> str | None:
        """The wall screen or tablet that heard it, when the satellite is one."""
        from homeframe.voice.scoped import scoped_voice_of

        try:
            return scoped_voice_of(self._ctx)._panel_for(body)  # noqa: SLF001
        except Exception:  # noqa: BLE001 - a satellite that is no screen
            return None

    def _window(self, panel: Any) -> tuple[dict[str, Any], Any] | None:
        """The window face's config on a screen's board, and the board; None
        when the board can't be read (then nothing is assumed missing)."""
        board_id = getattr(panel, "dashboard_id", None)
        if not board_id:
            return None
        try:
            board = self._ctx.dashboards.get_published(board_id)
        except Exception:  # noqa: BLE001 - a board that can't be read: not known
            return None
        if board is None:
            return None
        config: dict[str, Any] = {}
        for page in board.pages:
            for widget in page.widgets:
                if widget.type == "window":
                    config = {**(widget.config or {}), **config}
        return config, board

    def _has(self, domain: str) -> bool:
        """Does Home Assistant have any `domain.` entity (a screen falls back to
        the first one, frontend pages/window-menu.js)? True when not known."""
        try:
            return bool(self._ctx.registry.search(domains=[domain], limit=1))
        except Exception:  # noqa: BLE001 - no registry: not known
            return True

    def _wall_gap(self, panel: Any, what: str) -> str | None:
        """Why a wall screen or tablet has no sheet for `what` (#241): "off"
        (its board leaves it out of the menu) or "unset" (nothing to show it
        from), as its window face decides (pages/window-menu.js `routes`).
        None: it has one, or its board can't be read."""
        found = self._window(panel)
        if found is None:
            return None
        config, board = found
        if what == "shopping":
            return "off" if "shopping" in (config.get("menu_hide") or []) else None
        if what == "weather":
            chrome = getattr(board, "chrome", None)
            ambient = getattr(board, "ambient", None)
            if (_entity(config.get("weather")) or getattr(chrome, "weather_entity", None)
                    or getattr(ambient, "weather", None) or self._has("weather")):
                return None
            return "unset"
        if what == "calendar":
            ambient = getattr(board, "ambient", None)
            calendars = config.get("calendars") or list(getattr(ambient, "calendars", None) or [])
            return None if calendars or self._has("calendar") else "unset"
        return None

    def _shopping_empty(self, panels: list[Any]) -> bool:
        """Is the list these screens open as their shopping list known to have
        nothing on it? The board's own list, else the shopping list (as
        pages/window-menu.js `shoppingList` picks it). Not known: False."""
        from homeframe.automation.lists import lists_of

        try:
            lists = lists_of(self._ctx)
        except Exception:  # noqa: BLE001 - lists that can't be read: not known
            return False
        wanted: str | None = None
        for panel in panels:
            found = self._window(panel)
            if found is not None and (wanted := _entity(found[0].get("todo"))):
                break
        chosen = None
        for candidate in lists:
            if wanted and candidate["id"] == wanted:
                chosen = candidate
                break
        if chosen is None and not wanted:
            chosen = next((c for c in lists if c["id"] == "todo.shopping_list"
                           or "shopping" in list_keys(c)), lists[0] if lists else None)
        return chosen is not None and chosen.get("open") == 0

    def _force(self, panel_id: str, state: str) -> bool:
        """A screen state through the scheduler (rules/screen.py), as a rule's."""
        screens = getattr(self._ctx, "screens", None)
        if screens is None:
            return False
        try:
            screens.force(panel_id, state, source="voice")
        except Exception:  # noqa: BLE001 - a screen that can't is a screen not reached
            log.exception("voice_action_screen_failed", panel=panel_id, state=state)
            return False
        return True

    async def _add_to_list(self, body: dict[str, Any], caller: Caller, who: str | None,
                           policy: Any) -> dict[str, Any]:
        from homeframe.automation.lists import ItemBody, lists_of

        item = " ".join(str(body.get("item") or "").split()).strip(" .!?,")
        if not item:
            return _no("What should I add?")
        wanted = _LIST_WORD.sub("", clean(body.get("list") or "")).strip() or "shopping"
        if refused := self._refused(body, who, policy, INTENTS["add_to_list"]):
            return refused
        found = None
        for candidate in lists_of(self._ctx):
            if candidate["source"] != "homeframe":
                continue
            ident = str(candidate["id"]).casefold().removeprefix("todo.")
            if wanted in list_keys(candidate) or slug(wanted) == ident:
                found = candidate
                break
        if found is None:
            # Not a Homeframe list: Home Assistant's own to-do intents have it.
            return {"handled": False, "ok": False, "speech": None, "list": wanted}
        try:
            await run_action(self._ctx, "add_list_item",
                             ItemBody(list=found["id"], item=item[:255]), caller)
        except ActionError as exc:
            log.info("voice_action_failed", action="add_to_list", reason=exc.message)
            return _no(NOT_NOW)
        name = _LIST_WORD.sub("", str(found["name"])).strip().casefold()
        return {"handled": True, "ok": True, "list": found["id"], "item": item,
                "speech": f"Added {item} to the {name} list."}

    async def _whats_on(self, body: dict[str, Any], caller: Caller, who: str | None,
                        policy: Any) -> dict[str, Any]:
        from homeframe.brief import assemble
        from homeframe.brief.service import BriefService
        from homeframe.core.errors import ServiceError
        from homeframe.messages.service import messages_of
        from homeframe.models.person import person_id_for
        from homeframe.voice.message import voice_messages_of

        intent = INTENTS["whats_on"]
        ctx = self._ctx
        here = self._here(body)
        speaker, speaker_name = voice_messages_of(ctx)._speaker(body)  # noqa: SLF001
        messages = messages_of(ctx)
        said = re.sub(r"(?:'s|’s)$", "", clean(body.get("who") or "")).strip()
        person: tuple[str, str] | None = None
        room = here
        if said in _ME:
            if speaker is None:
                return _no("I don't know who's asking.")
            # `_speaker` found them among the household already.
            person = (speaker, speaker_name or speaker)
        elif said and said not in ("house", "home", "everyone", "family", "us", "we"):
            try:
                person = messages.find_person(said)
            except ServiceError:
                try:
                    room, _name = messages.find_room(said)
                except ServiceError:
                    return _no(f"I don't know anyone or any room called {said}.")
        if refused := self._refused(body, who, policy, intent, rooms=[room]):
            return refused
        service = BriefService(ctx)
        if person is not None:
            entity_id, name = person
            try:
                record = ctx.people.get(person_id_for(entity_id))
            except Exception:  # noqa: BLE001 - nobody on record shares nothing
                record = None
            try:
                their_room = ctx.where.room_of(entity_id)
            except Exception:  # noqa: BLE001
                their_room = None
            # The screens' own rule for whose day a room may see (brief/assemble.py).
            if not assemble.may_show(
                    entity_id, everywhere=bool(record and record.brief.everywhere),
                    screen_room=here, viewer=speaker,
                    person_room=None if their_room in (None, "away") else their_room):
                return {"handled": True, "ok": False, "why": "private",
                        "speech": f"{name}'s calendar is private."}
            brief = await service.for_person(entity_id)
            events = _events(brief)
            return {"handled": True, "ok": True, "events": events, "who": name,
                    "speech": events_speech(events, name)}
        calendars = self._calendars(room)
        brief = await (service.for_room(room, calendars=calendars) if room
                       else service.for_house(calendars=calendars))
        events = _events(brief)
        return {"handled": True, "ok": True, "events": events, "room": room,
                "speech": events_speech(events, None)}

    def _calendars(self, room: str | None) -> list[str]:
        """The house calendars the room's screens show (every screen's, for a
        room without one of its own)."""
        from homeframe.rules.looking import board_sources

        def of(panels: list[Any]) -> list[str]:
            out: list[str] = []
            for panel in panels:
                try:
                    found, _weather = board_sources(
                        self._ctx.dashboards, getattr(panel, "dashboard_id", None))
                except Exception:  # noqa: BLE001 - a board that can't be read has none
                    found = []
                out += [c for c in found if c not in out]
            return out

        panels = list(self._ctx.panels.list())
        return of([p for p in panels if room and p.room_id == room]) or of(panels)


def list_keys(candidate: dict[str, Any]) -> list[str]:
    """The words a list answers to by voice: its name and its id, as said."""
    name = _LIST_WORD.sub("", str(candidate["name"]).casefold()).strip()
    ident = str(candidate["id"]).casefold().removeprefix("todo.")
    return list(dict.fromkeys([name, ident, ident.replace("_", " ")]))


def voice_facts(ctx: Any) -> dict[str, Any]:
    """What the integration may decide without asking (#241), sent with every
    poll of the screens: the words Homeframe's own lists answer to (`lists`),
    and whether any screen's voice is held to a Kid, Guest or cautious profile
    (`held`). With nothing held, "add milk to the costco list" for a list that
    is not in `lists` is Home Assistant's own, and the integration hands it to
    Home Assistant's to-do intent without the round trip here. With anything
    held, every request is still asked here, where the profiles are."""
    keys: list[str] = []
    for local in ctx.local.config().lists:  # as automation/lists.py `lists_of` names them
        candidate = {"id": local.entity_id, "name": local.name}
        keys += [key for key in list_keys(candidate) if key and key not in keys]
    permissions = getattr(ctx, "permissions", None)
    held = False
    if permissions is not None:
        screens = [f"panel:{panel.id}" for panel in ctx.panels.list()] + [
            f"{screen_targets.TV_SCREEN}{tv['id']}" for tv in screen_targets.tv_rows()]
        try:
            held = any(permissions.voice_policy(key) is not None for key in screens)
        except Exception:  # noqa: BLE001 - unknown: ask here every time
            log.exception("voice_facts_unread")
            held = True
    return {"lists": keys, "held": held}


def _events(brief: dict[str, Any]) -> list[dict[str, Any]]:
    """A brief's events for today, the house's then each person's own."""
    out = [{"title": e["title"], "start": e.get("start"), "all_day": bool(e.get("all_day"))}
           for e in brief.get("events") or []]
    for entry in brief.get("people") or []:
        name = str(((entry.get("person") or {}).get("name")) or "").split(" ")[0]
        for event in entry.get("events") or []:
            out.append({"title": event["title"], "start": event.get("start"),
                        "all_day": bool(event.get("all_day")), **({"who": name} if name else {})})
    return out


def tv_pages(tv: dict[str, Any]) -> set[str]:
    """The pages a TV's app says it has (its hello's `pages`, tv/tv_api.py)."""
    try:
        state = json.loads(tv.get("state") or "{}")
    except (TypeError, ValueError):
        return set()
    pages = state.get("pages") if isinstance(state, dict) else None
    return {str(p) for p in pages} if isinstance(pages, list) else set()


def tv_command(tv: dict[str, Any], what: str) -> tuple[str, dict[str, Any]] | None:
    """(the command, its data) that shows `what` on this TV, or None: it can't."""
    page = TV_PAGE.get(what)
    if page is not None and page[0] in tv_pages(tv):
        return page[1], page[2]
    command = TV_VIEW.get(what)
    return (command, {}) if command else None


Sent = tuple[str, tuple[tuple[str, Any], ...]]


def _key(command: tuple[str, dict[str, Any]]) -> Sent:
    return command[0], tuple(sorted(command[1].items()))


def _grouped(awake: list[dict[str, Any]], commands: dict[str, Any]) -> list[Sent]:
    """The distinct (command, data) the awake TVs are sent, in order: one
    message for every TV that takes the same one."""
    out: list[Sent] = []
    for tv in awake:
        key = _key(commands[str(tv["id"])])
        if key not in out:
            out.append(key)
    return out


def _entity(value: Any) -> str | None:
    """An entity id from a board setting: the id itself, or `{entity: id}`."""
    if isinstance(value, dict):
        value = value.get("entity")
    return value if isinstance(value, str) and value else None


def _awake(tvs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the TVs whose set may be on, the ones known to be off): a set the
    server knows is off (tv/screen_watch.py) would show it to nobody."""
    from homeframe.tv import screen_watch

    on: list[dict[str, Any]] = []
    off: list[dict[str, Any]] = []
    for tv in tvs:
        (off if screen_watch.current.get(str(tv["id"])) is False else on).append(tv)
    return on, off


def _off_speech(target: Target, asleep: list[dict[str, Any]]) -> str:
    if len(asleep) == 1 and not target.panels and len(target.tvs) == 1:
        return f"{_capital(target.name)} is off."
    return "The TV is off." if len(asleep) == 1 else "The TVs are off."


def _gap_speech(what: str, missing: list[str], name: str) -> str:
    """"The weather isn't set up on the kitchen screen." (#241)"""
    view = _capital(VIEWS[what])
    if all(gap == "off" for gap in missing):
        return f"{view} is turned off on {name}."
    return f"{view} isn't set up on {name}."


def _no(speech: str) -> dict[str, Any]:
    return {"handled": True, "ok": False, "speech": speech}


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def voice_actions_of(ctx: Any) -> VoiceActions:
    service = getattr(ctx, "_voice_actions", None)
    if service is None:
        service = VoiceActions(ctx)
        ctx._voice_actions = service  # noqa: SLF001
    return service
