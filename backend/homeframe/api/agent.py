"""Endpoints the Pi screen agent uses — the whole of its server contract.

Designed so that provisioning a new panel is *register, install, done*. The
agent's on-disk config holds two values — the server URL and its device token —
and everything else (which dashboard, the screen policy, the kiosk URL) is
fetched from here. That is what makes deploying the bedroom identical to
deploying the kitchen: same image, same command, different record.

The agent authenticates with the same per-panel device token the browser uses
(FR-SEC-2), so there is one revocable credential per panel and no second
credential system to keep in step.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import itertools
import json
import re
import time
from typing import Annotated, Any, Literal, get_args

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, status
from pydantic import BaseModel, Field, field_validator

from homeframe.alarms.model import AlarmAnswer
from homeframe.auth.deps import get_context, get_ws_context, ws_origin_allowed
from homeframe.core import asked_restarts
from homeframe.core.context import AppContext
from homeframe.core.discovery import discovery_secret, proof
from homeframe.core.logging import get_logger
from homeframe.core.screen_status import SYSFS_BACKLIGHTS
from homeframe.core.timezone import house_zone_name
from homeframe.models.panel import (
    APP_PLATFORMS,
    DISK_LOW_MB,
    AgentPlatform,
    AndroidHealth,
    BacklightControl,
    DdcMonitor,
    LastRestart,
    MonitorDdc,
    Panel,
    TouchBlock,
    TouchFault,
    TouchScreen,
    clean_last_restart,
    clean_restarts,
    sane_vital,
    status_text,
    utcnow_iso,
)
from homeframe.models.rotation import TRANSFORMS, Transform, page_rotation
from homeframe.models.tiers import browser_flags_for, capabilities_for
from homeframe.panels import personal
from homeframe.provision.hardware import is_pc
from homeframe.provision.updates import (
    Hardware,
    UpdateResult,
    hardware_tier,
    software_of,
)
from homeframe.storage.json_store import RecordNotFound
from homeframe.system import household_report

log = get_logger(__name__)

router = APIRouter(prefix="/api/agent", tags=["agent"])

# Bumped when the agent's contract changes in a way an old agent cannot handle.
AGENT_API_VERSION = 1

# How long the directive queue may sit idle before the socket carries an
# application-level ping instead. Writing is the only way this end learns the
# TCP connection is dead — the desk's agent socket sat as a zombie for 14 hours
# because nothing between directives ever touched it — so the pings bound how
# long a dead agent can look connected to roughly a minute.
AGENT_PING_INTERVAL_SECONDS = 25.0

# One serial per accepted agent socket, so overlapping sessions for the same
# panel are distinguishable in the log. During the desk outage four sockets'
# connect lines interleaved and their four disconnects landed in one burst,
# and nothing said which was which — or how long any of them had really lived.
_session_serial = itertools.count(1)

# Panels whose last resting report said the board was still animating under
# the saver, so the warning is one line per episode: said when the sentinel
# first trips, cleared by a rest the page reports as quiet. In memory, like
# tiers.py's `_stripped_warned` — the fact is about this process's log.
_animating_warned: set[str] = set()
# Resting heartbeats in a row that reported motion. One is the fade into rest
# itself: the desk's first heartbeat 0.5 s into a rest caught its 0.8 s fade
# and warned of a regressed gate that was not (2026-10-29). A gate that has
# regressed animates on every one.
_animating_streak: dict[str, int] = {}
# Screens whose agent says the kiosk runs where it cannot be seen (#189), and
# why: one log line and one event when the reason appears or changes, none per
# heartbeat. In memory, like the sets above.
_screen_not_shown: dict[str, str] = {}
ANIMATING_HEARTBEATS = 2


@functools.cache
def shipped_agent_version() -> str | None:
    """The agent version this server ships (`/app/agent`, Dockerfile), read once.

    `None` when the source is not beside the server — a checkout run from an
    unusual cwd — which must read as "cannot say", never as "stale".
    """
    from homeframe.provision.install import AGENT_DIR

    try:
        source = (AGENT_DIR / "hadash_agent" / "__init__.py").read_text()
    except OSError:
        return None
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', source, re.MULTILINE)
    return match.group(1) if match else None


# Once per (panel, reported version), not once per heartbeat: a stale agent
# reports every 30 s, and one line per panel per version is the signal — the
# fleet ran three different builds for weeks and nothing said so.
_version_warned: set[tuple[str, str]] = set()


def _panel_from_token(request: Request | WebSocket, ctx: AppContext) -> Panel | None:
    from homeframe.api.panels import _authenticate_panel

    return _authenticate_panel(request, ctx)


async def _panel_from_token_async(request: Request | WebSocket, ctx: AppContext) -> Panel | None:
    """For the async handlers and the socket: the token check runs on the
    threadpool, so a legacy Argon2 verify can never stall the loop."""
    from homeframe.api.panels import authenticate_panel_async

    return await authenticate_panel_async(request, ctx)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="A valid panel device token is required",
    )


def _require_panel(request: Request, ctx: AppContext) -> Panel:
    """For a sync handler, which already runs on the threadpool."""
    panel = _panel_from_token(request, ctx)
    if panel is None:
        raise _unauthorized()
    return panel


async def _require_panel_async(request: Request, ctx: AppContext) -> Panel:
    panel = await _panel_from_token_async(request, ctx)
    if panel is None:
        raise _unauthorized()
    return panel


@router.get("/config")
def agent_config(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """Everything the agent needs to run, for the panel its token belongs to.

    Deliberately keyed off the *token* rather than a panel id in the path: an
    agent should not be able to ask for another panel's configuration even by
    accident, and there is no legitimate reason for it to name a panel at all.
    """
    panel = _require_panel(request, ctx)
    # Resolved through presence rules (#75): every place the agent can learn a
    # dashboard id must give the same answer as `/panel`, or an old agent that
    # navigates by `dashboard_path` fights the presence pushes. With no rules
    # the resolver is the identity function.
    dashboard_id = ctx.presence.resolve_for_panel(panel)

    return {
        "api_version": AGENT_API_VERSION,
        "panel": {
            "id": panel.id,
            "name": panel.name,
            "room_id": panel.room_id,
            "dashboard_id": dashboard_id,
        },
        # The kiosk URL without the token in it. The agent already holds the
        # token and injects it, so the URL can be logged, put in a systemd unit
        # and read over someone's shoulder without leaking a credential.
        # `/panel` rather than the board's own path, so the boot URL stops
        # deciding anything. An agent that relaunches its browser asks the server
        # where to go, which is what makes an admin reassignment durable across a
        # reboot. See ENDPOINT-CONTRACT.md.
        "kiosk_path": "/panel",
        # Kept for an agent too old to know about `/panel`: it will use whichever
        # key it recognizes, and the old one still points somewhere correct.
        "dashboard_path": f"/dashboards/{dashboard_id}" if dashboard_id else None,
        "screen": served_screen(panel),
        # Which way up (models/rotation.py), for a Pi's agent to keep: null is
        # "not set", and the agent leaves the screen as it is.
        **_rotation(panel),
        # The house's time zone, and whether to announce this server (`_house`).
        **_house(ctx, panel),
        # Policy from the tier, not from a file on the device.
        #
        # How often a panel reports and how loudly it logs are facts about the
        # household's tolerance, not about the board — but they lived in
        # /etc/hadash-agent.toml, so changing them meant editing three machines.
        # The browser flags are here for the same reason: a flag ladder maintained
        # per device is a ladder that drifts.
        #
        # The agent treats these as authoritative and falls back to its file when
        # the server cannot be reached, which is the same shape as the cached
        # screen policy.
        "tuning": _tuning_for(panel, ctx, said=_said_hardware(request)),
        # How to recover this panel's browser — the last device-local policy
        # from the #105 audit, served now that provisioning records topology.
        # Absent from heartbeat replies on purpose: "not mentioned" must not
        # mean "back to defaults" (the same rule the tuning block follows).
        "kiosk": panel.kiosk.model_dump(mode="json"),
        "heartbeat_seconds": 30,
        # A screen for a room or someone's own app (#90, panels/personal.py):
        # the app opens the other way when the admin switched it.
        **personal.summary(ctx, panel),
        # The tablet app's exit PIN (panels/android.py), to this tablet only:
        # a Pi has no exit, and the PIN is nobody else's business.
        **({"exit_pin": _exit_pin(ctx, panel)} if panel.android is not None else {}),
        # The security-camera stream (panels/tablet_camera.py), to a tablet
        # or a wall's agent only: the one place its URL, a secret, leaves the
        # server. Never in a heartbeat's reply (`_wall_av` carries its mark).
        **({"camera": _camera(ctx, panel)} if _streams_camera(panel) else {}),
        # This screen's sound in other rooms (music/screen_sound.py): the
        # stream's token, to the one screen serving it. Not in a heartbeat's
        # reply (`_wall_av` carries its mark), and nothing while the feature
        # is off.
        **(_screen_sound(ctx).served(panel) if _is_wall(panel) else {}),
        # Tablet display care (models/panel.py `TabletDisplay`): face wake,
        # auto brightness and the burn-in shift, which the app runs itself.
        **({"display": _display(panel)} if panel.platform == "android" else {}),
        # The voice satellite (models/panel.py `TabletVoice`): wake words and
        # the ESPHome name, which the app runs itself; to a tablet, and to the
        # iPhone and iPad app (ios-app/ Voice/: the same satellite and wake
        # words, listening only while the app is in front).
        **({"voice": _voice(ctx, panel)} if panel.platform in ("android", "ios") else {}),
        # The tablet as a speaker (models/panel.py `TabletSpeaker`): Music
        # Assistant over Sendspin, and the media player; to a tablet, and to
        # the iPhone and iPad app (ios-app/ Speaker/: the same Sendspin player).
        **({"speaker": _speaker(ctx, panel)} if panel.platform in APP_PLATFORMS else {}),
        # The tablet as a Bluetooth proxy (models/panel.py
        # `TabletBluetoothProxy`, #241): passive scanning on its ESPHome device.
        **({"bluetooth_proxy": _bluetooth_proxy(panel)} if panel.platform == "android" else {}),
        # Each kind of sound's level (models/panel.py `TabletVolume`), so the
        # app has them again after a restart; to a tablet only.
        **({"volume": _volume(panel)} if panel.platform == "android" else {}),
        # On-device person/dog counting (sleep/service.py), to a tablet only.
        **(
            _kept_when_unknown(presence=_presence(ctx, panel))
            if panel.platform == "android" else {}
        ),
        # A wall's microphone, speaker and camera choices and its voice
        # satellite (panels/av.py), to a Pi or PC agent only.
        **_wall_av(ctx, panel),
        # This panel's alarms for the next 48 h (alarms/service.py), so the
        # tablet's native fallback can ring when the page cannot; and what it
        # plays through the night, if anything (alarms/sleep_sounds.py). Each
        # is left out when it could not be worked out (`_kept_when_unknown`).
        **_kept_when_unknown(alarms=_alarms(ctx, panel), sleep_sound=_sleep_sound(ctx, panel)),
    }


def _rotation(panel: Panel) -> dict:
    """`{"rotation": ...}` for a Pi's or a mini PC's agent; nothing for the
    tablet app, whose way up is its orientation (`display`)."""
    if panel.platform not in ("pi", "pc"):
        return {}
    return {"rotation": panel.rotation}


def _house(ctx: AppContext, panel: Panel) -> dict:
    """What a Pi's or a mini PC's agent keeps in step with the house, in the
    config and in every report reply (a change lands within one report):

    - `timezone`: the house's zone by name, or null when nobody chose one. A
      screen from an image starts in UTC; its agent sets the system, itself
      and the browser to this (agent housezone.py).
    - `discovery.relay`: whether to announce this server on the screen's own
      network for new screens that cannot hear the server (agent relay.py).

    Nothing for the tablet app: Android keeps its own zone, and it does not relay.

    A mini PC is `pc`, not `pi` (`Panel.platform`): this once asked for `pi`
    alone, so the screens that start in UTC were the ones never told (#231).
    """
    if panel.platform not in ("pi", "pc"):
        return {}
    try:
        relay = software_of(ctx).relay_policy().enabled
    except Exception:  # noqa: BLE001 - a setting must never fail a heartbeat
        relay = True
    return {"timezone": house_zone_name(), "discovery": {"relay": relay}}


def _kept_when_unknown(**blocks: dict | None) -> dict:
    """The blocks that could be worked out; one that could not (None) is left
    out of the reply altogether.

    A device keeps what it last heard for a key a reply does not carry: the
    tablet app merges a reply over its config key by key (every version of it,
    `AgentConfig.merge`), and the Pi's agent only rewrites its offline alarms
    from a block that is there (agent offline.py). So leaving the key out says
    "no change". Sending an empty block instead said "you have no alarms" (or
    "stop the sleep sound"), and a single error on the server took a tablet's
    alarms away until the next good reply, or for good if the server went away
    right after (#186). A house that really has none still sends its empty
    block, which clears them.
    """
    return {key: block for key, block in blocks.items() if block is not None}


def _sleep_sound(ctx: AppContext, panel: Panel) -> dict | None:
    """What it plays through the night; None when that could not be worked out,
    so a sound that is playing is not stopped over an error (`_kept_when_unknown`)."""
    from homeframe.alarms.service import alarms_of

    try:
        return alarms_of(ctx).sleep.device_block(panel.id)
    except Exception:  # noqa: BLE001 - never fail a heartbeat over the rain
        log.exception("agent_sleep_sound_failed", panel=panel.id)
        return None


def _alarms(ctx: AppContext, panel: Panel) -> dict | None:
    """`{"revision", "upcoming": [...], "ringing": [...]}`, in the config and every heartbeat reply,
    with each alarm's rule (`zone`, `covered_ms`, `rules`: alarms/agent_view.py) for a
    tablet that stays offline past the 48 hours `upcoming` covers.

    In both because the tablet schedules its native fallback from whichever it
    heard last: a snooze pressed on the wall reaches the nightstand within one
    heartbeat even if its socket was down when the push went out.

    None when the block could not be built: the reply then carries no `alarms`
    at all and the device keeps the ones it has (`_kept_when_unknown`, #186).
    """
    from homeframe.alarms.service import alarms_of

    try:
        return alarms_of(ctx).agent_block(panel.id)
    except Exception:  # noqa: BLE001 - alarms must never fail a heartbeat
        log.exception("agent_alarms_failed", panel=panel.id)
        return None


def _presence(ctx: AppContext, panel: Panel) -> dict | None:
    """`{"enabled", "fps"}`: whether the tablet counts people and dogs, in the
    config and every heartbeat reply (the presence contract).

    None when it could not be worked out: the reply then carries no `presence`
    and the tablet keeps what it had (`_kept_when_unknown`, #194)."""
    from homeframe.sleep.service import sleep_of

    try:
        return sleep_of(ctx).agent_block(panel)
    except Exception:  # noqa: BLE001 - presence must never fail a heartbeat
        log.exception("agent_presence_failed", panel=panel.id)
        return None


def _display(panel: Panel) -> dict:
    """The tablet's display care as it is served. While the screen's
    brightness follows a Home Assistant entity (`ScreenPolicy.
    brightness_follows`, rules/brightness.py) the app's own light-sensor
    dimming is served off: the level the server sends is the level, not a
    ceiling the tablet dims under. The saved setting is not changed."""
    from homeframe.panels import android

    settings = android.display_settings(panel)
    if panel.screen.brightness_follows:
        settings["auto_brightness"] = False
    return settings


def _wall_av(ctx: AppContext, panel: Panel) -> dict:
    """`av`, `voice` and `av_wanted` for a wall's agent, in its config and in
    every report's reply: a change made while its socket was down lands
    within one report, and a restarted server gets the device list again."""
    from homeframe.panels import av

    if not av.is_wall(panel):
        return {}
    from homeframe.panels import looking_camera, tablet_camera

    return {
        "av": av.agent_settings(panel),
        "voice": av.agent_voice(ctx, panel),
        # Who's looking from the screen's own camera (panels/looking_camera.py).
        "looking": looking_camera.agent_settings(panel, ctx),
        # The house camera's settings ride the config only (the URL is a
        # secret). This mark moves when they do: an agent whose socket was
        # down when they changed reads its config again.
        "camera_rev": tablet_camera.rev(ctx, panel),
        **({"av_wanted": True} if av.wanted(ctx, panel) else {}),
        # This screen's sound in other rooms (music/screen_sound.py): the
        # session it is serving, so one that ended while its socket was down
        # is stopped within one report. Nothing while the feature is off.
        **_screen_sound(ctx).reply(panel),
    }


def _screen_sound(ctx: AppContext) -> Any:
    from homeframe.music.mode_link import screen_sound_of

    return screen_sound_of(ctx)


def _is_wall(panel: Panel) -> bool:
    from homeframe.panels import av

    return av.is_wall(panel)


def _streams_camera(panel: Panel) -> bool:
    """A device that can push its camera: a tablet with the app, or a wall
    with Homeframe's agent."""
    from homeframe.panels import av

    return panel.platform == "android" or av.is_wall(panel)


def _voice(ctx: AppContext, panel: Panel) -> dict:
    from homeframe.panels import android

    return android.voice_settings(panel, ctx)


def _speaker(ctx: AppContext, panel: Panel) -> dict:
    from homeframe.panels import android

    return android.speaker_settings(panel, ctx)


def _bluetooth_proxy(panel: Panel) -> dict:
    from homeframe.panels import android

    return android.bluetooth_proxy_settings(panel)


def _volume(panel: Panel) -> dict:
    from homeframe.panels import android

    return android.volume_settings(panel)


def _camera(ctx: AppContext, panel: Panel) -> dict:
    from homeframe.panels import tablet_camera

    return tablet_camera.agent_config(ctx, panel)


def _exit_pin(ctx: AppContext, panel: Panel) -> str | None:
    from homeframe.panels import android

    return android.exit_pin(ctx, panel.id)


#: What the agent says it runs on, with its config request (agent 0.7.19).
HARDWARE_HEADER = "X-Agent-Hardware"


def _said_hardware(request: Request) -> dict | None:
    """The hardware an agent names on its config request, or None.

    A screen just paired has reported nothing yet, so its first config was
    tuned for its board's profile; its first report then named the machine,
    the flags changed, and the browser restarted a second time (#251). The
    agent now says what it is with the request. Anything unreadable is as if
    nothing was said: an older agent sends no header at all.
    """
    raw = request.headers.get(HARDWARE_HEADER)
    if not raw or len(raw) > 2048:
        return None
    try:
        said = json.loads(raw)
        if not isinstance(said, dict):
            return None
        known = {k: v for k, v in said.items() if k in Hardware.model_fields}
        return Hardware.model_validate(known).model_dump(exclude_none=True) or None
    except ValueError:
        return None


def _tuning_for(panel: Panel, ctx: AppContext, *, said: dict | None = None) -> dict:
    """What this board should be told about how hard to work.

    The panel's own probed tier wins over the profile's, because a profile
    describes a screen and a tier describes the machine driving it — the desk is a
    `tablet`-shaped profile on a Pi 3 that needs `low`.

    `said` is the hardware named on this very request (`_said_hardware`): it
    is newer than the record, and what it leaves out (the browser's measured
    facts, before the browser is up) is kept from the record.
    """
    hardware = software_of(ctx).get(panel.id).get("hardware")
    if said:
        hardware = {**(hardware or {}), **said}
    # A mini PC's flags turn on hardware video decoding (models/tiers.py).
    pc = is_pc((hardware or {}).get("arch"))
    tier = panel.performance_tier
    if tier == "auto":
        # A screen that said what it is: a Pi's model or a PC's graphics
        # decides, as the SSH probe's would (provision/hardware.py).
        found = hardware_tier(hardware)
        if found:
            return _tuning(found, pc=pc)
        profile = None
        dashboard_id = ctx.presence.choose_for_panel(panel).entry_id
        if dashboard_id:
            dashboard = ctx.dashboards.get_published(dashboard_id)
            if dashboard is not None:
                profile = ctx.profiles.get(dashboard.profile_id)
        tier = profile.resolved_tier if profile else "standard"
    return _tuning(tier, pc=pc)


def _tuning(tier: str, *, pc: bool = False) -> dict:
    capabilities = capabilities_for(tier)
    return {
        "tier": capabilities.tier,
        "poll_seconds": capabilities.poll_seconds,
        "log_level": capabilities.log_level,
        "browser_flags": browser_flags_for(capabilities.tier, pc=pc),
    }


class PresenceReport(BaseModel):
    """The tablet's on-device counting (the presence contract): the most
    people and dogs seen in the last 10 s, the frame's mean luma (0..1, a
    darkness hint) and when. Counts only: no image ever leaves the tablet."""

    people: int = Field(ge=0, le=50)
    dogs: int = Field(default=0, ge=0, le=50)
    light: float | None = Field(default=None, ge=0, le=1)
    at: int | None = Field(default=None, ge=0)
    fps: float | None = Field(default=None, ge=0, le=60)


class AgentReport(BaseModel):
    """What the agent tells us about itself."""

    screen_state: str | None = Field(default=None, max_length=16)
    brightness: int | None = Field(default=None, ge=0, le=100)
    mechanism: str | None = Field(default=None, max_length=32)
    agent_version: str | None = Field(default=None, max_length=32)
    memory_mb: float | None = Field(default=None, ge=0)
    fps: float | None = Field(default=None, ge=0)
    # Set when the agent handled a touch, so the server's idle timer agrees
    # with the panel's rather than drifting from it.
    touched: bool = False
    # Whether a tap can still wake this panel. `None` from an older agent that
    # does not report it, which must not be read as "broken".
    touch_ok: bool | None = None
    # How many times the agent has found the display powered down without
    # having asked for it, and put it back. Non-zero means something on that
    # Pi — X's own DPMS, usually — is fighting the agent for the screen, and a
    # panel that silently self-heals every ten minutes is a fault nobody will
    # ever go looking for.
    display_recoveries: int | None = Field(default=None, ge=0)
    # Whether the browser answers on the DevTools port. `None` from an older
    # agent that does not report it, which must not be read as "broken".
    cdp_ok: bool | None = None
    # Whether software can actually change the display's power. `False` means
    # this panel's "off" is black pixels over a lit backlight — true on any
    # cage topology until the compositor grows a power protocol. `None` from
    # an older agent, or before the first real attempt.
    power_ok: bool | None = None
    # A write to this display's backlight timed out, now or before the
    # agent's start, so the agent leaves it alone (agent >= 0.7.14,
    # backlight.py `unanswered`, #189). Absent from an older agent.
    backlight_unanswered: bool | None = None
    # The backlight setting the agent works from (agent >= 0.7.15).
    backlight_mode: BacklightControl | None = None
    # Whether the monitor's brightness is set over its cable (agent >=
    # 0.7.16, ddc.py). Absent from an older agent.
    ddc: MonitorDdc | None = None
    # Each monitor that answers DDC/CI (agent >= 0.7.27, #246).
    ddc_monitors: list[DdcMonitor] | None = Field(default=None, max_length=8)
    # The glass check (agent ≥0.2.0). Whether the page's main thread is
    # demonstrably advancing frames, per the kiosk paint probe — `None` is
    # "could not be probed", never "broken" — and the resting face the
    # runtime says it is showing. The desk sat black all day with every
    # field above green; these two are the ones that would have said so.
    page_painting: bool | None = None
    screensaver_shown: str | None = Field(default=None, max_length=16)
    # The rest sentinel (agent ≥0.2.2). While a resting face is up: whether
    # the board beneath it is still running animations. The kitchen's
    # weather SVG kept the swapchain at 60 fps behind an opaque ambient face
    # for weeks and only a CDP census over SSH could see it; the agent's
    # probe now counts running animations outside the saver, so a regressed
    # rest gate shows up here rather than in a breakfast complaint. `None`
    # when no saver is up or the page could not be asked.
    animating_at_rest: bool | None = None
    # The recovery ladder ran out and the agent has the browser on the
    # conservative (GPU-off) path, reboots spaced out (agent safemode.py).
    safe_mode: bool | None = None
    # The Pi's kiosk switched itself from labwc to cage after labwc kept dying
    # at start (agent compositor.py, #189/#204). False when it did not.
    compositor_fallback: bool | None = None
    # Free space on the root filesystem, MB (newer agents; models/panel.py).
    disk_free_mb: float | None = Field(default=None, ge=0)
    # The device's vitals for the Device health page (#123; models/panel.py
    # `PanelHealth`): the Wi-Fi signal and how it is on the network, the
    # processor's temperature, and how long since it started. Sent by the Pi
    # agent (vitals.py) and the tablet app; a reading out of range is "not
    # said", never a refused heartbeat (`_sane_vitals`).
    wifi_rssi_dbm: int | None = None
    network: Literal["wifi", "ethernet"] | None = None
    temp_c: float | None = None
    uptime_s: int | None = None
    # Which way up (agent >= 0.5.0, display.py): the compositor's transform
    # as read back, whether the agent can turn it, why not, and whether touch
    # turns with it. All absent from an older agent.
    display_transform: Transform | None = None
    rotate_ok: bool | None = None
    rotate_why_not: str | None = Field(default=None, max_length=64)
    touch_follows: bool | None = None
    # What the touchscreen is doing wrong (agent >= 0.6.3, touchhealth.py,
    # #222): touches nobody made (`stream`), positions off the screen
    # (`off_screen`). Empty is "watched and fine"; absent is "not measured".
    touch_faults: list[TouchFault] | None = Field(default=None, max_length=4)
    touch_device: str | None = Field(default=None, max_length=80)
    touch_downs_per_s: float | None = Field(default=None, ge=0, le=10_000)
    # Touch kept from the kiosk's window system before it started, and why
    # (agent >= 0.7.8, touchguard.py, #189): the device sent touches nobody
    # made as the kiosk started, the kiosk kept dying, or the screen is set
    # to ignore touch. Empty is "let through"; absent is "no guard here".
    touch_blocked: list[TouchBlock] | None = Field(default=None, max_length=4)
    touch_blocked_device: str | None = Field(default=None, max_length=80)
    # Every touchscreen the kernel lists, for the Device page (agent >= 0.7.19,
    # #233): empty is "none found", absent is "not said".
    touchscreens: list[TouchScreen] | None = Field(default=None, max_length=4)
    # Running, but can it be seen (agent onscreen.py, #189): False when the
    # browser is up and something says it cannot be on the glass (a desktop
    # session has the display, seatd is not running, a desktop is set to
    # start at boot), and which. Absent from an older agent and while the
    # browser is not answering.
    screen_shown: bool | None = None
    screen_why_not: str | None = Field(default=None, max_length=64)
    # The Homeframe tablet app (docs/TABLET-APP.md) speaks this protocol and
    # says so: `platform` "android", and the rungs only a tablet has. The iPad
    # app (ios-app/) says "ios" and sends the battery's. A word the server
    # does not know is read as not said (`_known_platform`). A Pi
    # agent sends none of these, and `None` is read as a Pi.
    platform: AgentPlatform | None = None
    # A Pi agent (>= 0.4.0): what it runs on, OS packages waiting, and how its
    # last over-the-air update went (provision/updates.py).
    hardware: Hardware | None = None
    os_updates: int | None = Field(default=None, ge=0, le=100_000)
    update_result: UpdateResult | None = None
    # The root helper is installed and the server's update key pinned: it can
    # update over the air. A 0.3 agent says nothing, read as "reinstall".
    ota: bool | None = None
    #: Set up from a Homeframe image (install.sh --image): system updates are
    #: on for it until the admin chooses (`_software`).
    image: bool | None = None
    battery: int | None = Field(default=None, ge=0, le=100)
    plugged: bool | None = None
    battery_temp_c: float | None = Field(default=None, ge=-40, le=120)
    battery_health: str | None = Field(default=None, max_length=32)
    lockdown: Literal["device_owner", "home_app", "guided_access", "none"] | None = None
    app_foreground: bool | None = None
    # The security-camera stream: pushing now, and why not when it should be.
    camera_streaming: bool | None = None
    camera_error: str | None = Field(default=None, max_length=120)
    # Motion off the front camera's frames, `None` while it has none to read,
    # and whose frames (models/panel.py `AndroidHealth`).
    motion: bool | None = None
    motion_source: Literal["stream", "face_wake", "motion_sensor"] | None = None
    # Charging or full, by Android's battery status: plugged in and not
    # charging is a tablet holding at its charge limit, or a charger failing.
    charging: bool | None = None
    # Tablet display care: face wake's state, the room's light, and what auto
    # brightness shows under `brightness` (models/panel.py `AndroidHealth`).
    face_wake: str | None = Field(default=None, max_length=64)
    light_lux: float | None = Field(default=None, ge=0, le=200_000)
    # The proximity sensor reads near (app >=0.23.0, a tablet that has one).
    proximity: bool | None = None
    glass_brightness: int | None = Field(default=None, ge=0, le=100)
    media_volume: int | None = Field(default=None, ge=0, le=100)
    call_volume: int | None = Field(default=None, ge=0, le=100)
    # The app can hold an intercom call (app ≥0.9.0).
    intercom: bool | None = None
    # The app can send the front camera in a call (app >=0.24.0).
    intercom_camera: bool | None = None
    # How the app was installed: `play` (Google Play) and `amazon` (the Amazon
    # Appstore) update themselves from their store and the server never
    # installs over them (panels/android.py install).
    distribution: Literal["direct", "play", "amazon"] | None = None
    # Person/dog counting, absent while it is off (or from an older app).
    presence: PresenceReport | None = None
    # Counting is on but resting (app >=0.12.0: "dark", the room dark and the
    # screen asleep). The counts are unknown, never 0 (sleep/service.py).
    presence_paused: str | None = None

    # A wall's microphone, speaker and camera, and its voice satellite (agent
    # av.py, voice.py; #232): sent when they change. Kept loose here and read
    # in panels/av.py, so a newer agent's shape never refuses a heartbeat.
    av: dict[str, Any] | None = None
    voice: dict[str, Any] | None = None
    # A tablet used as a speaker (#85): what the app's Sendspin player is
    # doing, sent while it is on. Loose here, read in panels/android.py.
    speaker: dict[str, Any] | None = None
    # A tablet's Bluetooth proxy (#241): `scanning`, or why not, sent while it
    # is on. Loose here, read in panels/android.py `heard_bluetooth_proxy`.
    bluetooth_proxy: Any = None
    # A wall's camera watch for who's looking (panels/looking_camera.py).
    looking: dict[str, Any] | None = None
    # A wall's house camera: how its stream is going (panels/tablet_camera.py
    # `heard`). Loose here, as `av` is; codes only, never an address.
    house_camera: dict[str, Any] | None = None
    # A wall's sound for other rooms: whether it can serve it, and how the
    # stream is going (music/screen_sound.py `ScreenSoundReport`).
    screen_sound: dict[str, Any] | None = None
    # How root's sound setup on the screen stands (agent 0.7.3): running,
    # done, or failed and why. Loose here, read in panels/av.py.
    sound_setup: dict[str, Any] | None = None
    # Remote access (SSH) on the screen, as its root helper says it (agent
    # support.py; #235): off, installing, on until when, failed and why.
    # Loose here and read in panels/support.py, as `av` is.
    remote_access: dict[str, Any] | None = None

    # The tablet app's own crashes since it was installed, and the last one's
    # stack trace (newer apps): kept on the server (system/crashes.py).
    crashes: int | None = Field(default=None, ge=0, le=1_000_000)
    last_crash: str | None = None

    @field_validator("wifi_rssi_dbm", "temp_c", "uptime_s", "network", mode="before")
    @classmethod
    def _sane_vitals(cls, value: Any, info: Any) -> Any:
        # A reading the server cannot use (a driver's 0 or +20 dBm, a sensor's
        # 255 °C, a word it does not know) is not said; the report still counts.
        return sane_vital(info.field_name, value)

    # Every restart the screen made on its own, as running totals since it
    # was installed, by kind (models/panel.py `RESTART_KINDS`), and the last
    # one with its reason (#134). Both device kinds send them: the Pi agent
    # (agent restarts.py) and the tablet app. A total that grew is said once,
    # in the log and the screen's Activity (`_note_restarts`).
    restarts: dict[str, int] | None = None
    last_restart: LastRestart | None = None

    @field_validator("restarts", mode="before")
    @classmethod
    def _known_restarts(cls, value: Any) -> Any:
        # Unknown kinds dropped, totals clamped: never a refused heartbeat.
        return clean_restarts(value)

    @field_validator("last_restart", mode="before")
    @classmethod
    def _usable_last_restart(cls, value: Any) -> Any:
        # One the server cannot read is "not said", never a refused heartbeat.
        return clean_last_restart(value)

    @field_validator("last_crash", mode="before")
    @classmethod
    def _short_crash(cls, value: Any) -> Any:
        # Cut, never a refused heartbeat.
        from homeframe.system.redact import cut

        return cut(value, 4000) if isinstance(value, str) else None

    @field_validator("display_transform", mode="before")
    @classmethod
    def _known_transform(cls, value: Any) -> Any:
        # A name this server does not know is "not said", never a refused heartbeat.
        return value if value in TRANSFORMS else None

    @field_validator("platform", mode="before")
    @classmethod
    def _known_platform(cls, value: Any) -> Any:
        # An app newer than this server, or somebody else's client: a platform
        # word we do not know is "not said", never a refused heartbeat (the
        # screen would read as offline while it is plainly on the wall).
        return value if value in get_args(AgentPlatform) else None

    @field_validator("presence_paused", mode="before")
    @classmethod
    def _short_reason(cls, value: Any) -> Any:
        # A reason too long is cut, never a refused heartbeat (battery, screen...).
        return value[:32] if isinstance(value, str) else value

    def android(self) -> AndroidHealth | None:
        """The tablet's own rungs, when the app sent them (Android or iOS)."""
        if self.platform not in APP_PLATFORMS:
            return None
        return AndroidHealth(
            platform=self.platform,
            battery=self.battery,
            plugged=self.plugged,
            battery_temp_c=self.battery_temp_c,
            battery_health=(self.battery_health or "").lower() or None,
            lockdown=self.lockdown,
            app_foreground=self.app_foreground,
            camera_streaming=self.camera_streaming,
            camera_error=_scrub_camera_error(self.camera_error),
            motion=self.motion,
            motion_source=self.motion_source,
            charging=self.charging,
            face_wake=self.face_wake,
            light_lux=self.light_lux,
            proximity=self.proximity,
            glass_brightness=self.glass_brightness,
            media_volume=self.media_volume,
            call_volume=self.call_volume,
            intercom=self.intercom,
            intercom_camera=self.intercom_camera,
            distribution=self.distribution,
        )


def _scrub_camera_error(text: str | None) -> str | None:
    from homeframe.panels.tablet_camera import scrub_error

    return scrub_error(text)


MAX_SCREENSHOT_BYTES = 4 * 1024 * 1024


@router.post("/screenshot")
async def agent_screenshot(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """The glass, sent by the agent when the admin asked to see it."""
    panel = await _require_panel_async(request, ctx)
    if not request.headers.get("content-type", "").startswith("image/jpeg"):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            detail="JPEG only")
    body = await request.body()
    if not body or len(body) > MAX_SCREENSHOT_BYTES or not body.startswith(b"\xff\xd8"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not a JPEG")
    ctx.screenshots[panel.id] = (body, "image/jpeg", utcnow_iso())
    ctx.events.record(panel.id, "screenshot", bytes=len(body))
    return {"ok": True}


@router.post("/av/result")
async def agent_av_result(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """A microphone, speaker or camera test's answer (panels/av.py)."""
    from homeframe.panels import av

    panel = await _require_panel_async(request, ctx)
    try:
        body = av.TestResult.model_validate(await request.json())
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Not a test result") from exc
    return {"ok": av.finish_test(ctx, panel, body)}


@router.post("/av/still")
async def agent_av_still(
    request: Request, id: str = "", ctx: AppContext = Depends(get_context)  # noqa: A002
) -> dict:
    """The camera test's one still, sent by the agent for the admin who asked."""
    from homeframe.panels import av

    panel = await _require_panel_async(request, ctx)
    if not request.headers.get("content-type", "").startswith("image/jpeg"):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            detail="JPEG only")
    body = await request.body()
    if not body or len(body) > av.MAX_STILL_BYTES or not body.startswith(b"\xff\xd8"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not a JPEG")
    if not av.keep_still(ctx, panel, id, body):
        # Nobody is waiting for it: a picture no admin asked for is not kept.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No camera test waiting")
    return {"ok": True}


@router.post("/looking/still")
async def agent_looking_still(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """One still from a wall screen's own camera, for who's looking
    (panels/looking_camera.py): asked of Frigate's recognizer and dropped."""
    from homeframe.panels import looking_camera

    panel = await _require_panel_async(request, ctx)
    if not request.headers.get("content-type", "").startswith("image/jpeg"):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            detail="JPEG only")
    body = await request.body()
    if (not body or len(body) > looking_camera.MAX_STILL_BYTES
            or not body.startswith(b"\xff\xd8")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not a JPEG")
    return await looking_camera.still(ctx, panel, body)


@router.post("/support/report")
async def agent_support_report(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """The device report an admin asked for (panels/support.py): redacted and
    bounded on the screen, redacted again here with the house's own words."""
    from starlette.concurrency import run_in_threadpool

    from homeframe.panels import support

    panel = await _require_panel_async(request, ctx)
    raw = await request.body()
    if len(raw) > 2 * support.MAX_REPORT_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail="The report is too large")
    try:
        body = support.ReportResult.model_validate_json(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Not a device report") from exc
    if not support.waiting_for_report(ctx, panel, body.id):
        # Nobody is waiting for it: a report no admin asked for is not kept.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No report waiting")
    # Off the event loop: a quarter of a megabyte through the redactor.
    sections = await run_in_threadpool(support.redacted, ctx, body.sections)
    return {"ok": support.finish_report(ctx, panel, body, sections)}


async def _android_report(ctx: AppContext, before: Panel, updated: Panel) -> Panel:
    """What a tablet app's report means beyond the heartbeat.

    The first report from a Fully panel is the switch to the app landing
    (panels/android.py): the panel becomes an agent, and the Fully bridge
    stops driving it. Lockdown and the charger are events, once per change,
    because "it was unplugged at 3 a.m." is the history a dead tablet needs.
    Then battery care gets its look at the charge (panels/battery.py), and
    the tablet's own charge limit its hourly check (panels/charge_limit.py).
    """
    from homeframe.panels import android

    if before.kind == "fully":
        updated = android.adopt_report(ctx, updated)
    was = before.android
    now = updated.android
    if now is not None:
        if now.lockdown is not None and (was is None or was.lockdown != now.lockdown):
            ctx.events.record(updated.id, "lockdown", level=now.lockdown,
                              was=was.lockdown if was is not None else None)
        if now.plugged is not None and (was is None or was.plugged != now.plugged):
            ctx.events.record(updated.id, "plugged", on=now.plugged, battery=now.battery)
        if now.camera_streaming is not None and (
            was is None or was.camera_streaming != now.camera_streaming
            or (not now.camera_streaming and was.camera_error != now.camera_error)
        ):
            ctx.events.record(updated.id, "camera", streaming=now.camera_streaming,
                              error=now.camera_error)
    care = getattr(ctx, "battery_care", None)
    if care is not None:
        try:
            await care.on_report(updated)
        except Exception:  # noqa: BLE001 - battery care must never fail a heartbeat
            log.exception("battery_care_failed", panel=updated.id)
    try:
        # The tablet's own charge limit, about hourly, in the background.
        android.check_charge_limit_soon(ctx, updated)
    except Exception:  # noqa: BLE001 - nor may its check
        log.exception("charge_limit_schedule_failed", panel=updated.id)
    try:
        # Its ADB link: reachable, and held on network ADB (5555) when it is.
        android.check_adb_soon(ctx, updated)
    except Exception:  # noqa: BLE001 - nor may that
        log.exception("adb_check_schedule_failed", panel=updated.id)
    return updated


@router.post("/report")
async def agent_report(
    body: AgentReport, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """Heartbeat plus state, and the agent's chance to learn of a reassignment.

    One endpoint rather than a heartbeat and a separate state push: the agent
    calls this on a timer anyway, and two endpoints would let the two views
    disagree about when a panel was last seen.
    """
    panel = await _require_panel_async(request, ctx)
    # Before the write: which of the restarts in this report were asked for.
    judged = _judge_restarts(panel, body)

    # On the threadpool: the heartbeat is an fsync'd JSON write, and this
    # handler is async. Six of them a minute on the loop was six stalls a
    # minute for every socket the loop serves.
    updated = await to_thread.run_sync(
        functools.partial(
            ctx.panels.record_heartbeat,
            panel.id,
            # The keeper's subject: this is the report `is_online` believes.
            source="agent",
            memory_mb=body.memory_mb,
            fps=body.fps,
            screen_state=body.screen_state,
            agent_version=body.agent_version,
            cdp_ok=body.cdp_ok,
            power_ok=body.power_ok,
            backlight_unanswered=body.backlight_unanswered,
            backlight_mode=body.backlight_mode,
            ddc=body.ddc,
            ddc_monitors=(
                [item.model_dump() for item in body.ddc_monitors]
                if body.ddc_monitors is not None else None
            ),
            page_painting=body.page_painting,
            screensaver_shown=body.screensaver_shown,
            display_recoveries=body.display_recoveries,
            restarts=body.restarts,
            last_restart=body.last_restart,
            restarts_asked=judged.tally,
            last_restart_asked=judged.last_asked,
            asked_judged=bool(body.restarts),
            safe_mode=body.safe_mode,
            compositor_fallback=body.compositor_fallback,
            disk_free_mb=body.disk_free_mb,
            vitals={
                "wifi_rssi_dbm": body.wifi_rssi_dbm,
                "network": body.network,
                "temp_c": body.temp_c,
                "uptime_s": body.uptime_s,
            },
            touch={
                "touch_faults": body.touch_faults,
                "touch_device": body.touch_device,
                "touch_downs_per_s": body.touch_downs_per_s,
                "touch_blocked": body.touch_blocked,
                "touch_blocked_device": body.touch_blocked_device,
                "touchscreens": (
                    [item.model_dump() for item in body.touchscreens]
                    if body.touchscreens is not None else None
                ),
            },
            shown={
                "screen_shown": body.screen_shown,
                "screen_why_not": body.screen_why_not,
            },
            backlight=body.mechanism,
            display=(
                {
                    "display_transform": body.display_transform,
                    "rotate_ok": body.rotate_ok,
                    "rotate_why_not": body.rotate_why_not,
                    "touch_follows": body.touch_follows,
                }
                if body.rotate_ok is not None
                else None
            ),
            android=body.android(),
            # A mini PC's agent is the Pi's: its processor tells them apart.
            arch=body.hardware.arch if body.hardware else None,
        )
    ) or panel

    if body.platform == "android":
        updated = await _android_report(ctx, panel, updated)
    if body.platform in APP_PLATFORMS:
        from homeframe.panels import android as tablet

        tablet.heard_speaker(ctx, updated, body.speaker)
    if body.platform == "android":
        from homeframe.panels import android as tablet

        tablet.heard_bluetooth_proxy(ctx, updated, body.bluetooth_proxy)
    # A browser screen that just got its agent: the agent turns the display
    # now, so the page stops turning itself (models/rotation.py).
    if page_rotation(panel) != page_rotation(updated):
        ctx.directives.send(
            panel.id, {"type": "page_rotation", "transform": page_rotation(updated)}
        )
    _sleep_report(ctx, updated, body)
    if body.av is not None or body.voice is not None or body.sound_setup is not None:
        from homeframe.panels import av as wall_av

        if wall_av.is_wall(updated):
            wall_av.heard(ctx, updated, body.av, body.voice, body.sound_setup)
    if body.looking is not None:
        from homeframe.panels import av as wall_av
        from homeframe.panels import looking_camera

        if wall_av.is_wall(updated):
            looking_camera.heard(ctx, updated, body.looking)
    if body.house_camera is not None:
        from homeframe.panels import tablet_camera

        tablet_camera.heard(ctx, updated, body.house_camera)
    if body.screen_sound is not None and _is_wall(updated):
        _screen_sound(ctx).heard(updated, body.screen_sound)
    if body.remote_access is not None:
        from homeframe.panels import av as wall_av
        from homeframe.panels import support

        if wall_av.is_wall(updated):
            support.heard(ctx, updated, body.remote_access)

    if body.safe_mode is not None and bool(body.safe_mode) != bool(panel.health.safe_mode):
        ctx.events.record(panel.id, "safe_mode", on=bool(body.safe_mode))
    _note_crashes(ctx, panel, body)
    _note_version(ctx, panel, body)
    _note_restarts(ctx, panel, body, judged)
    if body.page_painting is not None and body.page_painting != panel.health.page_painting:
        ctx.events.record(panel.id, "page_painting", ok=body.page_painting)
    _note_screen_shown(ctx, panel.id, body)
    if body.backlight_unanswered and not panel.health.backlight_unanswered:
        # Once, on the way in (#189): the admin's page for the screen says it
        # in plain words (screen/IgnoreTouch.tsx), and so does the status.
        log.warning(
            "panel_backlight_unanswered",
            panel=panel.id,
            hint="a write to this display's backlight timed out, so the agent leaves "
                 "it alone and the screen rests on a black page. On such a display the "
                 "touchscreen can misbehave until the power is cut once "
                 "(docs/help/raspberry-pi.md)",
        )
        ctx.events.record(panel.id, "backlight_unanswered")
    if body.touch_faults and not panel.health.touch_faults:
        # Once, on the way in (#222): below Homeframe, but nothing else on
        # the screen's computer (a Pi or a mini PC) says it, and the symptom
        # is "taps do nothing".
        log.warning(
            "panel_touch_faulty",
            panel=panel.id,
            faults=body.touch_faults,
            device=body.touch_device,
            downs_per_s=body.touch_downs_per_s,
            hint="the touch panel or its driver sends touches nobody made, or positions "
                 "off the screen; on the screen's computer: sudo libinput debug-events. "
                 "The screen's Device page can set it to ignore touch "
                 "(docs/help/raspberry-pi.md, docs/help/mini-pc.md)",
        )
    if _touch_taken(body.touch_blocked) and not _touch_taken(panel.health.touch_blocked):
        # Once, on the way in (#189): the screen is up because its touch is
        # off, and nothing on the wall says so.
        log.warning(
            "panel_touch_blocked",
            panel=panel.id,
            why=body.touch_blocked,
            device=body.touch_blocked_device,
            hint="the screen's computer keeps its touchscreen from the kiosk: it sent "
                 "touches nobody made as the kiosk started, or the kiosk kept stopping. "
                 "The screen is a display; a mouse and a keyboard still work. Checked "
                 "again at each kiosk start (docs/help/raspberry-pi.md)",
        )
    was_low = panel.health.disk_free_mb is not None and panel.health.disk_free_mb < DISK_LOW_MB
    if body.disk_free_mb is not None and body.disk_free_mb < DISK_LOW_MB and not was_low:
        # Once, on the way down: the kiosk's profile and the agent's state need
        # room to write, and a full card fails one write at a time.
        log.error("panel_disk_full", panel=panel.id, free_mb=round(body.disk_free_mb),
                  hint="free space on the screen's card (journal, Chromium cache)")
        ctx.events.record(panel.id, "disk_full", free_mb=round(body.disk_free_mb))
    if body.safe_mode and not panel.health.safe_mode:
        # Once, on the transition: this is a panel that rebooted three times in
        # two hours and is now limping on purpose. It needs a person.
        log.error("panel_safe_mode", panel=panel.id,
                  hint="GPU compositing off, reboots spaced 2 h; clear from the admin once fixed")

    # The Pi agent's version. A tablet's `agent_version` is its Android app's,
    # which updates from the tablet APK store (panels/android.py), not by scp.
    shipped = shipped_agent_version() if body.platform not in APP_PLATFORMS else None
    if (
        body.agent_version
        and shipped
        and body.agent_version != shipped
        and (panel.id, body.agent_version) not in _version_warned
    ):
        _version_warned.add((panel.id, body.agent_version))
        log.warning(
            "agent_version_stale",
            panel=panel.id,
            reported=body.agent_version,
            shipped=shipped,
            hint="scp the agent source over and restart hadash-agent at uptime > 600 s "
                 "(docs/UPGRADE.md, the screen agent)",
        )

    if body.page_painting is False and panel.health.page_painting is not False:
        # Once, on the transition — a frozen page reports False on every
        # heartbeat until something reloads it, and one line is the signal.
        log.warning("page_not_painting", panel=panel.id)

    _animating_streak[panel.id] = (
        _animating_streak.get(panel.id, 0) + 1 if body.animating_at_rest is True else 0
    )
    if _animating_streak[panel.id] >= ANIMATING_HEARTBEATS:
        # Once per episode: a rest gate that has regressed trips this on
        # every resting heartbeat, and a quiet rest ends the episode.
        if panel.id not in _animating_warned:
            _animating_warned.add(panel.id)
            log.warning(
                "panel_animating_at_rest",
                panel=panel.id,
                hint=(
                    "the board is still running animations under the resting "
                    "face; the [data-saver] rest gate in "
                    "runtime/css/faces/rest-gate.css has regressed "
                    "(node e2e/rest-census.mjs to see which)"
                ),
            )
    elif body.animating_at_rest is False:
        _animating_warned.discard(panel.id)

    if body.power_ok is False and panel.health.power_ok is not False:
        # Once, on the transition — not on every heartbeat of a permanently
        # broken rung. The condition is structural (a compositor without a
        # power protocol), so the fix is topological, not a retry.
        if (body.mechanism or panel.health.backlight) in SYSFS_BACKLIGHTS:
            # A display with a backlight of its own (agent backlight.py,
            # #189): the writes keep failing, and the agent leaves it lit.
            log.warning(
                "display_backlight_uncontrollable",
                panel=panel.id,
                hint=(
                    "writes to this display's backlight fail: it may be dark "
                    "while it reads on. The agent writes 'on' again until one "
                    "goes through and stops dimming a display that keeps "
                    "refusing. Check the display's cable and power; on the Pi: "
                    "sudo hadash-doctor"
                ),
            )
        else:
            log.warning(
                "display_power_uncontrollable",
                panel=panel.id,
                hint=(
                    "software cannot power this display; 'off' is black pixels "
                    "over a lit backlight. Needs a compositor that implements "
                    "wlr-output-power-management (cage does not)."
                ),
            )

    if body.touched:
        ctx.screens.note_activity(panel.id, source="agent_touched")
        ctx.mqtt.publish_touch(panel.id)

    # A Frame has no touch by design (core/frames.py): its schedule, its room's
    # presence and its remotes wake it, so "no touchscreen" is not "cannot be
    # woken". Recorded, the guard refused every "off", night included (the
    # photo frame CM4's HDMI monitor stayed lit, 2026-12-02).
    # A screen set to ignore touch (#222) is not woken by a tap either.
    if (
        body.touch_ok is not None
        and getattr(panel, "frame", None) is None
        and not getattr(panel, "ignore_touch", False)
        # Nor one whose touch is kept from the kiosk (#189): the agent drops
        # its touches, and what it sends is not somebody at the screen.
        and not body.touch_blocked
    ):
        ctx.screens.set_wake_health(panel.id, body.touch_ok)

    if body.cdp_ok is False and panel.health.cdp_ok is not False:
        # Warning, once on the transition — `panel` is the pre-heartbeat
        # record, exactly as the two gates above rely on. Said on every
        # report, the bedroom produced 39 of these in a day for one fact.
        #
        # Without it, a panel whose kiosk was launched with no
        # `--remote-debugging-port` looks completely healthy: it heartbeats, it
        # obeys screen power, it reports its brightness. Navigate, reload and
        # the on-screen keyboard simply never work, each failing on its own and
        # each looking like a separate small bug. The bedroom panel ran that
        # way from the day it was installed.
        log.warning(
            "kiosk_devtools_unreachable",
            panel=panel.id,
            hint=(
                "The browser is not answering on its DevTools port. Navigate, "
                "reload and the on-screen keyboard need it. Launch Chromium "
                "with --remote-debugging-port."
            ),
        )

    if body.display_recoveries and body.display_recoveries > (
        panel.health.display_recoveries or 0
    ):
        # Warning, not info, and only when the running total has grown: the
        # agent reports the same total on every heartbeat, and the same
        # total is the same recovery. This is a panel that keeps going dark
        # on its own and putting itself back — it works, but only because
        # something is holding it up, and the day that stops working is a
        # dark screen in a kitchen with no explanation.
        log.warning(
            "display_recovered_by_agent",
            panel=panel.id,
            count=body.display_recoveries,
            hint="X's own DPMS is powering the output down; check the Xorg no-blanking config",
        )

    ctx.mqtt.publish_availability(panel.id, True)
    ctx.mqtt.publish_state(
        updated,
        brightness=body.brightness,
        screensaver=body.screen_state == "screensaver" if body.screen_state else None,
    )
    ctx.mqtt.publish_status(
        panel.id, status_text(updated, browser_attached=ctx.directives.has_browser(panel.id))
    )

    # Presence-resolved for the same reason as `/api/agent/config`: the two
    # replies must agree with `/panel` or the more frequent one wins the race
    # with the wrong answer.
    dashboard_id = ctx.presence.resolve_for_panel(updated)
    # Before the tuning: a Pi's first report says what it is, and its tier follows.
    software = _software(ctx, updated, body) if updated.platform not in APP_PLATFORMS else {}
    return {
        "ok": True,
        "heartbeat_seconds": 30,
        # Returned every time so a reassignment lands even if the agent's
        # socket was down when the directive was pushed.
        "dashboard_id": dashboard_id,
        # The same two keys, meaning the same two things, as `/api/agent/config`.
        # They disagreed for a while: config said `/panel` and this said the
        # board's own path, so an agent that reloaded from its last heartbeat
        # rather than its last config went back to a hardcoded board — the exact
        # durability problem `/panel` exists to remove, reintroduced on the path
        # taken more often.
        "kiosk_path": "/panel",
        "dashboard_path": f"/dashboards/{dashboard_id}" if dashboard_id else None,
        "screen": served_screen(updated),
        # Which way up, every time, like `screen`: a change made while the
        # socket was down lands within one report.
        **_rotation(updated),
        **_house(ctx, updated),
        # The current *target*, not just the policy: a screen change pushed
        # while the socket was down still lands within one heartbeat, the same
        # way `dashboard_id` rides this reply. `None` before the scheduler has
        # asserted anything, which an agent must read as "no opinion".
        "screen_target": ctx.screens.applied(updated.id),
        # Whether a *browser* is attached to this panel, which only the server
        # can answer — the agent and Chromium are separate processes on the
        # same box and neither can see the other's health.
        #
        # The agent's kiosk watchdog used to treat its own successful report as
        # evidence the browser was alive, which is a category error: it reset
        # the hang timer every 30s against a 90s threshold, so on any panel
        # that could reach its server the watchdog could never fire at all.
        # A browser that had crashed, hung, or was simply unreachable over CDP
        # would never be noticed.
        "browser_connected": ctx.directives.has_browser(updated.id),
        # The tier's tuning, browser flags included, as `/api/agent/config`
        # serves it. Only the config fetch carried it, and an agent fetches
        # config at start: a flag change waited for the panel's next reboot
        # (the accessibility switch, 2026-11-02). The agent writes new flags at
        # once and restarts the kiosk when the screen next rests.
        "tuning": _tuning_for(updated, ctx),
        # A tablet camera in "only when nobody is home": whether the house is
        # empty, on every heartbeat, so a socket that was down when it changed
        # catches up within one, and the app's answer never goes stale
        # (panels/tablet_presence.py).
        **_camera_presence(ctx, updated),
        **(
            _kept_when_unknown(presence=_presence(ctx, updated))
            if updated.platform == "android" else {}
        ),
        **_kept_when_unknown(alarms=_alarms(ctx, updated),
                             sleep_sound=_sleep_sound(ctx, updated)),
        **_wall_av(ctx, updated),
        **software,
    }


def _touch_taken(blocked: list[TouchBlock] | None) -> bool:
    """Whether touch is kept from the kiosk for something nobody chose (#189):
    any reason but the screen's own "Ignore touch"."""
    return any(why != "asked" for why in blocked or ())


def _note_screen_shown(ctx: AppContext, panel_id: str, body: AgentReport) -> None:
    """Once when a screen says its kiosk cannot be seen, and once when it can
    again: a Pi in that state says so on every heartbeat."""
    if body.screen_shown is None:
        return
    before = _screen_not_shown.get(panel_id)
    if body.screen_shown:
        if before is not None:
            del _screen_not_shown[panel_id]
            ctx.events.record(panel_id, "screen_not_shown", ok=True)
        return
    reason = body.screen_why_not or "unknown"
    if reason == before:
        return
    _screen_not_shown[panel_id] = reason
    log.warning(
        "screen_not_shown", panel=panel_id, reason=reason,
        hint="the kiosk is running where it cannot be seen; on the Pi: sudo hadash-doctor",
    )
    ctx.events.record(panel_id, "screen_not_shown", ok=False, reason=reason)


def _note_version(ctx: AppContext, panel: Panel, body: AgentReport) -> None:
    """A screen that came back on another version: kept in its history, so
    the Device health page can say when it last updated (#123) whether the
    update came over the air, from the admin's install, or from Google Play."""
    before, after = panel.health.agent_version, body.agent_version
    if before and after and before != after:
        ctx.events.record(panel.id, "version", before=before, after=after)
        if body.platform in APP_PLATFORMS and panel.use != "personal":
            # The household report's app updates (#239): the tablet or phone
            # app updated itself, and it is the new version that says so. A
            # Pi's update is counted where it ends (provision/updates.py).
            household_report.update_result("panel", panel.id, ok=True)


def _judge_restarts(panel: Panel, body: AgentReport) -> asked_restarts.Judged:
    """This report's restart totals against the stored ones, sorted into the
    screen's own and the ones somebody asked for (core/asked_restarts.py,
    #213). `panel` is the pre-heartbeat record."""
    last = body.last_restart
    before_version, version = panel.health.agent_version, body.agent_version
    return asked_restarts.judge(
        "panel",
        panel.id,
        before=panel.health.restarts,
        totals=body.restarts,
        tally=panel.health.restarts_asked,
        last_asked=panel.health.last_restart_asked,
        last_kind=last.kind if last is not None else None,
        last_reason=last.reason if last is not None else None,
        version_changed=bool(before_version and version and before_version != version),
    )


def _note_restarts(
    ctx: AppContext, panel: Panel, body: AgentReport, judged: asked_restarts.Judged
) -> None:
    """A screen that restarted itself since its last report: said once.

    The device reports running totals on every heartbeat, so the same totals
    are the same restarts — only a total that grew against the stored one
    (`panel` is the pre-heartbeat record) is news. Warning, not info, for the
    reason display_recoveries is one: a wall that keeps healing itself works,
    until the day it does not, and the totals are how that day is seen
    coming. One line and one Activity entry per kind that grew.

    A restart Homeframe or a person asked for (an update, Device health's
    Restart; `judged.asked`, #213) is not that: one info line and an
    `asked_restart` entry, which nothing counts as a fault.
    """
    if not body.restarts:
        return
    last = body.last_restart
    for kind, grew in judged.asked.items():
        log.info(
            "screen_restarted_as_asked", panel=panel.id, kind=kind, added=grew, why=judged.why
        )
        ctx.events.record(panel.id, "asked_restart", restart=kind, added=grew, why=judged.why)
    for kind, grew in judged.own.items():
        count = body.restarts[kind]
        reason = last.reason if last is not None and last.kind == kind else None
        log.warning(
            "screen_restarted_itself",
            panel=panel.id,
            kind=kind,
            count=count,
            reason=reason,
        )
        ctx.events.record(panel.id, "restart", restart=kind, count=count, added=grew,
                          reason=reason)


def _note_crashes(ctx: AppContext, panel: Panel, body: AgentReport) -> None:
    """A tablet app's crash, or a Pi whose browser kept failing until it went
    into safe mode: kept for a problem report and said in Activity."""
    from homeframe.system import crashes

    try:
        if body.platform == "android" and crashes.counted(ctx, panel.id, body.crashes):
            crashes.note(ctx, kind="tablet", device_id=panel.id, name=panel.name,
                         detail=body.last_crash or "", app_version=body.agent_version)
        elif body.platform not in APP_PLATFORMS and body.safe_mode \
                and not panel.health.safe_mode:
            crashes.note(ctx, kind="screen", device_id=panel.id, name=panel.name,
                         detail="The browser kept failing; the screen went into safe mode.",
                         app_version=body.agent_version)
    except Exception:  # noqa: BLE001 - a heartbeat never fails on this
        log.exception("crash_note_failed", panel=panel.id)


def _software(ctx: AppContext, panel: Panel, body: AgentReport) -> dict:
    """A Pi's update, OS-update schedule and whether now is a safe time to
    restart, on every heartbeat (§16.3). An old agent ignores the keys."""
    if body.platform in APP_PLATFORMS or not body.agent_version:
        return {}
    shipped = shipped_agent_version()
    book = software_of(ctx)
    try:
        book.heard(
            panel.id,
            version=body.agent_version,
            hardware=body.hardware,
            os_updates=body.os_updates,
            result=body.update_result,
            ota=body.ota,
        )
    except Exception:  # noqa: BLE001 - the software record must never fail a heartbeat
        log.exception("screen_software_record_failed", panel=panel.id)
        return {}
    wanted = book.wanted(panel.id)
    update = None
    if wanted and body.agent_version != wanted["version"] and (
        wanted.get("channel") == "test" or wanted["version"] == shipped
    ):
        # A nudge with an id, nothing more: the Pi's helper fetches the bundle
        # (a test build: from /agent/test/) from the server it pinned and
        # checks its signature.
        update = wanted
    return {
        "update": update,
        "os_updates_policy": _os_policy_for(book, body),
        "restart_ok": _restart_ok(_alarms(ctx, panel)),
    }


def _os_policy_for(book, body: AgentReport) -> dict:
    """The house's OS-update schedule. A screen from an image is an appliance:
    security updates are on for it (at the default time) until the admin has
    chosen either way under Screen updates."""
    policy = book.os_policy()
    if body.image and not book.os_policy_chosen():
        policy = policy.model_copy(update={"enabled": True})
    return policy.model_dump()


def _restart_ok(alarms: dict | None) -> bool:
    """Not while an alarm rings or is due within the hour (one with no time is
    not due), and not when the alarms could not be read: a restart can wait."""
    if alarms is None:
        return False
    if alarms.get("ringing"):
        return False
    soon = int(time.time() * 1000) + 3600 * 1000
    return not any(
        isinstance(a.get("at"), (int, float)) and a["at"] <= soon
        for a in alarms.get("upcoming") or []
    )


def _sleep_report(ctx: AppContext, panel: Panel, body: AgentReport) -> None:
    """The tablet's counts and any touch, to bedroom presence (sleep/service.py)."""
    from homeframe.sleep.service import sleep_of

    paused = body.presence_paused if body.presence is None else None
    if body.presence is None and not body.touched and not paused:
        # Neither: counting resumed with no frame yet, or it is off. Not paused now.
        if panel.platform == "android":
            with contextlib.suppress(Exception):
                sleep_of(ctx).unpaused(panel.id)
        return

    try:
        sleep_of(ctx).on_report(
            panel, body.presence.model_dump() if body.presence else None, touched=body.touched,
            paused=paused,
        )
    except Exception:  # noqa: BLE001 - presence must never fail a heartbeat
        log.exception("agent_presence_report_failed", panel=panel.id)


def _camera_presence(ctx: AppContext, panel: Panel) -> dict:
    from homeframe.panels import tablet_presence

    return tablet_presence.heartbeat(ctx, panel)


@router.post("/alarms/{alarm_id}/{action}")
async def agent_alarm(
    alarm_id: str,
    action: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    body: AlarmAnswer | None = None,
) -> dict:
    """Snooze or dismiss from the tablet's native alarm screen (docs/TABLET-APP.md).

    The same effect as the viewer routes (api/alarms.py), for the device token:
    the app's fallback rings when the page cannot, so it cannot rely on the
    page to answer either. Only an alarm that rings on this panel may be
    answered from it. The app queues and retries these while offline, so a
    409 (already dismissed elsewhere) is an answer, not a failure; it sends
    `at`, when it was pressed, so a snooze sent late runs from the press.
    """
    from homeframe.alarms.model import AlarmError
    from homeframe.alarms.service import alarms_of

    panel = await _require_panel_async(request, ctx)
    service = alarms_of(ctx)
    caller = f"panel:{panel.id}"
    try:
        alarm = service.get(alarm_id)
        if panel.id not in alarm.panels:
            raise AlarmError("No such alarm", status=404)
        if action == "snooze":
            pressed_at = body.at if body else None
            return service.snooze(alarm_id, caller=caller, pressed_at=pressed_at)
        if action == "dismiss":
            return service.dismiss(alarm_id, caller=caller)
    except AlarmError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    raise HTTPException(status_code=404, detail="Not an alarm action")


class ProximityReport(BaseModel):
    near: bool


@router.post("/proximity")
async def agent_proximity(
    body: ProximityReport, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """The tablet's proximity sensor went near or far (docs/TABLET-APP.md):
    straight to binary_sensor.<tablet>_proximity, as motion is. The app sends
    only changes, once a reading has held (0.23.3 and later); the report
    carries the same value every heartbeat. A value said again, and more
    changes in a row than a hand makes, are taken and not passed on
    (mqtt/bridge.py `publish_proximity`): the answer is the same either way."""
    panel = await _require_panel_async(request, ctx)
    ctx.mqtt.publish_proximity(panel, body.near)
    return {"ok": True}


class MotionReport(BaseModel):
    motion: bool
    source: Literal["stream", "face_wake", "motion_sensor"] | None = None


@router.post("/motion")
async def agent_motion(
    body: MotionReport, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """The tablet app's motion sensor changed (docs/TABLET-APP.md): straight to
    binary_sensor.<tablet>_motion, not after the next heartbeat. The app sends
    only changes, debounced on the tablet; the report carries the same value
    every heartbeat, and is what the console reads."""
    panel = await _require_panel_async(request, ctx)
    ctx.mqtt.publish_motion(panel, body.motion)
    return {"ok": True}


@router.websocket("/ws")
async def agent_socket(
    websocket: WebSocket, ctx: AppContext = Depends(get_ws_context)
) -> None:
    """Directives for one panel's agent: screen power, brightness, navigate.

    Separate from the browser's panel socket. They carry different traffic —
    the browser needs entity state, the agent needs none of it — and giving the
    agent the state stream would put a few hundred kilobytes an hour through a
    process whose entire job is writing to sysfs.
    """
    # The agent sends no Origin header and passes untouched; this gate is for
    # a browser page pointed here cross-origin, whose cookies the browser
    # would attach for it (see `ws_origin_allowed`).
    if not ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return

    panel = await _panel_from_token_async(websocket, ctx)
    if panel is None:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=64)

    def on_directive(directive: dict) -> None:
        try:
            queue.put_nowait(directive)
        except asyncio.QueueFull:
            # Dropping the oldest is right for screen commands: the newest one
            # is the truth, and replaying a backlog would flicker the panel
            # through every state it missed.
            try:
                queue.get_nowait()
                queue.put_nowait(directive)
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass

    unsubscribe = ctx.directives.subscribe(panel.id, on_directive)
    ctx.mqtt.publish_availability(panel.id, True)
    session = next(_session_serial)
    connected_at = time.monotonic()
    log.info("agent_connected", panel=panel.id, session=session)
    # The screen target a browser gets on connect, given to the agent too. An
    # agent that reconnects after the transition — the desk's did, daily —
    # otherwise holds whatever backlight state it last heard until the next
    # change, hours later.
    ctx.screens.resend(panel.id)

    async def pump() -> None:
        """Queue to socket, with a ping whenever the queue goes quiet."""
        while True:
            try:
                directive = await asyncio.wait_for(
                    queue.get(), timeout=AGENT_PING_INTERVAL_SECONDS
                )
            except TimeoutError:
                directive = {"type": "ping"}
            await websocket.send_json(directive)

    async def drain() -> None:
        """One long-lived reader, so the close frame is actually seen.

        Without it Starlette never delivers the disconnect and the handler
        sleeps in `queue.get()` forever — the session stays subscribed, the
        bus counts it as delivered-to, and it is only reaped when a later
        directive's write fails, possibly hours after the agent died. The
        agent sends no data frames today, so anything that is not a
        disconnect is ignored rather than answered.
        """
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return

    try:
        await websocket.send_json(
            {"type": "hello", "panel_id": panel.id,
             "screen": served_screen(panel)}
        )
        sender = asyncio.create_task(pump())
        receiver = asyncio.create_task(drain())
        done, pending = await asyncio.wait(
            {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for task in done:
            task.result()
    except Exception as exc:  # noqa: BLE001 — any disconnect ends the loop
        # Debug, not warning: a panel losing power or rebooting is the normal
        # way this ends, and logging it as a problem would fill the journal
        # with noise from a working system.
        log.debug("agent_socket_closed", panel=panel.id, reason=str(exc)[:80])
    finally:
        unsubscribe()
        with contextlib.suppress(Exception):
            await websocket.close()
        # The serial pairs this line with its `agent_connected`, and the
        # duration says whether this was a session or a blip — the old lines
        # carried neither, and correlating them against a Pi's journal during
        # the desk outage misled by hours.
        log.info(
            "agent_disconnected",
            panel=panel.id,
            session=session,
            seconds=round(time.monotonic() - connected_at, 1),
        )


# --- identity: the proof an agent asks for before adopting a discovered host --

#: What an agent may hand us to sign. `secrets.token_hex(16)` on the agent side
#: is 32 hex characters; the upper bound leaves room for a longer nonce without
#: letting the oracle sign arbitrary text.
_NONCE = re.compile(r"^[0-9a-f]{32,64}$")


@router.get("/identity")
def agent_identity(
    nonce: str, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """Prove to an agent that this host holds the install's discovery secret.

    Unauthenticated on purpose: the agent asking has not yet decided to trust
    this host, so it will not hand over its device token to ask. What it
    gets back is HMAC(secret, nonce + "\\n" + Host) — bound to the Host header
    the request arrived with, so a rogue that relays the nonce to the real
    server receives a proof over the real server's address, which the agent
    (signing over the address it actually reached) rejects. Not on `/healthz`:
    that endpoint's contract (FR-SEC-3) is liveness only, and an HMAC oracle,
    however narrow, is not that.
    """
    if not _NONCE.fullmatch(nonce):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="nonce must be 32 to 64 lowercase hex characters",
        )
    host = request.headers.get("host", "")
    return {"proof": proof(discovery_secret(ctx.secrets), nonce, host)}


def served_screen(panel: Any) -> dict[str, Any]:
    """The screen policy an agent works from, and whether a tap is how this
    screen is woken. A Frame has no touch by design (core/frames.py): its
    agent must not refuse "off" for want of a touchscreen, or it stays lit all
    night (agent service.py `_wake_guarded`; the photo frame CM4, 2026-12-02)."""
    ignore = bool(getattr(panel, "ignore_touch", False))
    frame = getattr(panel, "frame", None)
    # A Frame's "Dimmer from/until" (#217), from its settings as they are
    # saved: the agent keeps the window with its policy and wears the level
    # on a backlight it can set, with or without the server. Always served,
    # empty for any other screen, so a window taken away is taken away there
    # too. An agent before 0.7.26 does not read it.
    dimmer = (frame.served_dimmer() if frame is not None else
              {"dimmer_start": None, "dimmer_end": None, "dimmer_brightness": None})
    return {**panel.screen.model_dump(mode="json"),
            **dimmer,
            "touch_wakes": getattr(panel, "frame", None) is None and not ignore,
            # The screen takes no touch (#222): the agent drops it too.
            "ignore_touch": ignore,
            # Monitor standby (#246): the monitors' own power mode over the
            # cable as well. An agent before 0.7.27 does not read it.
            "ddc_power": bool(getattr(panel, "ddc_power", False)),
            # Who decides about the backlight (#189, models/panel.py
            # `BacklightControl`): in the config and in every reply, so a
            # change reaches the agent within one report. An agent before
            # 0.7.15 does not read it.
            "backlight": getattr(panel, "backlight_control", "auto")}


# --- the Homeframe app as someone's own (#90, panels/personal.py) ----------------


@router.get("/personal")
async def agent_personal(
    request: Request,
    form: Literal["phone", "tablet"] | None = None,
    widgets: str = "",
    ctx: AppContext = Depends(get_context),
) -> dict:
    """What the app polls while it is closed, as someone's personal app: its
    use (the admin may have made it a room's screen), its person, the messages
    routed to it now (for notifications), and their next event (the widget).
    `widgets` names the home-screen widgets the phone has placed (#127):
    `chores` adds their chores today, the chores up for grabs (`grabs`) and the
    pets with today's feedings (`pets`, #136), `household` who is home and what is open,
    `messages` their latest messages (`recent_messages`, #241).

    Asked every 15 minutes at most by Android's job scheduler, and on open.
    Each ask is its check-in (`personal_last_seen`): the admin's "Checks in
    from Sam's phone" (core/screen_status.py). `form`, when the app says
    it, is whether it runs on a phone or a tablet.
    """
    panel = await _require_panel_async(request, ctx)
    try:
        panel = ctx.panels.record_personal_checkin(panel.id, form=form)
    except RecordNotFound:
        raise _unauthorized() from None
    out = personal.summary(ctx, panel)
    if panel.use == "personal":
        out["messages"] = personal.inbox(ctx, panel)
        out["next_event"] = await personal.next_event(ctx, panel)
        wanted = {w.strip() for w in widgets.split(",")[:4]}
        # The messages widget (#241): their latest, seen or not.
        if "messages" in wanted:
            out["recent_messages"] = personal.recent_messages(ctx, panel)
        if wanted & {"chores", "household"}:
            from homeframe.panels import quick

            if "chores" in wanted:
                out["chores"] = await to_thread.run_sync(quick.my_chores, ctx, panel)
                # The same widget's chores up for grabs and pets (#136).
                out["grabs"] = await to_thread.run_sync(quick.my_grabs, ctx, panel)
                out["pets"] = await to_thread.run_sync(quick.widget_pets, ctx)
            if "household" in wanted:
                out["household"] = await quick.household(ctx, panel)
        # The household inbox's proposals waiting for this person (#52): the
        # app's "3 things from the school flyer" notification.
        from homeframe.api.inbox_phone import waiting

        out["inbox"] = waiting(ctx, panel)
    return out


class UseBody(BaseModel):
    use: Literal["room", "personal"]


@router.post("/use")
def agent_use(body: UseBody, request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """The app's own settings switched it (#90): a screen for a room, or its
    person's own app again. Someone's own needs an account it belongs to,
    which only the admin can give: without one the answer says so and
    nothing changes."""
    panel = _require_panel(request, ctx)
    if body.use == "personal" and (not panel.user_id or ctx.users.get(panel.user_id) is None):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Nobody is chosen for this app yet. In the Homeframe admin, open Screens, "
            "this screen, and choose whose app it is.",
        )
    if body.use != panel.use:
        updated = ctx.panels.update(panel.id, {"use": body.use})
        resolved = ctx.presence.resolve_for_panel(updated)
        if resolved:
            ctx.presence.note_shown(panel.id, resolved)
        ctx.audit.record(
            actor=f"panel:{panel.id}", action="panel.use", target=panel.id,
            detail={"use": body.use}, request=request,
        )
        panel = updated
    return personal.summary(ctx, panel)


@router.get("/tile")
async def agent_tile_choices(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """The scenes and scripts the quick-settings tile may run (never a lock,
    the garage or the alarm: panels/personal.py `tile_refusal`)."""
    await _require_panel_async(request, ctx)
    return {"choices": await personal.tile_choices(ctx)}


class TileBody(BaseModel):
    entity_id: str = Field(min_length=3, max_length=255, pattern=r"^(scene|script)\.[a-z0-9_]+$")


@router.post("/tile")
async def agent_tile(
    body: TileBody, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """The quick-settings tile was tapped: run its scene or script."""
    panel = await _require_panel_async(request, ctx)
    if panel.use != "personal":
        raise HTTPException(status.HTTP_409_CONFLICT, "The tile is for someone's own app.")
    try:
        refused = await personal.run_tile(ctx, body.entity_id, f"panel:{panel.id}")
    except Exception as exc:  # noqa: BLE001 - said to the person, as the tile's subtitle
        log.info("personal_tile_failed", panel=panel.id, error=str(exc))
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Home Assistant did not answer."
        ) from exc
    if refused is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, refused)
    ctx.audit.record(
        actor=f"panel:{panel.id}", action="panel.tile", target=body.entity_id, request=request
    )
    return {"ok": True}


class PushBody(BaseModel):
    """The app's own push token. Apple Push Notification service is the only
    provider: the Android app has none (it asks, and people use ntfy or the
    Home Assistant app)."""

    provider: Literal["apns"]
    token: str = Field(min_length=64, max_length=200, pattern=r"^[0-9a-f]+$")
    environment: Literal["development", "production"] = "production"
    # The app's bundle id: what the server's APNs key must be for.
    topic: str = Field(default="", max_length=155, pattern=r"^[A-Za-z0-9.-]*$")


@router.post("/personal/push")
async def agent_personal_push(
    body: PushBody, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """The iPhone and iPad app's APNs device token (#92, messages/apns.py), given
    at every launch. Kept either way; `enabled` says whether this server has an
    APNs key to use it with (without one the app's own check is the only way)."""
    from homeframe.messages.service import messages_of

    panel = await _personal_app(request, ctx)
    apns = messages_of(ctx).apns
    apns.register(panel.id, body.token, body.environment, body.topic)
    return {"ok": True, "enabled": apns.enabled}


# --- quick add, share and the widgets (#127, panels/quick.py, panels/inbox.py) --------


async def _personal_app(request: Request, ctx: AppContext) -> Panel:
    """Someone's own app, by its key in the header alone: these routes write, and
    a browser never sends that header by itself (no cookie or link reaches them)."""
    from homeframe.api.panels import PANEL_TOKEN_HEADER

    if not request.headers.get(PANEL_TOKEN_HEADER):
        raise _unauthorized()
    panel = await _require_panel_async(request, ctx)
    if panel.use != "personal":
        raise HTTPException(status.HTTP_409_CONFLICT, "This is for someone's own app.")
    return panel


@router.get("/personal/quick")
async def agent_personal_quick(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """What Quick add and Share to Homeframe offer: the calendars, lists and
    screens this person may use, and the defaults (today, their calendar, the
    shopping list, dinner)."""
    from homeframe.panels import quick

    panel = await _personal_app(request, ctx)
    return await quick.choices(ctx, panel)


#: A message's chosen screens (#127): named outside the model, whose `list` field
#: would shadow the builtin in its annotations.
ScreenIds = list[Annotated[str, Field(max_length=128)]]


class QuickAction(BaseModel):
    """One thing added from the phone (panels/quick.py `perform`)."""

    client_id: str = Field(default="", max_length=64)
    kind: Literal["event", "todo", "task", "meal", "chore", "claim", "fed", "message"]
    title: str = Field(default="", max_length=400)
    calendar: str = Field(default="", max_length=255)
    all_day: bool = False
    start: str = Field(default="", max_length=64)
    end: str = Field(default="", max_length=64)
    location: str = Field(default="", max_length=255)
    list: str = Field(default="", max_length=255)
    date: str = Field(default="", max_length=10)
    slot: str = Field(default="", max_length=32)
    chore_id: str = Field(default="", max_length=128)
    done: bool = True
    # A pet fed from the widget (#136); `again` a second feeding soon after the
    # last, `undo` the last feeding taken back.
    pet_id: str = Field(default="", max_length=128)
    again: bool = False
    undo: bool = False
    # A task's due date (YYYY-MM-DD).
    due: str = Field(default="", max_length=10)
    # A message (#127): to a person (`person.*`) or a room, on the screens chosen.
    text: str = Field(default="", max_length=300)
    person: str = Field(default="", max_length=128)
    room: str = Field(default="", max_length=128)
    urgent: bool = False
    deliver: Literal["", "auto", "phone", "both"] = ""
    screens: ScreenIds | None = Field(default=None, max_length=12)


@router.post("/personal/do")
async def agent_personal_do(
    body: QuickAction, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """Quick add's event, task, list item or meal, a message, or a chore ticked on
    the widget, done once per `client_id` (the phone's offline queue sends again
    after a lost answer). 403: the person's profile says no; 422: never as sent; 503: try later."""
    from homeframe.panels import quick

    panel = await _personal_app(request, ctx)
    try:
        return await quick.perform(ctx, panel, body.model_dump())
    except RuntimeError as exc:
        log.info("personal_do_failed", panel=panel.id, kind=body.kind, error=str(exc))
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


async def _personal_shower(request: Request, ctx: AppContext) -> tuple[Panel, Any]:
    """Somebody's own app and its person, for showing a library photo on a
    screen (#122): the same people who may share one from their phone."""
    from homeframe.panels import quick
    from homeframe.panels.personal import owner

    panel = await _personal_app(request, ctx)
    account = owner(ctx, panel)
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose whose app this is in the admin.")
    if quick._ended(quick._policies(ctx, panel)):  # noqa: SLF001
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Guest access has ended.")
    return panel, account


@router.get("/personal/photos")
async def agent_personal_photos(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """The albums "Show a photo from the library" picks from (#122): the
    house's picture library, and all of Immich for an admin's own app."""
    from homeframe.pictures import send

    _panel, account = await _personal_shower(request, ctx)
    return {"albums": send.pick_albums(everything=getattr(account, "role", None) == "admin")}


@router.get("/personal/photos/{album_id}")
async def agent_personal_album(
    album_id: str, request: Request, offset: int = 0, limit: int = 60,
    ctx: AppContext = Depends(get_context),
) -> dict:
    """One album's photos, newest first, a page at a time. Each `url` is a
    small picture, fetched with the app's own key (api/wallpapers.py)."""
    from homeframe.pictures import send

    _panel, account = await _personal_shower(request, ctx)
    try:
        return await send.pick_photos(
            album_id, everything=getattr(account, "role", None) == "admin",
            offset=max(0, min(offset, 100_000)), limit=max(1, min(limit, 120)))
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such album") from None


class PersonalShow(BaseModel):
    """A library photo onto a screen (pictures/send.py `show`)."""

    ref: str = Field(pattern=r"^[iubr]/[A-Za-z0-9._-]{1,128}$")
    album: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    target: str = Field(default="everywhere", max_length=100)
    seconds: int = Field(default=60, ge=10, le=600)
    note: str = Field(default="", max_length=140)


@router.post("/personal/show")
async def agent_personal_show(
    body: PersonalShow, request: Request, ctx: AppContext = Depends(get_context)
) -> dict:
    """Show a photo already in the library on a screen now (#122): what
    Share to Homeframe's "Show on a screen" does with a photo from the
    phone, with one picked from the house's albums instead. Nothing is
    uploaded, copied or changed."""
    from homeframe.core.errors import Invalid
    from homeframe.pictures import send

    panel, account = await _personal_shower(request, ctx)
    if not ctx.photo_sends.check(account.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "That is a lot of photos at once; wait a few minutes.")
    target = send.parse_target(body.target or "everywhere")
    if target.kind == "screen" and target.value in {
        p.id for p in ctx.panels.list() if p.use == "personal"
    }:
        raise Invalid("Choose a screen in a room.")
    if not await send.can_show(body.ref, body.album,
                               everything=getattr(account, "role", None) == "admin"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That photo is not in that album")
    shown = await send.show(ctx, body.ref, target=target, sender=account.name,
                            seconds=body.seconds, caption=body.note)
    ctx.audit.record(actor=f"panel:{panel.id}", action="photo.show", target=body.ref,
                     detail={"to": body.target or "everywhere", "walls": shown["walls"],
                             "tvs": shown["tvs"], "held": shown["held"]},
                     request=request)
    return {"ok": True, "to": "show", **shown}


@router.post("/personal/share")
async def agent_personal_share(request: Request, ctx: AppContext = Depends(get_context)) -> dict:
    """A photo, a PDF or words from the phone's share sheet. Multipart: `file`
    (or `text`: words shared from another app, to the inbox only), `to`
    ("inbox": the household inbox, pending for the admin; "show": on a screen
    now, a photo only), `target` ("screen:<id>", "room:<id>", "everywhere"),
    `seconds`, `note`, `client_id` (an inbox share sent again after a lost
    answer is kept once)."""
    import asyncio as _asyncio

    from starlette.datastructures import UploadFile

    from homeframe.core.errors import Invalid
    from homeframe.panels import quick
    from homeframe.panels.inbox import MAX_BYTES, TEXT_MAX, inbox_of, public
    from homeframe.panels.personal import owner
    from homeframe.pictures import send

    panel = await _personal_app(request, ctx)
    account = owner(ctx, panel)
    if account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Choose whose app this is in the admin.")
    policies = quick._policies(ctx, panel)  # noqa: SLF001
    if quick._ended(policies):  # noqa: SLF001
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Guest access has ended.")
    declared = request.headers.get("content-length") or ""
    if declared.isdigit() and int(declared) > MAX_BYTES + 64 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That file is larger than 25 MB.")
    form = await request.form(max_files=1, max_fields=8)
    shared_text = ""
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            shared_text = str(form.get("text") or "").strip()
            if not shared_text:
                raise Invalid("Choose a photo or a PDF to share.")
        to = str(form.get("to") or "inbox")
        note = str(form.get("note") or "")
        client_id = str(form.get("client_id") or "")
        raw_target = str(form.get("target") or "")
        try:
            seconds = int(str(form.get("seconds") or send.SECONDS_DEFAULT))
        except ValueError:
            raise Invalid("How long should it show?") from None
        chunks: list[bytes] = []
        size = 0
        while isinstance(upload, UploadFile) and (chunk := await upload.read(1024 * 1024)):
            size += len(chunk)
            if size > MAX_BYTES:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                                    "That file is larger than 25 MB.")
            chunks.append(chunk)
        data = b"".join(chunks)
        name = (upload.filename or "") if isinstance(upload, UploadFile) else ""
    finally:
        await form.close()
    done = quick._done_of(ctx)  # noqa: SLF001
    if client_id and quick.CLIENT_ID.match(client_id):
        again = done.get(panel.id, client_id)
        if again is not None:
            return {**again, "again": True}
    if shared_text and to != "inbox":
        raise Invalid("Words go to the household inbox; a photo can show on a screen.")
    if to == "show":
        if not ctx.photo_sends.check(account.id):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                "That is a lot of photos at once; wait a few minutes.")
        target = send.parse_target(raw_target or "everywhere")
        if target.kind == "screen" and target.value in {
            p.id for p in ctx.panels.list() if p.use == "personal"
        }:
            raise Invalid("Choose a screen in a room.")
        saved = await _asyncio.to_thread(send.store, data, keep=False)
        shown = await send.show(ctx, saved["ref"], target=target, sender=account.name,
                                seconds=seconds, caption=note)
        answer = {"ok": True, "to": "show", **shown}
        ctx.audit.record(actor=f"panel:{panel.id}", action="photo.send", target=saved["ref"],
                         detail={"to": raw_target or "everywhere", "walls": shown["walls"],
                                 "tvs": shown["tvs"], "held": shown["held"]},
                         request=request)
    elif to == "inbox":
        from homeframe.inbox.links import photo_in

        # One link to a photo (an Immich photo, a picture on the web) is kept
        # as the link, fetched through the inbox's link rules (inbox/links.py).
        linked = await photo_in(ctx, shared_text) if shared_text else None
        if linked is not None:
            record = inbox_of(ctx).add_link(
                linked[0], linked[1].content_type, name="", note=note,
                by=f"user:{account.id}", by_name=account.name, via=f"panel:{panel.id}")
        elif shared_text:
            if len(shared_text) > TEXT_MAX:
                raise Invalid("That is too long to share; share part of it.")
            record = await _asyncio.to_thread(
                inbox_of(ctx).add_text, shared_text, name="", note=note,
                by=f"user:{account.id}", by_name=account.name, via=f"panel:{panel.id}",
            )
        else:
            record = await _asyncio.to_thread(
                inbox_of(ctx).add, data, name=name, note=note, by=f"user:{account.id}",
                by_name=account.name, via=f"panel:{panel.id}",
            )
        answer = {"ok": True, "to": "inbox", "item": public(record)}
        ctx.audit.record(actor=f"panel:{panel.id}", action="inbox.add", target=record["id"],
                         detail={"kind": record["kind"], "link": bool(record.get("link"))},
                         request=request)
        # Read now when the household turned reading on (inbox/service.py).
        from homeframe.inbox.service import service_of

        service_of(ctx).added(record)
    else:
        raise Invalid("Send it to the household inbox, or show it on a screen.")
    if client_id and quick.CLIENT_ID.match(client_id):
        done.put(panel.id, client_id, answer)
    return answer
