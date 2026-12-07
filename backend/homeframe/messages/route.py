"""Where a message shows, as a pure function of what the house looks like now.

A message is addressed to a person or a room, never to a device: "tell Sam the
package is here". Which glass that means changes as Sam walks about, goes out
or goes to bed, so the answer is worked out again on every tick from a `World`
the service gathers (screens with their page open, TVs online, where everyone
is, which phones are linked to whom) and nothing else. Nothing here reads a
clock, a store or Home Assistant, which is what lets the tests walk Sam through
the house in a few lines.

For a person, by how it is delivered (`deliver`: the message's own choice,
else the person's default, else "auto"; docs/MESSAGES.md, "Where a message
shows"). "auto", in order:

1. the screens and TVs in the room Where is everyone puts them in;
2. else their phone, if an account is linked to them;
3. else, while they are home, every screen in the house, privately ("Message
   for Sam" until somebody taps Show);
4. else nowhere yet: it waits until they are home.

"phone" goes only to their phones (their personal app, a signed-in phone),
never to a room's screens, and waits when they have none. "both" goes to the
screens of the room they are in and their phones at once; when neither can
show it, it falls back to "auto".

Their notification service (push.py) is one of their phones only when their
"Send to the phone" choice lets this message through (`push_allowed`):
"always"; "away", while they are not home; "urgent", for an urgent one. A
message sent to their phone on purpose (its own `deliver` is "phone" or
"both") always may. Held back, it is routed as if they had no notification
service: at home, the room's screens (or every screen, privately) show it.

**Chosen screens** (#127): a message can name the screens it appears on
(`screens`, panel ids and TV ids). They take the place of the room rule: a
room's message shows on the chosen screens of that room; a person's on the
chosen screens, wherever those are, privately by the privacy setting when a
screen is not in the room the person is in. "both" adds their phones; "auto"
goes to their phones only when none of the chosen screens can show it now.

A screen in its night, or in a room that is asleep, is quiet: it gets nothing
that is not urgent, and a message whose only screens are quiet waits for
morning rather than going to a phone instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Literal

AWAY = "away"
# The delivery key of a person's notification service (push.py).
PUSH_PREFIX = "push:"

# Who sees the words of a message to a person on a screen: "away" (the
# default) hides them on a screen outside the person's room, "always" hides
# them everywhere but their phone, "never" shows them everywhere.
Privacy = Literal["away", "always", "never"]
PRIVACY_CHOICES: tuple[str, ...] = ("away", "always", "never")

# How a message to a person is delivered: "auto" (the room they are in, else
# their phone, ...), "phone" (only their phones), "both" (their room and their
# phones at once).
Deliver = Literal["auto", "phone", "both"]
DELIVER_CHOICES: tuple[str, ...] = ("auto", "phone", "both")

# When a message goes to their notification service (People → the person →
# Phone notifications, "Send to the phone"): every time, only while they are
# not home, or only an urgent one. Sent to their phone on purpose, it always may.
PushWhen = Literal["always", "away", "urgent"]
PUSH_WHEN_CHOICES: tuple[str, ...] = ("always", "away", "urgent")


@dataclass(frozen=True)
class Screen:
    """A wall or tablet whose page is open now, or a signed-in phone."""

    key: str  # the directive bus key: a panel id, or a phone's viewer key
    name: str
    room: str | None = None
    quiet: bool = False


@dataclass(frozen=True)
class Tv:
    id: str
    name: str
    room: str | None = None
    quiet: bool = False


@dataclass(frozen=True)
class PersonView:
    entity_id: str
    name: str
    # Where is everyone's answer: a room id, AWAY, or None (not placed).
    room: str | None = None
    # Their `person.*` (or presence entity): True home, False out, None unknown.
    home: bool | None = None
    # The directive keys of the phones signed in to accounts linked to them.
    phones: tuple[str, ...] = ()
    # Their default for a message that does not say (People → the person).
    deliver: Deliver = "auto"
    # Those of `phones` with Homeframe open now.
    online: tuple[str, ...] = ()
    # A notification service of their own (push.py: the Home Assistant app,
    # ntfy): a phone that hears at once, open or not.
    push: bool = False
    # When it may be used ("Send to the phone").
    push_when: PushWhen = "always"

    @property
    def has_phone(self) -> bool:
        return bool(self.phones or self.push)

    @property
    def is_home(self) -> bool:
        """Home by the router's own rule: placed in a room, or their
        `person.*` home and Where is everyone not saying they are away."""
        if self.room == AWAY:
            return False
        return self.room is not None or self.home is True


@dataclass(frozen=True)
class World:
    screens: tuple[Screen, ...] = ()
    tvs: tuple[Tv, ...] = ()
    rooms: dict[str, str] = field(default_factory=dict)
    people: dict[str, PersonView] = field(default_factory=dict)
    privacy: Privacy = "away"


@dataclass(frozen=True)
class Delivery:
    key: str
    name: str
    # "push": their notification service (push.py), not a screen with a key.
    kind: Literal["screen", "phone", "tv", "push"]
    # The words are kept back until somebody taps Show (docs/MESSAGES.md, Privacy).
    masked: bool = False


@dataclass(frozen=True)
class Route:
    deliveries: tuple[Delivery, ...] = ()
    # Where it is, or why it waits, in words for the history.
    reason: str = ""

    @property
    def showing(self) -> bool:
        return bool(self.deliveries)

    def keys(self) -> set[str]:
        return {d.key for d in self.deliveries if d.kind not in ("tv", "push")}

    def delivery(self, key: str) -> Delivery | None:
        return next(
            (d for d in self.deliveries if d.key == key and d.kind not in ("tv", "push")), None
        )

    @property
    def pushed(self) -> bool:
        """Whether it goes to the person's notification service (push.py)."""
        return any(d.kind == "push" for d in self.deliveries)


@dataclass(frozen=True)
class Addressed:
    """What the router needs of a message."""

    to_kind: Literal["person", "room"]
    to: str
    to_name: str
    urgent: bool = False
    # The message's own choice; None is the person's default.
    deliver: Deliver | None = None
    # The screens it appears on (#127): panel ids and TV ids; empty is "where
    # the rules say".
    screens: tuple[str, ...] = ()


def route(message: Addressed, world: World) -> Route:
    if message.screens:
        return _chosen(message, world)
    if message.to_kind == "room":
        return _to_room(message, world)
    return _to_person(message, world)


def _awake(items, urgent: bool):
    return [item for item in items if urgent or not item.quiet]


def _to_room(message: Addressed, world: World) -> Route:
    room_name = world.rooms.get(message.to)
    if room_name is None:
        return Route((), "That room is not in the house any more")
    screens = [s for s in world.screens if s.room == message.to]
    tvs = [t for t in world.tvs if t.room == message.to]
    if not screens and not tvs:
        return Route((), f"Waiting for a screen in {room_name}")
    awake_screens, awake_tvs = _awake(screens, message.urgent), _awake(tvs, message.urgent)
    if not awake_screens and not awake_tvs:
        return Route((), f"Waiting for morning: {room_name} is quiet")
    return Route(
        tuple(Delivery(s.key, s.name, "screen") for s in awake_screens)
        + tuple(Delivery(t.id, t.name, "tv") for t in awake_tvs),
        f"On the screens in {room_name}",
    )


def _mode(message: Addressed, person: PersonView) -> Deliver:
    mode = message.deliver or person.deliver or "auto"
    # A default of "phone" with no phone paired is today's rule, not a message
    # that waits for ever; one sent for the phone on purpose waits for it.
    if mode == "phone" and not person.has_phone and message.deliver is None:
        return "auto"
    return mode


def push_allowed(message: Addressed, person: PersonView) -> bool:
    """Whether this message may go to their notification service."""
    if person.push_when == "always" or message.deliver in ("phone", "both"):
        return True
    if person.push_when == "urgent":
        return message.urgent
    return not person.is_home


def _in_room(message: Addressed, world: World, person: PersonView, name: str) -> Route | None:
    """The screens of the room they are in (rule 1): a Route showing there, a
    Route waiting for morning when that room is quiet, or None (no room, or
    no screen in it)."""
    here = person.room if person.room not in (None, AWAY) else None
    if here is None:
        return None
    room_name = world.rooms.get(here, here)
    screens = [s for s in world.screens if s.room == here]
    tvs = [t for t in world.tvs if t.room == here]
    if not screens and not tvs:
        return None
    awake_screens = _awake(screens, message.urgent)
    awake_tvs = _awake(tvs, message.urgent)
    if not awake_screens and not awake_tvs:
        # Asleep in their room: morning, not their phone on the nightstand.
        return Route((), f"Waiting for morning: {room_name} is quiet")
    masked = world.privacy == "always"
    deliveries = tuple(Delivery(s.key, s.name, "screen", masked) for s in awake_screens)
    # A TV chip cannot be tapped to show its words: a private one stays off TVs.
    if not masked:
        deliveries += tuple(Delivery(t.id, t.name, "tv") for t in awake_tvs)
    if not deliveries:
        return None
    return Route(deliveries, f"On the screens in {room_name}, where {name} is")


def _phones(person: PersonView, name: str) -> tuple[Delivery, ...]:
    """Their phones: theirs, so never masked. Their notification service too."""
    out = tuple(Delivery(key, f"{name}'s phone", "phone") for key in person.phones)
    if person.push:
        out += (Delivery(f"{PUSH_PREFIX}{person.entity_id}", f"{name}'s phone", "push"),)
    return out


def _on_phone(person: PersonView, name: str) -> str:
    if person.online or person.push:
        return f"On {name}'s phone"
    return f"On {name}'s phone, when the app next opens or checks for messages"


def _to_person(message: Addressed, world: World) -> Route:
    person = world.people.get(message.to)
    if person is None:
        return Route((), f"{message.to_name} is not in the house any more")
    name = person.name or message.to_name
    if person.push and not push_allowed(message, person):
        # Not this one: as if they had no notification service.
        person = replace(person, push=False)
    mode = _mode(message, person)

    if mode == "phone":
        if person.has_phone:
            return Route(_phones(person, name), _on_phone(person, name))
        return Route((), f"Waiting for {name}'s phone: no Homeframe app is paired to them")

    if mode == "both":
        room = _in_room(message, world, person, name)
        if person.has_phone:
            if room is not None and room.deliveries:
                return Route(
                    room.deliveries + _phones(person, name), f"{room.reason}, and on {name}'s phone"
                )
            return Route(_phones(person, name), _on_phone(person, name))
        if room is not None:
            return room
        # Neither: today's rule below.

    return _auto(message, world, person, name)


def _auto(message: Addressed, world: World, person: PersonView, name: str) -> Route:
    # 1. The room they are in.
    room = _in_room(message, world, person, name)
    if room is not None:
        return room

    # 2. Their phone: theirs, so never masked.
    if person.has_phone:
        return Route(_phones(person, name), f"On {name}'s phone")

    # 3. Home, but nowhere better: every screen, privately.
    if person.is_home:
        awake = _awake(world.screens, message.urgent)
        if awake:
            masked = world.privacy != "never"
            said = "privately, " if masked else ""
            return Route(
                tuple(Delivery(s.key, s.name, "screen", masked) for s in awake),
                f"On every screen, {said}because no screen is in the room {name} is in",
            )
        if world.screens:
            return Route((), "Waiting for morning: every screen is quiet")
        return Route((), "Waiting for a screen to open")

    # 4. Out, with no phone: until they are home.
    return Route((), f"Waiting until {name} is home")


def _names(names: list[str]) -> str:
    """"Kitchen", "Kitchen and Hall", "Kitchen, Hall and 2 more"."""
    if len(names) <= 2:
        return " and ".join(names)
    if len(names) == 3:
        return f"{names[0]}, {names[1]} and {names[2]}"
    return f"{names[0]}, {names[1]} and {len(names) - 2} more"


def _chosen(message: Addressed, world: World) -> Route:
    """The screens the sender chose (#127), plus their phones for "both"."""
    wanted = set(message.screens)
    person: PersonView | None = None
    name = message.to_name
    if message.to_kind == "person":
        person = world.people.get(message.to)
        if person is None:
            return Route((), f"{message.to_name} is not in the house any more")
        name = person.name or message.to_name
        if person.push and not push_allowed(message, person):
            person = replace(person, push=False)
    elif message.to not in world.rooms:
        return Route((), "That room is not in the house any more")
    screens = [s for s in world.screens if s.key in wanted]
    tvs = [t for t in world.tvs if t.id in wanted]
    if message.to_kind == "room":
        # A room's message stays in its room, whatever was chosen once.
        screens = [s for s in screens if s.room == message.to]
        tvs = [t for t in tvs if t.room == message.to]
    awake_screens, awake_tvs = _awake(screens, message.urgent), _awake(tvs, message.urgent)

    def masked(room: str | None) -> bool:
        if person is None or world.privacy == "never":
            return False
        here = person.room if person.room not in (None, AWAY) else None
        return world.privacy == "always" or room is None or room != here

    deliveries = tuple(Delivery(s.key, s.name, "screen", masked(s.room)) for s in awake_screens)
    # A TV chip cannot be tapped to show its words: a private one stays off TVs.
    deliveries += tuple(Delivery(t.id, t.name, "tv") for t in awake_tvs if not masked(t.room))
    mode = _mode(message, person) if person is not None else "auto"
    phones = _phones(person, name) if person is not None and person.has_phone else ()
    if deliveries:
        where = f"On {_names([d.name for d in deliveries])}"
        if mode == "both" and phones:
            return Route(deliveries + phones, f"{where}, and on {name}'s phone")
        return Route(deliveries, where)
    if phones and mode in ("auto", "both"):
        return Route(phones, _on_phone(person, name))  # type: ignore[arg-type]
    if screens or tvs:
        return Route((), "Waiting for morning: the chosen screens are quiet")
    return Route((), "Waiting for the chosen screens to open")
