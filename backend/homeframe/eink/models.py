"""E-ink displays: the record, the display models Homeframe knows, refresh settings.

An e-ink display is a screen in the house like a wall or a TV, with
`kind: "eink"`, but it holds no connection: it wakes, fetches one picture,
draws it and sleeps. So it keeps its own records (the `eink_displays`
collection) rather than living among the panels, whose code — the screen
scheduler, the liveness alerts, the MQTT device, the directives — all assume
a screen that is awake and listening.

Two ways in:

  trmnl    a TRMNL-firmware display, speaking TRMNL's device API ("bring your
           own server", eink/trmnl.py). It registers itself at /api/setup and
           waits, showing a code, until somebody adds it in the admin.
  esphome  an ESP32 e-paper board running ESPHome with the config the admin
           generates (eink/esphome.py): it fetches its picture with its key.

Only a key's hash is stored, as with every other device key; the key itself is
said once (to the TRMNL firmware at setup, or to the admin for ESPHome).
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.core.languages import validate_screen_locale
from homeframe.eink.dither import LEVELS
from homeframe.eink.readers import READERS, note_for
from homeframe.eink.render import MAX_SIZE, MIN_SIZE

EINK_COLLECTION = "eink_displays"
EINK_SCHEMA_VERSION = 1
ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
MAC_PATTERN = r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$"
# A pairing code a person reads off the glass and types: no 0/O, 1/I/L.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
KEY_BYTES = 32
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
# The daily notes along the bottom of the face.
MAX_NOTES = 100
MAX_NOTE_LENGTH = 120

Protocol = Literal["trmnl", "esphome"]
UrgentSeverity = Literal["off", "info", "warning", "critical"]
Status = Literal["pending", "active"]


@dataclass(frozen=True)
class DisplayModel:
    id: str
    name: str
    protocol: Protocol
    width: int
    height: int
    levels: int
    # What the firmware is told to expect; both read PNG.
    image_format: Literal["png", "bmp", "png8"] = "png"
    note: str = ""
    # An e-reader running a TRMNL client (eink/readers.py): "kindle", "kobo"
    # or "koreader". It never calls /api/setup: the admin adds it and its key
    # is pasted into the client's config.
    reader: str | None = None


# The models the admin offers. A TRMNL says which it is (its `Model` header);
# an ESPHome board is picked when it is added.
MODELS: dict[str, DisplayModel] = {
    m.id: m
    for m in (
        DisplayModel("trmnl_og", "TRMNL (7.5\", 800x480)", "trmnl", 800, 480, 2,
                     note="Black and white; 4 grays work but refresh slower."),
        DisplayModel("trmnl_x", "TRMNL X (10.3\", 1872x1404)", "trmnl", 1872, 1404, 16),
        DisplayModel("trmnl_other", "Other TRMNL-firmware display", "trmnl", 800, 480, 2,
                     note="Drawn at the size the display reports."),
        DisplayModel("reterminal_e1001", "Seeed reTerminal E1001 (7.5\", ESP32-S3)", "esphome",
                     800, 480, 2),
        DisplayModel("waveshare_75_esp32", "Waveshare 7.5\" V2 on the ESP32 driver board",
                     "esphome", 800, 480, 2),
    )
}
# E-readers (eink/readers.py): 16 grays, an 8-bit grayscale PNG.
MODELS.update(
    {
        r.id: DisplayModel(r.id, r.name, "trmnl", r.width, r.height, 16, image_format="png8",
                           note=note_for(r), reader=r.client)
        for r in READERS
    }
)
# The TRMNL firmware's `Model` header, to ours.
TRMNL_MODEL_HEADER = {"og": "trmnl_og", "x": "trmnl_x"}
# Sizes the admin offers for a preview or a custom panel (the layouts are
# designed at these, and scale between them).
SIZES = [(800, 480), (1872, 1404), (296, 128), (480, 800)]


class RefreshSettings(BaseModel):
    """How often the display wakes. eink/refresh.py decides between them."""

    # An ordinary daytime refresh.
    day_seconds: int = Field(default=900, ge=60, le=21_600)
    # Someone is in the display's room (its occupancy sensors say so).
    active_seconds: int = Field(default=300, ge=60, le=21_600)
    # Nobody is home: the face changes little and nobody reads it.
    away_seconds: int = Field(default=3600, ge=60, le=21_600)
    # Night, as local times; the display sleeps through it and wakes at the
    # end with the morning's face. Both or neither.
    night_start: str | None = Field(default="23:00", pattern=HHMM)
    night_end: str | None = Field(default="06:00", pattern=HHMM)
    # Also treat the house's sleep state (the board's night entity) as night.
    follow_sleep_state: bool = True
    # Below this battery (and not charging), every interval is doubled and
    # nothing wakes it early.
    low_battery: int = Field(default=20, ge=0, le=100)

    # --- waking early for an alert (eink/refresh.py, "urgent") -------------
    # The display cannot be woken: a sleeping panel hears nothing. So while an
    # alert at least this severe is live for its room, it sleeps
    # `urgent_seconds` instead, so the alert's end shows soon too; and a rule
    # alert still counting down its delay wakes it when it is due. "off": never.
    # At night (or the house asleep) only "critical" ever wakes it early.
    urgent_severity: UrgentSeverity = "critical"
    urgent_seconds: int = Field(default=300, ge=120, le=900)
    # A budget, because battery comes first: at most this many early wakes for
    # one alert (then its normal pace, the alert still shown), and in a day.
    urgent_per_alert: int = Field(default=3, ge=1, le=10)
    urgent_per_day: int = Field(default=12, ge=0, le=48)

    @model_validator(mode="after")
    def _night_is_both_or_neither(self) -> RefreshSettings:
        if (self.night_start is None) != (self.night_end is None):
            raise ValueError("night_start and night_end go together")
        return self


class UrgentLog(BaseModel):
    """The early wakes a display has been given: its budget's running total.

    Kept on the display's record because the display itself remembers nothing
    between wakes. `alerts` holds only the alerts still live or due, so one
    that clears and comes back later starts again; `today` is per local day.
    """

    day: str | None = None
    today: int = Field(default=0, ge=0)
    alerts: dict[str, int] = Field(default_factory=dict)


def _clean_notes(notes: list[str]) -> list[str]:
    out = []
    for note in notes:
        text = " ".join(str(note).split())
        if len(text) > MAX_NOTE_LENGTH:
            raise ValueError(f"a note is at most {MAX_NOTE_LENGTH} characters")
        if text:
            out.append(text)
    if len(out) > MAX_NOTES:
        raise ValueError(f"at most {MAX_NOTES} notes")
    return out


class EinkDisplay(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    kind: Literal["eink"] = "eink"
    protocol: Protocol
    model: str = Field(max_length=64)
    status: Status = "active"
    width: int = Field(ge=MIN_SIZE, le=MAX_SIZE)
    height: int = Field(ge=MIN_SIZE, le=MAX_SIZE)
    levels: int = 2
    dither: Literal["ordered", "floyd"] = "ordered"
    image_format: Literal["png", "bmp", "png8"] = "png"
    # The picture turned clockwise by this much before it is sent, for a
    # panel whose own pixels are portrait and that is read on its side (an
    # e-reader, eink/readers.py). 90 and 270 draw the face at height x width.
    rotation: Literal[0, 90, 180, 270] = 0
    room_id: str | None = Field(default=None, max_length=64)
    # The window board whose settings the face reads (weather, calendars,
    # tiles). None: the room's board, else the house's own context.
    board_id: str | None = Field(default=None, max_length=64)
    refresh: RefreshSettings = Field(default_factory=RefreshSettings)
    # A band along the bottom of the face: one of `notes` a day, in turn, or
    # `note_override` instead while it is set. Nothing drawn when both are empty.
    notes: list[str] = Field(default_factory=list)
    note_override: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)
    # The language its face is drawn in (core/languages.py `screen_choice`):
    # None uses the house's.
    locale: str | None = Field(default=None, max_length=35)
    # Larger type for the lists, notes and footer (eink/render.py): for a display
    # read from across a room or by someone who reads large print.
    large_text: bool = False

    # TRMNL: the device's MAC (its `ID` header) and the code it shows.
    mac: str | None = Field(default=None, pattern=MAC_PATTERN)
    code: str | None = Field(default=None, max_length=CODE_LENGTH)

    token_hash: str | None = None
    token_created_at: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    # What the display last said about itself.
    last_seen: str | None = None
    firmware: str | None = Field(default=None, max_length=64)
    battery_voltage: float | None = None
    battery_percent: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    rssi: int | None = None
    # What it was last told: the refresh and why ("someone in the room").
    last_refresh_seconds: int | None = None
    last_refresh_reason: str | None = Field(default=None, max_length=128)
    last_log_at: str | None = None
    urgent: UrgentLog = Field(default_factory=UrgentLog)
    schema_version: int = EINK_SCHEMA_VERSION

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list) or len(value) > MAX_NOTES:
            raise ValueError(f"notes is a list of at most {MAX_NOTES}")
        return _clean_notes([str(v) for v in value])

    @field_validator("note_override", mode="before")
    @classmethod
    def _override(cls, value: object) -> str | None:
        text = " ".join(str(value).split()) if value is not None else ""
        return text or None

    @field_validator("locale", mode="before")
    @classmethod
    def _language(cls, value: object) -> str | None:
        return validate_screen_locale(value)  # type: ignore[arg-type]

    @field_validator("levels")
    @classmethod
    def _levels(cls, value: int) -> int:
        if value not in LEVELS:
            raise ValueError(f"levels must be one of {LEVELS}")
        return value

    @model_validator(mode="after")
    def _bmp_is_one_bit(self) -> EinkDisplay:
        if self.image_format == "bmp" and self.levels != 2:
            raise ValueError("BMP images are 1-bit: use PNG for grays")
        return self

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def public(self, now: datetime | None = None) -> dict[str, Any]:
        """What the admin sees: never the key's hash."""
        data = self.model_dump(mode="json", exclude={"token_hash"})
        data["has_key"] = self.token_hash is not None
        model = MODELS.get(self.model)
        data["model_name"] = model.name if model else self.model
        data["reader"] = model.reader if model else None
        data["overdue"] = self.overdue(now)
        return data

    def overdue(self, now: datetime | None = None) -> bool:
        """Whether the display has missed its check-ins (#134).

        An e-ink display sleeps between refreshes and wakes when it was told
        to; one that has not come back by twice that interval plus five
        minutes has a flat battery, lost its Wi-Fi or crashed, and its glass
        keeps showing the last face as if nothing had happened — which is
        exactly why the admin has to say so. False when it has never been
        seen or never been told an interval: nothing to be late for.
        """
        if not self.last_seen or not self.last_refresh_seconds:
            return False
        try:
            seen = datetime.fromisoformat(self.last_seen)
        except ValueError:
            return False
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=UTC)
        late_after = self.last_refresh_seconds * 2 + 300
        return ((now or datetime.now(UTC)) - seen).total_seconds() > late_after


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def new_key() -> str:
    return "hfe_" + secrets.token_urlsafe(KEY_BYTES)


def new_reader_mac() -> str:
    """An address for an e-reader to say as its `ID`: locally administered
    (the 02 prefix), so it is never a real device's."""
    return "02:" + ":".join(f"{b:02X}" for b in secrets.token_bytes(5))


def normalise_mac(value: str | None) -> str | None:
    if not value:
        return None
    mac = value.strip().upper().replace("-", ":")
    return mac if len(mac) == 17 else None
