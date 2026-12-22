"""Scoped voice on Kid and Guest tablets (#68, docs/PERMISSIONS.md "Voice").

Home Assistant's Assist acts as Home Assistant's own user, past every check
Homeframe makes. So a Kid or Guest tablet's voice does not go straight to the
house's assistant: the Homeframe integration in Home Assistant keeps an Assist
pipeline of its own, "Homeframe scoped voice", whose conversation agent is the
integration's scoped agent, and points those tablets' satellites at it
(custom_components/homeframe/scoped_voice.py). The agent recognizes the request
with Home Assistant's own sentence matcher, asks Homeframe here whether this
screen may (`check`), and only then hands it to Home Assistant's built-in agent.

This module is Homeframe's half:

- `scopes()`: which tablets need the scoped assistant, and as which profile.
  The integration reads it on each `report`.
- `report(body)`: what the integration did. A Kid or Guest tablet's wake word
  is on only while the integration says that tablet's satellite runs through
  the scoped pipeline; until then (no integration, an older one, a pipeline
  someone changed in Home Assistant) the tablet's voice stays off, with the
  reason in the admin. A change asks the tablet to read its config at once.
- `check(body)`: the decision (permissions/voice.py), with each refusal in the
  audit trail.
- `queue_song(body)`: "add <song> to the queue", one song to the end of the
  room's queue, held to the screen's music level like the music sheet (#67).
- Speaker identity: with the Kid profile's "a grown-up's voice" option and the
  house's voice ID entity set, a known adult's voice on a Kid screen gets the
  house's full assistant for that request.
- Unknown voices (#126): an Adult tablet can hold a voice the house's voice ID
  does not recognize to a cautious profile (`resolve`); it is routed through
  the scoped pipeline like a Kid or Guest tablet, and fails closed the same
  way until the integration says it is.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.permissions.policy import Refusal
from homeframe.permissions.voice import VoicePolicy, VoiceVerdict, check_voice, refusal_speech

log = get_logger(__name__)

#: A voice ID's word on who spoke counts for this many seconds.
SPEAKER_FRESH_S = 45.0
#: The audit trail's `what` for a refused voice request.
VOICE_WHAT = "voice"
#: How a spoken request is cut for the trail.
MAX_TEXT = 160


def _now() -> datetime:
    return datetime.now().astimezone()


class ScopedVoice:
    def __init__(self, ctx: Any, *, clock: Any = time.time) -> None:
        self._ctx = ctx
        self._clock = clock
        self._lock = threading.Lock()
        #: panel id -> what the integration last said about its satellite.
        self._routed: dict[str, dict[str, Any]] = {}
        #: The integration's last report as a whole (agent, pipeline, problem).
        self._integration: dict[str, Any] | None = None

    # --- which tablets ----------------------------------------------------

    def _permissions(self) -> Any:
        return getattr(self._ctx, "permissions", None)

    def _tablets(self) -> list[Any]:
        try:
            # The Homeframe app's satellites: an Android tablet's, and an
            # iPhone's or iPad's (ios-app/ Voice/), the same ESPHome device.
            return [p for p in self._ctx.panels.list() if p.platform in ("android", "ios")]
        except Exception:  # noqa: BLE001 - no panels store: no tablets
            return []

    def policy(self, panel_id: str) -> VoicePolicy | None:
        """The screen's voice policy: None for a screen whose voice is the house's
        own (Adult, Admin, Simple)."""
        permissions = self._permissions()
        if permissions is None:
            return None
        return permissions.voice_policy(f"panel:{panel_id}")

    def routed(self, panel_id: str) -> bool:
        with self._lock:
            return bool((self._routed.get(panel_id) or {}).get("routed"))

    def state(self, panel_id: str) -> dict[str, Any]:
        """How this tablet's voice works now: `mode` full (the house's own
        assistant), scoped (Kid or Guest, through the scoped agent) or off;
        `profile`; and, when off, `why`: profile_off, ended or routing."""
        policy = self.policy(panel_id)
        if policy is None:
            return {"mode": "full", "profile": None, "why": None}
        out = {"profile": policy.profile, "unknown": policy.unknown}
        if policy.ended:
            return {"mode": "off", **out, "why": "ended"}
        if not policy.enabled:
            return {"mode": "off", **out, "why": "profile_off"}
        if not self.routed(panel_id):
            return {"mode": "off", **out, "why": "routing"}
        return {"mode": "scoped", **out, "why": None}

    def scopes(self) -> list[dict[str, Any]]:
        """Every tablet and whether its satellite must run through the scoped
        pipeline (`scope`: kid or guest; None: the house's own)."""
        from homeframe.panels.android import voice_device_name

        out = []
        for panel in self._tablets():
            policy = self.policy(panel.id)
            scope = policy.profile if policy is not None and policy.enabled and not policy.ended \
                else None
            out.append({"panel": panel.id, "name": panel.name, "room": panel.room_id,
                        "esphome": voice_device_name(panel), "scope": scope})
        return out

    def integration(self) -> dict[str, Any]:
        """The integration's routing as the admin sees it."""
        with self._lock:
            last = dict(self._integration or {})
            routed = {k: dict(v) for k, v in self._routed.items()}
        return {
            "reported": bool(last),
            "at": last.get("at"),
            "agent": last.get("agent"),
            "pipeline": last.get("pipeline"),
            "problem": last.get("problem"),
            "screens": routed,
        }

    # --- the integration's report ---------------------------------------------

    def report(self, body: dict[str, Any]) -> dict[str, Any]:
        """Take the integration's word on each tablet's satellite; a tablet whose
        voice changes is asked to read its config again. Answers the scopes."""
        before = {panel.id: self.state(panel.id)["mode"] for panel in self._tablets()}
        screens = body.get("screens") if isinstance(body.get("screens"), dict) else {}
        problem = str(body.get("problem") or "")[:300] or None
        ready = bool(body.get("ready")) and problem is None
        with self._lock:
            self._routed = {
                str(panel_id): {
                    "routed": ready and bool((info or {}).get("routed")),
                    "satellite": str((info or {}).get("satellite") or "") or None,
                    "select": str((info or {}).get("select") or "") or None,
                    "problem": str((info or {}).get("problem") or "")[:200] or None,
                }
                for panel_id, info in screens.items()
                if isinstance(info, dict)
            }
            self._integration = {
                "at": _now().isoformat(timespec="seconds"),
                "agent": str(body.get("agent") or "") or None,
                "pipeline": str(body.get("pipeline") or "") or None,
                "problem": problem,
            }
        self.refresh(before)
        return {"screens": self.scopes()}

    def refresh(self, before: dict[str, str]) -> None:
        """Ask each tablet whose voice mode changed since `before` to read its config."""
        directives = getattr(self._ctx, "directives", None)
        for panel in self._tablets():
            if before.get(panel.id) != self.state(panel.id)["mode"] and directives is not None:
                directives.send(panel.id, {"type": "agent_config"})

    # --- the check -------------------------------------------------------------

    def _panel_for(self, body: dict[str, Any]) -> str | None:
        from homeframe.panels.android import voice_device_name

        tablets = self._tablets()
        wanted = str(body.get("panel") or "").strip()
        if wanted and any(p.id == wanted for p in tablets):
            return wanted
        name = str(body.get("esphome") or "").strip().lower()
        if name:
            for panel in tablets:
                if voice_device_name(panel) == name:
                    return panel.id
        return None

    def _room_policy(self, body: dict[str, Any]) -> tuple[str, VoicePolicy] | None:
        """A satellite that is no Homeframe tablet: the strictest Kid or Guest
        screen in its room, if any."""
        from homeframe.overseerr.requesting import room_screens, satellite_room

        room = None
        for key in ("satellite", "device"):
            room = room or satellite_room(self._ctx, str(body.get(key) or "") or None)
        if room is None:
            return None
        permissions = self._permissions()
        for key in room_screens(self._ctx, room):
            policy = permissions.voice_policy(key) if permissions is not None else None
            if policy is not None:
                return key, policy
        return None

    def screen_policy(self, body: dict[str, Any]) -> tuple[str | None, VoicePolicy | None]:
        """The Kid or Guest policy a request from the house's own pipeline is
        held to (a voice message, #70): the tablet's own, else the strictest Kid
        or Guest screen in the satellite's room; (None, None) for the house's
        own voice. Unlike `check`, a satellite Homeframe can't place is not held
        to the Guest defaults: it was not routed through the scoped pipeline."""
        panel_id = self._panel_for(body)
        if panel_id is not None:
            policy = self.policy(panel_id)
            return (f"panel:{panel_id}", policy) if policy is not None else (None, None)
        found = self._room_policy(body)
        return found if found is not None else (None, None)

    def adult_speaker(self, policy: VoicePolicy, body: dict[str, Any]) -> str | None:
        return self._adult_speaker(policy, body)

    def resolve(self, policy: VoicePolicy,
                body: dict[str, Any]) -> tuple[VoicePolicy | None, str | None]:
        """The policy this request is held to, given who is speaking: (None,
        speaker) for the house's full assistant.

        - A Kid screen: a known grown-up's voice gets full access when the
          Kid profile allows it; anyone else is the screen's Kid.
        - An Adult screen holding unknown voices to a cautious profile
          (#126): a known Adult or Admin gets full access; a known Kid or
          Guest person is held to their own profile, in this room and their
          own rooms; a voice the house does not recognize (or one the voice
          ID can't tell, or a household kid with no profile of their own)
          gets the cautious profile.
        """
        if not policy.unknown:
            speaker = self._adult_speaker(policy, body)
            return (None, speaker) if speaker is not None else (policy, None)
        permissions = self._permissions()
        if permissions is None or policy.ended:
            return policy, None
        candidates = [str(body["person"])] if body.get("person") else []
        heard = self._voice_id(permissions.get().voice_speaker_entity, policy.room)
        if heard:
            candidates.append(heard)
        for candidate in candidates:
            record = _person_record(self._ctx, candidate)
            if record is None:
                continue
            if _is_adult(self._ctx, candidate):
                return None, candidate
            if getattr(record, "kid", False) and \
                    permissions.person_assignment(record.id).profile not in ("kid", "guest"):
                # A household kid with no profile of their own: cautious.
                return policy, None
            mine = permissions.person_voice_policy(record.id, policy.room)
            if mine is None:
                # Simple: the house's own voice, as on a Simple screen.
                return None, candidate
            return mine, None
        return policy, None

    def known_adult(self, body: dict[str, Any]) -> Any:
        """The household person record of a grown-up recognized as speaking
        (#239, grants by voice), by the rules a grown-up's voice on a Kid
        tablet goes by: the Home Assistant user of the conversation
        (`person`), and the house's voice ID heard just now, each a household
        person (not a kid) with the Adult or Admin profile. Stricter than
        that: when either one names somebody the house knows who is not a
        grown-up, nobody is. None: nobody recognized."""
        candidates = [str(body["person"])] if body.get("person") else []
        heard = self.heard_speaker(body)
        if heard:
            candidates.append(heard)
        known = [(c, _person_record(self._ctx, c)) for c in candidates]
        known = [(c, record) for c, record in known if record is not None]
        if not known or not all(_is_adult(self._ctx, c) for c, _record in known):
            return None
        return known[0][1]

    def heard_speaker(self, body: dict[str, Any] | None = None) -> str | None:
        """Who the house's voice ID heard just now, if it is set up; with the
        request (`body`), only a voice heard in the room that asked."""
        permissions = self._permissions()
        if permissions is None:
            return None
        try:
            room = self._asking_room(body) if body is not None else None
            return self._voice_id(permissions.get().voice_speaker_entity, room)
        except Exception:  # noqa: BLE001 - no voice ID is nobody known
            return None

    def write_down(self, caller: str, verdict: VoiceVerdict, intent: str, text: str) -> None:
        self._write_down(caller, verdict, intent, text)

    def check(self, body: dict[str, Any]) -> dict[str, Any]:
        """May this satellite's voice do this? `{allow, scoped, profile, speech,
        category, why}`; `scoped` false is the house's own assistant."""
        intent = str(body.get("intent") or "").strip()
        targets = [str(t) for t in (body.get("targets") or []) if isinstance(t, str)][:64]
        text = str(body.get("text") or "")[:MAX_TEXT]
        panel_id = self._panel_for(body)
        caller: str
        policy: VoicePolicy | None
        if panel_id is not None:
            caller, policy = f"panel:{panel_id}", self.policy(panel_id)
        else:
            found = self._room_policy(body)
            if found is not None:
                caller, policy = found
            else:
                # Nothing Homeframe knows routed through the scoped pipeline:
                # it was pointed there on purpose, so the strictest default.
                caller = f"satellite:{body.get('satellite') or body.get('device') or 'unknown'}"
                permissions = self._permissions()
                policy = permissions.default_voice_policy("guest") if permissions else None
        if policy is None:
            return {"allow": True, "scoped": False, "profile": None}
        screen_profile = policy.profile
        policy, speaker = self.resolve(policy, body)
        if policy is None:
            log.info("scoped_voice_adult_speaker", caller=caller, speaker=speaker, intent=intent)
            return {"allow": True, "scoped": False, "profile": screen_profile, "speaker": speaker}
        permissions = self._permissions()
        facts = permissions.facts if permissions is not None else (lambda _ref: None)
        verdict = check_voice(policy, intent, targets, facts=facts, now=_now())
        if not verdict.allow:
            self._write_down(caller, verdict, intent, text)
        return {
            "allow": verdict.allow,
            "scoped": True,
            "profile": verdict.profile,
            "category": verdict.category,
            "why": verdict.why,
            "speech": verdict.speech,
        }

    def _write_down(self, caller: str, verdict: VoiceVerdict, intent: str, text: str) -> None:
        permissions = self._permissions()
        if permissions is None:
            return
        reason = "ask_adult" if verdict.profile == "kid" else "not_here"
        refusal = Refusal(profile=verdict.profile, reason=reason, why=verdict.why or "intent")
        targets = [verdict.target] if verdict.target else list(verdict.targets[:7])
        permissions.write_down(caller, refusal, VOICE_WHAT, targets or [intent or "?"],
                               extra={"intent": intent, "text": text,
                                      "category": verdict.category})

    # --- who is speaking ---------------------------------------------------------

    def _adult_speaker(self, policy: VoicePolicy, body: dict[str, Any]) -> str | None:
        """A known grown-up speaking on a Kid screen, when the Kid profile allows
        it and the house has voice ID (or Home Assistant knows the user)."""
        permissions = self._permissions()
        if policy.profile != "kid" or permissions is None or policy.ended:
            return None
        config = permissions.get()
        if not config.voice("kid").adult_voice:
            return None
        candidates = []
        if body.get("person"):
            candidates.append(str(body["person"]))
        heard = self._voice_id(config.voice_speaker_entity, policy.room)
        if heard:
            candidates.append(heard)
        for candidate in candidates:
            if _is_adult(self._ctx, candidate):
                return candidate
        return None

    def _asking_room(self, body: dict[str, Any]) -> str | None:
        try:
            return self._room_of(str(body.get("panel") or "") or None, body)
        except Exception:  # noqa: BLE001 - an unplaced request
            return None

    def _voice_id(self, entity_id: str, room: str | None = None) -> str | None:
        """Who the house's voice ID heard last, if it was just now.

        The value is `name@epoch`, optionally `@score@room` after it (#240):
        when both the voice's room and the asking `room` are known and differ,
        it was somebody else's command in another room, so nobody is known.
        The score is the voice ID's own; it decides who before writing a name."""
        if not entity_id:
            return None
        states = getattr(self._ctx, "states", None)
        state = states.get(entity_id) if states is not None else None
        if not state:
            return None
        value = str(state.get("state") or "").strip()
        if not value or value in ("unknown", "unavailable"):
            return None
        parts = value.split("@")
        name = parts[0]
        epoch = parts[1] if len(parts) > 1 else ""
        heard_in = parts[3].strip() if len(parts) > 3 else ""
        if room and heard_in and heard_in != room:
            return None
        now = self._clock()
        if epoch:
            try:
                at = float(epoch)
            except ValueError:
                return None
        else:
            changed = state.get("last_changed") or state.get("last_updated")
            try:
                at = datetime.fromisoformat(str(changed)).timestamp()
            except (TypeError, ValueError):
                return None
        if not name or abs(now - at) > SPEAKER_FRESH_S:
            return None
        return name

    # --- music --------------------------------------------------------------------

    async def queue_song(self, body: dict[str, Any]) -> dict[str, Any]:
        """One song, by name, to the end of the queue playing in the screen's room."""
        song = str(body.get("song") or "").strip()[:200]
        panel_id = self._panel_for(body)
        if not song:
            return {"ok": False, "speech": "Which song?"}
        permissions = self._permissions()
        caller = f"panel:{panel_id}" if panel_id else None
        policy = self.policy(panel_id) if panel_id else None
        if policy is not None:
            policy, _known = self.resolve(policy, body)
        if policy is not None:
            verdict = check_voice(policy, "HomeframeQueueSong", [],
                                  facts=permissions.facts, now=_now())
            if not verdict.allow:
                self._write_down(caller or "satellite", verdict, "HomeframeQueueSong", song)
                return {"ok": False, "speech": verdict.speech}
        access = (permissions.music_access(caller) if permissions is not None and caller
                  else {"level": "full", "play_next": False, "limit": 3, "who": "A guest"})
        if access["level"] == "none":
            return {"ok": False, "speech": refusal_speech(policy.profile if policy else "guest")}
        room = self._room_of(panel_id, body)
        return await _add_song(self._ctx, room, song, access)

    def _room_of(self, panel_id: str | None, body: dict[str, Any]) -> str | None:
        if panel_id:
            panel = self._ctx.panels.get(panel_id)
            if panel is not None and panel.room_id:
                return panel.room_id
        from homeframe.overseerr.requesting import satellite_room

        return satellite_room(self._ctx, str(body.get("satellite") or body.get("device") or ""))


async def _add_song(ctx: Any, room: str | None, song: str, access: dict[str, Any]) -> dict:
    from homeframe.music.client import MusicError
    from homeframe.music.guest import GuestRefused
    from homeframe.music.mode_link import music_mode_of

    if room is None:
        return {"ok": False, "speech": "I don't know which room this is."}
    try:
        player = next((r.player_id for r in music_mode_of(ctx).rooms() if r.id == room), None)
        if player is None:
            return {"ok": False, "speech": "There's no music in this room."}
        players = await ctx.music.command("players/all") or []
        found = next((p for p in players
                      if isinstance(p, dict) and p.get("player_id") == player), None)
        state = (found or {}).get("playback_state") or (found or {}).get("state")
        if state not in ("playing", "paused"):
            return {"ok": False, "speech": "Nothing is playing here. Start the music first."}
        results = await ctx.music.search(song, limit=1, kinds=["tracks"])
        tracks = (results.get("results") or {}).get("tracks") or []
        if not tracks:
            return {"ok": False, "speech": f"I couldn't find {song}."}
        track = tracks[0]
        uri = str(track.get("uri") or "")
        said = str(track.get("name") or song)
        if track.get("artist"):
            said = f"{said} by {track['artist']}"
        if access.get("level") == "queue":
            added = await music_mode_of(ctx).guests.add(
                ctx.music, player, uri, "add", str(access.get("who") or "A guest"),
                int(access.get("limit") or 3),
                lambda: ctx.music.play(uri, player, enqueue="add", radio_mode=False))
            line = f" It's {added['in_line']}." if added.get("in_line") else ""
            return {"ok": True, "speech": f"Added {said}.{line}"}
        await ctx.music.play(uri, player, enqueue="add", radio_mode=False)
        return {"ok": True, "speech": f"Added {said} to the queue."}
    except GuestRefused as exc:
        return {"ok": False, "speech": str(exc)}
    except MusicError:
        log.warning("scoped_voice_queue_failed", room=room)
        return {"ok": False, "speech": "I couldn't reach the music right now."}


def _person_record(ctx: Any, who: str) -> Any:
    """The household person `who` names (an id, `person.*`, or a name), or None."""
    from homeframe.overseerr.requesting import person_key

    key = person_key(who)
    people = getattr(ctx, "people", None)
    if key is None or people is None:
        return None
    try:
        record = people.get(key)
        if record is None:
            wanted = who.strip().casefold()
            record = next((p for p in people.list()
                           if wanted in (p.display_name.casefold(), p.id,
                                         (p.entity_id or "").casefold())), None)
    except Exception:  # noqa: BLE001 - nobody known is nobody
        return None
    return record


def _is_adult(ctx: Any, who: str) -> bool:
    """A household person (not a kid) whose profile is Adult or Admin."""
    record = _person_record(ctx, who)
    if record is None or getattr(record, "kid", False):
        return False
    permissions = getattr(ctx, "permissions", None)
    if permissions is None:
        return False
    assignment = permissions.person_assignment(record.id)
    return assignment.profile in ("adult", "admin")


def scoped_voice_of(ctx: Any) -> ScopedVoice:
    """The server's one ScopedVoice, made on first use."""
    service = getattr(ctx, "_scoped_voice", None)
    if service is None:
        service = ScopedVoice(ctx)
        ctx._scoped_voice = service  # noqa: SLF001
    return service
