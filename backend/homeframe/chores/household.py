"""Who chores can be for, and who can approve a spend.

The household is People's (api/people.py): Home Assistant's `person.*`
entities, decorated with what is stored here — plus kid profiles, which are
People records with no entity at all. A child rarely has a phone, so rarely a
`person.*` entity worth the name; on a wall they are picked by their face.

An adult is a signed-in account that is either the admin, or a phone linked
to a person who is not marked as a kid. A phone nobody linked is not an adult
here: the server cannot tell whose it is, and "whoever holds the phone" is
not an approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeframe.models.person import Person, person_id_for

LOCAL_PREFIX = "local_"


@dataclass(frozen=True)
class Member:
    id: str
    name: str
    entity_id: str
    kid: bool = False
    photo_url: str | None = None
    crop: dict[str, Any] = field(default_factory=dict)
    # Their colour (#rrggbb, People): the ring round their face on the chart.
    colour: str | None = None

    @property
    def slug(self) -> str:
        """The `<person>` in `sensor.homeframe_<person>_points`: the entity's
        own name (`person.alex` → `alex`), or a kid profile's."""
        if self.entity_id.startswith("person."):
            return self.entity_id.split(".", 1)[1]
        return self.id.removeprefix(LOCAL_PREFIX)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "kid": self.kid,
                "photo_url": self.photo_url, "crop": self.crop, "local": not self.entity_id,
                "colour": self.colour}


def _member(person: Person, name: str, entity_id: str) -> Member:
    return Member(
        id=person.id,
        name=person.display_name or name,
        entity_id=entity_id,
        kid=person.kid,
        photo_url=(
            f"/api/people/{person.id}/photo?v={person.photo.revision}" if person.photo else None
        ),
        crop=person.crop.model_dump(),
        colour=person.colour,
    )


def household(ctx) -> list[Member]:
    """Everyone a chore can be for: HA's people, then the kid profiles."""
    found: list[tuple[str, str]] = []
    for entity_id, info in ctx.registry.snapshot.entities.items():
        if info.domain == "person" and not info.disabled:
            found.append((entity_id, info.name or entity_id.split(".", 1)[-1]))
    if not found:
        # The registry needs a synced connection; the state store has the
        # household sooner (the same fallback People uses).
        for entity_id, state in ctx.states.get_many(
            [e for e in ctx.states.subscribed_entities if e.startswith("person.")]
        ).items():
            found.append(
                (entity_id, (state.get("attributes") or {}).get("friendly_name") or entity_id)
            )

    members = []
    for entity_id, name in found:
        person_id = person_id_for(entity_id)
        person = ctx.people.get(person_id) or Person(id=person_id, entity_id=entity_id)
        members.append(_member(person, name, entity_id))
    for person in ctx.people.list():
        if not person.entity_id:
            members.append(_member(person, person.display_name or person.id, ""))
    return sorted(members, key=lambda m: m.name.lower())


def is_adult(ctx, user) -> bool:
    """Whether this signed-in account may approve spending points."""
    if user is None:
        return False
    if getattr(user, "role", None) == "admin":
        return True
    entity_id = getattr(user, "person_entity_id", None)
    if not entity_id:
        return False
    person = ctx.people.get(person_id_for(entity_id))
    return not (person is not None and person.kid)


def adult_by_pin(ctx, pin: str):
    """The adult whose PIN this is, or None. Argon2 per candidate: call it off
    the event loop."""
    if not pin or not pin.isdigit():
        return None
    for user_id in ctx.users_with_pin():
        user = ctx.users.get(user_id)
        if user is not None and is_adult(ctx, user) and ctx.users.verify_pin(user, pin):
            return user
    return None
