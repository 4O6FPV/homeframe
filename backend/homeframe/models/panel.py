"""Panel registry — FR-SEC-2, FR-P-6.

A panel is a physical screen. The registry is what lets the promise
hold — "reassign which dashboard it shows, see heartbeat/online status, and
reassign remotely (no keyboard on the Pi)".

Two fields carry most of the weight:

- **`token_hash`.** The device token is shown *once*, at provisioning, and only
  its hash is stored. That means a leaked `panels/` directory does not yield
  working panel credentials, and it means we cannot re-display a token later —
  a deliberate trade, since re-provisioning is cheap and a recoverable
  credential is a permanently exposed one.
- **`dashboard_id` is the screen's own pick, and optional.** Without one the
  screen shows its room's board (`Room.board_id`); a rule's `switch_dashboard`
  is a passing directive, never stored, so there is nothing to "fall back" from
  (the old `default_dashboard_id` is folded in by rules/board_migrate.py).
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from homeframe.core.languages import validate_screen_locale
from homeframe.ha.entity_ids import validate_entity_ids
from homeframe.models.frame import FrameSettings
from homeframe.models.profile import PerformanceTier
from homeframe.models.rotation import Transform, turned_by
from homeframe.models.stay_open import StayOpen, unique
from homeframe.models.text_size import TextSize
from homeframe.pictures.rules import RoomPhotos

PANEL_COLLECTION = "panels"
ROOM_COLLECTION = "rooms"
PANEL_SCHEMA_VERSION = 1

ID_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"

# A panel is considered offline once it has missed several heartbeats. Long
# enough that a brief network blip does not flap the admin display.
OFFLINE_AFTER_SECONDS = 90.0
HEARTBEAT_INTERVAL_SECONDS = 30.0

# 32 bytes of urlsafe randomness: the token lives in a kiosk URL and in the
# panel's local storage, so it must survive being long-lived.
TOKEN_BYTES = 32


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


#: The ways a screen restarts itself, as both device kinds report them
#: (#134): the tablet app's `app` (the app process came back after a crash),
#: `renderer` (the WebView's renderer died and was replaced), `hang` (the app
#: stopped answering and was restarted) and `frozen` (the page stopped and was
#: reloaded); the Pi agent's `kiosk` (the watchdog restarted the browser),
#: `reboot` (the watchdog rebooted the Pi), `agent` (the agent came back after
#: dying) and `wifi` (the radio was reset after minutes offline). A Pi also
#: sends `app` for a browser that crashed and systemd started again.
RESTART_KINDS = ("app", "renderer", "hang", "frozen", "kiosk", "reboot", "agent", "wifi")
RESTART_MAX = 1_000_000


def clean_restarts(value: Any) -> dict[str, int] | None:
    """A device's restart totals, kept to the known kinds and a sane range.

    Unknown kinds are dropped and out-of-range totals clamped — never a
    refused heartbeat: a newer app's new kind must not cost a panel its
    report. Not a dict: not said.
    """
    if not isinstance(value, dict):
        return None
    totals: dict[str, int] = {}
    for kind in RESTART_KINDS:
        raw = value.get(kind)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        totals[kind] = max(0, min(RESTART_MAX, int(raw)))
    return totals


def clean_last_restart(value: Any) -> dict[str, Any] | None:
    """A device's last restart (`{kind, reason, at}`) as the server keeps it.

    One the server cannot read is "not said", never a refused heartbeat.
    """
    if not isinstance(value, dict):
        return None
    kind, at = value.get("kind"), value.get("at")
    if not isinstance(kind, str) or not kind:
        return None
    if isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0:
        return None
    reason = value.get("reason")
    return {
        "kind": kind[:16],
        "reason": reason[:200] if isinstance(reason, str) else "",
        "at": int(at),
    }


class LastRestart(BaseModel):
    """The most recent restart a screen made on its own, and why."""

    kind: str = Field(max_length=16)
    reason: str = Field(default="", max_length=200)
    #: When, in epoch seconds by the device's clock.
    at: int = Field(ge=0)

    @field_validator("reason", mode="before")
    @classmethod
    def _cut_reason(cls, value: Any) -> Any:
        # Cut, never a refused heartbeat.
        if value is None:
            return ""
        return value[:200] if isinstance(value, str) else value

    @field_validator("kind", mode="before")
    @classmethod
    def _cut_kind(cls, value: Any) -> Any:
        return value[:16] if isinstance(value, str) else value


TouchFault = Literal["stream", "off_screen"]
#: Why touch is kept from the kiosk's window system on a Pi or mini PC
#: (agent touchguard.py, the root helper's `kiosk-guard`, #189): the device
#: sent touches nobody made (`stream`) or positions off the screen
#: (`off_screen`) as the kiosk started, the kiosk kept dying (`crash_loop`),
#: or the screen is set to ignore touch (`asked`).
TouchBlock = Literal["stream", "off_screen", "crash_loop", "asked"]


class TouchScreen(BaseModel):
    """One touchscreen as the screen's agent lists it (#233)."""

    name: str = Field(max_length=80)
    link: Literal["usb", "i2c", "other"] = "other"
    watched: bool = False
    blocked: TouchBlock | None = None


#: Who decides about a wall screen's backlight (#189, agent backlight.py
#: `MODES`): Homeframe, until the backlight does not answer (`auto`); nobody,
#: it is never written to and the screen rests on a black page (`leave`);
#: Homeframe, whatever happened before (`control`).
BacklightControl = Literal["auto", "leave", "control"]

#: Whether a wall screen's HDMI or DisplayPort monitor takes its brightness
#: over the cable (DDC/CI, #59; agent ddc.py `STATUSES`): it does (`ok`); no
#: monitor answered (`unsupported`); the screen lacks the tool or the access
#: to ask (`unavailable`); it answered and then stopped, and is left alone
#: (`unanswered`).
MonitorDdc = Literal["ok", "unsupported", "unavailable", "unanswered"]


class DdcMonitor(BaseModel):
    """One monitor that answers DDC/CI, as the screen's agent lists it (#246,
    agent >= 0.7.27, ddc.py `monitors`): which one (its I2C bus, its
    connector and its maker and model, never a serial number), whether it
    still answers, and what its power over the cable is while the screen's
    "Monitor standby" is on: switched (`ok`), not offered by the monitor
    (`unsupported`), or given up after it did not answer on a wake
    (`wake_failed`). `None`: the setting is off, or not known yet."""

    bus: int = Field(ge=0, le=255)
    connector: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=80)
    status: Literal["ok", "unanswered"] = "ok"
    power: Literal["ok", "unsupported", "wake_failed"] | None = None


class PanelHealth(BaseModel):
    """What the panel reports about itself ("panel heartbeat can
    report memory/FPS health")."""

    memory_mb: float | None = None
    fps: float | None = None
    reported_at: str | None = None
    # Which agent is on the machine.
    #
    # Reported on every heartbeat since the agent was written and thrown away
    # here, so the admin could not tell an install from an upgrade — and an
    # upgrade and a fresh install are different operations, one of which
    # rewrites the kiosk unit on a working panel. It also answers "did that
    # deploy actually land", which otherwise needs an SSH session.
    agent_version: str | None = None
    # Whether the browser is answering on its DevTools port. `None` from an
    # agent too old to say, which must not be read as "broken".
    cdp_ok: bool | None = None
    # Whether software can actually power the display, from the agent's own
    # verified attempts. `False` = "off" is black pixels over a lit backlight.
    power_ok: bool | None = None
    # A write to this display's backlight timed out, now or before the
    # agent's start, so the agent leaves the backlight alone and the screen
    # rests on a black page (agent backlight.py `unanswered`, #189). On such
    # a display the touchscreen can misbehave until the power is cut once.
    # `None`: not said (an older agent). This report's word.
    backlight_unanswered: bool | None = None
    # The backlight setting the agent works from (`BacklightControl`; agent
    # >= 0.7.15): the admin says when a change has arrived. `None`: not said
    # (an older agent, which knows no setting). This report's word.
    backlight_mode: BacklightControl | None = None
    # Whether the monitor's brightness is set over its cable (`MonitorDdc`;
    # agent >= 0.7.16). `None`: not said (an older agent, a display with a
    # backlight of its own, one that is left alone). This report's word.
    ddc: MonitorDdc | None = None
    # Each monitor that answers (`DdcMonitor`; agent >= 0.7.27): the admin
    # names the one that stopped answering. `None`: not said, or none. This
    # report's word.
    ddc_monitors: list[DdcMonitor] | None = None
    # The glass check — the subject every field above misses. The desk sat on
    # its near-black night face all day with power_ok, cdp_ok and screen_state
    # all honestly green. page_painting is the agent's paint-probe verdict on
    # whether the page's main thread is demonstrably advancing frames; `None`
    # means "could not be probed", never "broken". screensaver_shown is the
    # resting face the runtime says it is showing (same vocabulary as the
    # runtime's `shown` heartbeat; "awake" when no resting face is up).
    page_painting: bool | None = None
    screensaver_shown: str | None = None
    # The agent's recovery ladder ran out: browser on the GPU-off path,
    # reboots spaced two hours apart, until an admin clears it.
    safe_mode: bool | None = None
    # The Pi switched from labwc to cage by itself (agent compositor.py, #204).
    compositor_fallback: bool | None = None
    # What the touchscreen is doing wrong (agent touchhealth.py, #222):
    # `stream` is touches nobody made, `off_screen` is positions outside the
    # panel's own range. Empty: watched and fine. `None`: not measured (no
    # touchscreen, an older agent). This report's reading, never carried
    # forward. With it when something is wrong: the kernel's name for the
    # device and how many touches a second it sent.
    touch_faults: list[TouchFault] | None = None
    touch_device: str | None = None
    touch_downs_per_s: float | None = None
    # Touch kept from the kiosk's window system before it started, and why
    # (agent touchguard.py, #189). Empty: the guard ran and let touch through.
    # `None`: no guard on this screen (an older agent, a Pi on its own
    # desktop). With it: the device kept away. This report's word.
    touch_blocked: list[TouchBlock] | None = None
    touch_blocked_device: str | None = None
    # Every touchscreen the kernel lists (agent >= 0.7.19, #233): name, how
    # it is connected, whether the agent listens to it, and why the kiosk's
    # guard keeps it away. Empty: none found. `None`: not said (older agent).
    touchscreens: list[TouchScreen] | None = None
    # Running, but can it be seen (agent onscreen.py, #189/#217): False when
    # the browser is up and something says its picture is not reaching the
    # display, with the agent's short reason ("desktop-session:user",
    # "seatd-not-running"). `None`: not said (an older agent, no browser to
    # vouch for). This report's word, never carried forward.
    screen_shown: bool | None = None
    screen_why_not: str | None = None
    # How many times the agent has found the display powered down without
    # asking for it and put it back — a running total, so the server can
    # tell "the same fault, reported again" from "it happened again", and
    # warn only on the second. Carried forward across reports that omit it.
    display_recoveries: int | None = None
    # Every restart the screen made on its own, as running totals since it
    # was installed, by kind (`RESTART_KINDS`), and the last one with its
    # reason (#134). Carried forward like display_recoveries, and for the
    # same reason: the next report's totals are compared with these, and a
    # total that grew is a restart the admin hears about once. `None`: a
    # device too old to say.
    restarts: dict[str, int] | None = None
    last_restart: LastRestart | None = None
    # The part of `restarts` that Homeframe or a person asked for (an update,
    # Device health's Restart), as the server judged each one when its total
    # grew (core/asked_restarts.py, #213), and whether `last_restart` is one
    # of them. The screen's own restarts are `restarts` less these. Kept by
    # the server, never reported by the device.
    restarts_asked: dict[str, int] | None = None
    last_restart_asked: bool = False
    # Free space on the device's root filesystem, in MB (newer agents). A
    # full card is a kiosk that cannot write its profile and an agent that
    # cannot write its state, and nothing said so (resilience drill
    # 2026-11-30). `None`: not said.
    disk_free_mb: float | None = None
    # The device's own vitals for the Device health page (#123), each a
    # reading of this report, never carried forward: a reading from an hour
    # ago presented as now is the lie this record avoids. `None`: not said
    # (an older agent or app, a device that cannot read it).
    #
    # The Wi-Fi signal in dBm (-30 is next to the access point, -80 is barely
    # holding on), and how the device is on the network: `wifi` or
    # `ethernet` (a wired screen has no signal to report, which is not a
    # fault).
    wifi_rssi_dbm: int | None = Field(default=None, ge=-127, le=0)
    network: Literal["wifi", "ethernet"] | None = None
    # The processor's temperature (a Pi's SoC, a TV's thermal zone); a
    # tablet's battery temperature is `AndroidHealth.battery_temp_c`.
    temp_c: float | None = Field(default=None, ge=-40, le=150)
    # Seconds since the device started: a screen that keeps rebooting shows
    # a short uptime long before anyone notices the reboots.
    uptime_s: int | None = Field(default=None, ge=0)
    # How the agent dims and darkens this display (agent backlight.py):
    # `bl_power` and `brightness` are a real backlight; `ddc` is a monitor
    # dimmed over its cable (#59); `dpms` can only power the output down (an
    # HDMI monitor that does not answer DDC/CI), so a dim level is the page's
    # to draw (a Frame's dim, core/frames.py). `None`: not said (no agent, an old one).
    backlight: str | None = Field(default=None, max_length=32)
    # Which way up the picture is, as the agent read it back from the
    # compositor (agent display.py), whether the agent can turn it, why not
    # when it cannot ("no-kiosk-compositor": a desktop's own session, or the
    # kiosk is down; "no-wlr-randr"), and whether touch turns with it (None:
    # no touchscreen). `None` throughout from an agent too old to say.
    display_transform: Transform | None = None
    rotate_ok: bool | None = None
    rotate_why_not: str | None = Field(default=None, max_length=64)
    touch_follows: bool | None = None


#: What a device's vitals may be (#123); a reading outside them is a driver's
#: placeholder (Android's -127 dBm "no signal", a sensor's 255 °C), not news.
VITAL_RANGES: dict[str, tuple[float, float]] = {
    "wifi_rssi_dbm": (-126, -1),
    "temp_c": (-40, 150),
    "uptime_s": (0, 10 * 365 * 86400),
}
NETWORKS = ("wifi", "ethernet")


def sane_vital(name: str, value: Any) -> Any:
    """A device's reading as the server keeps it, or `None` when it is unusable.

    Used where the reports arrive (the agent report, the TV heartbeat) so a
    newer device's odd value is "not said" and never a refused report.
    """
    if name == "network":
        return value if value in NETWORKS else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    low, high = VITAL_RANGES[name]
    if not low <= value <= high:  # NaN compares false, so it is never in range
        return None
    return round(float(value), 1) if name == "temp_c" else int(value)


class FullyDeviceHealth(BaseModel):
    """What an Android tablet says about itself — the only vocabulary it has.

    `PanelHealth` above is written for a Pi: an agent measures frames, memory
    and its own DevTools port and reports them. A Fully Kiosk tablet has no
    agent and cannot measure any of that, so every one of those fields is null
    for a tablet forever — and a row of nulls beside a `screen_connected` that
    can only ever be false reads as a dead panel. It was read that way: a tablet
    with its screen on, the right page loaded and a heartbeat seconds old sat in
    the admin as "No screen", at danger, for as long as anybody cared to look.

    What a tablet *can* say is what `getDeviceInfo` says, so those are its
    rungs, kept separately rather than squeezed into the agent's fields. Each
    one is three-valued on purpose: `None` means the device did not say, which
    is neither healthy nor broken, and rendering it as either is how a health
    display stops being believed.

    No URL is ever recorded here. Both `startUrl` and `currentPage` carry the
    panel's device token, and this record is served to the admin — so the
    question "is the tablet showing our panel?" is answered as a boolean by the
    only code that may hold both URLs.
    """

    # When this was written, whether or not the device answered.
    reported_at: str | None = None
    # Identity, which does not change between polls and is therefore kept even
    # when the tablet stops answering: "which device is this" stays true.
    device_name: str | None = None
    app_version: str | None = None
    # Everything below is what was true at `reported_at`. On a poll that could
    # not reach the device these all go back to `None` rather than standing:
    # a tablet that has not answered for an hour is a tablet whose screen we
    # know nothing about, and saying "screen on" from a stale reading is the
    # exact dishonesty this record exists to avoid.
    battery_level: int | None = None
    plugged_in: bool | None = None
    screen_on: bool | None = None
    # Fully's own app in the foreground. False means something else is on the
    # glass, whatever page Fully is holding behind it.
    foreground: bool | None = None
    # Whether the page on the glass is our panel. `None` when the device did
    # not say — real tablets return an empty `currentPage` while showing the
    # right page perfectly well.
    page_ok: bool | None = None
    # Why the last poll failed, in the words the operator needs, cleared the
    # moment one succeeds. A tablet that is broken must say which rung broke;
    # "unhealthy" on its own sends nobody anywhere.
    unreachable: str | None = None


class KioskDeviceHealth(BaseModel):
    """What an adopted kiosk app says about its screen (kiosk/adapter.py).

    The same three-valued stance as `FullyDeviceHealth`: `None` is "the app
    did not say" (or cannot: Panel Assistant has no battery reading, WallPanel
    no current page), never healthy and never broken. No URL is kept: the
    page an app reports carries the screen's token, so whether it is ours is
    answered as a boolean by the bridge, which holds both.
    """

    reported_at: str | None = None
    app_version: str | None = Field(default=None, max_length=64)
    battery_level: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    screen_on: bool | None = None
    brightness: int | None = Field(default=None, ge=0, le=100)
    page_ok: bool | None = None
    # Why the last look found nothing, in words for the admin; cleared once
    # the app answers again.
    unreachable: str | None = Field(default=None, max_length=300)
    # The voice satellite and speaker the app runs itself (Kiosk Satellite),
    # as Home Assistant entity ids: the screen's page shows them as the app's.
    voice_entity: str | None = Field(default=None, max_length=255)
    speaker_entity: str | None = Field(default=None, max_length=255)
    # Whether Homeframe can send the app a page (Kiosk Satellite: only with
    # its remote admin's token); None where the app's catalog says.
    sets_page: bool | None = None


# What an agent's report may call itself; a mini PC's agent is the Pi's and
# says nothing, so `Panel.platform` reads its processor (`PC_ARCHES`). `ios` is
# the iPhone and iPad app (ios-app/, in development), which speaks the same
# protocol and has none of what the server does to an Android tablet over ADB.
AgentPlatform = Literal["pi", "android", "ios"]
#: The Homeframe apps: they follow the server's directives and keep no schedule
#: of their own (rules/screen.py sends each level), they turn with the device,
#: and nothing of the Linux agent's applies. What only an Android tablet has
#: (ADB, the voice satellite, the camera stream) asks for "android" by name.
APP_PLATFORMS = frozenset({"android", "ios"})
#: The processors of a mini PC, as `uname -m` and Debian name them
#: (provision/hardware.py tiers by the same two).
PC_ARCHES = frozenset({"x86_64", "amd64"})
# "guided_access": the iPhone and iPad app, while iOS's Guided Access holds the
# device to it (the one lock iOS has; the app can see it, never start it).
Lockdown = Literal["device_owner", "home_app", "guided_access", "none"]
# How a wall tablet's battery is kept off 100% (panels/battery.py,
# panels/charge_limit.py): the tablet's own charge limit switched on over ADB,
# a smart plug on its charger, or nothing at all.
BatteryCareMode = Literal["builtin", "smart_plug", "off"]
# Whether the tablet's own charge limit is on, as the server last found it
# over ADB; `unsupported` is a brand whose limit we do not know how to set.
ChargeLimitState = Literal["on", "off", "unsupported", "error"]


class AndroidHealth(BaseModel):
    """What the Homeframe tablet app says about its tablet (docs/TABLET-APP.md).

    The app speaks the Pi agent's protocol, so `health` above carries what the
    two share — screen state, version, touch, the paint probe. These are the
    rungs only a tablet has: a battery that lives on a charger for years, and
    how firmly the app holds the glass. Beside `health` rather than in it, for
    the reason `fully_health` is: `record_heartbeat` rebuilds `PanelHealth`
    from every report, and this record is written by the same report but only
    when the app sends it.

    Three-valued like `FullyDeviceHealth`: `None` is "the app did not say",
    never healthy and never broken.
    """

    reported_at: str | None = None
    platform: AgentPlatform = "android"
    # Percent, as the battery manager reports it.
    battery: int | None = Field(default=None, ge=0, le=100)
    plugged: bool | None = None
    battery_temp_c: float | None = Field(default=None, ge=-40, le=120)
    # Android's BatteryManager words, lowercased: "good", "overheat", "dead",
    # "over_voltage", "cold", "failure", "unknown". Anything but "good" is a
    # battery somebody should look at (panels/battery.py).
    battery_health: str | None = Field(default=None, max_length=32)
    # How firmly the app holds the glass: device owner (lock task), the home
    # app (immersive, the status bar can still come down), or neither.
    lockdown: Lockdown | None = None
    # The app is what is on the glass. False means something else came to
    # the front, which in home-app lockdown the app puts right by itself.
    app_foreground: bool | None = None
    # The security-camera stream (`Panel.camera_stream`): whether the app is
    # pushing the front camera to its RTSP server right now, and, when it is
    # not but should be, why — a short phrase the app chose ("too hot",
    # "unplugged", "server refused"), never the stream's URL.
    camera_streaming: bool | None = None
    camera_error: str | None = Field(default=None, max_length=120)
    # Motion the app reads off camera frames it is already taking (face wake,
    # the stream) or, with `CameraStream.motion_sensor`, its own: `None`
    # while it has no frames to read. `motion_source` says whose frames:
    # `stream`, `face_wake` or `motion_sensor`.
    motion: bool | None = None
    motion_source: str | None = Field(default=None, max_length=16)
    # Charging right now, from Android's battery status (charging or full).
    # Plugged in but not charging is what a tablet holding at its charge
    # limit says, and also what a failing charger says (panels/battery.py).
    charging: bool | None = None
    # Tablet display care (`Panel.tablet_display`): face wake's state — `off`,
    # `idle` (the screen is in use, so it is not looking), `watching` (its own
    # low-rate camera), `watching_stream` (frames from the security-camera
    # stream) or why it cannot look — the room's light in lux, and what auto
    # brightness put on the glass under the server's `brightness`.
    face_wake: str | None = Field(default=None, max_length=64)
    light_lux: float | None = Field(default=None, ge=0, le=200_000)
    # Something is close to the tablet's proximity sensor; `None` without one,
    # from an older app, and while the kiosk is behind something.
    proximity: bool | None = None
    glass_brightness: int | None = Field(default=None, ge=0, le=100)
    # The tablet's media stream, 0..100: replies, sleep sounds, the page's sounds.
    media_volume: int | None = Field(default=None, ge=0, le=100)
    # Its call stream, 0..100: a live intercom call (app >=0.10.0).
    call_volume: int | None = Field(default=None, ge=0, le=100)
    # The app can hold an intercom call (app ≥0.9.0, intercom/calls.py).
    intercom: bool | None = None
    # The app can send the tablet's front camera in a call, and the tablet has
    # one (app >=0.24.0, intercom/calls.py `_tablet_camera`).
    intercom_camera: bool | None = None
    # The tablet's own charge limit as the server last found it over ADB
    # (panels/charge_limit.py). The server's findings, not the app's: a report
    # carries them forward rather than blanking them (storage/panels.py).
    # `manufacturer` is `ro.product.manufacturer`, lowercased.
    charge_limit: ChargeLimitState | None = None
    manufacturer: str | None = Field(default=None, max_length=64)
    charge_limit_checked_at: str | None = None
    # Whether this server last reached the tablet over ADB, and when it looked
    # (panels/android.py check_adb): the admin's word on whether an install,
    # a grant or a test pass can reach it, before anyone needs one.
    adb_reachable: bool | None = None
    adb_checked_at: str | None = None
    # How the app was installed: `direct` (the server's ADB install, a GitHub
    # release), or a store that updates it, so the server never installs over
    # it: `play` (Google Play) or `amazon` (the Amazon Appstore, #91;
    # core/app_stores.py). `None` from an app before 0.17.
    distribution: Literal["direct", "play", "amazon"] | None = None


# The tablet's front camera pushed to an RTSP server (go2rtc), which Frigate
# then takes as one more camera (panels/tablet_camera.py). The publish URL is
# not here: it may carry a user and password, so it lives in the encrypted
# secret store under `tablet.<id>.camera_url`, like the exit PIN.
CAMERA_RESOLUTION = r"^[1-9][0-9]{2,3}x[1-9][0-9]{2,3}$"


# When the tablet's camera streams: never, always, or only while every
# household person is known to be out (panels/tablet_presence.py).
CameraMode = Literal["off", "always", "away"]


class CameraStream(BaseModel):
    # `enabled` is what it always was, "the camera is on in some mode", kept
    # for an app or a client that predates `mode`; `mode` decides. A record
    # without `mode` is from before it, when on was `always`.
    enabled: bool = False
    mode: CameraMode = "off"
    # The front camera opened for motion alone, when neither the stream nor
    # face wake has it open. Off by default: otherwise motion is only read
    # from frames the camera is already taking.
    motion_sensor: bool = False
    # A camera that runs all day warms a tablet; on battery it would also
    # empty it. Unplugged, the stream stops unless this is turned off.
    only_when_plugged: bool = True
    resolution: str = Field(default="1280x720", pattern=CAMERA_RESOLUTION)
    fps: int = Field(default=5, ge=1, le=30)
    bitrate_kbps: int = Field(default=1200, ge=100, le=8000)
    # A wall screen's camera mounted upside down: its agent turns the picture
    # half a turn before sending it. A tablet's app does not read this.
    upside_down: bool = False
    # A wall screen's picture settings (#242). `sharpness` is 0 to 10, mapped by
    # the agent onto the camera's own range; None leaves the camera as it is.
    # `mains_hz` is the anti-flicker frequency; None follows the house's region.
    sharpness: int | None = Field(default=None, ge=0, le=10)
    mains_hz: Literal[50, 60] | None = None

    @field_validator("resolution")
    @classmethod
    def _sane_size(cls, value: str) -> str:
        width, height = (int(side) for side in value.split("x"))
        if not (160 <= width <= 2592 and 120 <= height <= 1944):
            raise ValueError("resolution is between 160x120 and 2592x1944")
        return value

    @model_validator(mode="before")
    @classmethod
    def _mode_from_enabled(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("mode") is None:
            data = {**data, "mode": "always" if data.get("enabled") else "off"}
        return data

    @model_validator(mode="after")
    def _enabled_from_mode(self) -> CameraStream:
        self.enabled = self.mode != "off"
        return self

    def size(self) -> tuple[int, int]:
        width, height = self.resolution.split("x")
        return int(width), int(height)


# --- Tablet display care (docs/TABLET-APP.md) ---
class TabletDisplay(BaseModel):
    """What the tablet app does for its own glass, on the tablet, per tablet.

    Served to the app as `display` in its agent config (api/agent.py), edited
    on the screen's console (`PUT /api/panels/{id}/android/display`). All on
    by default: none of them sends anything off the tablet.
    """

    # The front camera looks for a face while the screen rests (on-device
    # detection; no frame stored or sent). Woken as a proximity wake is.
    face_wake: bool = True
    # Brightness follows the room's light sensor, never above the server's
    # brightness (day level, or the night dim), and the night face stays dim.
    auto_brightness: bool = True
    # Burn-in care: the page moves one pixel every `burn_in_minutes`, at most
    # `burn_in_px` from where it belongs, while nobody is touching it.
    burn_in_shift: bool = True
    burn_in_minutes: int = Field(default=3, ge=1, le=60)
    burn_in_px: int = Field(default=4, ge=1, le=12)
    # Which way up the screen is held: "auto" turns with the tablet; the rest
    # fix it, for a stand or a case ("_reverse" is the same, upside down).
    orientation: Literal[
        "auto", "landscape", "landscape_reverse", "portrait", "portrait_reverse"
    ] = "auto"
# --- end Tablet display care ---


# --- Tablet voice satellite (docs/TABLET-APP.md) ---
# A wake word's id, as the app's bundled model is named ("okay_nabu").
WAKE_WORD = r"^[a-z0-9_]{1,64}$"
# An ESPHome device name: lowercase letters, digits and hyphens, at most 31.
ESPHOME_NAME = r"^[a-z0-9][a-z0-9-]{0,30}$"


class TabletVoice(BaseModel):
    """The tablet as a Home Assistant voice satellite, on the tablet, per tablet.

    Served to the app as `voice` in its agent config (api/agent.py), edited
    on the screen's console (`PUT /api/panels/{id}/android/voice`). Off by
    default: on, the tablet listens for the wake word itself and sends
    nothing until it hears it, then streams the speech to Assist over the
    ESPHome protocol.
    """

    enabled: bool = False
    # The wake words the app listens for (its bundled models); the second is
    # optional, and is never the first again.
    wake_word: str = Field(default="okay_nabu", pattern=WAKE_WORD)
    second_wake_word: str | None = Field(default="hey_jarvis", pattern=WAKE_WORD)
    # The ESPHome device name the tablet advertises; None is
    # `homeframe-<panel id>` (`device_name`).
    name: str | None = Field(default=None, pattern=ESPHOME_NAME)
    # How readily the tablet wakes (#275): `None` is each wake word model's own
    # cutoff; "more" and "most" wake on less certain sounds, "less" on more
    # certain ones, by the agent's math (agent voice.py `SENSITIVITY`, the app's
    # WakeWords.kt `WakeSensitivity`). A wall's is `ScreenAv.wake_sensitivity`.
    sensitivity: Literal["less", "more", "most"] | None = None

    @model_validator(mode="after")
    def _two_different_words(self) -> TabletVoice:
        if self.second_wake_word is not None and self.second_wake_word == self.wake_word:
            raise ValueError("The second wake word must differ from the first")
        return self

    def device_name(self, panel_id: str) -> str:
        """The name the tablet advertises: `name`, else `homeframe-<panel id>`."""
        if self.name:
            return self.name
        return f"homeframe-{panel_id.replace('_', '-')}".lower()[:31]
# --- end Tablet voice satellite ---


# --- A wall screen's microphone, speaker and camera (#232) ---
class ScreenAv(BaseModel):
    """Which microphone, speaker and camera a wall screen uses, and how loud
    (docs/help/wall-screen-sound.md). Served to the Pi or PC agent as `av`
    (api/agent.py); the agent makes the choices the sound server's defaults.

    `None` for a device is "automatic": a USB device before a built-in one,
    HDMI sound last (agent av.py `pick`); the id is the agent's stable id for
    the device. `None` for a volume leaves the level as it is on the device.
    """

    microphone: str | None = Field(default=None, min_length=1, max_length=200)
    speaker: str | None = Field(default=None, min_length=1, max_length=200)
    camera: str | None = Field(default=None, min_length=1, max_length=200)
    speaker_volume: int | None = Field(default=None, ge=0, le=100)
    microphone_volume: int | None = Field(default=None, ge=0, le=100)
    # The wall's voice satellite hears nothing while this is on (its wake
    # words and name are `Panel.tablet_voice`, shared with the tablet app).
    voice_muted: bool = False
    # How readily the wall's satellite wakes: `None` is each wake word
    # model's own cutoff; "more" and "most" wake on less certain sounds,
    # "less" on more certain ones (agent voice.py `SENSITIVITY`).
    wake_sensitivity: Literal["less", "more", "most"] | None = None
    # Live intercom calls on this wall (#242, intercom/calls.py): its page
    # rings, and talks with the microphone and speaker chosen above. Off
    # until the household turns it on.
    intercom: bool = False
    # ... and the other end sees this wall's camera while a call it answered
    # or placed is live. Off until turned on; nothing without `intercom`.
    intercom_camera: bool = False
# --- end wall screen sound ---


# --- Tablet as a speaker (docs/TABLET-APP.md, "The tablet as a speaker") ---
# A Sendspin server's address: ws:// on the home network (the protocol
# encrypts inside it), with a path.
SENDSPIN_URL = r"^wss?://[^\s/?#]+(/[^\s?#]*)?$"


class WallWatch(BaseModel):
    """Watching on the wall screen itself (#234, docs/help/watch-on-a-wall-screen.md).

    Off by default, and only ever on where the hardware has the capability
    (`onscreen_video`, models/tiers.py: the top tier). The page is told only
    when both hold (`watch` in the hello, media/wallwatch.py `served`).

    `youtube` is its own switch because it is the one part that reaches
    outside the house: the embedded player loads from YouTube's
    privacy-enhanced host, and nothing does until this is on.
    """

    enabled: bool = False
    youtube: bool = False
    # What a video starts at, 0 to 100: a wall in a kitchen at the last
    # person's volume is how a film starts at full blast at 6 a.m.
    volume: int = Field(default=40, ge=0, le=100)
    # YouTube's captions on this screen, as the player's CC last left them
    # (#240): chosen on the screen, kept here so a cleared browser or a new
    # kiosk keeps them (media/wallwatch.py `set_youtube_captions`).
    youtube_captions: bool = False


class TabletSpeaker(BaseModel):
    """The tablet as a speaker, per tablet (#85): a Music Assistant player
    over Sendspin, in sync with the house's other speakers, and a
    `media_player` in Home Assistant (the ESPHome device the voice satellite
    is, run for its media player alone while the voice is off).

    Served to the app as `speaker` in its agent config (api/agent.py),
    edited on the screen's console (`PUT /api/panels/{id}/android/speaker`).
    Off by default: on, the tablet keeps a connection open to Music
    Assistant and listens for Home Assistant on its ESPHome port.
    """

    enabled: bool = False
    # Music Assistant's Sendspin server; None is the Music Assistant
    # connection's host on Sendspin's port (8927), else found on the network.
    server_url: str | None = Field(default=None, pattern=SENDSPIN_URL, max_length=255)
    # Dip the music for a few seconds under a chime or a message (messages/chime.py).
    duck: bool = True
# --- end Tablet as a speaker ---


# --- Tablet as a Bluetooth proxy (docs/help/bluetooth-proxies.md, #241) ---
class TabletBluetoothProxy(BaseModel):
    """The tablet as a Home Assistant Bluetooth proxy, per tablet: the
    ESPHome device the voice satellite is also offers passive Bluetooth
    scanning, and Home Assistant takes it as one more Bluetooth adapter
    (room presence with Bermuda, sensors, plant monitors).

    Served to the app as `bluetooth_proxy` in its agent config
    (api/agent.py), edited on the screen's console (`PUT
    /api/panels/{id}/android/bluetooth-proxy`). Off by default: on, the
    tablet scans only while Home Assistant is connected and asks for
    advertisements, in Android's low power mode.
    """

    enabled: bool = False
# --- end Tablet as a Bluetooth proxy ---


# --- Tablet sound levels (docs/TABLET-APP.md) ---
class TabletVolume(BaseModel):
    """How loud each kind of sound is on this tablet, 0..100 each; None is not
    set yet (the app leaves that sound as it was).

    Served to the app as `volume` in its agent config (api/agent.py) and with
    each `volume` directive; set from the screen's Volume sheet or the console
    (`PUT /api/panels/{id}/android/volume`). The media stream is the louder of
    `replies` and `announcements` (`master`), and the app turns the quieter one
    down under it; sleep sounds keep their own level, under that stream.
    """

    # Assist's spoken replies, and the wake/timer sounds with them.
    replies: int | None = Field(default=None, ge=0, le=100)
    # Home Assistant announcements, its media player, intercom messages.
    announcements: int | None = Field(default=None, ge=0, le=100)
    # A live intercom call (Android's call stream).
    calls: int | None = Field(default=None, ge=0, le=100)
    # The level an alarm for this screen gets when it is set without one
    # (alarms/service.py `with_defaults`); an alarm's own volume wins.
    alarms: int | None = Field(default=None, ge=0, le=100)

    def master(self) -> int | None:
        """The media stream's level: the louder of replies and announcements."""
        levels = [v for v in (self.replies, self.announcements) if v is not None]
        return max(levels) if levels else None


VOLUME_KINDS = ("replies", "announcements", "calls", "alarms")
# --- end Tablet sound levels ---


# A Home Assistant switch the server turns on and off to keep a tablet's
# battery in its middle band (panels/battery.py). Only a switch: this is a
# smart plug, and nothing else is ever called through this field.
# (The rest of HA's rule, no leading/trailing/doubled underscores, is the
# validator's: pydantic's regex engine has no look-around.)
CHARGER_SWITCH = r"^switch\.[a-z0-9_]+$"

# An adoptable device's id in the catalog (panels/devices.py).
DEVICE_MODEL = r"^[a-z0-9][a-z0-9_]{0,47}$"
# What a screen's own relays, buttons and sensors are in Home Assistant (#148):
# a relay is a switch or a light, a button press is an event (or a button to
# press), and a wall panel's thermostat, cover output and readings are theirs.
OWN_ENTITY_DOMAINS = frozenset(
    {"switch", "light", "cover", "fan", "climate", "button", "event", "sensor", "binary_sensor"}
)
MAX_OWN_ENTITIES = 12

# Where a tablet's ADB answers once paired: "host:port" (panels/android.py).
ADB_ADDRESS = r"^[A-Za-z0-9.-]{1,64}:[0-9]{1,5}$"


# What drives the glass. `agent` is a Pi running our native screen agent, which
# holds a WebSocket and does its own reporting; `fully` is an Android tablet
# running Fully Kiosk Browser, which has no agent at all — the *server* drives
# its screen over Fully's local REST API and polls it for health. One record
# shape for both, because everything the household cares about (room, dashboard,
# screen policy, health) is identical; only the transport differs.
#
# The Homeframe tablet app is an `agent`: it speaks the Pi agent's protocol and
# says `platform: "android"` in its report (`AndroidHealth`).
#
# `kiosk` is a screen that already runs another kiosk app (FreeKiosk, Kiosk
# Satellite, Panel Assistant, TouchKio, WallPanel) and was adopted as it is (kiosk/,
# docs/ADOPT-KIOSKS.md): like `fully`, the server drives it from this side,
# through the app's own documented interface, and `kiosk_app` says which.
PanelKind = Literal["agent", "fully", "kiosk"]
# The kiosk apps an adopted screen can run (kiosk/apps.py). Fully Kiosk is not
# here: it keeps its own kind, `fully`, and its own bridge (fully/).
KioskAppId = Literal["freekiosk", "kiosk_satellite", "panel_assistant", "touchkio", "wallpanel"]
# What the Homeframe app on this device is for (#90): a screen for a room (the
# wall face, kiosk lock, night mode, alarms, wake word), or one person's own
# app on their phone (their board, opened on demand, no kiosk, no camera or
# microphone). Every record from before is a room screen.
PanelUse = Literal["room", "personal"]
# What the Homeframe app runs on, as it said when it paired (#108): a phone or
# a tablet. The admin calls it by that name (core/screen_status.py).
PanelForm = Literal["phone", "tablet"]
#: A user account's id (api/users.py USER_ID_PATTERN): whose personal app it is.
USER_REF = r"^[a-z0-9][a-z0-9_-]{0,63}$"
# What names an adopted screen to its app: the root of its MQTT topics
# (`freekiosk/lobby`, `touchkio/rpi_ABC123`) or a Home Assistant device id.
# No MQTT wildcard (`+`, `#`), no spaces, no leading or doubled slash.
# Or a FreeKiosk reached through its REST API (kiosk/freekiosk_rest.py):
# `rest:<host>:<port>`, the host a name of up to 253 characters or an IPv6
# address in brackets.
KIOSK_REF = (
    r"^[A-Za-z0-9_.:-]{1,64}(/[A-Za-z0-9_.:-]{1,64}){0,3}$"
    r"|^rest:(\[[0-9a-f:.]{2,45}\]|[a-z0-9_.-]{1,253}):[0-9]{1,5}$"
)


# `ambient` is the resting state a panel actually wears — time, weather, who is
# home, and anything wrong — as against `clock`, which is a clock on black, and
# `black`, which is the page switched off behind a lit backlight.
# `night` is the bedroom answer and `dim` is its blunter cousin. `dim` keeps
# the dashboard and lowers the backlight, which is still cameras and graphs and
# six domain colors at eight per cent. `night` replaces the page with a
# near-black face: the time, and three or four outlined things you can press
# without looking. Everything below applies to both.
#
# `dim` is the bedroom answer, and it is not the same as any of the others.
# `off` is unusable at 3am — you cannot see whether you left the garage open
# without waking the panel and being blinded by it. `black` and `clock` show
# nothing you can press. `dim` leaves the dashboard exactly where it was and
# drops the backlight, so a glance is enough and a tap works first time.
#
# `photos` turns the idle panel into a picture frame: the family album,
# full-bleed, on a slow rotation, with a small clock in a corner. An idle mode
# rather than a night one by intent — it is what a hallway or kitchen panel
# wears in the daytime, not what a bedroom wears at 2am.
ScreenMode = Literal["ambient", "clock", "black", "dim", "night", "off", "photos"]


class OkToWake(BaseModel):
    """An ok-to-wake clock for a child's room (#136), on this screen.

    From the night face's start until the wake time the resting screen shows
    a moon; for `almost_minutes` before the wake time a rising sun; from the
    wake time, for `ok_minutes`, a full sun. A picture and a color for each,
    so a child who cannot read knows whether it is time to get up. Off unless
    turned on: a screen without it behaves as it always did.

    Times are local "HH:MM", as the night window's are. The stage is worked
    out in rules/okwake.py, and again on the screen from the same numbers
    (frontend core/okwake.js), so the picture turns on time even when the
    server cannot be reached at that minute.
    """

    enabled: bool = False
    # Monday to Friday mornings, and Saturday and Sunday mornings.
    weekday_time: str = Field(default="07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekend_time: str = Field(default="07:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    # When the night face starts. None: at the screen's night start
    # (`ScreenPolicy.night_start`). A screen that follows a sleep signal
    # (`night_follows`) starts it earlier, when the signal says asleep.
    start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    # The "almost time" picture, this long before the wake time. 0: none.
    almost_minutes: int = Field(default=15, ge=0, le=60)
    # How long the "OK to get up" picture stays before the screen goes back
    # to what it does by day.
    ok_minutes: int = Field(default=30, ge=5, le=240)
    # The backlight under the night and almost-time pictures, in percent.
    # Never above the screen's own `night_brightness` (rules/okwake.py
    # `face_level`): the lower of the two is what is sent.
    brightness: int = Field(default=5, ge=1, le=100)
    # A Home Assistant light that follows the stages. None: no light is
    # touched. Its brightness at each stage, in percent; 0 turns it off.
    light: str | None = Field(default=None, max_length=255)
    light_night: int = Field(default=0, ge=0, le=100)
    light_almost: int = Field(default=10, ge=0, le=100)
    light_ok: int = Field(default=40, ge=0, le=100)

    @field_validator("start", mode="before")
    @classmethod
    def _no_start_is_none(cls, value: Any) -> Any:
        return value or None

    @field_validator("light")
    @classmethod
    def _light_is_a_light(cls, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        entity_id = validate_entity_ids([entity_id])[0]
        if not entity_id.startswith("light."):
            raise ValueError("ok_to_wake.light must be a light entity")
        return entity_id


class ScreenPolicy(BaseModel):
    """Per-panel screen behavior — the settings that differ room to room.

    A kitchen panel and a bedroom panel want opposite things from the same
    hardware and the same code: the kitchen shows a clock after a long idle and
    wakes when someone walks in, the bedroom goes genuinely dark at night and
    wakes only on a deliberate tap. Encoding that as *rules* would work, but it
    makes a per-room preference into an authoring exercise; it belongs on the
    panel, next to which room the panel is in.

    Times are local "HH:MM" strings rather than UTC instants, because "10pm" is
    what someone means and it should not move twice a year.
    """

    # 0 disables idle behavior entirely.
    idle_seconds: int = Field(default=0, ge=0, le=86_400)
    # Ambient by default: a wall panel spends most of its life idle, and what
    # it looks like idle is what the product looks like.
    idle_mode: ScreenMode = "ambient"
    # What palette the resting screen wears. `dark` regardless of the panel's
    # theme — the default, by direct instruction ("idle seems like always
    # darker makes sense"): a resting screen is a screen at rest, and a bright
    # rectangle on a wall is not rest. `auto` follows the panel's theme and
    # phase (the artifact's per-theme rest tokens); `light` forces the light
    # face.
    idle_appearance: Literal["dark", "auto", "light"] = "dark"

    # Both or neither. A window that wraps midnight is the normal case.
    night_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    night_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    night_mode: ScreenMode = "off"
    # How dim `dim` is, as a percentage of the backlight. Low enough not to
    # light a dark room, high enough to read across one — 10 is a glow, 30 is
    # a lamp. Only consulted for `dim`.
    night_brightness: int = Field(default=12, ge=1, le=100)
    # What the backlight should return to when dim ends, when nothing better
    # is known. The bridge learns the real answer from the device itself and
    # that learning always wins — this is the fallback for the one blind
    # spot: a backend restarted mid-dim, facing a tablet wearing the night
    # level, with no memory of what it wore before. `None` keeps the old
    # behavior (restore to full).
    day_brightness: int | None = Field(default=None, ge=1, le=100)
    # The day's brightness from a Home Assistant entity instead (#85): a lux
    # sensor, a 0-100 number, or a light (rules/brightness.py says how each is
    # read), kept between `brightness_min` and `brightness_max`. Inside its
    # night the screen wears `night_brightness` whatever the entity says. A
    # tablet running the app stops dimming by its own light sensor while this
    # is set (api/agent.py `_display`); a screen that is not driven by an
    # agent (Fully, an adopted kiosk app) does not follow it.
    brightness_follows: str | None = Field(default=None, max_length=255)
    brightness_min: int = Field(default=10, ge=1, le=100)
    brightness_max: int = Field(default=100, ge=1, le=100)
    # How long the panel waits inside the night window before it sleeps.
    #
    # Night used to outrank idle outright — "a bedroom panel at 2am is dark
    # whether or not somebody touched it a minute ago". True at 2am and wrong
    # at 11pm, when you are awake, watching television, and the panel has just
    # replaced itself with a sleeping face while your hand is on it.
    #
    # So the night window changes *how fast* it sleeps, not whether it can be
    # used. A touch brings back the dashboard — dark and desaturated, because
    # it is night — and a minute later it settles back to the face.
    night_idle_seconds: int = Field(default=60, ge=0, le=3600)
    # Night as the house knows it, not as the clock guesses it.
    #
    # Home Assistant already decides whether the household is asleep — the
    # bedroom's sleep state machine, `input_select.sleep_state` (awake /
    # watching / drowsy / asleep) — and the panels ignored it: five places
    # each decided "night" on their own (the plan's Phase 2 finding). With an
    # entity here, its states in `night_states` are night, early bedtime and
    # all, and a state in `wake_states` that *changed inside the window*
    # (somebody got up at six) is day. Anything else inside the window is the
    # window's call: `watching` at 23:00 is somebody in bed with the TV on,
    # not somebody up, and sleep detection that missed bedtime leaves
    # sleep_state reading the `awake` it was set to that morning.
    night_follows: str | None = Field(default=None, max_length=255)
    night_states: list[str] = Field(
        default_factory=lambda: ["asleep"], max_length=8
    )
    wake_states: list[str] = Field(
        default_factory=lambda: ["awake"], max_length=8
    )
    # How long a wake state must hold inside the night window before it ends
    # the night, and only after the entity read a night state this night
    # (#105): the house's sleep_state flapped awake <-> watching twenty times
    # one night and woke the Frame each time. 0 counts a wake at once (still
    # only after asleep).
    wake_hold_minutes: int = Field(default=5, ge=0, le=120)

    # Presence entities that wake the panel — an mmWave sensor sees someone
    # walk in before they reach the glass, which is the difference between a
    # panel that is useful on arrival and one you have to prod first.
    wake_on: list[str] = Field(default_factory=list, max_length=8)
    # Motion waking a *bedroom* panel at 3am is exactly wrong, so presence-wake
    # is opt-out per window rather than global.
    wake_on_during_night: bool = False
    # Keep the screen up for as long as `wake_on` says somebody is there.
    #
    # USER-REPORTED: "we don't want tablets to sleep if there is motion, or
    # make that configurable from the admin side."
    #
    # Presence-wake alone is EDGE-triggered — it fires when a sensor goes to
    # `on` and never again. Stand still in the kitchen reading a recipe and the
    # sensor stays `on`, no change is emitted, nothing refreshes the activity
    # clock, and the panel idles out from under you. Walking about keeps it lit
    # only because walking about keeps re-triggering the sensor.
    #
    # With this on, the idle clock is also held down while any `wake_on` entity
    # reads `on`, so a still person counts as a present one. When they leave,
    # the sensor clears and the normal `idle_seconds` countdown starts from
    # that moment rather than from the last twitch.
    #
    # Off by default because it is a real behavior change for every existing
    # panel, and because a sensor stuck `on` would otherwise pin a screen at
    # full brightness forever with nothing in the UI explaining why. Night is
    # unaffected: this defers to `wake_on_during_night` exactly as waking does.
    stay_awake_while_present: bool = False

    # Wake for a Severe or Extreme official weather alert when its attention
    # card is raised for this screen's room (standalone/weather_alerts.py
    # `Announcer`). Off by default: nothing wakes a screen that did not ask.
    # No sound and no brightness change; the idle rule rests it again.
    wake_for_weather: bool = False
    # In the screen's quiet hours (its night, or its room asleep) it stays
    # dark even so, unless this is on, and then only for an Extreme alert:
    # a bedroom's default is to be left alone.
    wake_for_weather_at_night: bool = False

    # The ok-to-wake clock for a child's room (#136). Off by default.
    ok_to_wake: OkToWake = Field(default_factory=OkToWake)

    @field_validator("wake_on")
    @classmethod
    def _wake_entities_are_real_ids(cls, wake_on: list[str]) -> list[str]:
        # One malformed id here used to poison the shared `subscribe_entities`
        # for every panel; refusing it at the boundary is the cheap half of
        # the guard (the state store filters what still reaches it).
        return validate_entity_ids(wake_on)

    @field_validator("night_follows", "brightness_follows")
    @classmethod
    def _night_entity_is_a_real_id(cls, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        return validate_entity_ids([entity_id])[0]

    @model_validator(mode="after")
    def _night_window_is_complete(self) -> ScreenPolicy:
        if bool(self.night_start) != bool(self.night_end):
            raise ValueError("night_start and night_end must be set together")
        if self.brightness_min > self.brightness_max:
            raise ValueError("brightness_min cannot be above brightness_max")
        if self.ok_to_wake.enabled and not (self.ok_to_wake.start or self.night_start):
            raise ValueError(
                "ok_to_wake needs a start time, or a night window on the screen"
            )
        return self

    @property
    def has_night_window(self) -> bool:
        return bool(self.night_start and self.night_end)

    def is_night(self, now: time) -> bool:
        """Whether `now` falls in the night window, wrapping midnight."""
        if not self.has_night_window:
            return False
        start = _parse_hhmm(self.night_start)
        end = _parse_hhmm(self.night_end)
        if start is None or end is None:
            return False
        if start <= end:
            return start <= now < end
        # Wraps midnight: 22:00 -> 07:00.
        return now >= start or now < end

    def window_opened(self, now: datetime) -> datetime | None:
        """When the night window `now` sits in opened, or None outside it."""
        if not self.is_night(now.timetz().replace(tzinfo=None)):
            return None
        start = _parse_hhmm(self.night_start)
        opened = now.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
        # Past midnight in a wrapping window: it opened yesterday evening.
        return opened if opened <= now else opened - timedelta(days=1)

    def window_closes(self, now: datetime) -> datetime | None:
        """When the night window `now` sits in closes, or None outside it —
        the next scheduled change, which a manual "on" at night holds until
        at the latest (rules/screen.py, #104)."""
        if not self.is_night(now.timetz().replace(tzinfo=None)):
            return None
        end = _parse_hhmm(self.night_end)
        closes = now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
        # Before midnight in a wrapping window: it closes tomorrow morning.
        return closes if closes > now else closes + timedelta(days=1)


def _parse_hhmm(value: str | None) -> time | None:
    if not value:
        return None
    try:
        hour, minute = (int(part) for part in value.split(":", 1))
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return time(hour, minute)


# --- Who's looking (rules/looking.py) ---------------------------------------
# Kept in one block, apart from the tablet's own fields, so it merges cleanly.

# A Frigate camera name: what Frigate's config keys a camera by.
FRIGATE_CAMERA = r"^[A-Za-z0-9_-]{1,64}$"


class LookingPolicy(BaseModel):
    """Who is looking at this screen, from Frigate's face recognition.

    `face_camera` is the Frigate camera whose recognized faces count as "at
    this screen": a tablet's own stream, or a room camera facing a wall
    panel. Unset (or `enabled` off), nobody is recognized here. A recognition
    at or above `min_score` wakes the screen and greets the person, at most
    once per `cooldown_minutes` per person, and makes them the screen's viewer
    for a while, so board rules naming them apply.
    """

    enabled: bool = False
    face_camera: str | None = Field(default=None, pattern=FRIGATE_CAMERA)
    min_score: float = Field(default=0.85, ge=0.5, le=1.0)
    cooldown_minutes: int = Field(default=10, ge=1, le=240)
    # A wall screen's own camera (panels/looking_camera.py): its agent sends
    # one small still when something moves in front of it, and Frigate is
    # asked whose face it is. Off, the agent never opens the camera for this.
    own_camera: bool = False

    @property
    def active(self) -> bool:
        return self.enabled and (bool(self.face_camera) or self.own_camera)

    @property
    def uses_own_camera(self) -> bool:
        return self.enabled and self.own_camera


def looking_of(panel: Any) -> LookingPolicy:
    """The panel's policy, whatever shape a `model_construct` record left it in."""
    raw = getattr(panel, "looking", None)
    if isinstance(raw, LookingPolicy):
        return raw
    try:
        return LookingPolicy.model_validate(raw or {})
    except ValueError:
        return LookingPolicy()


# --- end Who's looking --------------------------------------------------------


class KioskTopology(BaseModel):
    """How this panel's browser is supervised — the recovery decision (#130).

    Defaults are the fleet standard (the managed cage unit every panel runs
    since the kitchen migration); a desktop-mode install records its own shape
    at provision time. Served to the agent so 'how do we restart the browser'
    is decided here, once, rather than in a file on each machine — the same
    contract as poll_seconds and the browser flags. The agent's file values
    remain its offline fallback.
    """

    service: str = Field(default="hadash-kiosk.service", max_length=128)
    user_service: bool = False
    restart: str = Field(default="unit", max_length=32)


# A sysfs USB device path below a hub: bus-port, then .port per hub level.
SCREEN_USB_PORT = r"^[0-9]+-[0-9]+(\.[0-9]+)+$"


#: `Panel.photos_from`: "own", "room:<room id>" or "screen:<screen id>".
PHOTOS_FROM = r"^(own|(room|screen):[a-zA-Z0-9][a-zA-Z0-9_-]{0,63})$"


class Panel(BaseModel):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    room_id: str | None = Field(default=None, max_length=64)
    dashboard_id: str | None = Field(default=None, max_length=64)

    # `agent` unless said otherwise, so every record written before tablets
    # existed keeps meaning what it meant.
    kind: PanelKind = "agent"
    # A room's screen, or one person's own app (#90, panels/personal.py). A
    # personal one shows its person's board (their home board, their away
    # board while they are out: rules/presence.py `choose_for_user`), is
    # listed under them in the admin, and gets their messages as their phone.
    use: PanelUse = "room"
    # Whose it is (a user account, auth/users.py), for `use == "personal"`.
    # Kept when it goes back to being a room screen, so switching back and
    # forth never asks again.
    user_id: str | None = Field(default=None, pattern=USER_REF)
    # The Homeframe app: a phone or a tablet, as it said at pairing or on its
    # personal check-in. None for anything else, and for an app paired before
    # it was kept (the admin then reads its WebView's user agent).
    form: PanelForm | None = None
    # Where Fully Kiosk's admin API answers, for `kind == "fully"` only —
    # "host" or "host:port" (2323 when unsaid). The admin *password* is
    # deliberately not here: it lives in the encrypted secret store under
    # `fully.<id>.password`, same rule as the Frigate credentials.
    fully_host: str | None = Field(default=None, max_length=128)
    # For `kind == "kiosk"` only: which app runs the screen, and how that app
    # names it (`KIOSK_REF`). Nothing secret: the screen's kiosk URL, which
    # carries its token, is in the encrypted store under `kiosk.<id>.url`.
    kiosk_app: KioskAppId | None = None
    kiosk_ref: str | None = Field(default=None, pattern=KIOSK_REF)
    # The USB port a Pi panel's screen is powered from, as sysfs names it
    # ("1-1.2": hub 1-1, port 2), for the admin's Restart screen
    # (panels/remote.py). Unset on screens with their own power.
    screen_usb_port: str | None = Field(default=None, pattern=SCREEN_USB_PORT)
    # Restart that screen each time it comes out of rest (rules/screen.py), for
    # a monitor whose controller hangs on the way back: the desk's 7" went
    # black with its port powered, its touch alive and the page drawing, and
    # only a power cut brought it back. Needs `screen_usb_port`.
    screen_restart_on_wake: bool = False
    # An intercom call to this screen connects after its chime, without
    # Answer (intercom/calls.py). Off unless the household turns it on; the
    # red on-call bar shows either way.
    intercom_auto_answer: bool = False
    # A tablet's front camera in a live intercom call (#242): the app sends it
    # while the call is live, never while it rings or on a call that answered
    # itself, and the page says so. Off until turned on. A wall's is
    # `ScreenAv.intercom_camera`.
    intercom_camera: bool = False
    # A soft chime when a message arrives on this screen (messages/chime.py);
    # the house's own setting and a silent message still win.
    message_chime: bool = True
    # Larger text (models/text_size.py): how big this screen draws its words.
    # A person's own step wins on a screen that is theirs (a signed-in phone).
    text_size: TextSize = "standard"
    # The language this screen says its words in (core/languages.py
    # `screen_choice`): None uses the house's. A person's own wins on a
    # screen that is theirs.
    locale: str | None = Field(default=None, max_length=35)
    # Which way up the picture is (models/rotation.py): a wlroots transform,
    # turned by the agent, the page, or (a tablet) not this setting at all.
    # None: not set, so what the screen was installed with stays.
    rotation: Transform | None = None
    # Take no touch at all (#222): the page drops touches
    # (runtime/ignore-touch.js) and the agent neither wakes on one nor counts
    # it as somebody there, so a panel that sends touches nobody made can
    # still be a display. A mouse and a keyboard still work.
    ignore_touch: bool = False
    # Monitor standby (#246): the screen's agent also switches its monitors'
    # own power mode over the cable (DDC/CI, VCP 0xD6; agent ddc.py), in
    # addition to the output's power. Off until somebody turns it on: some
    # monitors need their own button to wake from it. Served to the agent
    # (api/agent.py `served_screen`).
    ddc_power: bool = False
    # Who decides about this screen's backlight (`BacklightControl`, #189):
    # served to the screen's agent (api/agent.py `served_screen`).
    backlight_control: BacklightControl = "auto"
    # Video on this screen itself (#234): off until somebody turns it on.
    wall_watch: WallWatch = Field(default_factory=WallWatch)
    # This screen's sound played in other rooms (#265, music/screen_sound.py),
    # when its own room is one of them: the screen's speakers are silenced
    # and the room's speaker plays, so every room is in step. True keeps the
    # screen's own speakers instead (they run ahead of the other rooms) and
    # leaves the room's speaker out.
    sound_keep_speakers: bool = False
    # Now Playing on this screen (#128, #202): the card above the tiles while
    # music plays in its room, and the quiet line when it rests. On unless
    # somebody turns it off for this screen.
    now_playing: bool = True
    # Go back to the home board after a quiet spell (runtime/home-return.js):
    # this many seconds with no touch closes what is open and returns the
    # screen to its own board's first page. 0 is never. On by default at two
    # minutes: a wall that never rests while people are about sat on the
    # camera page a child opened for hours (issue #56).
    home_after_s: int = Field(default=120, ge=0, le=3600)
    # What stays open through that spell (models/stay_open.py); None follows
    # the house's choice (models/appearance.py).
    home_stay_open: list[StayOpen] | None = Field(default=None, max_length=10)

    # Only the hash is persisted; the token itself is shown once at creation.
    token_hash: str | None = None
    token_created_at: str | None = None
    # The basic view's Home Screen icon (panels/home_link.py, #271): the digest
    # of its own key (a cookie in the icon's browser), when it was paired and
    # last opened, and the count of the pass Safari's page shows now. The key
    # ends with the screen's: a new token, a revoke or a new pairing clears it.
    home_key_hash: str | None = None
    home_key_created_at: str | None = None
    home_last_seen: str | None = None
    home_pass_n: int = Field(default=0, ge=0)

    last_seen: str | None = None
    # The two liveness subjects, split. `last_seen` used to be written by
    # whoever called `record_heartbeat` — the agent, the Fully bridge, *and*
    # the dashboard page's own heartbeat — so any browser holding the panel
    # token kept a dead panel looking alive: the bedroom Pi was off the network
    # for five days with a minutes-old `last_seen`, refreshed by a browser
    # somewhere that still had its URL. `agent_last_seen` is written only by
    # the machine's keeper (the Pi agent, or the Fully bridge standing in as a
    # tablet's agent); `browser_last_seen` is the page saying hello, which is
    # evidence about a browser and nothing else.
    agent_last_seen: str | None = None
    browser_last_seen: str | None = None
    # Someone's own app checking in while it is closed (`/api/agent/personal`,
    # every 15 minutes at most). Its own subject, like the two above: it is
    # not the room screen's service, and must never make one look alive.
    personal_last_seen: str | None = None
    # The page's own user agent, said once per connection: which engine is
    # actually drawing this panel (a tablet's WebView lags its Android).
    browser_ua: str | None = Field(default=None, max_length=300)
    # How far the page's clock is from the server's, in seconds (core/connection.js,
    # from each pong's `now`): a Pi has no clock of its own, and one that boots without
    # NTP shows the wrong time on the wall with nothing else noticing. None: not said.
    browser_clock_skew_s: int | None = None
    health: PanelHealth = Field(default_factory=PanelHealth)
    # The tablet's own report, for `kind == "fully"` only; `None` on a Pi and
    # on a tablet nobody has polled yet.
    #
    # Beside `health` rather than inside it, because `record_heartbeat` builds a
    # fresh `PanelHealth` out of the agent's fields on every report — a device
    # reading nested in there would be erased by the next heartbeat from any
    # source, which is a subtle way of making a health display lie.
    fully_health: FullyDeviceHealth | None = None
    # An adopted kiosk app's report, for `kind == "kiosk"` only.
    kiosk_health: KioskDeviceHealth | None = None
    # The tablet app's own report (`AndroidHealth`); `None` on a Pi, whose
    # agent sends no platform, and on a Fully tablet.
    android: AndroidHealth | None = None
    # The processor the agent runs on, as it last said (`hardware.arch` in
    # its report: "aarch64" on a Pi, "x86_64" on a mini PC). What tells a
    # mini PC from a Pi (`platform`); `None` until an agent says.
    arch: str | None = Field(default=None, max_length=32)
    # Where the tablet's ADB answered at setup ("host:port"), for installing
    # and updating the app (panels/android.py). Not a credential: the server's
    # ADB key is what the tablet trusts.
    adb_address: str | None = Field(default=None, pattern=ADB_ADDRESS)
    # Battery care. A tablet that sits at 100% on a charger for two years
    # swells; one held near 80 does not. `builtin` switches on the tablet's
    # own charge limit over ADB (panels/charge_limit.py), `smart_plug` keeps
    # the charge in a band with the plug below, `off` does neither. A record
    # from before the choice is `smart_plug` if it has a plug, else `builtin`.
    battery_care: BatteryCareMode = "builtin"
    # Smart plug mode (panels/battery.py): the plug the tablet's charger is
    # on, and the band its charge is kept in — off at `charge_high`, on at
    # `charge_low`.
    charger_switch: str | None = Field(default=None, pattern=CHARGER_SWITCH, max_length=255)
    charge_low: int = Field(default=40, ge=5, le=90)
    charge_high: int = Field(default=80, ge=15, le=100)
    # The security-camera stream's settings (`CameraStream`); its URL is a
    # secret (panels/tablet_camera.py). Off until somebody turns it on.
    camera_stream: CameraStream = Field(default_factory=CameraStream)
    # --- Tablet display care: face wake, auto brightness, burn-in shift ---
    tablet_display: TabletDisplay = Field(default_factory=TabletDisplay)
    # --- Tablet voice satellite: wake words, the ESPHome name ---
    tablet_voice: TabletVoice = Field(default_factory=TabletVoice)
    # --- A wall screen's microphone, speaker, camera and volumes (#232) ---
    av: ScreenAv = Field(default_factory=ScreenAv)
    # --- Tablet as a speaker: Music Assistant (Sendspin), a media player ---
    tablet_speaker: TabletSpeaker = Field(default_factory=TabletSpeaker)
    # --- Tablet as a Bluetooth proxy (#241) ---
    tablet_bluetooth_proxy: TabletBluetoothProxy = Field(default_factory=TabletBluetoothProxy)
    # --- Tablet sound levels: replies, announcements, calls, alarms ---
    tablet_volume: TabletVolume = Field(default_factory=TabletVolume)
    # MQTT topic prefix the Pi's screen agent publishes under (FR-P-1).
    mqtt_prefix: str | None = Field(default=None, max_length=128)
    screen_state: str | None = Field(default=None, max_length=32)
    screen: ScreenPolicy = Field(default_factory=ScreenPolicy)
    # The screensaver profile this wall uses (models/screensaver.py); None is the
    # default. Its idle fields in `screen` are written from the profile.
    screensaver_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    # Whose photos and photo rules this screen shows (#122, core/frames.py
    # `photo_plan`). None: its own Frame albums, else its room's photos, else
    # its screensaver's. "own": never the room's. "room:<id>" or
    # "screen:<id>": the same as that room or that screen ("Same as").
    photos_from: str | None = Field(default=None, pattern=PHOTOS_FROM)
    kiosk: KioskTopology = Field(default_factory=KioskTopology)
    # What this *machine* can afford to render, as opposed to what its screen
    # is shaped like.
    #
    # The tier lived only on the device profile, which describes a screen —
    # 1920x1080 at 315 PPI — and says nothing about the board driving it. Two
    # panels can share a profile and be a Pi 5 and a Pi 3. The desk kiosk is
    # exactly that: a `tablet`-class profile, which resolves to `standard`,
    # on a Pi 3 with 856MB that needs `low`.
    #
    # The probe already works this out from the model and the RAM, and had
    # nowhere to put the answer. Set at install time; `auto` means fall back to
    # the profile, so panels nobody has probed behave as before.
    performance_tier: PerformanceTier = "auto"

    # --- A device somebody already owned (#148, panels/devices.py) ---
    # Which device this screen is, when it is one of the adoptable ones (a
    # wall panel, a photo frame): its catalog id. The screen's page then says
    # the device's limits, and an `auto` tier takes the device's (panels/tiering.py).
    device_model: str | None = Field(default=None, pattern=DEVICE_MODEL)
    # The device's own relays, buttons and sensors, as the Home Assistant
    # entities its integration made (a Shelly Wall Display's relay, an NSPanel
    # Pro's two). Homeframe drives none of them itself: the room's board
    # offers them as tiles (core/window_plan.py), through Home Assistant.
    own_entities: list[str] = Field(default_factory=list, max_length=MAX_OWN_ENTITIES)
    # --- end #148 ---

    # --- Who's looking (rules/looking.py) ---
    looking: LookingPolicy = Field(default_factory=LookingPolicy)
    # --- end Who's looking ---

    # --- Frame (models/frame.py) ---
    # Set: this screen is a Frame, a display-only photo frame. It always shows
    # the built-in frame board, filled from these settings (core/frames.py).
    frame: FrameSettings | None = None
    # --- end Frame ---

    #: Moved on by each edit in the admin (storage/json_store.py `Edit`); an
    #: edit sent from an older one is refused rather than saved over this.
    revision: int = Field(default=0, ge=0)
    schema_version: int = PANEL_SCHEMA_VERSION

    @model_validator(mode="before")
    @classmethod
    def _battery_care_from_the_plug(cls, data: Any) -> Any:
        # A record written before the choice: a tablet with a plug was being
        # cared for by it, and goes on being so.
        if isinstance(data, dict) and "battery_care" not in data:
            mode = "smart_plug" if data.get("charger_switch") else "builtin"
            return {**data, "battery_care": mode}
        return data

    @field_validator("locale", mode="before")
    @classmethod
    def _screen_language(cls, value: object) -> str | None:
        return validate_screen_locale(value)  # type: ignore[arg-type]
    @field_validator("home_stay_open")
    @classmethod
    def _stay_open_once_each(cls, values: list[str] | None) -> list[str] | None:
        return unique(values)

    @field_validator("own_entities")
    @classmethod
    def _own_entities_are_real_ids(cls, values: list[str]) -> list[str]:
        seen: list[str] = []
        for value in validate_entity_ids(values):
            if value.split(".", 1)[0] not in OWN_ENTITY_DOMAINS:
                raise ValueError(
                    f"{value!r} is not a relay, button or sensor a screen can have "
                    f"(one of: {', '.join(sorted(OWN_ENTITY_DOMAINS))})"
                )
            if value not in seen:
                seen.append(value)
        return seen

    @field_validator("charger_switch")
    @classmethod
    def _charger_is_a_real_id(cls, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        return validate_entity_ids([entity_id])[0]

    @model_validator(mode="after")
    def _charge_band_has_room(self) -> Panel:
        # The band is the hysteresis: a plug switched off at 80 and on at 78
        # would click every few minutes for the life of the tablet.
        if self.charge_high - self.charge_low < 10:
            raise ValueError("charge_high must be at least 10 above charge_low")
        return self

    @property
    def personal(self) -> bool:
        """One person's own app (#90): never a wall, never offline-alerted."""
        return self.use == "personal"

    @property
    def platform(self) -> str | None:
        """`pi`, `pc`, `android` or `ios` for an agent panel, `None` for a Fully tablet.

        The tablet app says it is one, and which. The Linux agent is the same
        on a Pi and on a mini PC, so the processor it reports tells them apart: x86-64 is
        a PC. An agent that never said (an old one, or before its first
        report) is a Pi.
        """
        if self.kind != "agent":
            return None
        android = self.android
        # A record loaded via model_construct carries a plain dict here.
        said = android.get("platform") if isinstance(android, dict) else getattr(
            android, "platform", None
        )
        if said in APP_PLATFORMS:
            return said
        return "pc" if (getattr(self, "arch", None) or "").lower() in PC_ARCHES else "pi"

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def public(self) -> dict[str, Any]:
        """Shape the admin UI receives. Never includes the token or its hash."""
        return {
            "id": self.id,
            "revision": self.revision,
            "name": self.name,
            "kind": self.kind,
            "use": self.use,
            "user_id": self.user_id,
            "form": self.form,
            "fully_host": self.fully_host,
            "kiosk_app": self.kiosk_app,
            "kiosk_ref": self.kiosk_ref,
            "screen_usb_port": self.screen_usb_port,
            "screen_restart_on_wake": self.screen_restart_on_wake,
            "intercom_auto_answer": self.intercom_auto_answer,
            "intercom_camera": self.intercom_camera,
            # Whether the tablet can do that, and why not (an app too old, no
            # front camera): null for anything but a tablet with the app.
            "call_camera": _call_camera(self),
            "message_chime": self.message_chime,
            "text_size": self.text_size,
            "locale": self.locale,
            "rotation": self.rotation,
            # Who turns it (models/rotation.py): the admin's row says how.
            "rotation_by": turned_by(self),
            "home_after_s": self.home_after_s,
            "home_stay_open": self.home_stay_open,
            "ignore_touch": self.ignore_touch,
            "ddc_power": self.ddc_power,
            "backlight_control": self.backlight_control,
            "wall_watch": self.wall_watch.model_dump(),
            "now_playing": self.now_playing,
            "sound_keep_speakers": self.sound_keep_speakers,
            "room_id": self.room_id,
            "dashboard_id": self.dashboard_id,
            "photos_from": self.photos_from,
            # The motion tier the install recorded (or "auto"): the Device tab
            # and the support table say it, and it was stored but never shown.
            "performance_tier": self.performance_tier,
            "device_model": self.device_model,
            "own_entities": list(self.own_entities),
            "has_token": self.token_hash is not None,
            "token_created_at": self.token_created_at,
            # The basic view's Home Screen icon, when one is paired: never its key.
            "home_icon": (
                {"created_at": self.home_key_created_at, "last_seen": self.home_last_seen}
                if self.home_key_hash is not None and self.token_hash is not None
                else None
            ),
            "last_seen": self.last_seen,
            # Both subjects, separately, so the admin can say "the browser is
            # here but the agent has been silent since Tuesday" — the exact
            # sentence the merged timestamp made unsayable.
            "agent_last_seen": self.agent_last_seen,
            "browser_last_seen": self.browser_last_seen,
            "personal_last_seen": self.personal_last_seen,
            "browser_ua": self.browser_ua,
            "browser_clock_skew_s": self.browser_clock_skew_s,
            "online": self.is_online,
            "health": self.health.model_dump(mode="json"),
            # The tablet's rungs, in the tablet's words. Null for a Pi panel,
            # which has an agent to speak for it. Same model_construct
            # defensiveness as `screen` below.
            "fully_health": (
                None
                if self.fully_health is None
                else (
                    self.fully_health.model_dump(mode="json")
                    if hasattr(self.fully_health, "model_dump")
                    else dict(self.fully_health)
                )
            ),
            "kiosk_health": (
                None
                if self.kiosk_health is None
                else (
                    self.kiosk_health.model_dump(mode="json")
                    if hasattr(self.kiosk_health, "model_dump")
                    else dict(self.kiosk_health)
                )
            ),
            # What runs the agent (`pi`, `pc`, `android`), and the tablet app's
            # own rungs: battery, lockdown, whether it holds the glass. Null
            # on a Pi and on a mini PC.
            "platform": self.platform,
            "android": (
                None
                if self.android is None
                else (
                    self.android.model_dump(mode="json")
                    if hasattr(self.android, "model_dump")
                    else dict(self.android)
                )
            ),
            "adb_address": self.adb_address,
            "battery_care": self.battery_care,
            "charger_switch": self.charger_switch,
            "charge_low": self.charge_low,
            "charge_high": self.charge_high,
            # The camera stream's settings, never its URL (a secret): the
            # admin's listing adds the URL masked (panels/tablet_camera.py).
            "camera_stream": (
                self.camera_stream.model_dump(mode="json")
                if hasattr(self.camera_stream, "model_dump")
                else dict(self.camera_stream)
            ),
            # --- Tablet display care ---
            "tablet_display": (
                self.tablet_display.model_dump(mode="json")
                if hasattr(self.tablet_display, "model_dump")
                else dict(self.tablet_display)
            ),
            # --- Tablet voice satellite ---
            "tablet_voice": (
                self.tablet_voice.model_dump(mode="json")
                if hasattr(self.tablet_voice, "model_dump")
                else dict(self.tablet_voice)
            ),
            # --- A wall screen's microphone, speaker and camera ---
            "av": (
                self.av.model_dump(mode="json")
                if hasattr(self.av, "model_dump")
                else dict(self.av)
            ),
            # --- Tablet as a speaker ---
            "tablet_speaker": (
                self.tablet_speaker.model_dump(mode="json")
                if hasattr(self.tablet_speaker, "model_dump")
                else dict(self.tablet_speaker)
            ),
            # --- Tablet as a Bluetooth proxy ---
            "tablet_bluetooth_proxy": (
                self.tablet_bluetooth_proxy.model_dump(mode="json")
                if hasattr(self.tablet_bluetooth_proxy, "model_dump")
                else dict(self.tablet_bluetooth_proxy)
            ),
            # --- Tablet sound levels ---
            "tablet_volume": (
                self.tablet_volume.model_dump(mode="json")
                if hasattr(self.tablet_volume, "model_dump")
                else dict(self.tablet_volume)
            ),
            "mqtt_prefix": self.mqtt_prefix,
            "screen_state": self.screen_state,
            # The screen policy, so the admin can EDIT it (#123). It was
            # settable over PATCH since the model existed and readable nowhere,
            # which made "change the timeout" an exercise in editing JSON.
            #
            # A record loaded via model_construct carries this as a plain dict
            # — validation was skipped, so the nested model never came to be.
            # Both shapes serve identically.
            "screen": (
                self.screen.model_dump(mode="json")
                if hasattr(self.screen, "model_dump")
                else dict(self.screen)
            ),
            # --- Who's looking (rules/looking.py) ---
            "looking": looking_of(self).model_dump(mode="json"),
            # --- end Who's looking ---
            # --- Frame ---
            "frame": (
                None if self.frame is None
                else self.frame.model_dump(mode="json")
                if hasattr(self.frame, "model_dump") else dict(self.frame)
            ),
            # The recovery topology (#130), read-only in the admin: it is a
            # fact recorded at install time, not a setting to fiddle.
            "kiosk": (
                self.kiosk.model_dump(mode="json")
                if hasattr(self.kiosk, "model_dump")
                else dict(self.kiosk)
            ),
        }

    @property
    def liveness_seen(self) -> str | None:
        """The timestamp liveness is judged by: the machine's keeper, never
        the page.

        For an `agent` panel that is the Pi agent's report; for a `fully`
        panel it is the bridge's poll, which records under the same subject
        because the bridge *is* that tablet's agent — one derivation, correct
        for both kinds. Records written before the split have only the merged
        `last_seen`; falling back to it is safe now because browser heartbeats
        no longer refresh it, so a dead panel's legacy value ages out instead
        of being kept fresh by a surviving page.
        """
        return self.agent_last_seen or self.last_seen

    @property
    def liveness_age_seconds(self) -> float | None:
        """Seconds since the keeper last reported, `None` for never."""
        stamp = self.liveness_seen
        if not stamp:
            return None
        try:
            seen = datetime.fromisoformat(stamp)
        except ValueError:
            return None
        return (datetime.now(UTC) - seen).total_seconds()

    @property
    def is_online(self) -> bool:
        """FR-P-6: admin shows each panel online/offline.

        Judged by `liveness_seen`, deliberately not by any browser evidence:
        the kitchen's kiosk browser kept heartbeating for three days after its
        agent died, and the admin showed the panel online the whole time.
        """
        age = self.liveness_age_seconds
        return age is not None and age < OFFLINE_AFTER_SECONDS


class Room(BaseModel):
    """Rooms exist so a reactive rule can target "whichever panel is in the
    occupied room" (FR-R-3) rather than a specific panel id."""

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    # Entities whose "on" state means someone is in this room.
    occupancy_sources: list[str] = Field(default_factory=list, max_length=32)
    # The board this room's screens show unless one picks its own
    # (rules/presence.py, the one rule). Usually built by the room window.
    board_id: str | None = Field(default=None, max_length=64, pattern=ID_PATTERN)
    # Where is everyone (where/model.py). The floor ("1", "2", "upstairs"):
    # rooms that share one share a floor, and a move between floors wants
    # more evidence. Unset: no floor, never a floor change.
    floor: str | None = Field(default=None, max_length=32)
    # Frigate cameras that look into this room: a face one of them recognizes
    # puts that person here.
    cameras: list[str] = Field(default_factory=list, max_length=16)
    # This room's photos and photo rules (#122, pictures/rules.py): what its
    # screens show unless one has its own. None: each screen's own.
    photos: RoomPhotos | None = None
    #: The screen voice uses when a request said in this room names no screen
    #: (#241, voice/actions.py `find_screens`): a wall or tablet's id, or
    #: `tv:<id>`. None, or a screen no longer in the room: every screen in it.
    main_screen: str | None = Field(default=None, max_length=80)
    #: Moved on by each edit in the admin (storage/json_store.py `Edit`); an
    #: edit sent from an older one is refused rather than saved over this.
    revision: int = Field(default=0, ge=0)
    schema_version: int = PANEL_SCHEMA_VERSION

    @field_validator("occupancy_sources")
    @classmethod
    def _sources_are_real_ids(cls, sources: list[str]) -> list[str]:
        return validate_entity_ids(sources)

    @field_validator("floor", mode="before")
    @classmethod
    def _floor_text(cls, value: Any) -> str | None:
        if value is None or isinstance(value, bool):
            return None
        text = str(value).strip()
        return text or None

    @field_validator("cameras")
    @classmethod
    def _camera_names(cls, cameras: list[str]) -> list[str]:
        for camera in cameras:
            if not re.fullmatch(FRIGATE_CAMERA, camera):
                raise ValueError(f"{camera!r} is not a Frigate camera name")
        return list(dict.fromkeys(cameras))

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


@dataclass(frozen=True)
class IssuedToken:
    """A freshly minted token: the plaintext exists only in this object."""

    token: str
    hash: str


def _call_camera(panel: Panel) -> dict[str, Any] | None:
    # Imported here: panels/tablet_camera.py imports this module.
    from homeframe.panels.tablet_camera import call_camera

    return call_camera(panel)


def issue_token() -> IssuedToken:
    from homeframe.auth.tokens import hash_token

    token = secrets.token_urlsafe(TOKEN_BYTES)
    # A plain digest, deliberately. 32 random urlsafe bytes need no KDF — a
    # KDF slows down guessing a low-entropy secret, and this one cannot be
    # guessed. The Argon2 verify it replaced was a 44 ms / 64 MiB lever
    # reachable, unauthenticated, by anyone who could reach the port: one
    # verify per presented token per panel, on the event loop.
    return IssuedToken(token=token, hash=hash_token(token))


# Below this a screen's disk is said to be full (status_text, the agent report's
# warning): Chromium's profile and the journal need room to write.
DISK_LOW_MB = 200


def status_text(panel: Panel, *, browser_attached: bool | None) -> str:
    """One phrase for whether this panel's glass is right, worst first.

    For Home Assistant (sensor.<panel>_status) and the morning check-in: the
    admin's pill says the same thing in more words.
    """
    health = panel.health
    if health.safe_mode:
        return "safe mode"
    if health.page_painting is False:
        return "page frozen"
    if health.disk_free_mb is not None and health.disk_free_mb < DISK_LOW_MB:
        return "disk full"
    if browser_attached is False:
        return "no browser"
    if health.power_ok is False:
        return "no power control"
    return "ok"
