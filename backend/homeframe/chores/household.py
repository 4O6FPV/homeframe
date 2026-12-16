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
    # Their color (#rrggbb, People): the ring round their face on the chart.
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


def pin_adults(ctx) -> list:
    """The adults who have a PIN: the people a wall's PIN pad can name (#239).
    A child's PIN, or one on an account linked to nobody, opens nothing."""
    adults = []
    for user_id in ctx.users_with_pin():
        user = ctx.users.get(user_id)
        if user is not None and is_adult(ctx, user):
            adults.append(user)
    return adults


def adult_by_pin(ctx, pin: str):
    """The adult whose PIN this is, or None. A PIN is one account's (set_pin
    refuses one somebody else has), so the first match is the only one.
    Argon2 per candidate: call it off the event loop."""
    # A PIN is 4-12 digits (UserStore.set_pin); anything else is nobody's,
    # whatever a socket frame carried, and costs no hashing.
    if not isinstance(pin, str) or not pin.isdigit() or not 4 <= len(pin) <= 12:
        return None
    for user in pin_adults(ctx):
        if ctx.users.verify_pin(user, pin):
            return user
    return None


#: What `pin_owner` answers for the household PIN (below): written down as
#: "the household PIN", never as the account that happens to hold it.
HOUSEHOLD_PIN = "household-pin"


def household_pin_holder(ctx):
    """The account whose PIN a wall took before each adult had their own
    (#239): the first account with a PIN, as walls chose it then, while no
    adult has one. Kept so no house loses its wall PIN on upgrade; it stops
    the moment any adult sets theirs. None when an adult has a PIN, or
    nobody does."""
    if pin_adults(ctx):
        return None
    for user_id in ctx.users_with_pin():
        user = ctx.users.get(user_id)
        if user is not None and user.pin_hash:
            return user
    return None


def wall_pin_set(ctx) -> bool:
    """Whether a wall's PIN pad has any PIN to take: an adult's, or the
    household PIN."""
    return bool(pin_adults(ctx)) or household_pin_holder(ctx) is not None


def pin_owner(ctx):
    """For `ServiceCaller.call(pin_owner=...)`: whose PIN this is, as an
    account id, among the adults who have one; `HOUSEHOLD_PIN` for the
    household PIN while no adult has one; None for anybody else's."""

    def owner(pin: str) -> str | None:
        adult = adult_by_pin(ctx, pin)
        if adult is not None:
            return adult.id
        holder = household_pin_holder(ctx)
        if (holder is not None and isinstance(pin, str) and pin.isdigit()
                and 4 <= len(pin) <= 12 and ctx.users.verify_pin(holder, pin)):
            return HOUSEHOLD_PIN
        return None

    return owner
