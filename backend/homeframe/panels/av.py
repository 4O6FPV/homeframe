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

import secrets
import time
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError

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
MAX_STILL_BYTES = 4 * 1024 * 1024
#: What a test can end in (agent av.py), as the admin words them.
RESULTS = (
    "good", "low", "silent", "played", "ok", "no_microphone", "no_speaker", "no_camera",
    "no_answer", "busy", "no_jpeg", "no_tools", "no_service", "busy_test", "failed",
)
SETTINGS = ("microphone", "speaker", "camera", "speaker_volume", "microphone_volume",
            "voice_muted")

NOT_A_WALL = (
    "Only a screen with the Homeframe agent (a Raspberry Pi or a PC) has these settings. "
    "A tablet's are on its own Audio and Device pages."
)


class Device(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    bus: Literal["usb", "bluetooth", "built_in", "hdmi"] = "built_in"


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


class AvReport(BaseModel):
    """`av` in the agent's report: what the screen has and what it uses."""

    audio: Audio = Field(default_factory=Audio)
    cameras: list[Device] = Field(default_factory=list, max_length=16)
    picked: Picked = Field(default_factory=Picked)


class VoiceReport(BaseModel):
    """`voice` in the agent's report: the satellite's unit as the agent has it."""

    service: Literal["off", "not_installed", "installing", "starting", "running", "error"] = "off"
    why: str | None = Field(default=None, max_length=64)
    connected: bool | None = None
    installed: bool | None = None
    supported: bool | None = None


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


def is_wall(panel: Panel) -> bool:
    """A screen whose own agent can do this: a Pi or a PC, not a tablet."""
    return (panel.kind or "agent") == "agent" and panel.platform != "android"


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
    return _settings(panel).model_dump(mode="json", exclude={"voice_muted"})


def agent_voice(ctx: AppContext, panel: Panel) -> dict[str, Any]:
    """`voice` for a wall's agent: the tablet's shape (`android.voice_settings`,
    its profile holds included) and the wall's mute."""
    return {**android.voice_settings(panel, ctx), "muted": _settings(panel).voice_muted}


def wanted(ctx: AppContext, panel: Panel) -> bool:
    """Whether the server has no device list for this wall (it restarted):
    the agent says it again."""
    return is_wall(panel) and "devices" not in ctx.av.get(panel.id, {})


def heard(ctx: AppContext, panel: Panel, av: Any, voice: Any) -> None:
    """A report's `av` and `voice`. A shape this server does not know is not
    kept, and never refuses the heartbeat."""
    if av is not None:
        try:
            devices = AvReport.model_validate(av).model_dump(mode="json")
        except ValidationError:
            devices = None
        if devices is not None:
            kept = _kept(ctx, panel.id)
            before = kept.get("devices")
            kept["devices"] = devices
            kept["devices_at"] = utcnow_iso()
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
        "voice": {**android.voice_settings(panel, ctx), "status": kept.get("voice")},
        "test": test_view(ctx, panel_id),
    }


def set_settings(
    ctx: AppContext, panel_id: str, sent: dict[str, Any], *, actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Change which devices a wall uses and how loud; absent fields keep what
    is set, a device or volume sent as null is back to automatic."""
    panel = _wall(ctx, panel_id)
    merged = _settings(panel).model_dump(mode="json")
    for key in SETTINGS:
        if key in sent:
            merged[key] = sent[key] if key != "voice_muted" else bool(sent[key])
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
    if "voice_muted" in sent:
        ctx.directives.send(panel_id, {"type": "voice", "settings": agent_voice(ctx, updated)})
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
    if panel.platform == "android":
        return android.set_voice(ctx, panel_id, sent, actor=actor, request=request)
    if not is_wall(panel):
        raise Invalid("Only a screen with the Homeframe agent or the Homeframe tablet app "
                      "can be a voice satellite")
    status = ctx.av.get(panel_id, {}).get("voice") or {}
    if sent.get("enabled") and status.get("supported") is False:
        raise Invalid("This screen's computer is 32-bit, and the voice satellite needs a "
                      "64-bit one (a Raspberry Pi 4 or 5 with the 64-bit system, or a PC).")
    out = android.set_voice(ctx, panel_id, sent, actor=actor, request=request, wall=True)
    updated = ctx.panels.get(panel_id) or panel
    ctx.directives.send(panel_id, {"type": "voice", "settings": agent_voice(ctx, updated)})
    return {**out, "status": status or None}


def setup_sound(ctx: AppContext, panel_id: str, *, actor: str, request: Any) -> dict[str, Any]:
    """Ask the screen to install its sound server (agent `sound_setup`): for
    a screen set up before sound was part of the install."""
    _wall(ctx, panel_id)
    if not ctx.directives.has_agent(panel_id):
        raise Conflict(NOT_CONNECTED)
    ctx.audit.record(actor=actor, action="panel.av.setup", target=panel_id, request=request)
    ctx.events.record(panel_id, "av_setup")
    return {"delivered": bool(ctx.directives.send(panel_id, {"type": "sound_setup"}))}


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
    result = body.result if body.result in RESULTS else "failed"
    running.update(
        state="done", ok=bool(body.ok) and result in ("good", "low", "silent", "played", "ok"),
        result=result, device=body.device, peak_db=body.peak_db, rms_db=body.rms_db,
        series=[max(0, min(100, int(v))) for v in body.series], volume=body.volume,
        at=utcnow_iso(),
    )
    ctx.events.record(panel.id, "av_test_result", test=body.test, result=result)
    return True


def keep_still(ctx: AppContext, panel: Panel, request_id: str, image: bytes) -> bool:
    """The camera test's still, kept (in memory) for the admin who asked."""
    kept = ctx.av.get(panel.id, {})
    running = kept.get("test")
    if not running or running.get("id") != request_id or running.get("test") != "camera":
        return False
    kept["still"] = (image, utcnow_iso())
    return True


def test_view(ctx: AppContext, panel_id: str) -> dict[str, Any] | None:
    """The last test and its result, as the admin polls it. A test the agent
    never answered ends as `no_answer`."""
    kept = ctx.av.get(panel_id, {})
    test = kept.get("test")
    if not test:
        return None
    if test["state"] == "running" and time.monotonic() - test["started"] >= TEST_TIMEOUT_S:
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
