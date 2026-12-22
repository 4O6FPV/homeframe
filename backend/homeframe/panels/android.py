"""The Homeframe tablet app over ADB: install, hand over, lock down, update.

A tablet running the app is an ordinary `agent` panel (docs/TABLET-APP.md);
what is different is how the app gets there. This is the TV path
(tv/adb.py is the wire, and the only one) pointed at another package:

- **Its own APK store** at `<data>/tablet/apk`, newest by upload time, never
  mixed with the TV builds — installing a TV launcher on a wall tablet is a
  mistake nothing downstream would catch. A release image's bundled build
  (`/app/tablet-apk`) is copied in at start, keeping its build time.
- **Provisioning hands over the panel's token over ADB**, the way the TV's
  is: minted here, sent with `am start`, stored once the tablet took it. The
  token and the discovery secret never reach a log line or a response —
  anything adb says back is scrubbed of both before it goes anywhere.
- **One operation per tablet at a time.** Two at once (an install and the
  idle queue) is how a TV once ended up holding a token the server did not.
- **Update when idle**, the TV queue's design with its own state: persisted,
  checked every two minutes, installed when nobody has touched the tablet for
  five minutes and its screen is resting.
- **The tablet's own charge limit** (panels/charge_limit.py) is switched on
  at install and provisioning, and checked again about hourly from the
  tablet's report, in the background and under the same one-at-a-time lock.

What the admin's routes (api/android.py) do, without HTTP. Refusals are
core/errors.py's; an `AdbError` not turned into one here is the tablet not
answering, which app.py says as a bad gateway.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
import time
from typing import TYPE_CHECKING, Any

from homeframe.core import app_stores, asked_restarts
from homeframe.core.discovery import discovery_secret
from homeframe.core.env import getenv
from homeframe.core.errors import BadRequest, Conflict, Invalid, NotFound, ServiceError, TooLarge
from homeframe.core.logging import get_logger
from homeframe.models.panel import (
    VOLUME_KINDS,
    AndroidHealth,
    Panel,
    TabletBluetoothProxy,
    TabletDisplay,
    TabletSpeaker,
    TabletVoice,
    TabletVolume,
    issue_token,
    utcnow_iso,
)
from homeframe.panels import charge_limit, devices
from homeframe.storage.json_store import RecordNotFound
from homeframe.tv import adb

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

PACKAGE = "app.homeframe.tablet"
KIOSK_ACTIVITY = f"{PACKAGE}/.KioskActivity"
PROVISION_ACTIVITY = f"{PACKAGE}/.ProvisionActivity"
ADMIN_RECEIVER = f"{PACKAGE}/.AdminReceiver"

BUNDLED_DIR = "/app/tablet-apk"
MAX_APK_BYTES = 500 * 1024 * 1024

# Update when idle: nobody at the glass this long, and checked this often.
IDLE_AFTER_SECONDS = 5 * 60
IDLE_CHECK_SECONDS = 120

# What the app needs and cannot ask a person for on a wall: changing the
# screen timeout and brightness, coming back to the front over another app
# (home-app lockdown), staying alive under Doze, keeping Wireless debugging
# on, and the camera it streams from.
GRANTS: list[tuple[str, str]] = [
    ("write_settings", f"appops set {PACKAGE} WRITE_SETTINGS allow"),
    ("draw_over_apps", f"appops set {PACKAGE} SYSTEM_ALERT_WINDOW allow"),
    ("battery_optimisation", f"dumpsys deviceidle whitelist +{PACKAGE}"),
    # Keeps Wireless debugging on across restarts (the app's AdbKeeper), so
    # updates still reach the tablet; its port moves, which _target finds.
    ("adb_keeper", f"pm grant {PACKAGE} android.permission.WRITE_SECURE_SETTINGS"),
    # The front camera, for the security-camera stream (panels/tablet_camera.py);
    # a wall has nobody to tap Allow.
    ("camera", f"pm grant {PACKAGE} android.permission.CAMERA"),
    # The microphone, for the Home Assistant voice satellite (docs/TABLET-APP.md);
    # the app opens it only when the server turns voice on.
    ("microphone", f"pm grant {PACKAGE} android.permission.RECORD_AUDIO"),
    # Bluetooth scanning, for the Home Assistant Bluetooth proxy (#241); the
    # app scans only when the server turns the proxy on. Android 12 and later:
    # Nearby devices, declared never for location. Before 12 scanning needs
    # the location permission, which the app uses for nothing else.
    ("bluetooth", f'if [ "$(getprop ro.build.version.sdk)" -ge 31 ]; then '
                  f"pm grant {PACKAGE} android.permission.BLUETOOTH_SCAN; else "
                  f"pm grant {PACKAGE} android.permission.ACCESS_FINE_LOCATION; fi"),
    # Notifications (Android 13+ asks for them at run time): the foreground
    # service's notice and the alarm's full-screen ring, which a wall has nobody
    # to allow. Before 13 they need no grant, and `pm grant` would refuse an
    # unknown permission, so it is only asked of 13 and later.
    ("notifications", f'if [ "$(getprop ro.build.version.sdk)" -ge 33 ]; then '
                      f"pm grant {PACKAGE} android.permission.POST_NOTIFICATIONS; fi"),
    # Screen "off" without device owner is a black window the tablet's own
    # timeout then switches off. Awake, the app holds the screen on itself, so
    # the timeout only ever runs when Homeframe said off. A tablet coming from
    # Fully had it at "never": a lit backlight behind black all night
    # (2026-10-31).
    ("screen_timeout", "settings put system screen_off_timeout 120000"),
    # Which app is in front, so the watchdog never covers a system prompt
    # (ADB's "Allow wireless debugging?") that nobody could then answer.
    ("usage_access", f"appops set {PACKAGE} GET_USAGE_STATS allow"),
]

# The PIN that opens the app's hidden exit (five taps in a corner): a secret,
# never in the panel record, a log line or an admin response. Served only in a
# tablet's own agent config (api/agent.py).
EXIT_PIN = re.compile(r"^[0-9]{4,12}$")


def exit_pin_key(panel_id: str) -> str:
    return f"tablet.{panel_id}.exit_pin"


def exit_pin(ctx: AppContext, panel_id: str) -> str | None:
    return ctx.secrets.get(exit_pin_key(panel_id))


def set_exit_pin(
    ctx: AppContext, panel_id: str, pin: str | None, *, actor: str = "admin", request: Any = None
) -> bool:
    """Set (or, with `None`, clear) a tablet's exit PIN; whether one is set now."""
    _panel(ctx, panel_id)
    if pin is None:
        ctx.secrets.delete(exit_pin_key(panel_id))
    else:
        if not EXIT_PIN.fullmatch(pin):
            raise Invalid("The exit PIN is 4 to 12 digits")
        ctx.secrets.set(exit_pin_key(panel_id), pin)
    ctx.audit.record(actor=actor, action="panel.android.exit_pin", target=panel_id,
                     detail={"set": pin is not None}, request=request)
    # The tablet fetches its config again at once rather than at its next refresh.
    ctx.directives.send(panel_id, {"type": "agent_config"})
    return pin is not None


# --- display care -------------------------------------------------------------

DISPLAY_SETTINGS = (
    "face_wake",
    "auto_brightness",
    "burn_in_shift",
    "burn_in_minutes",
    "burn_in_px",
    "orientation",
)


def display_settings(panel: Panel) -> dict[str, Any]:
    """`display` in the tablet's agent config: face wake, auto brightness and
    the burn-in shift (models/panel.py `TabletDisplay`)."""
    current = panel.tablet_display
    settings = (
        current if isinstance(current, TabletDisplay) else TabletDisplay.model_validate(current)
    )
    return settings.model_dump(mode="json")


def set_display(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Change a tablet's display care; absent fields keep what is set. The
    app is asked to read its config again at once."""
    panel = _panel(ctx, panel_id)
    if panel.platform != "android":
        raise Invalid("Only a tablet running the Homeframe app has display care")
    merged = display_settings(panel)
    merged.update({key: sent[key] for key in DISPLAY_SETTINGS if sent.get(key) is not None})
    try:
        settings = TabletDisplay.model_validate(merged)
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0]) from exc
    try:
        ctx.panels.update(panel_id, {"tablet_display": settings.model_dump(mode="json")})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.android.display", target=panel_id,
                     detail=settings.model_dump(mode="json"), request=request)
    ctx.directives.send(panel_id, {"type": "agent_config"})
    # Face wake is one of the motion sensor's eyes: binary_sensor.<tablet>_motion
    # comes and goes with it (mqtt/bridge.py).
    updated = ctx.panels.get(panel_id)
    if updated is not None:
        ctx.mqtt.announce(updated)
    return settings.model_dump(mode="json")


# --- voice satellite ----------------------------------------------------------

VOICE_SETTINGS = ("enabled", "wake_word", "second_wake_word", "name", "sensitivity")


def _voice(panel: Panel) -> TabletVoice:
    current = panel.tablet_voice
    return current if isinstance(current, TabletVoice) else TabletVoice.model_validate(current)


def voice_device_name(panel: Panel) -> str:
    """The ESPHome name this tablet advertises (`homeframe-<panel id>` unless set)."""
    return _voice(panel).device_name(panel.id)


def voice_settings(panel: Panel, ctx: Any = None) -> dict[str, Any]:
    """`voice` in the tablet's agent config: whether it is a voice satellite,
    its wake words, and the ESPHome name it advertises (models/panel.py
    `TabletVoice`), that name resolved as `device_name`.

    On a Kid or a Guest screen (docs/PERMISSIONS.md, "Voice", #68) the voice
    is `scoped` (that profile) when the Homeframe integration routes the
    tablet's satellite through its scoped agent; otherwise it is off whatever
    is stored, with `held_by` (the profile) and `held_why` (profile_off, ended
    or routing). The stored setting is kept and comes back when that changes."""
    settings = _voice(panel)
    out = {**settings.model_dump(mode="json"), "device_name": settings.device_name(panel.id)}
    return _with_state(out, _voice_state(ctx, panel.id))


def _with_state(out: dict[str, Any], state: dict[str, Any] | None) -> dict[str, Any]:
    if state is None or state["mode"] == "full":
        return out
    if state["mode"] == "scoped":
        return {**out, "scoped": state["profile"]}
    return {**out, "enabled": False, "held_by": state["profile"], "held_why": state["why"]}


def _voice_state(ctx: Any, panel_id: str) -> dict[str, Any] | None:
    permissions = getattr(ctx, "permissions", None) if ctx is not None else None
    if permissions is None:
        return None
    return permissions.voice_state(panel_id)


def set_voice(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str = "admin",
    request: Any = None,
    wall: bool = False,
) -> dict[str, Any]:
    """Change a tablet's voice satellite; absent fields keep what is set, and
    `second_wake_word` sent as null is none. The app is asked to read its
    config again at once; `name` sent as "" is back to the default.

    `wall`: a Pi or PC screen's satellite (panels/av.py `set_voice`), which
    keeps the same settings under the same rules."""
    panel = _panel(ctx, panel_id)
    if panel.platform not in ("android", "ios") and not wall:
        raise Invalid("Only a tablet running the Homeframe app can be a voice satellite")
    state = _voice_state(ctx, panel_id)
    if state is not None and state["mode"] == "off" and state["why"] != "routing" \
            and sent.get("enabled"):
        # The profile's voice is off, or the guest's stay has ended
        # (docs/PERMISSIONS.md, "Voice"): turned on under Permissions, not here.
        held = str(state["profile"])
        raise Invalid(
            f"The voice assistant stays off while this screen has the {held.title()} profile "
            "and that profile's voice is off. Turn it on under Permissions first.")
    merged = _voice(panel).model_dump(mode="json")
    for key in VOICE_SETTINGS:
        if key not in sent:
            continue
        if key == "name" and sent[key] == "":
            merged["name"] = None
        elif sent[key] is not None or key in ("second_wake_word", "sensitivity"):
            merged[key] = sent[key]
    try:
        settings = TabletVoice.model_validate(merged)
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0]) from exc
    try:
        ctx.panels.update(panel_id, {"tablet_voice": settings.model_dump(mode="json")})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.android.voice", target=panel_id,
                     detail=settings.model_dump(mode="json"), request=request)
    ctx.directives.send(panel_id, {"type": "agent_config"})
    out = {**settings.model_dump(mode="json"), "device_name": settings.device_name(panel_id)}
    return _with_state(out, _voice_state(ctx, panel_id))


# --- the tablet as a speaker (#85) ---------------------------------------------

SPEAKER_SETTINGS = ("enabled", "server_url")
# Sendspin's port and path on a Music Assistant server (its default; the
# address can be set by hand when it differs).
SENDSPIN_PORT = 8927
SENDSPIN_PATH = "/sendspin"


def _speaker(panel: Panel) -> TabletSpeaker:
    current = panel.tablet_speaker
    return current if isinstance(current, TabletSpeaker) else TabletSpeaker.model_validate(current)


def _music_sendspin_url(ctx: Any) -> str | None:
    """Sendspin on the Music Assistant this server is connected to: its host,
    Sendspin's port. None without a Music Assistant connection."""
    from urllib.parse import urlsplit

    store = getattr(ctx, "music_config", None) if ctx is not None else None
    try:
        connection = store.get() if store is not None else None
    except Exception:  # noqa: BLE001 - a missing address, never a failed config
        return None
    if connection is None:
        return None
    host = urlsplit(connection.base_url).hostname
    if not host:
        return None
    if ":" in host:  # an IPv6 literal
        host = f"[{host}]"
    return f"ws://{host}:{SENDSPIN_PORT}{SENDSPIN_PATH}"


def speaker_settings(panel: Panel, ctx: Any = None) -> dict[str, Any]:
    """`speaker` in the tablet's agent config: whether the tablet is a
    speaker, the name it goes by in Music Assistant (the screen's name), and
    the Sendspin server it connects to, `server_url` as set, else the Music
    Assistant connection's host (null: the app looks on the network)."""
    settings = _speaker(panel)
    return {
        **settings.model_dump(mode="json"),
        "player_name": panel.name[:64],
        "server_url": settings.server_url or _music_sendspin_url(ctx),
    }


#: What the app says its player is doing (`speaker.state` in its report).
SPEAKER_STATES = ("connecting", "connected", "playing")


def heard_speaker(ctx: Any, panel: Panel, said: Any) -> None:
    """The app's report: what its Sendspin player is doing (`{state, server?,
    error?}`), or nothing while the speaker is off on the tablet. Kept for the
    console's Speaker section (`speaker_status`), in memory only: the next
    report says it again."""
    kept = ctx.av.setdefault(panel.id, {})
    state = said.get("state") if isinstance(said, dict) else None
    if state not in SPEAKER_STATES:
        kept.pop("tablet_speaker", None)
        return

    def text(key: str, limit: int) -> str | None:
        value = said.get(key)
        return value.strip()[:limit] or None if isinstance(value, str) else None

    before = (kept.get("tablet_speaker") or {}).get("state")
    kept["tablet_speaker"] = {
        "state": state,
        "server": text("server", 64),
        # Only while it cannot connect; an address in it is not passed on.
        "error": _plain_error(text("error", 120)) if state == "connecting" else None,
        "at": utcnow_iso(),
    }
    if before != state:
        log.info("tablet_speaker_state", panel=panel.id, state=state)


def _plain_error(text: str | None) -> str | None:
    """A connection error without the address it names."""
    if not text:
        return None
    return re.sub(r"\b(?:wss?|https?)://\S+", "the address", text)


def speaker_status(ctx: Any, panel: Panel) -> dict[str, Any] | None:
    """What a tablet's speaker is doing, for the admin: `None` when it is not
    a speaker (or the app has not said yet), else `{state, server, error, at}`
    with `state` one of `SPEAKER_STATES`."""
    if panel.platform not in ("android", "ios") or not _speaker(panel).enabled:
        return None
    return (getattr(ctx, "av", None) or {}).get(panel.id, {}).get("tablet_speaker")


def set_speaker(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Turn the tablet as a speaker on or off, or set its Sendspin server;
    absent fields keep what is set, `server_url` sent as "" or null goes back
    to the Music Assistant connection's. The app reads its config again at once."""
    panel = _panel(ctx, panel_id)
    if panel.platform not in ("android", "ios"):
        raise Invalid("Only a tablet, iPhone or iPad running the Homeframe app can be a speaker")
    merged = _speaker(panel).model_dump(mode="json")
    if sent.get("enabled") is not None:
        merged["enabled"] = bool(sent["enabled"])
    if "server_url" in sent:
        merged["server_url"] = sent["server_url"] or None
    if sent.get("duck") is not None:
        merged["duck"] = bool(sent["duck"])
    try:
        settings = TabletSpeaker.model_validate(merged)
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0]) from exc
    try:
        ctx.panels.update(panel_id, {"tablet_speaker": settings.model_dump(mode="json")})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.android.speaker", target=panel_id,
                     detail=settings.model_dump(mode="json"), request=request)
    ctx.directives.send(panel_id, {"type": "agent_config"})
    updated = ctx.panels.get(panel_id)
    return speaker_settings(updated if updated is not None else panel, ctx)


# --- Bluetooth proxy ------------------------------------------------------------


def _bluetooth_proxy(panel: Panel) -> TabletBluetoothProxy:
    current = getattr(panel, "tablet_bluetooth_proxy", None) or {}
    if isinstance(current, TabletBluetoothProxy):
        return current
    return TabletBluetoothProxy.model_validate(current)


def bluetooth_proxy_settings(panel: Panel) -> dict[str, Any]:
    """`bluetooth_proxy` in the tablet's agent config: whether it offers
    Home Assistant passive Bluetooth scanning on its ESPHome device."""
    return _bluetooth_proxy(panel).model_dump(mode="json")


#: What the app says of its scanner (`bluetooth_proxy` in its report;
#: the app's voice/BluetoothProxy.kt `BleScanState`).
BLUETOOTH_STATES = (
    "waiting", "scanning", "no_permission", "bluetooth_off", "unsupported", "failed",
)


def heard_bluetooth_proxy(ctx: Any, panel: Panel, said: Any) -> None:
    """The app's report: what its Bluetooth proxy is doing, or nothing while
    it is off. Kept in memory for the console (`bluetooth_proxy_status`)."""
    kept = ctx.av.setdefault(panel.id, {})
    if said not in BLUETOOTH_STATES:
        kept.pop("tablet_bluetooth_proxy", None)
        return
    before = (kept.get("tablet_bluetooth_proxy") or {}).get("state")
    kept["tablet_bluetooth_proxy"] = {"state": said, "at": utcnow_iso()}
    if before != said:
        log.info("tablet_bluetooth_proxy_state", panel=panel.id, state=said)


def bluetooth_proxy_status(ctx: Any, panel: Panel) -> dict[str, Any] | None:
    """What a tablet's Bluetooth proxy is doing, for the admin: `None` when
    it is off (or the app has not said yet), else `{state, at}`."""
    if panel.platform != "android" or not _bluetooth_proxy(panel).enabled:
        return None
    return (getattr(ctx, "av", None) or {}).get(panel.id, {}).get("tablet_bluetooth_proxy")


def set_bluetooth_proxy(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Turn the tablet as a Bluetooth proxy on or off. The app reads its
    config again at once; Home Assistant sees the change when the tablet's
    ESPHome device restarts with it, a few seconds later."""
    panel = _panel(ctx, panel_id)
    if panel.platform != "android":
        raise Invalid("Only a tablet running the Homeframe app can be a Bluetooth proxy")
    merged = _bluetooth_proxy(panel).model_dump(mode="json")
    if sent.get("enabled") is not None:
        merged["enabled"] = bool(sent["enabled"])
    settings = TabletBluetoothProxy.model_validate(merged)
    try:
        ctx.panels.update(panel_id, {"tablet_bluetooth_proxy": settings.model_dump(mode="json")})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.android.bluetooth_proxy", target=panel_id,
                     detail=settings.model_dump(mode="json"), request=request)
    ctx.directives.send(panel_id, {"type": "agent_config"})
    return settings.model_dump(mode="json")


# --- sound levels ---------------------------------------------------------------


def _volume(panel: Panel) -> TabletVolume:
    current = panel.tablet_volume
    return current if isinstance(current, TabletVolume) else TabletVolume.model_validate(current)


def volume_settings(panel: Panel) -> dict[str, Any]:
    """`volume` in the tablet's agent config and its `volume` directive: the
    levels as saved, None where none is (models/panel.py `TabletVolume`)."""
    return _volume(panel).model_dump(mode="json")


def _house_alarm_volume(ctx: AppContext) -> int | None:
    from homeframe.alarms.service import alarms_of

    try:
        return int(alarms_of(ctx).defaults()["volume"])
    except Exception:  # noqa: BLE001 - a level to show, never a failure
        return None


def volume_levels(ctx: AppContext, panel: Panel) -> dict[str, int | None]:
    """The levels as the Volume sheet shows them: what is saved, else what the
    tablet reports (its media and call streams), else the house's alarm
    default for `alarms`. None only where nothing is known."""
    saved = _volume(panel)
    health = panel.android
    media = health.media_volume if health is not None else None
    call = getattr(health, "call_volume", None) if health is not None else None
    fallback = {
        "replies": media,
        "announcements": media,
        "calls": call,
        "alarms": _house_alarm_volume(ctx) if saved.alarms is None else None,
    }
    return {
        kind: getattr(saved, kind) if getattr(saved, kind) is not None else fallback[kind]
        for kind in VOLUME_KINDS
    }


def set_volume_levels(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, int],
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Change a tablet's sound levels; absent ones keep what the sheet showed
    (`volume_levels`), so the first change saves the rest as they sounded —
    all but `alarms`, which follows the house's default until it is set. The
    app gets them at once as a `volume` directive, whose `percent` (the media
    stream) an app from before levels still follows."""
    panel = _panel(ctx, panel_id)
    if panel.platform != "android":
        raise Conflict("Only a tablet running the Homeframe app has a volume")
    merged = {**volume_levels(ctx, panel), "alarms": _volume(panel).alarms}
    merged.update({kind: int(sent[kind]) for kind in VOLUME_KINDS if sent.get(kind) is not None})
    try:
        settings = TabletVolume.model_validate(merged)
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0]) from exc
    levels = settings.model_dump(mode="json")
    if levels != volume_settings(panel):
        try:
            ctx.panels.update(panel_id, {"tablet_volume": levels})
        except RecordNotFound as exc:
            raise NotFound("Panel not found") from exc
        ctx.audit.record(actor=actor, action="panel.android.volume", target=panel_id,
                         detail=levels, request=request)
    master = settings.master()
    ctx.directives.volume(panel_id, master, levels=levels)
    return {"percent": master, "levels": levels}


_REFUSED = re.compile(r"\b(error|exception|failure|unknown package|not found|denied)\b", re.I)


# --- the store --------------------------------------------------------------

_configured: str | None = None


def configure(directory: str | os.PathLike[str]) -> None:
    """Pin the tablet data dir (the server passes <settings.data_dir>/tablet)."""
    global _configured
    _configured = os.fspath(directory)


def data_dir() -> str:
    explicit = getenv("TABLET_DATA")
    if explicit:
        return explicit
    if _configured:
        return _configured
    return os.path.join(getenv("DATA_DIR", "/data"), "tablet")


def apk_dir() -> str:
    return os.path.join(data_dir(), "apk")


def apks() -> list[str]:
    """Uploaded tablet APKs, oldest first by upload time (as the TV store)."""
    if not os.path.isdir(apk_dir()):
        return []
    return sorted(
        (name for name in os.listdir(apk_dir()) if name.endswith(".apk")),
        key=lambda name: os.path.getmtime(os.path.join(apk_dir(), name)),
    )


def newest() -> str | None:
    found = apks()
    return found[-1] if found else None


async def save_apk(data: bytes) -> str:
    """Keep an uploaded tablet build; its name."""
    # An APK is a zip: anything else would be installed on every tablet and fail there.
    if not data.startswith(b"PK\x03\x04"):
        raise Invalid("Not an APK")
    if len(data) > MAX_APK_BYTES:
        raise TooLarge("Larger than 500 MB")
    os.makedirs(apk_dir(), exist_ok=True)
    name = f"homeframe-tablet-{time.strftime('%Y%m%d-%H%M%S')}.apk"

    def write() -> None:
        with open(os.path.join(apk_dir(), name), "wb") as fh:
            fh.write(data)

    await asyncio.to_thread(write)
    return name


def seed(bundled_dir: str | None = None) -> list[str]:
    """Copy bundled tablet APKs the store lacks, keeping their build time
    (tv/bundled_app.py's rule: a newer upload still wins)."""
    source = bundled_dir or getenv("TABLET_APK_DIR") or BUNDLED_DIR
    if not os.path.isdir(source):
        return []
    os.makedirs(apk_dir(), exist_ok=True)
    copied = []
    for name in sorted(os.listdir(source)):
        if not name.endswith(".apk") or os.path.exists(os.path.join(apk_dir(), name)):
            continue
        shutil.copy2(os.path.join(source, name), os.path.join(apk_dir(), name))
        copied.append(name)
    if copied:
        log.info("tablet_app_bundled", apks=copied)
    return copied


# --- a tablet ---------------------------------------------------------------

_locks: dict[str, asyncio.Lock] = {}


def _lock(panel_id: str) -> asyncio.Lock:
    return _locks.setdefault(panel_id, asyncio.Lock())


def _panel(ctx: AppContext, panel_id: str) -> Panel:
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    return panel


def _address(panel: Panel, ip: str | None, port: int | None) -> tuple[str, int]:
    """The address given, else the one that answered at setup."""
    known_ip, _, known_port = (panel.adb_address or "").rpartition(":")
    ip = ip or known_ip
    if not ip:
        raise BadRequest("no address yet: give the tablet's IP address & Port")
    port = port or (int(known_port) if known_port.isdigit() else 5555)
    return ip, port


def _remember(ctx: AppContext, panel_id: str, ip: str, port: int) -> None:
    """The address that answered becomes the tablet's, as a TV's does."""
    try:
        ctx.panels.update(panel_id, {"adb_address": f"{ip}:{port}"})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc


async def _target(ctx: AppContext, panel: Panel, ip: str | None, port: int | None) -> str:
    """A connected target for the tablet: the address it answered at last,
    else classic network ADB on 5555, else the port wireless debugging moved
    to. Reached over wireless debugging, adbd is switched to 5555 at once
    (`_hold`), so the next Wi-Fi reconnect does not lose it again."""
    asked = port
    ip, port = _address(panel, ip, port)
    try:
        target = await adb.connect(ip, port)
    except adb.AdbError as exc:
        # An address someone typed is taken as given.
        if asked is not None:
            raise Conflict(str(exc)) from exc
        target = None
        # Classic network ADB, held across Wi-Fi reconnects until a restart.
        if port != adb.TCPIP_PORT:
            with contextlib.suppress(adb.AdbError):
                target = await adb.connect(ip, adb.TCPIP_PORT)
        # Wireless debugging takes a new port at every restart (and comes back
        # off after a Wi-Fi reconnect until someone turns it on). A tablet this
        # server has paired with still trusts its key, so the port it moved to
        # is the one that connects.
        if target is None:
            target = await adb.find_wireless_port(ip)
        if target is None:
            raise Conflict(str(exc)) from exc
    target = await _hold(target, ip)
    port = int(target.rpartition(":")[2])
    if panel.adb_address != f"{ip}:{port}":
        _remember(ctx, panel.id, ip, port)
    _reached(ctx, panel.id, True)
    return target


async def _hold(target: str, ip: str) -> str:
    """Reached on a wireless-debugging port: adbd switched to classic network
    ADB on 5555 (tv/adb.py tcpip), which survives the tablet's Wi-Fi dropping
    and coming back, where wireless debugging turns itself off. The tablet
    living room lost its link mid-pass on 2026-11-28 and could not be reached
    again without a hand on it. On any failure the wireless target stands."""
    if target.rpartition(":")[2] == str(adb.TCPIP_PORT):
        return target
    try:
        held = await adb.tcpip(target, ip)
    except adb.AdbError as exc:
        log.info("adb_tcpip_failed", target=target, reason=str(exc)[:200])
        # The switch may have dropped the wireless link even though 5555 never
        # answered: whatever connects now is the target.
        with contextlib.suppress(adb.AdbError):
            return await adb.connect(ip, int(target.rpartition(":")[2]))
        found = await adb.find_wireless_port(ip)
        if found is None:
            raise Conflict(f"lost {target} switching it to network ADB: {exc}") from exc
        return found
    log.info("adb_tcpip_held", was=target, now=held)
    return held


def _reached(ctx: AppContext, panel_id: str, reachable: bool) -> None:
    """The finding for the admin's status (AndroidHealth.adb_reachable), written
    only when it changed or is due again, so reports do not churn the record."""
    panel = ctx.panels.get(panel_id)
    was = panel.android.adb_reachable if panel is not None and panel.android is not None else None
    if was is reachable and not _adb_due_record(panel):
        return
    with contextlib.suppress(RecordNotFound):
        ctx.panels.record_adb(panel_id, reachable=reachable)


def _adb_due_record(panel: Panel | None) -> bool:
    android = panel.android if panel is not None else None
    checked = android.adb_checked_at if android is not None else None
    return charge_limit._age(checked) >= ADB_RECORD_SECONDS


def _scrub(text: str, *secrets_: str) -> str:
    for secret in secrets_:
        if secret:
            text = text.replace(secret, "***")
    return text


async def check(ctx: AppContext, panel_id: str, ip: str | None, port: int | None) -> dict[str, Any]:
    """The guide's poll: unreachable / unauthorized / offline / ready, never an
    error for the tablet's part (tv/adb.py `check`)."""
    ip, port = _address(_panel(ctx, panel_id), ip, port)
    result = await adb.check(ip, port)
    if result["state"] == "ready":
        _remember(ctx, panel_id, ip, port)
    return result


async def pair(
    ctx: AppContext, panel_id: str, ip: str, pair_port: int, code: str, port: int | None
) -> dict[str, Any]:
    """Wireless debugging's pairing code, then — given the connect port — a check."""
    _panel(ctx, panel_id)
    try:
        await adb.pair(ip, pair_port, code)
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc
    out: dict[str, Any] = {"paired": True}
    if port:
        out["check"] = await adb.check(ip, port)
        if out["check"]["state"] == "ready":
            _remember(ctx, panel_id, ip, port)
    return out


async def install(
    ctx: AppContext, panel_id: str, ip: str | None = None, port: int | None = None
) -> dict[str, Any]:
    """The newest tablet build, `install -r`; the app is put back on the glass
    when it was already running there."""
    async with _lock(panel_id):
        panel = _panel(ctx, panel_id)
        if from_store(panel):
            _queue.discard(panel_id)
            _save_queue()
            raise Conflict(store_says(panel))
        name = newest()
        if name is None:
            raise BadRequest("no tablet APK uploaded")
        target = await _target(ctx, panel, ip, port)
        try:
            # An update stops the app: not the tablet restarting itself (#213).
            asked_restarts.ask("panel", panel_id, "update")
            out = await adb.install_apk(target, os.path.join(apk_dir(), name))
            # The grants again: an install is where the app needs them first
            # (the home-app watchdog draws over other apps), and re-asserting
            # them on an update costs nothing.
            for _grant, command in GRANTS:
                await adb.shell(target, command)
            # Installing kills the running app; a tablet that was showing it
            # must not be left on the launcher underneath.
            if panel.platform == "android":
                await adb.shell(target, f"am start -n {KIOSK_ACTIVITY}")
        except (adb.AdbError, OSError) as exc:
            raise Conflict(str(exc)) from exc
        # The tablet's own charge limit, checked on every install: an update
        # is the one moment the server is sure to be connected.
        await charge_limit.ensure(ctx, panel, target)
        if panel_id in _queue:  # it has the newest build now
            _queue.discard(panel_id)
            _save_queue()
        ctx.events.record(panel_id, "app_installed", apk=name)
        return {"ok": True, "apk": name, "install": out[-200:]}


async def provision(
    ctx: AppContext,
    panel_id: str,
    server_url: str,
    ip: str | None = None,
    port: int | None = None,
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Hand the app this server, the panel's token and the discovery secret.

    The tablet first, then the server: the token is minted, sent over ADB,
    and only stored once `am start` took it, so a provision that fails
    leaves both ends on the old token rather than the server alone on a new
    one. Neither secret is ever logged or returned — adb's own words are
    scrubbed of both before they go anywhere.
    """
    if not server_url.startswith(("http://", "https://")):
        raise Invalid("The server address starts with http:// or https://")
    async with _lock(panel_id):
        panel = _panel(ctx, panel_id)
        target = await _target(ctx, panel, ip, port)
        issued = issue_token()
        secret = discovery_secret(ctx.secrets)
        pin = exit_pin(ctx, panel_id) or ""
        extras = " ".join(
            f"--es {key} {shlex.quote(value)}"
            for key, value in (
                ("server_url", server_url.rstrip("/")),
                ("panel_token", issued.token),
                ("discovery_secret", secret),
                ("panel_id", panel.id),
                *((("exit_pin", pin),) if pin else ()),
            )
        )
        try:
            out = await adb.shell(target, f"am start -n {PROVISION_ACTIVITY} {extras}")
        except adb.AdbError as exc:
            raise Conflict(_scrub(str(exc), issued.token, secret, pin)) from None
        if _REFUSED.search(out):
            raise Conflict(
                "The tablet did not start the app's setup: "
                + _scrub(out, issued.token, secret, pin)[-300:]
            )
        try:
            ctx.panels.rotate_token(panel_id, issued)
            # A tablet from here on, before its first report: the app asks for
            # its config (and its exit PIN) before it reports anything.
            if panel.android is None:
                ctx.panels.update(panel_id, {"android": AndroidHealth().model_dump(mode="json")})
        except RecordNotFound as exc:
            raise NotFound("Panel not found") from exc
        if panel.kind == "fully":
            # Switching from Fully (docs/ADD-A-SCREEN.md): the bridge would
            # bring Fully back to the front until the app's first report
            # makes this panel an agent.
            ctx.fully.pause(panel_id)
        await charge_limit.ensure(ctx, _panel(ctx, panel_id), target)
        ctx.events.record(panel_id, "app_provisioned")
        ctx.audit.record(actor=actor, action="panel.android.provision", target=panel_id,
                         request=request)
        return {"ok": True, "server_url": server_url.rstrip("/")}


def _keeps_its_home(panel: Panel) -> None:
    """Refuse for a device that must keep its maker's home app (#148,
    panels/devices.py `keep_home`: a Shelly Wall Display, which Shelly says
    another home app effectively bricks). Before anything is sent to it."""
    device = devices.get(panel.device_model)
    if device is not None and device.keep_home:
        raise Conflict(
            f"A {device.name} must keep its maker's own home screen: another home app can "
            "leave it unusable. Homeframe runs on it as an ordinary app."
        )


async def make_home(
    ctx: AppContext, panel_id: str, ip: str | None = None, port: int | None = None
) -> dict[str, Any]:
    """The app becomes the default home screen (home-app lockdown). The old
    launcher stays installed; choosing it again is the way back."""
    _keeps_its_home(_panel(ctx, panel_id))
    async with _lock(panel_id):
        target = await _target(ctx, _panel(ctx, panel_id), ip, port)
        try:
            out = await adb.set_home_activity(target, KIOSK_ACTIVITY)
            if _REFUSED.search(out):
                raise Conflict(f"Android did not take the home screen: {out[-300:]}")
            await adb.shell(target, f"am start -n {KIOSK_ACTIVITY}")
        except adb.AdbError as exc:
            raise Conflict(str(exc)) from exc
        ctx.events.record(panel_id, "app_home_set")
        return {"ok": True}


async def restart_app(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    """Device health's Restart (#123): the app stopped and started again over
    ADB, for a tablet whose app has stopped answering or whose page is stuck.
    The tablet itself is not restarted, and its settings stay as they are."""
    async with _lock(panel_id):
        target = await _target(ctx, _panel(ctx, panel_id), None, None)
        try:
            asked_restarts.ask("panel", panel_id, "restart")
            await adb.shell(target, f"am force-stop {PACKAGE}")
            await adb.shell(target, f"am start -n {KIOSK_ACTIVITY}")
        except adb.AdbError as exc:
            raise Conflict(str(exc)) from exc
    ctx.events.record(panel_id, "app_restarted")
    return {"ok": True}


async def webview_debugging(
    ctx: AppContext,
    panel_id: str,
    on: bool,
    ip: str | None = None,
    port: int | None = None,
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Let Chrome DevTools inspect this tablet's board (WebView debugging), or
    stop it. Off in every release build until this says otherwise, per tablet,
    and only over ADB (the app's ProvisionActivity, which only the ADB shell
    may start): a measuring session (the frame probes) turns it on, then off.
    The WebView takes it at once; the app keeps it across restarts."""
    async with _lock(panel_id):
        target = await _target(ctx, _panel(ctx, panel_id), ip, port)
        try:
            out = await adb.shell(
                target,
                f"am start -n {PROVISION_ACTIVITY} --es webview_debug {'on' if on else 'off'}",
            )
        except adb.AdbError as exc:
            raise Conflict(str(exc)) from exc
        if _REFUSED.search(out):
            raise Conflict(f"The tablet did not take it: {out[-300:]}")
        ctx.audit.record(
            actor=actor,
            action="panel.android.webview_debugging",
            target=panel_id,
            request=request,
            detail={"on": on},
        )
        return {"ok": True, "webview_debugging": on}


async def grant(
    ctx: AppContext, panel_id: str, ip: str | None = None, port: int | None = None
) -> dict[str, Any]:
    """The app's permissions, and keeping this server's ADB authorization
    (Android 11+ forgets it after 7 days, and updates would stop)."""
    async with _lock(panel_id):
        target = await _target(ctx, _panel(ctx, panel_id), ip, port)
        granted: dict[str, bool] = {}
        try:
            for name, command in GRANTS:
                out = await adb.shell(target, command)
                granted[name] = not _REFUSED.search(out)
            keeps = await adb.keep_authorized(target)
        except adb.AdbError as exc:
            raise Conflict(str(exc)) from exc
        return {"granted": granted, "keeps_authorization": keeps}


def _accounts(dump: str) -> tuple[int, list[str]]:
    """How many accounts `dumpsys account` lists, and of which kinds — never
    whose: the names are email addresses and stay on the tablet."""
    counts = [int(found) for found in re.findall(r"Accounts:\s*(\d+)", dump)]
    listed = re.findall(r"Account \{name=[^,]*, type=([\w.]+)\}", dump)
    count = sum(counts) if counts else len(listed)
    return count, sorted(set(listed))


async def owner_check(
    ctx: AppContext, panel_id: str, ip: str | None = None, port: int | None = None
) -> dict[str, Any]:
    """Whether Android will accept the app as device owner, and why not.

    It refuses on any tablet with an account signed in or a second user (a
    guest, a work profile); saying which before trying is the difference
    between an instruction and a stack trace.
    """
    target = await _target(ctx, _panel(ctx, panel_id), ip, port)
    return await _owner_check(target)


async def _owner_check(target: str) -> dict[str, Any]:
    try:
        accounts, kinds = _accounts(await adb.shell(target, "dumpsys account"))
        users = len(re.findall(r"UserInfo\{", await adb.shell(target, "pm list users")))
        owners = await adb.shell(target, "dumpsys device_policy")
    except adb.AdbError as exc:
        raise Conflict(str(exc)) from exc
    already = ADMIN_RECEIVER.split("/")[0] in owners and "Device Owner" in owners
    reason = None
    if already:
        reason = None
    elif accounts:
        reason = (
            f"The tablet has {accounts} account{'s' if accounts != 1 else ''} on it"
            + (f" ({', '.join(kinds)})" if kinds else "")
            + ". Android only makes an app device owner on a tablet with no accounts: "
            "remove them in Settings → Passwords & accounts (or reset the tablet), then "
            "check again. Home app lockdown works without this."
        )
    elif users > 1:
        reason = (
            "The tablet has more than one user (a guest or a work profile). Remove the "
            "others in Settings → System → Multiple users, then check again."
        )
    return {
        "accounts": accounts,
        "account_types": kinds,
        "users": users,
        "already": already,
        "eligible": already or reason is None,
        "reason": reason,
    }


async def make_owner(
    ctx: AppContext, panel_id: str, ip: str | None = None, port: int | None = None,
    *, actor: str = "admin", request: Any = None,
) -> dict[str, Any]:
    """`dpm set-device-owner`, after the accounts check says Android will take it."""
    _keeps_its_home(_panel(ctx, panel_id))
    async with _lock(panel_id):
        target = await _target(ctx, _panel(ctx, panel_id), ip, port)
        checked = await _owner_check(target)
        if checked["already"]:
            return {"ok": True, "already": True}
        if not checked["eligible"]:
            raise Conflict(checked["reason"])
        try:
            out = await adb.shell(target, f"dpm set-device-owner {ADMIN_RECEIVER}")
        except adb.AdbError as exc:
            raise Conflict(str(exc)) from exc
        if "Success" not in out:
            raise Conflict(f"Android refused: {out[-300:]}")
        ctx.events.record(panel_id, "app_device_owner")
        ctx.audit.record(actor=actor, action="panel.android.device_owner", target=panel_id,
                         request=request)
        return {"ok": True, "already": False}


async def switch_back(
    ctx: AppContext, panel_id: str, *, base_url: str, actor: str, request: Any
) -> dict[str, Any]:
    """From the app back to Fully Kiosk, for a panel that came from Fully.

    `kind` goes back to `fully` and the token is rotated, which points Fully
    at a fresh kiosk URL and cuts the app off — without that, the app's next
    report would make the panel an agent again. Choosing Fully as the home
    app on the tablet is the person's half (docs/ADD-A-SCREEN.md).
    """
    from homeframe.panels import registry

    async with _lock(panel_id):
        panel = _panel(ctx, panel_id)
        if not panel.fully_host or ctx.fully.client_for(
            panel.model_copy(update={"kind": "fully"})
        ) is None:
            raise Conflict(
                "This screen was never a Fully Kiosk tablet, so there is nothing to go back to."
            )
        try:
            ctx.panels.update(panel_id, {"kind": "fully"})
        except RecordNotFound as exc:
            raise NotFound("Panel not found") from exc
        ctx.fully.resume(panel_id)
        ctx.fully.watch(panel_id)
        _, _, _, note = await registry.rotate_token(
            ctx, panel_id, base_url=base_url, actor=actor, request=request
        )
        ctx.events.record(panel_id, "switched_to_fully")
        return {"ok": True, "note": note}


_checks: set[asyncio.Task] = set()


async def check_charge_limit(ctx: AppContext, panel_id: str) -> str | None:
    """The tablet's own charge limit, checked (and switched on) between
    installs (panels/charge_limit.py); what was found, or `None` when the
    tablet is busy with another operation or could not be reached. Either
    way it is not asked again within the hour."""
    lock = _lock(panel_id)
    if lock.locked():
        # An install or a provision is on it, and checks the limit itself.
        return None
    async with lock:
        panel = ctx.panels.get(panel_id)
        if panel is None:
            return None
        try:
            target = await _target(ctx, panel, None, None)
        except (ServiceError, adb.AdbError) as exc:
            # Not reached: the last finding stands (the limit is a setting on
            # the tablet, kept across restarts), and the next hour tries again.
            log.info("charge_limit_unreachable", panel=panel_id, reason=str(exc)[:200])
            return None
        return await charge_limit.ensure(ctx, panel, target)


# --- the ADB link (wireless debugging, held on 5555) --------------------------

#: How often a reporting tablet's ADB link is looked at while it answers, and
#: while it does not (each look is a connect; a lost link also scans the
#: wireless-debugging ports, so not more often than this).
ADB_CHECK_SECONDS = 30 * 60
ADB_RETRY_SECONDS = 5 * 60
#: A standing finding is written again at most this often.
ADB_RECORD_SECONDS = 6 * 3600
_adb_tried: dict[str, float] = {}


def adb_due(panel: Panel, now: float) -> bool:
    """Whether a report from this tablet should have its ADB link looked at:
    an Android tablet this server has reached before, not looked at lately
    (sooner while it is lost)."""
    if panel.platform != "android" or not panel.adb_address:
        return False
    tried = _adb_tried.get(panel.id)
    if tried is None:
        return True
    lost = panel.android is not None and panel.android.adb_reachable is False
    return now - tried >= (ADB_RETRY_SECONDS if lost else ADB_CHECK_SECONDS)


async def check_adb(ctx: AppContext, panel_id: str) -> bool | None:
    """The tablet reports, so it is on the network: is it reachable over ADB?
    `_target` tries the known address, then 5555, then the wireless-debugging
    ports, and holds what it reaches on 5555. The finding is the admin's
    `adb_reachable`. `None` when another operation is on the tablet (it
    connects itself) or the tablet is unknown."""
    lock = _lock(panel_id)
    if lock.locked():
        return None
    async with lock:
        panel = ctx.panels.get(panel_id)
        if panel is None:
            return None
        try:
            await _target(ctx, panel, None, None)
        except (ServiceError, adb.AdbError) as exc:
            log.info("adb_unreachable", panel=panel_id, reason=str(exc)[:200])
            _reached(ctx, panel_id, False)
            return False
        return True


def check_adb_soon(ctx: AppContext, panel: Panel) -> bool:
    """After a report: look at the tablet's ADB link in the background when it
    is due, so the heartbeat never waits on adb. Whether one was started."""
    now = time.monotonic()
    if not adb_due(panel, now):
        return False
    _adb_tried[panel.id] = now
    task = asyncio.get_running_loop().create_task(check_adb(ctx, panel.id))
    _checks.add(task)
    task.add_done_callback(_check_done)
    return True


def check_charge_limit_soon(ctx: AppContext, panel: Panel) -> bool:
    """After a report: check the tablet's charge limit in the background when
    it is due, so the heartbeat never waits on adb. Whether one was started."""
    now = time.monotonic()
    if not charge_limit.due(panel, now):
        return False
    charge_limit.tried(panel.id, now)
    task = asyncio.get_running_loop().create_task(check_charge_limit(ctx, panel.id))
    _checks.add(task)
    task.add_done_callback(_check_done)
    return True


def _check_done(task: asyncio.Task) -> None:
    _checks.discard(task)
    if not task.cancelled() and task.exception() is not None:
        log.error("tablet_check_failed", error=str(task.exception()))


def adopt_report(ctx: AppContext, panel: Panel) -> Panel:
    """The app's first report on a Fully panel: it is an agent now.

    Same id, room, board and screen policy; Fully stays installed with its
    password kept, so `switch_back` needs nothing re-typed.
    """
    try:
        updated = ctx.panels.update(panel.id, {"kind": "agent"})
    except RecordNotFound:
        return panel
    ctx.fully.unwatch(panel.id)
    ctx.events.record(panel.id, "switched_to_app")
    log.info("panel_switched_to_app", panel=panel.id)
    return updated


# --- update when idle ---------------------------------------------------------

_queue: set[str] = set()
_task: asyncio.Task | None = None
_ctx: AppContext | None = None


def _queue_file() -> str:
    return os.path.join(data_dir(), "update-queue.json")


def _save_queue() -> None:
    os.makedirs(data_dir(), exist_ok=True)
    with open(_queue_file(), "w") as fh:
        json.dump(sorted(_queue), fh)


def is_idle(ctx: AppContext, panel: Panel) -> bool:
    """Safe to restart the app: the tablet answers, nobody has touched it for
    five minutes, and its screen is resting rather than in use."""
    if not panel.is_online:
        return False
    quiet = ctx.screens.seconds_since_activity(panel.id)
    if quiet is not None and quiet < IDLE_AFTER_SECONDS:
        return False
    report = ctx.browser_reports.get(panel.id) or {}
    if report.get("active") is True:
        return False
    shown = panel.health.screensaver_shown
    return (
        panel.screen_state in ("off", "screensaver")
        or (shown is not None and shown != "awake")
        or report.get("active") is False
    )


def _tablets(ctx: AppContext) -> set[str]:
    return {
        p.id
        for p in ctx.panels.list()
        if p.platform == "android" and p.adb_address and not from_store(p)
    }


def from_store(panel: Panel) -> bool:
    """Installed from Google Play or the Amazon Appstore (the app says so,
    core/app_stores.py): the store updates it, never ADB."""
    return panel.android is not None and app_stores.store(panel.android.distribution) is not None


def store_says(panel: Panel) -> str:
    """What a tablet with Homeframe from a store says instead of an update."""
    return app_stores.kept_by("tablet", panel.android.distribution if panel.android else None)


def update_when_idle(ctx: AppContext, wanted: list[str] | None) -> list[str]:
    """Queue set-up tablets (all, or those `wanted`) for the newest build; each
    installs when it is next idle (checked every 2 min). The whole queue."""
    global _task, _ctx
    _ctx = ctx
    ids = _tablets(ctx)
    _queue.update(ids & set(wanted or ids))
    _save_queue()
    if _queue and (_task is None or _task.done()):
        _task = asyncio.get_running_loop().create_task(_loop())
    return sorted(_queue)


def queued() -> list[str]:
    return sorted(_queue)


async def run_queue_once(ctx: AppContext) -> list[str]:
    """One pass of the queue; the tablets updated."""
    done = []
    for panel_id in sorted(_queue):
        panel = ctx.panels.get(panel_id)
        if panel is None:
            _queue.discard(panel_id)
            _save_queue()
            continue
        try:
            if is_idle(ctx, panel):
                await install(ctx, panel_id)
                done.append(panel_id)
        except ServiceError as exc:
            ctx.events.record(panel_id, "app_update_failed", reason=str(exc.detail)[:200])
        except Exception:  # noqa: BLE001 - one tablet's failure must not stop the queue
            log.exception("tablet_idle_update_failed", panel=panel_id)
    return done


async def _loop() -> None:
    while _queue and _ctx is not None:
        await run_queue_once(_ctx)
        await asyncio.sleep(IDLE_CHECK_SECONDS)


async def start(ctx: AppContext) -> None:
    """At server start: the data dir, the bundled build, and the queue a
    restart must not forget."""
    global _task, _ctx
    configure(ctx.settings.data_dir / "tablet")
    _ctx = ctx
    try:
        seed()
    except OSError as exc:
        log.warning("tablet_app_seed_failed", error=str(exc))
    try:
        with open(_queue_file()) as fh:
            _queue.update(json.load(fh))
    except (OSError, ValueError):
        pass
    if _queue and (_task is None or _task.done()):
        _task = asyncio.get_running_loop().create_task(_loop())


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        # Stopping: however the loop ended is no longer anyone's concern.
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await _task
        _task = None
    _queue.clear()
