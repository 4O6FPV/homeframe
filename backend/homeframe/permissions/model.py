"""What a profile is, as stored: assignments to screens and people, and the
per-profile options (docs/PERMISSIONS.md).

One record, `permissions`, in the configuration collection. No record means
every screen and every person is Adult, which is what Homeframe did before
profiles existed: nothing changes until an admin chooses something.

The hard rule lives in the shapes as well as in the check (policy.py): the
options of a Kid or Guest profile cannot name locks, nor scenes and scripts as
a kind (only ones an admin approved by name, each checked, #65), and
there is no field anywhere that loosens locks, the alarm, garage doors or doors
for them. A record that asks for it is refused when it is saved, and the check
does not read it even if one were stored by hand.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

PERMISSIONS_RECORD_ID = "permissions"
PERMISSIONS_SCHEMA_VERSION = 1

ProfileId = Literal["admin", "adult", "kid", "guest", "simple"]
#: How much of the music a screen or a person may use (#67): `full` (play,
#: skip, volume, rooms, the queue), `queue` (see what plays and add songs to
#: the queue, nothing else) or `none`.
MusicLevel = Literal["full", "queue", "none"]
MUSIC_LEVELS: tuple[str, ...] = ("full", "queue", "none")
#: Whom a screen or a person may call on the intercom (#197, docs/INTERCOM.md):
#: `everyone` (rooms, people and everyone at once), `rooms` (a room or a
#: person, not everyone at once) or `none` (it answers and places no calls).
IntercomLevel = Literal["everyone", "rooms", "none"]
INTERCOM_LEVELS: tuple[str, ...] = ("everyone", "rooms", "none")
#: Each restricted profile's intercom as it comes: a Kid calls rooms and
#: people, a Guest answers only. Every other profile calls everyone.
DEFAULT_INTERCOM: dict[str, str] = {"kid": "rooms", "guest": "none"}
PROFILES: tuple[str, ...] = ("admin", "adult", "kid", "guest", "simple")
#: The profiles that restrict anything, and so have options.
RESTRICTED: tuple[str, ...] = ("kid", "guest", "simple")
#: Never locks, alarm, garage or doors, whatever their options say.
NEVER_SENSITIVE: frozenset[str] = frozenset({"kid", "guest"})

#: What a profile may switch, by kind, in the admin's words; each kind is the
#: Home Assistant domains behind it. A domain no kind names is not offered to a
#: restricted profile at all.
KINDS: dict[str, tuple[str, ...]] = {
    "lights": ("light",),
    "switches": ("switch", "input_boolean"),
    "fans": ("fan",),
    "covers": ("cover",),
    "climate": ("climate", "humidifier", "water_heater"),
    "media": ("media_player", "remote", "music_assistant"),
    "lists": ("todo", "shopping_list"),
    "calendars": ("calendar",),
    "vacuums": ("vacuum", "lawn_mower"),
    # Simple only: a script or a scene can do anything, Homeframe cannot see
    # inside one, so Kid and Guest are never offered these.
    "scenes": ("scene", "script", "button", "input_button"),
}
#: Kinds a Kid or Guest profile can never be given. Locks, the alarm and the
#: garage are no kind at all: they are `simple_locks`, Simple's alone.
FORBIDDEN_KINDS: frozenset[str] = frozenset({"scenes"})
#: What an admin can allow or deny one person, over that person's profile
#: (#150, docs/PERMISSIONS.md "One person's overrides"): the kinds a temporary
#: grant can be, the cameras and the music. Never scenes and scripts, never
#: particular things by name, and so never a lock, the alarm, a garage door,
#: a gate or a door: an override reaches no further than a grant an admin
#: could give without a confirmation.
OVERRIDE_CAPABILITIES: tuple[str, ...] = (
    *(kind for kind in KINDS if kind not in FORBIDDEN_KINDS), "cameras", "music",
)
#: `allow` adds it to what the person's profile has; `deny` takes it away,
#: whatever the profile, an allow or a temporary grant says: deny wins.
OverrideEffect = Literal["allow", "deny"]
#: The TV and music kind, which Kid's hours apply to.
MEDIA_DOMAINS: frozenset[str] = frozenset(KINDS["media"])

#: Each restricted profile as it comes, before any option is changed.
DEFAULT_KINDS: dict[str, tuple[str, ...] | None] = {
    "kid": ("lights", "switches", "fans", "covers", "media", "lists"),
    "guest": ("lights", "climate", "fans"),
    # None: every kind; locks, the alarm and the garage only with `simple_locks`.
    "simple": None,
}

#: What a Kid or Guest tablet's voice assistant may do (#68,
#: docs/PERMISSIONS.md "Voice"), by category, in the admin's words. Things to
#: switch count only in the screen's own room; the rest has no room.
#: "messages" is a voice message to one of the household ("tell Sam dinner's
#: ready", #70, voice/message.py).
VOICE_CATEGORIES: tuple[str, ...] = (
    "lights", "fans", "covers", "climate", "timers", "weather", "time", "music", "lists",
    "messages", "cameras",
)
#: The categories that switch things, and the domains behind each.
VOICE_DOMAINS: dict[str, tuple[str, ...]] = {
    "lights": ("light",),
    "fans": ("fan",),
    "covers": ("cover",),
    "climate": ("climate",),
}
#: Each profile's voice as it comes. A Kid is family, so a Kid tablet may
#: message the household from the start; a Guest's may not until it is ticked.
#: `cameras` (putting a camera on the room's screens) is in neither: a child
#: or a visitor does not call a camera up by voice, in its own room either,
#: until an admin ticks it.
DEFAULT_VOICE: dict[str, tuple[str, ...]] = {
    "kid": ("lights", "timers", "weather", "time", "music", "messages"),
    "guest": ("lights", "timers", "weather", "time", "music"),
}
#: The profiles whose tablets get the scoped assistant.
VOICE_PROFILES: tuple[str, ...] = tuple(DEFAULT_VOICE)

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_SCREEN_KEY = re.compile(r"^(panel|tv):[a-z0-9][a-z0-9_-]{0,63}$|^visitors$")
_PERSON_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,96}$")
_ROOM = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SCENE = re.compile(r"^(scene|script)\.[a-z0-9_]{1,128}$")
_ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]{1,128}$")


class Hours(BaseModel):
    """A window of the day, `start` to `end` (16:00-19:30; 21:00-07:00 runs over
    midnight), on the days listed (0 is Monday; all days when empty)."""

    start: str
    end: str
    days: list[int] = Field(default_factory=list, max_length=7)

    @field_validator("start", "end")
    @classmethod
    def _time(cls, value: str) -> str:
        value = value.strip()
        if not _TIME.match(value):
            raise ValueError(f"{value!r} is not a time of day (HH:MM)")
        return value

    @field_validator("days")
    @classmethod
    def _days(cls, values: list[int]) -> list[int]:
        if any(day < 0 or day > 6 for day in values):
            raise ValueError("a day is 0 (Monday) to 6 (Sunday)")
        return sorted(set(values))

    @model_validator(mode="after")
    def _not_empty(self) -> Hours:
        if self.start == self.end:
            raise ValueError("a window needs a start and a different end")
        return self


def _scene_ids(values: list[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        value = value.strip().lower()
        if not _SCENE.match(value):
            raise ValueError(f"{value!r} is not a scene or a script")
        if value not in out:
            out.append(value)
    return out


class VoiceOptions(BaseModel):
    """A Kid or Guest profile's voice assistant (#68): on or off, and what it
    may do. Unset fields keep the profile's own."""

    #: Off: the tablets with this profile have no voice assistant at all.
    enabled: bool = True
    #: What it may do, by category (VOICE_CATEGORIES). None: the profile's default.
    allow: list[str] | None = Field(default=None, max_length=len(VOICE_CATEGORIES))
    #: Read from records saved before #65 only: the approved scenes and scripts
    #: are the profile's own list now (`Options.scenes`), for taps and voice
    #: alike, and a record's list here is moved there when it is read.
    scenes: list[str] = Field(default_factory=list, max_length=32)
    #: Kid only: a grown-up the house's voice ID recognizes gets full access
    #: on this screen. Off unless chosen.
    adult_voice: bool = False

    @field_validator("allow")
    @classmethod
    def _allow(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        unknown = [value for value in values if value not in VOICE_CATEGORIES]
        if unknown:
            raise ValueError(f"not something the voice assistant does: {', '.join(unknown)}")
        return [category for category in VOICE_CATEGORIES if category in values]

    @field_validator("scenes")
    @classmethod
    def _scenes(cls, values: list[str]) -> list[str]:
        return _scene_ids(values)

    def categories(self, profile: str) -> tuple[str, ...]:
        """What this profile's voice may do: the choice, else the default."""
        if self.allow is not None:
            return tuple(self.allow)
        return DEFAULT_VOICE.get(profile, ())


class Options(BaseModel):
    """A restricted profile's options. Unset fields keep the profile's own."""

    #: What may be switched, by kind (KINDS). None: the profile's default.
    kinds: list[str] | None = Field(default=None, max_length=len(KINDS))
    #: Which rooms (Home Assistant areas). None: every room (Kid, Simple) or
    #: none but the screen's own (Guest).
    rooms: list[str] | None = Field(default=None, max_length=64)
    #: Also the room the screen is in. None: the profile's default (Guest yes).
    here: bool | None = None
    #: When TV and music may be used. Empty: any time.
    media_hours: list[Hours] = Field(default_factory=list, max_length=8)
    #: How much of the music (MusicLevel). None: the profile's default (Guest
    #: "queue only"; Kid and Simple "full" when they have TV and music, else none).
    music: MusicLevel | None = None
    #: Whom it may call on the intercom (IntercomLevel, #197). None: the
    #: profile's default (Kid rooms and people, Guest nobody, Simple everyone).
    intercom: IntercomLevel | None = None
    #: The voice assistant on this profile's tablets (#68): Kid and Guest only.
    voice: VoiceOptions | None = None
    #: Scenes and scripts an admin approved for this profile (#65), by entity
    #: id: Kid and Guest only, run from the screens and by voice alike. Each is
    #: also checked against Home Assistant (permissions/scenes.py) and refused
    #: while anything it does touches a lock, the alarm, a garage door or a door.
    scenes: list[str] = Field(default_factory=list, max_length=32)

    @field_validator("scenes")
    @classmethod
    def _scenes(cls, values: list[str]) -> list[str]:
        return _scene_ids(values)

    @model_validator(mode="after")
    def _voice_scenes_are_the_profiles(self) -> Options:
        """A record saved before #65 kept the list under voice: it is this one."""
        if self.voice is not None and self.voice.scenes:
            merged = _scene_ids([*self.scenes, *self.voice.scenes])
            if len(merged) > 32:
                raise ValueError("at most 32 scenes and scripts")
            self.scenes = merged
            self.voice.scenes = []
        return self

    @field_validator("kinds")
    @classmethod
    def _kinds(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        unknown = [value for value in values if value not in KINDS]
        if unknown:
            raise ValueError(f"not a kind of thing: {', '.join(unknown)}")
        return [kind for kind in KINDS if kind in values]

    @field_validator("rooms")
    @classmethod
    def _rooms(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        out: list[str] = []
        for value in values:
            if not _ROOM.match(value):
                raise ValueError(f"{value!r} is not a room id")
            if value not in out:
                out.append(value)
        return out


#: The cautious profiles an Adult screen's unknown voices can be given (#126).
UnknownVoice = Literal["kid", "guest"]


class Assignment(BaseModel):
    profile: ProfileId = "adult"
    #: The last day a Guest profile holds (the house's own calendar day). After
    #: it, the screen or person may do nothing until given a profile again.
    expires: date | None = None
    #: This screen's (or person's) music, whatever its profile says (#67).
    #: None: the profile's own. An Adult screen at a party can be "queue".
    music: MusicLevel | None = None
    #: With "queue only": guests here may also put a song next, not only at
    #: the end of the queue. Off unless chosen.
    play_next: bool = False
    #: A person's own rooms (#126): "Mia: her bedroom". Allowed for the
    #: room-scoped things her profile may switch, on her phone and wherever
    #: Homeframe knows it is her (her voice), in addition to the profile's
    #: rooms. People only; never widens what kinds of things she may switch,
    #: and never loosens a restricted screen (docs/PERMISSIONS.md).
    rooms: list[str] = Field(default_factory=list, max_length=64)
    #: An Adult screen's unknown voices (#126): with the house's voice ID set,
    #: a voice it does not recognize is held to this cautious profile instead
    #: of the screen's. None: off (the default). Screens only.
    unknown_voice: UnknownVoice | None = None

    @field_validator("rooms")
    @classmethod
    def _rooms(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            if not _ROOM.match(value):
                raise ValueError(f"{value!r} is not a room id")
            if value not in out:
                out.append(value)
        return out

    @model_validator(mode="after")
    def _only_guests_end(self) -> Assignment:
        if self.expires is not None and self.profile != "guest":
            raise ValueError("only a Guest profile ends on a date")
        if self.unknown_voice is not None and self.profile not in ("adult", "admin"):
            raise ValueError("Unknown voices are an Adult screen's option")
        return self

    @property
    def is_default(self) -> bool:
        """Adult with nothing else chosen: not stored."""
        return (self.profile == "adult" and self.music in (None, "full") and not self.play_next
                and not self.rooms and self.unknown_voice is None)


class PermissionsConfig(BaseModel):
    id: str = PERMISSIONS_RECORD_ID
    #: `panel:<id>`, `tv:<id>`, or `visitors` (the guest board on the Wi-Fi).
    screens: dict[str, Assignment] = Field(default_factory=dict)
    #: A person's record id (`person_alex`, or a kid's own id).
    people: dict[str, Assignment] = Field(default_factory=dict)
    #: Options per restricted profile (`kid`, `guest`, `simple`).
    options: dict[str, Options] = Field(default_factory=dict)
    #: Simple may use locks, the alarm and the garage (never Kid or Guest: there
    #: is no such switch for them).
    simple_locks: bool = False
    #: At most this many songs added by guests ("queue only") waiting in one
    #: room's queue at once (#67), so a party cannot flood it.
    guest_queue_limit: int = Field(default=3, ge=1, le=50)
    #: "Added by" on the queue's songs that guests added, for the hosts (#67).
    guest_badges: bool = False
    #: The house's voice ID, if it has one (#68): an entity whose state names
    #: the last voice it recognized (`person.alex`, a name, or `name@<epoch>`).
    #: Empty: no voice ID, and a Kid screen's voice is always a kid's.
    voice_speaker_entity: str = Field(default="", max_length=160)
    #: One person's overrides (#150): person id, then capability
    #: (OVERRIDE_CAPABILITIES), then `allow` or `deny`. Empty on every install
    #: until an admin adds one, and then nothing else changes.
    overrides: dict[str, dict[str, OverrideEffect]] = Field(default_factory=dict)
    revision: int = Field(default=0, ge=0)
    schema_version: int = PERMISSIONS_SCHEMA_VERSION

    @field_validator("screens")
    @classmethod
    def _screens(cls, values: dict[str, Assignment]) -> dict[str, Assignment]:
        for key, value in values.items():
            if not _SCREEN_KEY.match(key):
                raise ValueError(f"{key!r} is not a screen")
            if value.rooms:
                raise ValueError(
                    "A screen's room is where it is: only people have rooms of their own")
            if value.unknown_voice is not None and not key.startswith("panel:"):
                raise ValueError("Unknown voices are a tablet's option")
        # Adult is the default: not stored, so the record stays the list of choices.
        return {key: value for key, value in values.items() if not value.is_default}

    @field_validator("people")
    @classmethod
    def _people(cls, values: dict[str, Assignment]) -> dict[str, Assignment]:
        for key, value in values.items():
            if not _PERSON_KEY.match(key):
                raise ValueError(f"{key!r} is not a person")
            if value.unknown_voice is not None:
                raise ValueError("Unknown voices are a screen's option")
        return {key: value for key, value in values.items() if not value.is_default}

    @field_validator("overrides")
    @classmethod
    def _overrides(
        cls, values: dict[str, dict[str, OverrideEffect]]
    ) -> dict[str, dict[str, OverrideEffect]]:
        if len(values) > 200:
            raise ValueError("at most 200 people have overrides")
        for person, mine in values.items():
            if not _PERSON_KEY.match(person):
                raise ValueError(f"{person!r} is not a person")
            unknown = sorted(set(mine) - set(OVERRIDE_CAPABILITIES))
            if unknown:
                # Refused, not dropped (the hard rule, and scenes, #65): nobody
                # should believe an override gave somebody the front door.
                raise ValueError(
                    f"An override can't be {' or '.join(unknown)}: only "
                    f"{', '.join(OVERRIDE_CAPABILITIES)}. Locks, the alarm, garage doors, "
                    "gates, doors, scenes and scripts are never an override")
        # In the catalog's order; a person with none is not stored.
        return {person: {capability: mine[capability] for capability in OVERRIDE_CAPABILITIES
                         if capability in mine}
                for person, mine in values.items() if mine}

    def overrides_of(self, person_id: str | None) -> dict[str, str]:
        """This person's overrides (capability to `allow` or `deny`)."""
        return dict(self.overrides.get(person_id) or {}) if person_id else {}

    @field_validator("options")
    @classmethod
    def _options(cls, values: dict[str, Options]) -> dict[str, Options]:
        for profile, options in values.items():
            if profile not in RESTRICTED:
                raise ValueError(f"{profile!r} has no options (only Kid, Guest and Simple do)")
            if profile in NEVER_SENSITIVE:
                # The hard rule (docs/PERMISSIONS.md): refused, not dropped, so
                # nobody believes a kid's screen was given the front door.
                forbidden = FORBIDDEN_KINDS & set(options.kinds or ())
                if forbidden:
                    raise ValueError(
                        f"{profile.title()} can never have {' or '.join(sorted(forbidden))}"
                    )
            if options.scenes and profile not in NEVER_SENSITIVE:
                raise ValueError("Approved scenes and scripts are for Kid and Guest")
            if options.media_hours and profile != "kid":
                raise ValueError("TV and music hours are a Kid option")
            if options.voice is not None:
                if profile not in VOICE_PROFILES:
                    raise ValueError("The voice assistant's options are for Kid and Guest")
                if options.voice.adult_voice and profile != "kid":
                    raise ValueError("A grown-up's voice is a Kid option")
        return values

    @field_validator("voice_speaker_entity")
    @classmethod
    def _speaker_entity(cls, value: str) -> str:
        value = value.strip()
        if value and not _ENTITY.match(value):
            raise ValueError(f"{value!r} is not an entity id")
        return value

    def voice(self, profile: str) -> VoiceOptions:
        """A profile's voice options as they apply (the defaults when unset)."""
        options = self.options.get(profile)
        return (options.voice if options is not None and options.voice is not None
                else VoiceOptions())

    @property
    def restricts_anything(self) -> bool:
        """Whether any screen or person has a profile other than Adult/Admin."""
        return any(
            a.profile in RESTRICTED or a.music in ("queue", "none")
            for a in (*self.screens.values(), *self.people.values())
        ) or any(effect == "deny" for mine in self.overrides.values() for effect in mine.values())

    @property
    def unknown_voices(self) -> bool:
        """Whether any screen holds unknown voices to a cautious profile and
        the house has a voice ID to tell who spoke (#126)."""
        return bool(self.voice_speaker_entity) and any(
            a.unknown_voice is not None for a in self.screens.values())


def default_music(profile: str, kinds: list[str] | tuple[str, ...] | None = None) -> str:
    """A profile's music when nothing more is chosen (#67): Admin and Adult
    full; Guest "queue only" unless TV and music were given it; Kid and Simple
    full with TV and music among their kinds, else none."""
    if profile not in RESTRICTED:
        return "full"
    if kinds is None:
        kinds = DEFAULT_KINDS[profile]
    if kinds is None or "media" in kinds:
        return "full"
    return "queue" if profile == "guest" else "none"


def default_intercom(profile: str) -> str:
    """Whom a profile may call when nothing more is chosen (#197)."""
    return DEFAULT_INTERCOM.get(profile, "everyone")


def profiles_catalog() -> list[dict[str, object]]:
    """The profiles in the admin's order, with what each restricts by default."""
    return [
        {
            "id": profile,
            "restricted": profile in RESTRICTED,
            "never_locks": profile in NEVER_SENSITIVE,
            "kinds": list(DEFAULT_KINDS[profile]) if DEFAULT_KINDS.get(profile) else None,
            "music": default_music(profile),
            "intercom": default_intercom(profile),
        }
        for profile in PROFILES
    ]


def voice_catalog() -> dict[str, object]:
    """The voice assistant's categories and each profile's defaults (#68)."""
    return {
        "categories": list(VOICE_CATEGORIES),
        "defaults": {profile: list(allowed) for profile, allowed in DEFAULT_VOICE.items()},
        "rooms": sorted(VOICE_DOMAINS),
    }


def overrides_catalog() -> list[str]:
    """What an override can be, in the page's order (#150)."""
    return list(OVERRIDE_CAPABILITIES)


def kinds_catalog() -> list[dict[str, object]]:
    return [
        {"id": kind, "domains": list(domains), "forbidden_for": sorted(NEVER_SENSITIVE)
         if kind in FORBIDDEN_KINDS else []}
        for kind, domains in KINDS.items()
    ]
