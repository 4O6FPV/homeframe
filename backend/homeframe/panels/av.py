"""A wall screen's microphone, speaker and camera, and its voice satellite (#232).

A Pi or PC screen's agent (agent av.py) says what sound and camera devices it
has, when that changes; an admin chooses which are used and how loud, and can
test each from the screen's Device page; and the same screen can be a Home
Assistant voice satellite (agent voice.py), with the wake words and the name
the tablet app's satellite has (`Panel.tablet_voice`).

What the agent reports is kept in memory (`ctx.av`): it is a view of the
device, the agent says it again when the server asks (`av_wanted` in the
report's reply), and nothing here is worth a write to the disk per change.

Privacy: the tests are an admin's, each is written to the audit trail and the
screen's history, and only levels (never sound) and one still leave the
screen. Nothing else opens its microphone or camera.
"""

from __future__ import annotations

import re
import secrets
import time
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_serializer

from homeframe.core.errors import Conflict, Invalid, NotFound
from homeframe.models.panel import Panel, ScreenAv, utcnow_iso
from homeframe.panels import android
from homeframe.panels.remote import NOT_CONNECTED
from homeframe.storage.json_store import RecordNotFound

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

TESTS = ("microphone", "speaker", "camera")
#: A test older than this with no answer did not get one.
TEST_TIMEOUT_S = 25
#: How long "asked" stands with no word from the screen about its setup.
SETUP_ASKED_S = 300
#: A microphone test whose screen said it is putting the microphone right
#: first (`fixing`: the device restarts itself, then the test runs again).
FIXING_TIMEOUT_S = 100
MAX_STILL_BYTES = 4 * 1024 * 1024
#: What a test can end in (agent av.py), as the admin words them.
RESULTS = (
    "good", "low", "silent", "played", "ok", "no_microphone", "no_speaker", "no_camera",
    "no_answer", "busy", "no_jpeg", "no_tools", "no_service", "busy_test", "failed",
    # A microphone that is there and sends no data at all.
    "no_data",
    # The camera test, while the house camera's stream has the camera
    # (panels/tablet_camera.py): no picture is taken.
    "house_camera",
)
SETTINGS = ("microphone", "speaker", "camera", "speaker_volume", "microphone_volume",
            "voice_muted", "wake_sensitivity", "intercom", "intercom_camera")
#: The settings that are the voice satellite's: served to the agent as `voice`.
VOICE_SETTINGS = ("voice_muted", "wake_sensitivity")
#: The wall's intercom (#242) is its page's and the server's: the agent is
#: told of a call's camera when there is one (`camera_hold`), not of these.
INTERCOM_SETTINGS = ("intercom", "intercom_camera")
#: The on/off settings: sent as anything, kept as a bool.
SWITCHES = ("voice_muted", *INTERCOM_SETTINGS)

NOT_A_WALL = (
    "Only a screen with the Homeframe agent (a Raspberry Pi or a PC) has these settings. "
    "A tablet's are on its own Audio and Device pages."
)


class Device(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    bus: Literal["usb", "bluetooth", "built_in", "hdmi"] = "built_in"


class Sharpness(BaseModel):
    """A camera's own `sharpness` control: its range, default and value now."""

    min: int = Field(ge=-1000, le=1000)
    max: int = Field(ge=-1000, le=1000)
    default: int | None = Field(default=None, ge=-1000, le=1000)
    value: int | None = Field(default=None, ge=-1000, le=1000)


class Picture(BaseModel):
    """What a wall's camera offers for its picture (agent picture.py): the
    Motion-JPEG sizes it gives, and its sharpness control when it has one."""

    sizes: list[str] = Field(default_factory=list, max_length=24)
    sharpness: Sharpness | None = None

    @field_validator("sizes")
    @classmethod
    def _sizes(cls, value: list[str]) -> list[str]:
        return [s for s in value if re.fullmatch(r"[0-9]{3,4}x[0-9]{3,4}", s)]


class CameraDevice(Device):
    picture: Picture | None = None

    @model_serializer(mode="wrap")
    def _no_empty_picture(self, handler: Any) -> dict[str, Any]:
        out = handler(self)
        if out.get("picture") is None:
            out.pop("picture", None)
        return out


class Card(BaseModel):
    name: str = Field(max_length=120)
    bus: Literal["usb", "bluetooth", "built_in", "hdmi"] = "built_in"
    capture: bool = False


class Audio(BaseModel):
    ok: bool = False
    why: Literal["no_tools", "no_service"] | None = None
    inputs: list[Device] = Field(default_factory=list, max_length=32)
    outputs: list[Device] = Field(default_factory=list, max_length=32)
    # The kernel's sound cards, said only while the sound server is missing.
    hardware: list[Card] = Field(default_factory=list, max_length=16)


class Picked(BaseModel):
    microphone: str | None = Field(default=None, max_length=200)
    microphone_auto: bool = True
    speaker: str | None = Field(default=None, max_length=200)
    speaker_auto: bool = True
    camera: str | None = Field(default=None, max_length=200)
    camera_auto: bool = True


class DeviceLevels(BaseModel):
    """The picked speaker's and microphone's own levels when the list was
    read, percent (a device can stand above 100); absent from an agent that
    does not say them."""

    speaker: int | None = Field(default=None, ge=0, le=1000)
    microphone: int | None = Field(default=None, ge=0, le=1000)


class AvReport(BaseModel):
    """`av` in the agent's report: what the screen has and what it uses."""

    audio: Audio = Field(default_factory=Audio)
    cameras: list[CameraDevice] = Field(default_factory=list, max_length=16)
    picked: Picked = Field(default_factory=Picked)
    levels: DeviceLevels = Field(default_factory=DeviceLevels)


class VoiceReport(BaseModel):
    """`voice` in the agent's report: the satellite's unit as the agent has it."""

    service: Literal["off", "not_installed", "installing", "starting", "running", "error"] = "off"
    why: str | None = Field(default=None, max_length=64)
    connected: bool | None = None
    installed: bool | None = None
    supported: bool | None = None
    # The satellite's own playback level, percent (the media player Home
    # Assistant shows), while it runs: its replies play at this level and
    # then the speaker's, and so does the speaker test.
    volume: int | None = Field(default=None, ge=0, le=100)
    # Whether a wake word here goes to realtime voice now (#241): False while
    # the server wants it means the satellite has no hand-over yet.
    realtime: bool | None = None


class SoundSetup(BaseModel):
    """`sound_setup` in the agent's report: how root's sound setup on the
    screen stands (its `sound-result.json`), or that it could not be asked."""

    state: Literal["running", "done", "failed"]
    reason: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9_]*$")
    voice: bool = False
    at: str | None = Field(default=None, max_length=40)


class TestResult(BaseModel):
    """A test's answer from the agent (POST /api/agent/av/result)."""

    id: str = Field(min_length=1, max_length=64)
    test: Literal["microphone", "speaker", "camera"]
    ok: bool = False
    result: str = Field(max_length=32)
    device: str | None = Field(default=None, max_length=120)
    peak_db: float | None = Field(default=None, ge=-200, le=10)
    rms_db: float | None = Field(default=None, ge=-200, le=10)
    series: list[int] = Field(default_factory=list, max_length=64)
    volume: int | None = Field(default=None, ge=0, le=100)
    # The speaker test: the satellite's own level the tone was played at.
    voice_volume: int | None = Field(default=None, ge=0, le=100)


def is_wall(panel: Panel) -> bool:
    """A screen whose own agent can do this: a Pi or a PC, not a tablet."""
    return (panel.kind or "agent") == "agent" and panel.platform in ("pi", "pc")


def _wall(ctx: AppContext, panel_id: str) -> Panel:
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    if not is_wall(panel):
        raise Invalid(NOT_A_WALL)
    return panel


def _kept(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    return ctx.av.setdefault(panel_id, {})


def _settings(panel: Panel) -> ScreenAv:
    current = panel.av
    return current if isinstance(current, ScreenAv) else ScreenAv.model_validate(current or {})


# --- what the agent is served, and what it says ----------------------------------


def agent_settings(panel: Panel) -> dict[str, Any]:
    """`av` in the agent's config and report reply."""
    return _settings(panel).model_dump(
        mode="json", exclude={*VOICE_SETTINGS, *INTERCOM_SETTINGS})


def intercom(ctx: AppContext, panel: Any) -> tuple[bool, bool]:
    """(calls, camera) for the intercom (#242, intercom/calls.py): whether
    this wall takes and places live calls, and whether its camera is shown in
    them. Both are the household's choice (`ScreenAv.intercom`,
    `intercom_camera`), and each needs the device: a microphone the screen's
    sound server lists, a camera the agent lists. A server that has not heard
    the device list yet (it restarted) says no until it has."""
    if not isinstance(panel, Panel) or not is_wall(panel):
        return False, False
    settings = _settings(panel)
    if not settings.intercom:
        return False, False
    devices = (getattr(ctx, "av", None) or {}).get(panel.id, {}).get("devices") or {}
    audio = devices.get("audio") or {}
    if not audio.get("ok") or not audio.get("inputs"):
        return False, False
    return True, bool(settings.intercom_camera and devices.get("cameras"))


def _tell_intercom(ctx: AppContext, panel: Any, before: tuple[bool, bool]) -> None:
    """The wall's page asks again who it can call, now: its Intercom switch
    was turned on or off, or the microphone it needs came or went. Without
    this the menu's Intercom entry followed minutes later, at the page's next
    look (frontend runtime/intercom-boot.js)."""
    if intercom(ctx, panel) != before:
        ctx.directives.send(panel.id, {"type": "intercom", "refresh": True})


def agent_voice(ctx: AppContext, panel: Panel) -> dict[str, Any]:
    """`voice` for a wall's agent: the tablet's shape (`android.voice_settings`,
    its profile holds included), the wall's mute and its wake sensitivity,
    `realtime`: its wake word goes to realtime voice (#241,
    voice/realtime/screens.py) instead of Home Assistant's pipeline, and
    `follow_up`: the house's one follow-up setting, for both."""
    from homeframe.voice.realtime.screens import follow_up, uses_realtime

    settings = _settings(panel)
    return {**android.voice_settings(panel, ctx), "muted": settings.voice_muted,
            "sensitivity": settings.wake_sensitivity,
            "realtime": uses_realtime(ctx, panel), "follow_up": follow_up(ctx)}


def wanted(ctx: AppContext, panel: Panel) -> bool:
    """Whether the server has no device list for this wall (it restarted):
    the agent says it again."""
    return is_wall(panel) and "devices" not in ctx.av.get(panel.id, {})


def heard(ctx: AppContext, panel: Panel, av: Any, voice: Any, sound_setup: Any = None) -> None:
    """A report's `av`, `voice` and `sound_setup`. A shape this server does
    not know is not kept, and never refuses the heartbeat."""
    if sound_setup is not None:
        try:
            setup = SoundSetup.model_validate(sound_setup).model_dump(mode="json")
        except ValidationError:
            setup = None
        if setup is not None:
            kept = _kept(ctx, panel.id)
            before = kept.get("setup") or {}
            kept["setup"] = setup
            if setup["state"] != "running" and (before.get("state"), before.get("at")) != (
                    setup["state"], setup["at"]) and before:
                # How it ended, in the screen's history (once per run; not
                # for the old result a restarted server is told again).
                ctx.events.record(panel.id, "av_setup_result", state=setup["state"],
                                  why=setup["reason"])
    if av is not None:
        try:
            devices = AvReport.model_validate(av).model_dump(mode="json")
        except ValidationError:
            devices = None
        if devices is not None:
            kept = _kept(ctx, panel.id)
            before = kept.get("devices")
            could = intercom(ctx, panel)
            kept["devices"] = devices
            kept["devices_at"] = utcnow_iso()
            _tell_intercom(ctx, panel, could)
            if before is not None and _names(before) != _names(devices):
                # Something was plugged in or pulled: the screen's history says so.
                ctx.events.record(panel.id, "av_devices", **_counts(devices))
    if voice is not None:
        try:
            status = VoiceReport.model_validate(voice).model_dump(mode="json")
        except ValidationError:
            return
        kept = _kept(ctx, panel.id)
        before = kept.get("voice")
        kept["voice"] = status
        if before is None or before.get("service") != status["service"]:
            ctx.events.record(panel.id, "voice_satellite", state=status["service"],
                              why=status["why"])


def _names(devices: dict[str, Any]) -> set[str]:
    audio = devices.get("audio") or {}
    return {f"{kind}:{d['id']}" for kind, group in (
        ("in", audio.get("inputs") or []), ("out", audio.get("outputs") or []),
        ("cam", devices.get("cameras") or [])) for d in group}


def _counts(devices: dict[str, Any]) -> dict[str, int]:
    audio = devices.get("audio") or {}
    return {"microphones": len(audio.get("inputs") or []),
            "speakers": len(audio.get("outputs") or []),
            "cameras": len(devices.get("cameras") or [])}


# --- the admin's view and settings -------------------------------------------------


def view(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    """Everything the screen's "Microphone, speaker and camera" section shows."""
    panel = _wall(ctx, panel_id)
    kept = ctx.av.get(panel_id, {})
    return {
        "settings": _settings(panel).model_dump(mode="json"),
        "devices": kept.get("devices"),
        "devices_at": kept.get("devices_at"),
        "connected": ctx.directives.has_agent(panel_id),
        "voice": {**android.voice_settings(panel, ctx), "status": kept.get("voice"),
                  "sensitivity": _settings(panel).wake_sensitivity},
        "test": test_view(ctx, panel_id),
        # Sound setup on the screen: asked, running, done, or failed and why.
        "setup": _setup_view(kept),
    }


def set_settings(
    ctx: AppContext, panel_id: str, sent: dict[str, Any], *, actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Change which devices a wall uses and how loud; absent fields keep what
    is set, a device or volume sent as null is back to automatic."""
    panel = _wall(ctx, panel_id)
    could = intercom(ctx, panel)
    merged = _settings(panel).model_dump(mode="json")
    for key in SETTINGS:
        if key in sent:
            merged[key] = bool(sent[key]) if key in SWITCHES else sent[key]
    try:
        settings = ScreenAv.model_validate(merged)
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0]) from exc
    try:
        updated = ctx.panels.update(panel_id, {"av": settings.model_dump(mode="json")})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    ctx.audit.record(actor=actor, action="panel.av.settings", target=panel_id,
                     detail=settings.model_dump(mode="json"), request=request)
    ctx.directives.send(panel_id, {"type": "av", "settings": agent_settings(updated)})
    if any(key in sent for key in VOICE_SETTINGS):
        ctx.directives.send(panel_id, {"type": "voice", "settings": agent_voice(ctx, updated)})
    if "speaker_volume" in sent and actor != f"panel:{panel_id}":
        # A video playing on the screen itself shows this level as its volume
        # (#234, pages/wall-watch/player.js): its page hears the change now.
        # Not the screen's own change: it knows, and an echo could arrive late.
        level = speaker_level(ctx, panel_id)
        if level is not None:
            ctx.directives.send(panel_id, {"type": "watch", "action": "speaker", "value": level})
    _tell_intercom(ctx, updated, could)
    return view(ctx, panel_id)


def set_voice(
    ctx: AppContext, panel_id: str, sent: dict[str, Any], *, actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """The screen as a voice satellite, a tablet or a wall: the tablet's
    settings and rules (`android.set_voice`). A wall's agent is told at once."""
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    if panel.platform in ("android", "ios"):
        return android.set_voice(ctx, panel_id, sent, actor=actor, request=request)
    if not is_wall(panel):
        raise Invalid("Only a screen with the Homeframe agent or the Homeframe tablet app "
                      "can be a voice satellite")
    status = ctx.av.get(panel_id, {}).get("voice") or {}
    if sent.get("enabled") and status.get("supported") is False:
        raise Invalid("This screen's computer is 32-bit, and the voice satellite needs a "
                      "64-bit one (a Raspberry Pi 4 or 5 with the 64-bit system, or a PC).")
    # A wall's wake sensitivity is its `ScreenAv.wake_sensitivity`, the one its
    # agent reads (`agent_voice`): sent here it is saved there, never kept
    # unused in `tablet_voice` (#275).
    sent = dict(sent)
    level = sent.pop("sensitivity", ...)
    out = android.set_voice(ctx, panel_id, sent, actor=actor, request=request, wall=True)
    if level is not ...:
        set_settings(ctx, panel_id, {"wake_sensitivity": level}, actor=actor, request=request)
    updated = ctx.panels.get(panel_id) or panel
    voice = agent_voice(ctx, updated)
    ctx.directives.send(panel_id, {"type": "voice", "settings": voice})
    return {**out, "sensitivity": voice["sensitivity"], "status": status or None}


# --- the screen's own control (the board's Volume sheet) ---------------------------

#: What a board may change about its own sound: how loud, and the mute.
#: Which device is used stays the admin's.
LEVELS = ("speaker_volume", "microphone_volume", "voice_muted")


def levels(ctx: AppContext, panel_id: str) -> dict[str, Any]:
    """What the board's own Volume sheet shows: the speaker and the microphone
    this wall uses, each with its level (0-100), and the voice assistant's
    mute. A part the screen does not have (no sound server, no such device,
    the assistant off) is null, and the sheet leaves it out.

    A level is the one saved (`ScreenAv`, the admin's own setting); where
    none is saved yet, the device's as the agent last read it, else null."""
    panel = _wall(ctx, panel_id)
    settings = _settings(panel)
    devices = ctx.av.get(panel_id, {}).get("devices") or {}
    audio = devices.get("audio") or {}
    picked = devices.get("picked") or {}

    def part(kind: str, saved: int | None) -> dict[str, Any] | None:
        if not audio.get("ok") or not picked.get(kind):
            return None
        if saved is None:
            saved = (devices.get("levels") or {}).get(kind)
        return {"volume": None if saved is None else max(0, min(100, int(saved)))}

    microphone = part("microphone", settings.microphone_volume)
    listening = microphone is not None and bool(android.voice_settings(panel, ctx).get("enabled"))
    return {
        "speaker": part("speaker", settings.speaker_volume),
        "microphone": microphone,
        "voice": {"muted": settings.voice_muted} if listening else None,
    }


def speaker_level(ctx: AppContext, panel_id: str) -> int | None:
    """The level of the speaker this screen uses (0-100): the one a video on
    the screen itself plays at. None where it has no speaker level of its own
    (not a wall, no sound server, no speaker, or a level nobody knows yet)."""
    try:
        speaker = levels(ctx, panel_id)["speaker"]
    except (Invalid, NotFound):
        return None
    return None if speaker is None else speaker["volume"]


def set_levels(
    ctx: AppContext, panel_id: str, sent: dict[str, Any], *, actor: str, request: Any = None,
) -> dict[str, Any]:
    """The board's own change: the same settings the admin edits, by the same
    path (`set_settings`: saved, audited, sent to the agent at once), levels
    and mute only."""
    change = {key: sent[key] for key in LEVELS if sent.get(key) is not None}
    if not change:
        raise Invalid("No level to set")
    set_settings(ctx, panel_id, change, actor=actor, request=request)
    return levels(ctx, panel_id)


def setup_sound(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict[str, Any]:
    """Ask the screen to install its sound server (agent `sound_setup`): for
    a screen set up before sound was part of the install."""
    _wall(ctx, panel_id)
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    ctx.audit.record(actor=actor, action="panel.av.setup", target=panel_id, request=request)
    ctx.events.record(panel_id, "av_setup")
    delivered = bool(ctx.directives.send(panel_id, {"type": "sound_setup"}))
    if delivered:
        # Until the screen says how it goes (`sound_setup` in its report).
        kept = _kept(ctx, panel_id)
        kept["setup"] = {"state": "asked", "reason": None, "voice": False, "at": utcnow_iso()}
        kept["setup_asked"] = time.monotonic()
    return {"delivered": delivered, "setup": _setup_view(ctx.av.get(panel_id, {}))}


def _setup_view(kept: dict[str, Any]) -> dict[str, Any] | None:
    """Sound setup as the admin sees it. `asked` is the server's own word
    until the screen reports; a screen that never does (software before
    0.7.3 says nothing about setup) is not left "asked" for ever."""
    setup = kept.get("setup")
    if setup and setup.get("state") == "asked" and \
            time.monotonic() - kept.get("setup_asked", 0.0) > SETUP_ASKED_S:
        return None
    return setup


# --- the tests -----------------------------------------------------------------------


def start_test(
    ctx: AppContext, panel_id: str, test: str, *, device: str | None = None,
    volume: int | None = None, actor: str, request: Any,
) -> dict[str, Any]:
    """Ask the screen to run one test now. The answer arrives from its agent
    (`finish_test`); the admin reads it with `test_view`."""
    _wall(ctx, panel_id)
    if test not in TESTS:
        raise Invalid("Unknown test")
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    kept = _kept(ctx, panel_id)
    running = kept.get("test")
    if running and running.get("state") == "running" and \
            time.monotonic() - running["started"] < TEST_TIMEOUT_S:
        raise Conflict("A test is already running on this screen. Try again in a moment.")
    request_id = secrets.token_hex(8)
    kept["test"] = {"id": request_id, "test": test, "state": "running",
                    "started": time.monotonic(), "at": utcnow_iso()}
    kept.pop("still", None)
    # Who looked through the camera or listened, and when: both trails.
    ctx.audit.record(actor=actor, action=f"panel.av.test.{test}", target=panel_id,
                     detail={"device": device, **({"volume": volume} if test == "speaker" else {})},
                     request=request)
    ctx.events.record(panel_id, "av_test", test=test, by=actor)
    directive: dict[str, Any] = {"type": "av_test", "test": test, "id": request_id}
    if device:
        directive["device"] = device
    if test == "speaker" and volume is not None:
        directive["volume"] = volume
    ctx.directives.send(panel_id, directive)
    return test_view(ctx, panel_id) or {}


def finish_test(ctx: AppContext, panel: Panel, body: TestResult) -> bool:
    """The agent's answer; False when it is not for the test now running."""
    running = ctx.av.get(panel.id, {}).get("test")
    if not running or running.get("id") != body.id or running.get("test") != body.test:
        return False
    if body.result == "fixing":
        # Not the answer yet: the microphone sent no data, the screen is
        # putting it right and tests again. Once, and only while it runs.
        if running.get("state") != "running" or running.get("stage") == "fixing":
            return False
        running.update(stage="fixing", started=time.monotonic(), device=body.device)
        return True
    result = body.result if body.result in RESULTS else "failed"
    running.update(
        state="done", ok=bool(body.ok) and result in ("good", "low", "silent", "played", "ok"),
        result=result, device=body.device, peak_db=body.peak_db, rms_db=body.rms_db,
        series=[max(0, min(100, int(v))) for v in body.series], volume=body.volume,
        voice_volume=body.voice_volume, at=utcnow_iso(),
    )
    ctx.events.record(panel.id, "av_test_result", test=body.test, result=result)
    return True


def keep_still(ctx: AppContext, panel: Panel, request_id: str, image: bytes) -> bool:
    """The camera test's still, kept (in memory) for the admin who asked."""
    kept = ctx.av.get(panel.id, {})
    running = kept.get("test")
    if not running or running.get("id") != request_id or running.get("test") != "camera":
        return False
    from homeframe.panels import tablet_camera

    # A camera mounted upside down: the admin sees it the right way up.
    kept["still"] = (tablet_camera.upright(panel, image), utcnow_iso())
    return True


def test_view(ctx: AppContext, panel_id: str) -> dict[str, Any] | None:
    """The last test and its result, as the admin polls it. A test the agent
    never answered ends as `no_answer`."""
    kept = ctx.av.get(panel_id, {})
    test = kept.get("test")
    if not test:
        return None
    limit = FIXING_TIMEOUT_S if test.get("stage") == "fixing" else TEST_TIMEOUT_S
    if test["state"] == "running" and time.monotonic() - test["started"] >= limit:
        test.update(state="done", ok=False, result="no_answer")
    out = {key: value for key, value in test.items() if key != "started"}
    out["still"] = test["test"] == "camera" and "still" in kept and bool(test.get("ok"))
    return out


def still(ctx: AppContext, panel_id: str) -> tuple[bytes, str] | None:
    _wall(ctx, panel_id)
    return ctx.av.get(panel_id, {}).get("still")


def forget(ctx: AppContext, panel_id: str) -> None:
    """A removed screen's list, test and still."""
    ctx.av.pop(panel_id, None)
