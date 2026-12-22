"""Messages by voice (#70, docs/MESSAGES.md "By voice"): "tell Sam dinner's ready".

A sentence heard by a voice satellite becomes a message for a person (or a
room, or everyone at home), sent through the same messages service as the
admin's and Home Assistant's (messages/service.py): the screen in their room,
their phone, quiet hours, private by default. It reaches here three ways, all
`POST /api/integration/v1/voice/message`:

- the Homeframe integration's intent, `HomeframeSendMessage`, from the
  sentences it ships (`custom_components/homeframe/sentences/en/`), with the
  words as said;
- the scoped agent on a Kid or Guest tablet, which hears "tell ..." itself so
  no sentence file is needed there;
- `homeframe.notify_person` with `satellite`, `sender` or `dry_run`, already
  taken apart (a house's own voice assistant that parses for itself).

`parse` is pure: the sentence and the household's names in, who and what out.
`VoiceMessages.send` holds it to the screen's profile (a Kid or Guest tablet,
or a satellite in a room with one, may message the household only when the
profile's "messages" category is ticked; never a room), notes who sent it (the
speaker when known, else the room), and answers a short sentence to speak.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from homeframe.core.errors import ServiceError
from homeframe.core.logging import get_logger
from homeframe.voice.message_words import (
    EVERYONE,
    INTENT,
    TEXT_MAX,
    Heard,
    NotHeard,
    end_sentence,
    first_capital,
    parse,
)

log = get_logger(__name__)




def _done(heard: Heard, names: list[str], waiting: bool) -> str:
    """The spoken answer: short, and says where it went when that was asked."""
    who = names[0] if len(names) == 1 and heard.kind != "everyone" else heard.name
    if heard.deliver == "phone":
        whose = "everyone's phones" if heard.kind == "everyone" else f"{who}'s phone"
        return f"Okay, I'll send it to {whose}."
    doing = {"remind": "remind", "ask": "ask"}.get(heard.verb, "tell")
    line = f"Okay, I'll {doing} {who}"
    if heard.deliver == "both":
        line += ", on their phone too" if heard.kind == "person" else ", on their phones too"
    elif waiting and heard.kind == "person":
        line += " when they're home"
    return line + "."


class VoiceMessages:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx

    def _service(self) -> Any:
        from homeframe.messages.service import messages_of

        return messages_of(self._ctx)

    def _speaker(self, body: dict[str, Any]) -> tuple[str | None, str | None]:
        """Who spoke, as (`person.*` or None, name): Home Assistant's user, else
        the house's voice ID."""
        from homeframe.voice.scoped import scoped_voice_of

        service = self._service()
        heard_by_voice_id = scoped_voice_of(self._ctx).heard_speaker(body)
        for said in (str(body.get("person") or "").strip(), heard_by_voice_id):
            if not said:
                continue
            try:
                entity_id, name = service.find_person(said)
                return entity_id, name
            except ServiceError:
                continue
        return None, None

    def _room(self, body: dict[str, Any]) -> str | None:
        """The room it was said in: the tablet's, else the satellite's, else
        the one named (`area`)."""
        from homeframe.overseerr.requesting import satellite_room
        from homeframe.voice.scoped import scoped_voice_of

        panel_id = scoped_voice_of(self._ctx)._panel_for(body)  # noqa: SLF001
        if panel_id:
            panel = self._ctx.panels.get(panel_id)
            if panel is not None and panel.room_id:
                return str(panel.room_id)
        for key in ("satellite", "device"):
            room = satellite_room(self._ctx, str(body.get(key) or "") or None)
            if room:
                return room
        return str(body.get("area") or "").strip() or None

    def _sender(self, body: dict[str, Any], speaker_name: str | None) -> str:
        if str(body.get("sender") or "").strip():
            return str(body["sender"]).strip()[:128]
        if speaker_name:
            return speaker_name
        room = self._room(body)
        if room:
            name = self._service().rooms().get(room)
            if name:
                return str(name)
        return "Voice"

    def heard(self, body: dict[str, Any]) -> Heard | NotHeard | None:
        """The message in `body`: its words (`text`), or already taken apart
        (`person` or `room` or `everyone`, `message`, `deliver`)."""
        service = self._service()
        if str(body.get("text") or "").strip():
            return parse(str(body["text"]), service.people(), service.rooms())
        message = end_sentence(first_capital(str(body.get("message") or "")))[:TEXT_MAX]
        deliver = body.get("deliver") or None
        to = str(body.get("to") or "").strip()
        if body.get("everyone") or to.casefold() in ("everyone", "everybody"):
            heard = Heard("everyone", EVERYONE, "everyone", message, deliver)
        elif to:
            try:
                entity_id, name = service.find_person(to)
            except ServiceError:
                try:
                    room_id, room_name = service.find_room(to.removeprefix("the "))
                except ServiceError:
                    return NotHeard(f"I don't know anyone called {to}.")
                heard = Heard("room", room_id, f"the {room_name.lower()}", message, deliver)
            else:
                heard = Heard("person", entity_id, name, message, deliver)
        else:
            return NotHeard("Who is the message for?")
        if not message:
            return NotHeard(f"What should I tell {heard.name}?")
        return heard

    async def send(self, body: dict[str, Any]) -> dict[str, Any]:
        """Take the message apart, hold it to the screen's profile, send it (or,
        with `dry_run`, only say what would be sent). Answers `handled` (false:
        not a message, leave the sentence to the assistant), `ok`, `speech`, and
        what was sent: `to` (names), `ids`, `message`, `deliver`, `sender`."""
        from homeframe.permissions.voice import check_voice, refusal_speech
        from homeframe.voice.scoped import _now, scoped_voice_of

        dry_run = bool(body.get("dry_run"))
        heard = self.heard(body)
        if heard is None:
            return {"handled": False, "ok": False, "speech": None}
        if isinstance(heard, NotHeard):
            return {"handled": True, "ok": False, "speech": heard.speech}
        scoped = scoped_voice_of(self._ctx)
        caller, policy = scoped.screen_policy(body)
        speaker, speaker_name = self._speaker(body)
        if policy is not None:
            # Who is speaking (#126): a known grown-up's voice is the house's.
            policy, _known = scoped.resolve(policy, body)
        if policy is not None:
            permissions = getattr(self._ctx, "permissions", None)
            facts = permissions.facts if permissions is not None else (lambda _ref: None)
            verdict = check_voice(policy, INTENT, [], facts=facts, now=_now())
            if verdict.allow and heard.kind == "room":
                # The household only: a room's screens are anybody's.
                verdict = replace(verdict, allow=False, why="room",
                                  speech=refusal_speech(policy.profile))
            if not verdict.allow:
                if not dry_run:
                    scoped.write_down(caller or "satellite", verdict, INTENT,
                                      str(body.get("text") or heard.text))
                return {"handled": True, "ok": False, "speech": verdict.speech,
                        "why": verdict.why, "profile": verdict.profile}
        sender = self._sender(body, speaker_name)
        service = self._service()
        if heard.kind == "everyone":
            targets = self._everyone(heard, speaker)
            if not targets:
                return {"handled": True, "ok": False,
                        "speech": "There's nobody else home to tell."}
        else:
            targets = [(heard.kind, heard.to, heard.name)]
        sent: list[Any] = []
        names: list[str] = []
        refused: list[str] = []
        for kind, to, name in targets:
            try:
                message = service.send(
                    text=heard.text, person=to if kind == "person" else None,
                    room=to if kind == "room" else None, sender=sender,
                    deliver=heard.deliver if kind == "person" else None, dry_run=dry_run,
                    urgent=bool(body.get("urgent")), hours=body.get("hours"),
                    silent=bool(body.get("silent")),
                )
            except ServiceError as exc:
                # "Everyone on their phones": the ones with a phone still get it.
                refused.append(exc.detail)
                continue
            sent.append(message)
            names.append(name)
        if not sent:
            return {"handled": True, "ok": False, "speech": _short(refused[0])}
        if refused:
            log.info("voice_message_partly_sent", sent=len(sent), refused=len(refused))
        waiting = all(m.status == "waiting" and m.reason.startswith("Waiting until")
                      for m in sent)
        log.info("voice_message", to_kind=heard.kind, count=len(sent), dry_run=dry_run,
                 deliver=heard.deliver or "default", scoped=policy is not None)
        return {
            "handled": True,
            "ok": True,
            "dry_run": dry_run,
            "speech": _done(heard, names, waiting),
            "to": names,
            "ids": [] if dry_run else [m.id for m in sent],
            "message": heard.text,
            "deliver": heard.deliver,
            "sender": sender,
        }

    def _everyone(self, heard: Heard, speaker: str | None) -> list[tuple[str, str, str]]:
        """Everyone at home but the speaker; with "on their phones", everyone
        but the speaker, home or not."""
        from homeframe.messages import world

        out = []
        for entity_id, name in self._service().people():
            if entity_id == speaker:
                continue
            home = world._home(self._ctx, entity_id)  # noqa: SLF001
            if heard.deliver != "phone" and home is False:
                continue
            out.append(("person", entity_id, name))
        return out


def _short(detail: str) -> str:
    """A refusal's first sentence, for speaking ("Sam has no phone with Homeframe.")."""
    first = re.split(r"(?<=[.!?])\s", str(detail or "").strip(), maxsplit=1)[0]
    return first or "I couldn't send that."


def voice_messages_of(ctx: Any) -> VoiceMessages:
    service = getattr(ctx, "_voice_messages", None)
    if service is None:
        service = VoiceMessages(ctx)
        ctx._voice_messages = service  # noqa: SLF001
    return service
