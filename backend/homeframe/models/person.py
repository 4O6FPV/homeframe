"""People and their photographs.

Home Assistant already knows who lives here — every `person.*` entity is a
household member with a name and a presence state — so the list of people is
never something anybody types in. What HA usually does *not* have is a picture:
`entity_picture` is empty unless somebody wired up a profile image, and the
panel falls back to initials.

So this is the thin layer that HA is missing: a photograph per person, uploaded
here, with the one piece of metadata that makes a photograph usable as an
avatar.

**Why a focal point rather than a crop box.** Household photos are almost never
headshots. Crop a full-length portrait to a circle about its center and you put
somebody's shirt on the wall. The obvious fix is to store a pixel rectangle,
but a rectangle is bound to the source image's dimensions and to one output
size — and the same person appears at 36px in a card, 56px in the people tile,
and 96px on the resting screen. A focal point plus a zoom is resolution-
independent: it means "this fraction of the way across, this fraction down,
this much magnified", which renders correctly at every size and survives the
image being replaced with a different one later.

It is also *editable without re-uploading*. Nudging somebody's face into frame
is a metadata write, not a new file, which matters because getting it right
takes three or four tries.

**Why the default focal point is not the center.** Faces sit above the middle
of almost every photograph a person takes of another person. 0.5/0.38 is right
far more often than 0.5/0.5, so the first render of a fresh upload is usually
close enough to leave alone.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.ha.entity_ids import valid_entity_id
from homeframe.models.image import (
    ALLOWED_IMAGE_TYPES,
    MAX_PHOTO_BYTES,
    ImageContentType,
    sniff_image_type,
    utcnow_iso,
)
from homeframe.models.shift_rotation import ShiftRotation
from homeframe.models.text_size import TextSize
from homeframe.models.where import PersonWhere

# Re-exported so the people modules keep importing people things. The
# definitions live in `image.py` because none of them was ever about people.
__all__ = [
    "ALLOWED_IMAGE_TYPES",
    "MAX_PHOTO_BYTES",
    "PERSON_COLLECTION",
    "PERSON_ID_PATTERN",
    "PERSON_SCHEMA_VERSION",
    "Person",
    "PersonBrief",
    "PetInfo",
    "PetSpecies",
    "PersonPhoto",
    "PhotoCrop",
    "frigate_face_of",
    "person_id_for",
    "sniff_image_type",
    "utcnow_iso",
]

PERSON_COLLECTION = "people"
PERSON_SCHEMA_VERSION = 1

# A person record is keyed by its entity id with the dot flattened, so the id
# is stable across renames and safe as a filename and a URL segment.
#
# A pet's record (#157) keeps the id it had in the chores setup, which is made
# from its name and may hold a hyphen ("mr-whiskers"); a person's never does.
PERSON_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,96}$"

PetSpecies = Literal["dog", "cat", "bird", "fish", "rabbit", "other"]


def person_id_for(entity_id: str) -> str:
    """`person.alex_doe` → `person_alex_doe`."""
    return entity_id.strip().lower().replace(".", "_")


class PhotoCrop(BaseModel):
    """Where in the photograph the face is, and how close to sit to it."""

    # 0..1 across and down the source image.
    focal_x: float = Field(default=0.5, ge=0.0, le=1.0)
    focal_y: float = Field(default=0.38, ge=0.0, le=1.0)
    # 1.0 fills the circle with the short edge; above that crops in further.
    # Capped at 4 because past that a downscaled upload has no pixels left.
    zoom: float = Field(default=1.0, ge=1.0, le=4.0)


class PersonPhoto(BaseModel):
    content_type: ImageContentType
    size_bytes: int = Field(ge=1)
    uploaded_at: str = Field(default_factory=utcnow_iso)
    # Bumped on every upload and appended to the photo URL, so a replaced
    # picture appears immediately on panels that cached the old one. Without it
    # a stable URL plus a long cache header means the old face stays for a day.
    revision: int = Field(default=1, ge=1)


CALENDAR_PATTERN = r"^calendar\.[a-z0-9_]+$"


class Commute(BaseModel):
    """One place a person goes (work, a second office, school): its drive-time
    sensor and the words that say, on their calendar, that today they go there."""

    # What the brief calls it: "Office", "Downtown studio".
    name: str = Field(min_length=1, max_length=40)
    # A travel-time sensor to it (Waze or Google Maps travel time): minutes.
    sensor: str = Field(max_length=255)
    # Words in a calendar event's place or title that mean today they go here
    # ("studio", "Main St"). The name itself always counts.
    keywords: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("a commute needs a name")
        return value

    @field_validator("sensor")
    @classmethod
    def _sensor(cls, value: str) -> str:
        value = value.strip()
        if not valid_entity_id(value):
            raise ValueError(f"{value!r} is not a valid Home Assistant entity id")
        return value

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            value = value.strip()[:40]
            if value and value.casefold() not in (v.casefold() for v in out):
                out.append(value)
        return out


class PersonBrief(BaseModel):
    """What their morning brief reads beyond their calendars (brief/). All optional:
    an unset one leaves its line out of the brief, never shows as an error."""

    # A travel-time sensor (minutes to wherever they go, e.g. Waze's): with it,
    # the brief says when to leave for their first event that has a place.
    travel_time: str | None = Field(default=None, max_length=255)
    # The places they go, each with its own drive time (a person can have
    # several). The brief shows them all, compactly, and puts first the one
    # today's calendar says they are going to.
    commutes: list[Commute] = Field(default_factory=list, max_length=6)
    # How they slept: a duration sensor (hours, minutes or seconds by its unit).
    sleep_duration: str | None = Field(default=None, max_length=255)
    # Their brief may show on every screen in the house, not only on the ones
    # in the room they are in and on their own phone.
    everywhere: bool = False

    @field_validator("travel_time", "sleep_duration")
    @classmethod
    def _entities(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not valid_entity_id(value):
            raise ValueError(f"{value!r} is not a valid Home Assistant entity id")
        return value


class PersonPush(BaseModel):
    """Notifications to their phone for a message to them (messages/push.py,
    docs/MESSAGES.md): the Home Assistant app's notify service, ntfy, or both.
    An ntfy access token is kept in the secret store, never here."""

    # `notify.mobile_app_<device>` (any `notify.*` service is accepted).
    ha_notify: str | None = Field(default=None, pattern=r"^notify\.[a-z0-9_]+$", max_length=255)
    # An ntfy server (https://ntfy.sh or the house's own) and a topic on it.
    ntfy_url: str | None = Field(default=None, pattern=r"^https?://[^\s/?#]+(/[^\s?#]*)?$",
                                 max_length=255)
    ntfy_topic: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    # When a message goes to the phone (messages/route.py `push_allowed`):
    # "always", "away" (only while they are not home, or when the message is
    # sent to their phone on purpose) or "urgent" (only an urgent one, or one
    # sent to their phone on purpose). A record saved before this choice
    # existed, with a service set, reads as "always" (Person `_push_when`).
    when: Literal["always", "away", "urgent"] = "away"

    @property
    def ntfy(self) -> bool:
        return bool(self.ntfy_url and self.ntfy_topic)

    @property
    def any(self) -> bool:
        return bool(self.ha_notify or self.ntfy)


_HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class PersonWake(BaseModel):
    """A child's ok-to-wake clock (#136), kept on the child rather than on a
    screen: every screen in `room_id` shows it (rules/okwake.py
    `policy_for`), and so do the e-ink displays and the basic view there. A
    screen with a clock of its own keeps its own. The brightness under the
    picture is the screen's; a light that follows needs a screen's own clock.

    The times mean what a screen's own clock's do (models/panel.py `OkToWake`).
    """

    #: The room they sleep in (a Rooms record), picked from the list.
    room_id: str = Field(min_length=1, max_length=64)
    weekday_time: str = Field(default="07:00", pattern=_HHMM)
    weekend_time: str = Field(default="07:30", pattern=_HHMM)
    #: When the moon comes up. Always set: a room has no night of its own.
    start: str = Field(default="19:00", pattern=_HHMM)
    almost_minutes: int = Field(default=15, ge=0, le=60)
    ok_minutes: int = Field(default=30, ge=5, le=240)


class PetInfo(BaseModel):
    """What makes a People record a pet (#157): its kind, and when it eats.

    A pet is a member of the household with a name and a photo and nothing
    else of a person's: no sign-in, no presence, no calendar, no chores of
    its own. `PeopleStore.list()` leaves pets out, so nothing that goes
    through the household meets one; `PeopleStore.pets()` is where they are.
    """

    species: PetSpecies = "other"
    # Meal times (HH:MM), in order. With them the "fed" mark starts again at
    # each meal; with none it lasts the day.
    meals: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("meals")
    @classmethod
    def _meals(cls, values: list[str]) -> list[str]:
        for value in values:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                raise ValueError("a meal time is HH:MM, 00:00 to 23:59")
        return sorted(set(values))


class Person(BaseModel):
    """A household member, as the panel needs them.

    Deliberately *not* a copy of HA's person entity: no presence, no device
    trackers, no zone. Those are live state and belong on the WebSocket. This
    record holds only what HA cannot tell us.
    """

    id: str = Field(pattern=PERSON_ID_PATTERN)
    entity_id: str
    # An override, empty by default. HA's friendly name is the source of truth
    # right up until somebody is called "Alex Doe" in HA and "Dad" at home.
    display_name: str = Field(default="", max_length=64)
    photo: PersonPhoto | None = None
    crop: PhotoCrop = Field(default_factory=PhotoCrop)
    # Who's looking (rules/looking.py): the name this person has in Frigate's
    # face library. Unset, it is the person entity's own name: `person.alex`
    # is matched as `alex` (any case) — `frigate_face_of` is the one reading.
    frigate_face: str | None = Field(default=None, min_length=1, max_length=64)
    # Their own calendar (a `calendar.*` entity), for the greeting's "what is
    # next for you". Unset, the greeting reads the screen's house calendars.
    calendar: str | None = Field(default=None, pattern=CALENDAR_PATTERN, max_length=255)
    # Their calendars, for their morning brief (brief/) and the greeting. Set,
    # they replace `calendar`, the single one the greeting had first.
    calendars: list[str] = Field(default_factory=list, max_length=16)
    # Their morning brief's other sources and who may see it (brief/).
    brief: PersonBrief = Field(default_factory=PersonBrief)
    # Where is everyone (where/): the devices that say where they are.
    where: PersonWhere = Field(default_factory=PersonWhere)
    # Chores (chores/): a child. They are picked by their face on a wall, never
    # sign in, and cannot approve spending points. A kid profile is a record
    # with no `entity_id` at all — most children have no `person.*` in HA.
    kid: bool = False
    # Larger text (models/text_size.py) on a screen that is theirs (their
    # signed-in phone). Unset, that screen's own step holds.
    text_size: TextSize | None = None
    # Their color on the screens (#rrggbb): their calendar's events, their
    # chores, their dot. Unset, a screen picks one from their name.
    colour: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    # Where a message to them goes when it does not say (messages/route.py,
    # docs/MESSAGES.md): "auto" where they are, "phone" only their phone,
    # "both" their room and their phone at once.
    deliver: Literal["auto", "phone", "both"] = "auto"
    # Notifications to their phone (messages/push.py).
    push: PersonPush = Field(default_factory=PersonPush)
    # Their shift rotation (#129, models/shift_rotation.py): a repeating work pattern
    # shown as a light band on the family calendar. None: they keep none.
    rotation: ShiftRotation | None = None
    # Their ok-to-wake clock (#136), shown on the screens in their room.
    # None: they have none.
    wake: PersonWake | None = None
    # A pet (#157), not a person: set, this record is in `PeopleStore.pets()`
    # and in nothing that lists the household.
    pet: PetInfo | None = None
    #: Moved on by each edit in the admin (storage/json_store.py `Edit`); an
    #: edit sent from an older one is refused rather than saved over this.
    revision: int = Field(default=0, ge=0)
    schema_version: int = PERSON_SCHEMA_VERSION

    @model_validator(mode="before")
    @classmethod
    def _push_when(cls, data: Any) -> Any:
        """Phone notifications set up before "Send to the phone" existed went
        out every time: such a record keeps doing so ("always") rather than
        changing silently to the new default. Done on load, with no schema
        bump, so an older build still reads the record."""
        if not isinstance(data, dict):
            return data
        push = data.get("push")
        if not isinstance(push, dict) or "when" in push:
            return data
        if push.get("ha_notify") or (push.get("ntfy_url") and push.get("ntfy_topic")):
            return {**data, "push": {**push, "when": "always"}}
        return data

    @field_validator("calendars")
    @classmethod
    def _calendars(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            value = value.strip()
            if not re.match(CALENDAR_PATTERN, value):
                raise ValueError(f"{value!r} is not a calendar.* entity")
            if value not in out:
                out.append(value)
        return out

    @property
    def has_photo(self) -> bool:
        return self.photo is not None

    @property
    def own_calendars(self) -> list[str]:
        """Their calendars: the list, else the single one set before it."""
        return list(self.calendars) or ([self.calendar] if self.calendar else [])


def frigate_face_of(entity_id: str, person: Person | None) -> str:
    """The Frigate face-library name for a household person, case-folded.

    The stored `frigate_face` when set, else the entity's object id
    (`person.alex` → `alex`), which is what a face library is usually
    filled with.
    """
    if person is not None and person.frigate_face and person.frigate_face.strip():
        return person.frigate_face.strip().casefold()
    return entity_id.split(".", 1)[-1].casefold()
