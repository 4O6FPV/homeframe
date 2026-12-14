"""The panel routes' request bodies (api/panels.py) — what each endpoint accepts."""

from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, field_validator

from homeframe.fully.client import FullyError, normalize_host
from homeframe.ha.entity_ids import validate_entity_ids
from homeframe.models.panel import (
    CHARGER_SWITCH,
    ID_PATTERN,
    MAX_OWN_ENTITIES,
    SCREEN_USB_PORT,
    USER_REF,
    BacklightControl,
    BatteryCareMode,
    LookingPolicy,
    PanelUse,
    ScreenPolicy,
    WallWatch,
)
from homeframe.models.profile import PerformanceTier
from homeframe.models.rotation import Transform
from homeframe.models.stay_open import StayOpen
from homeframe.models.text_size import TextSize
from homeframe.pictures.rules import RoomPhotos


class CreatePanelRequest(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    room_id: str | None = Field(default=None, max_length=64)
    # The screen's own board. Omitted, it shows its room's board.
    dashboard_id: str | None = Field(default=None, max_length=64)
    # What this machine can render, when it is already known.
    #
    # Provisioning probes it and writes it, so the usual path needs nothing here.
    # But a board registered by hand, or one the probe guessed wrong about, has to
    # be correctable from the admin rather than by editing a record — and the tier
    # decides the stream budget, the browser flags and how often the agent
    # reports, so a wrong one is not cosmetic.
    performance_tier: PerformanceTier = "auto"
    # Settable at creation, not only afterwards. Registering a bedroom panel
    # and having it default to "never sleeps" until someone remembers a second
    # call is the wrong way round for the one setting that panel exists for.
    screen: ScreenPolicy = Field(default_factory=ScreenPolicy)


def _tablet_address(value: str) -> str:
    """A Fully tablet's address as typed: refused here (a 422) unless it is only
    a host and port (fully/client.py `normalize_host`)."""
    try:
        normalize_host(value)
    except FullyError as exc:
        raise ValueError(str(exc)) from None
    return value


TabletAddress = Annotated[
    str, Field(min_length=1, max_length=128), AfterValidator(_tablet_address)
]


class UpdatePanelRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    # The Homeframe app (#90): a screen for a room, or someone's own app; and
    # whose (an account id), which "personal" needs.
    use: PanelUse | None = None
    user_id: str | None = Field(default=None, pattern=USER_REF)
    screen: ScreenPolicy | None = None
    # A screensaver profile id (models/screensaver.py); "default" or "" for the default.
    screensaver_id: str | None = Field(default=None, max_length=64)
    # Whose photos it shows (#122): "own", "room:<id>", "screen:<id>"; "" or
    # null for the usual (its own albums, else its room's, else its screensaver's).
    photos_from: str | None = Field(default=None, max_length=80)
    room_id: str | None = Field(default=None, max_length=64)
    # null: no board of its own, so it shows its room's board.
    dashboard_id: str | None = Field(default=None, max_length=64)
    performance_tier: PerformanceTier | None = None
    # Which adoptable device it is (#148, panels/devices.py); null or "" clears it.
    device_model: str | None = Field(default=None, max_length=48)
    # Its own relays, buttons and sensors, as Home Assistant entities (#148).
    own_entities: list[str] | None = Field(default=None, max_length=MAX_OWN_ENTITIES)
    mqtt_prefix: str | None = Field(default=None, max_length=128)
    # Fully devices only: tablets move (DHCP) and passwords get re-typed in an
    # Android settings screen, and neither should mean delete-and-re-register.
    # The password is write-only — it goes to the secret store, never into the
    # record and never back out of any endpoint.
    fully_host: TabletAddress | None = None
    fully_password: str | None = Field(default=None, min_length=1, max_length=256)
    # Pi panels only: the screen's USB port for Restart screen; null clears it.
    screen_usb_port: str | None = Field(default=None, pattern=SCREEN_USB_PORT)
    # Restart the screen each time it wakes from rest (needs the port).
    screen_restart_on_wake: bool | None = None
    # Intercom calls to this screen connect without Answer (still chimed, still shown).
    intercom_auto_answer: bool | None = None
    # A tablet's front camera in a live intercom call (#242).
    intercom_camera: bool | None = None
    # A soft chime when a message arrives here (messages/chime.py).
    message_chime: bool | None = None
    # Larger text (models/text_size.py): standard, large or larger.
    text_size: TextSize | None = None
    # The screen's own language (core/languages.py): a tag with a catalog;
    # null or "" goes back to the house's.
    locale: str | None = Field(default=None, max_length=35)
    # Which way up (models/rotation.py): a wlroots transform; null is "not
    # set", which leaves the screen as it was installed.
    rotation: Transform | None = None
    # Seconds without a touch before the screen goes back home; 0 is never.
    home_after_s: int | None = Field(default=None, ge=0, le=3600)
    # Take no touch at all (#222, models/panel.py).
    ignore_touch: bool | None = None
    # Monitor standby over the cable (#246, models/panel.py).
    ddc_power: bool | None = None
    # Who decides about the backlight (#189, models/panel.py `BacklightControl`).
    backlight_control: BacklightControl | None = None
    # Video on this screen itself (#234, models/panel.py `WallWatch`).
    wall_watch: WallWatch | None = None
    # Now Playing on this screen (#202, models/panel.py): false turns it off.
    now_playing: bool | None = None
    # Its own speakers kept while its sound plays in rooms (#265, models/panel.py).
    sound_keep_speakers: bool | None = None
    # What stays open through it (models/stay_open.py); null follows the house.
    home_stay_open: list[StayOpen] | None = Field(default=None, max_length=10)
    # Battery care: the tablet's own charge limit (`builtin`), a smart plug
    # (`smart_plug`) or nothing (`off`). For a smart plug (panels/battery.py),
    # the tablet charger's plug, a Home Assistant switch (null clears it), and
    # the band its charge is kept in. The record checks the band has room for
    # hysteresis.
    battery_care: BatteryCareMode | None = None
    charger_switch: str | None = Field(default=None, pattern=CHARGER_SWITCH, max_length=255)
    charge_low: int | None = Field(default=None, ge=5, le=90)
    charge_high: int | None = Field(default=None, ge=15, le=100)
    # --- Who's looking (rules/looking.py): the whole policy, as one object ---
    looking: LookingPolicy | None = None


class HeartbeatRequest(BaseModel):
    memory_mb: float | None = Field(default=None, ge=0, le=1_000_000)
    fps: float | None = Field(default=None, ge=0, le=1000)
    screen_state: str | None = Field(default=None, max_length=32)



class FullyTestRequest(BaseModel):
    """Reach a tablet before registering it — the probe-before-install rule."""

    host: TabletAddress
    # Write-only, used for the length of one request. Fully passwords are set
    # by a person in an Android settings screen, so no minimum is imposed here
    # beyond "present".
    password: str = Field(min_length=1, max_length=256)


class CreateFullyRequest(BaseModel):
    """Register an Android tablet running Fully Kiosk as a panel.

    The same record a Pi panel gets, plus where Fully's admin API answers and
    its password. The password goes straight to the secret store; it is never
    persisted anywhere else and never returned.
    """

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    host: TabletAddress
    password: str = Field(min_length=1, max_length=256)
    room_id: str | None = Field(default=None, max_length=64)
    dashboard_id: str | None = Field(default=None, max_length=64)
    screen: ScreenPolicy = Field(default_factory=ScreenPolicy)


class RoomRequest(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    occupancy_sources: list[str] = Field(default_factory=list, max_length=32)
    # The board the room's screens show unless one picks its own. Left out, the
    # room keeps the one it has (a rename must not drop it); null clears it.
    board_id: str | None = Field(default=None, max_length=64, pattern=ID_PATTERN)
    # Where is everyone: left out, the room keeps its own (Room validates).
    floor: str | int | None = None
    cameras: list[str] | None = Field(default=None, max_length=16)
    # The room's photos and photo rules (#122): left out, the room keeps its
    # own; null clears them (each screen shows its own again).
    photos: RoomPhotos | None = None
    # The screen voice uses in this room (#241): left out, the room keeps its
    # own; null clears it (every screen in the room).
    main_screen: str | None = Field(default=None, max_length=80)

    @field_validator("occupancy_sources")
    @classmethod
    def _sources_are_real_ids(cls, sources: list[str]) -> list[str]:
        return validate_entity_ids(sources)


class RemoteTap(BaseModel):
    x: float = Field(ge=0, le=10_000)
    y: float = Field(ge=0, le=10_000)


class ScreenRequest(BaseModel):
    """The admin's Turn on / Turn off (#104)."""

    on: bool


class KeyboardRequest(BaseModel):
    """One keystroke, or one short run of printable text.

    Split rather than merged because they inject differently: printable text
    goes through DevTools' `Input.insertText`, which respects IME and composes
    correctly, while Enter and Backspace have to be dispatched as real key
    events or a page's `keydown` handlers never see them — and a search box
    that ignores Enter is a search box that does not search.
    """

    text: str | None = Field(default=None, max_length=64)
    key: str | None = Field(default=None, max_length=16)
