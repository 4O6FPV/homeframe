"""A screen's own camera as a security camera (docs/TABLET-APP.md).

The Homeframe tablet app can push its front camera, H.264 over RTSP, to a
go2rtc server; Frigate then takes that stream as one more camera, for
detection, recording and face recognition. Nothing is recorded on the
tablet, and this server never touches the video: it keeps the settings and
hands them to the tablet.

A wall screen with a camera (a Raspberry Pi or a PC with Homeframe's agent)
is the same feature with a second kind of device (docs/WALL-VOICE.md, "The
house camera"): the same setting (`Panel.camera_stream`), the same secret,
the same modes and the same route. Its agent is served the same `camera`
object and runs the stream as a unit of its own (agent camera.py). What
differs is listed where it differs: `update` (a wall has no battery and no
motion sensor setting, and needs a camera its agent reports), `heard` (a
wall says how its stream is going in its report's `house_camera`), and
`rtsps://`, which only a wall's streamer can speak.

The publish URL (`rtsp://<go2rtc host>:8554/<stream name>`) may carry a user
and password, so the whole URL is a secret:

- it lives in the encrypted secret store under `tablet.<id>.camera_url`,
  never in the panel record, a log line or the audit detail;
- the admin only ever sees it masked: host, port and path, credentials as
  `***`;
- it leaves the server in one place, the device's own `GET /api/agent/config`
  (api/agent.py);
- a URL that does not validate is refused with a reason that does not repeat
  it (the route takes it untyped, so FastAPI's 422 never echoes it either).
"""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from homeframe.core.errors import Invalid, NotFound
from homeframe.core.logging import get_logger
from homeframe.core.timezone import japan_mains_hz
from homeframe.models.panel import CameraStream, Panel
from homeframe.storage.json_store import RecordNotFound

if TYPE_CHECKING:  # pragma: no cover
    from homeframe.core.context import AppContext

log = get_logger(__name__)

MAX_URL = 512
DEFAULT_RTSP_PORT = 554
_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$|^\[[0-9A-Fa-f:.]{2,45}\]$")
# A go2rtc stream name and whatever path a server wants; nothing that needs
# quoting on an RTSP request line.
_PATH = re.compile(r"^/[A-Za-z0-9._~%/-]{1,255}$")
_USERINFO = re.compile(r"^[A-Za-z0-9._~%!$&'()*+,;=-]*(:[A-Za-z0-9._~%!$&'()*+,;=-]*)?$")


def url_key(panel_id: str) -> str:
    return f"tablet.{panel_id}.camera_url"


def check_url(url: Any, *, tls: bool = False) -> str:
    """The URL, if it is an RTSP publish URL this app can push to; otherwise
    `Invalid`, saying what is wrong without saying the URL. `tls`: the device
    can also speak `rtsps://` (a wall's streamer; the tablet app cannot)."""
    if not isinstance(url, str):
        raise Invalid("The stream URL must be text, like rtsp://<go2rtc host>:8554/<name>")
    url = url.strip()
    if not url or len(url) > MAX_URL or any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise Invalid("The stream URL must be one line, at most 512 characters")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise Invalid("The stream URL's port is not a number between 1 and 65535") from None
    if parts.scheme.lower() != "rtsp" and not (tls and parts.scheme.lower() == "rtsps"):
        raise Invalid("The stream URL must start with rtsp://")
    netloc = parts.netloc
    userinfo, _, hostport = netloc.rpartition("@")
    host = hostport.rsplit(":", 1)[0] if not hostport.endswith("]") else hostport
    if not host or not _HOST.match(host):
        raise Invalid("The stream URL needs a host, like rtsp://<go2rtc host>:8554/<name>")
    if port is not None and not 1 <= port <= 65535 or hostport.endswith(":"):
        raise Invalid("The stream URL's port is not a number between 1 and 65535")
    if userinfo and not _USERINFO.match(userinfo):
        raise Invalid("The stream URL's user and password must be percent-encoded")
    if not _PATH.match(parts.path or ""):
        raise Invalid("The stream URL needs a stream name, like rtsp://<go2rtc host>:8554/<name>")
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise Invalid("The stream URL takes no ?query or #fragment")
    return url


def mask(url: str | None) -> str | None:
    """Host, port and path; any credentials as `***`. For the admin, and
    the only form of the URL it ever gets."""
    if not url:
        return None
    try:
        parts = urlsplit(url)
        hostport = parts.netloc.rpartition("@")[2]
        creds = "***@" if "@" in parts.netloc else ""
        scheme = "rtsps" if parts.scheme.lower() == "rtsps" else "rtsp"
        return f"{scheme}://{creds}{hostport}{parts.path}"
    except ValueError:
        return "rtsp://***"


def stored_url(ctx: AppContext, panel_id: str) -> str | None:
    return ctx.secrets.get(url_key(panel_id))


def _settings(panel: Panel) -> CameraStream:
    current = panel.camera_stream
    return current if isinstance(current, CameraStream) else CameraStream.model_validate(current)


def mode_of(panel: Panel) -> str:
    """The camera's mode: `off`, `always` or `away` (only when nobody is home)."""
    return _settings(panel).mode


def public(ctx: AppContext, panel: Panel) -> dict[str, Any]:
    """The admin's view: the settings, the URL masked, and whether the house
    is empty as the server sees it now (what `away` streams on), with why."""
    from homeframe.panels.tablet_presence import presence

    url = stored_url(ctx, panel.id)
    house_empty, reason = presence(ctx)
    return {
        **_settings(panel).model_dump(mode="json"),
        "url": mask(url),
        "has_url": url is not None,
        "presence": {"house_empty": house_empty, "reason": reason},
        # A wall's stream, as its agent last said (`heard`); a tablet's is in
        # its record (`android.camera_streaming`, `camera_error`).
        **({"status": ctx.av.get(panel.id, {}).get("house_camera")} if is_wall(panel) else {}),
    }


def is_wall(panel: Panel) -> bool:
    """A Pi or PC screen with Homeframe's own agent (panels/av.py)."""
    from homeframe.panels import av

    return av.is_wall(panel)


def has_camera(ctx: AppContext, panel: Panel) -> bool:
    """Whether the device can stream at all: a tablet with the app, or a wall
    whose agent says it has a camera."""
    if panel.platform == "android":
        return True
    from homeframe.panels import looking_camera

    return looking_camera.has_camera(ctx, panel)


def holds_camera(ctx: AppContext, panel: Panel) -> bool:
    """Whether a wall's stream has its camera at every hour (`always` with a
    URL): then nothing else on the screen opens it, and the who's-looking
    watch is not served (panels/looking_camera.py). In `away` the camera
    changes hands with the house, which the agent arbitrates itself."""
    return (is_wall(panel) and mode_of(panel) == "always"
            and stored_url(ctx, panel.id) is not None)


def upright(panel: Panel, image: bytes) -> bytes:
    """A still from a wall screen's own camera, the right way up (#232).

    The stream of a camera mounted upside down is turned by the agent's
    encoder. A still (the admin's "Take one picture", the who's-looking
    watch) comes straight from the camera, and the agent carries no picture
    library, so it is turned here: the pixels, half a turn, as a new JPEG. A
    picture this cannot read goes on as it came."""
    if not is_wall(panel) or not _settings(panel).upside_down:
        return image
    import io

    from PIL import Image

    try:
        with Image.open(io.BytesIO(image)) as source:
            turned = source.convert("RGB").transpose(Image.Transpose.ROTATE_180)
        out = io.BytesIO()
        turned.save(out, format="JPEG", quality=90)
    except Exception as exc:  # noqa: BLE001 - whatever Pillow says of a bad picture
        log.info("camera_still_not_turned", panel=panel.id, error=str(exc))
        return image
    return out.getvalue()


def rev(ctx: AppContext, panel: Panel) -> str:
    """A mark that moves when anything the device is served moves, the URL
    included. It goes only where the URL itself goes (the device's own
    config, and its own report's reply), so a wall whose socket was down when
    the setting changed reads its config again."""
    settings = _settings(panel)
    text = "|".join([settings.mode, settings.resolution, str(settings.fps),
                     str(settings.bitrate_kbps), "turned" if settings.upside_down else "",
                     str(settings.sharpness), str(settings.mains_hz or japan_mains_hz() or ""),
                     stored_url(ctx, panel.id) or ""])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def agent_config(ctx: AppContext, panel: Panel) -> dict[str, Any]:
    """What the tablet is told (`camera` in its agent config): the full URL,
    to this tablet only. `mode` is `off` without a URL to push to.

    In `away` the tablet streams only while `house_empty` is true, which the
    server also sends as a `camera_presence` directive the moment it changes
    and in every heartbeat reply (panels/tablet_presence.py). `enabled` is for
    an app from before `mode`, which knows nothing of presence: in `away` it
    is on only while the house is empty right now, so such an app streams at
    worst until its next config read, never on a guess."""
    from homeframe.panels.tablet_presence import presence

    settings = _settings(panel)
    url = stored_url(ctx, panel.id)
    mode = settings.mode if url else "off"
    house_empty = presence(ctx)[0] if mode == "away" else None
    return {
        # A wall's agent only: a tablet's shape is as it always was.
        **({"rev": rev(ctx, panel)} if is_wall(panel) else {}),
        "enabled": mode == "always" or (mode == "away" and house_empty is True),
        "mode": mode,
        "house_empty": house_empty,
        "motion_sensor": settings.motion_sensor,
        "url": url,
        "only_when_plugged": settings.only_when_plugged,
        "resolution": settings.resolution,
        "fps": settings.fps,
        "bitrate_kbps": settings.bitrate_kbps,
        **({"upside_down": settings.upside_down, "sharpness": settings.sharpness,
            "mains_hz": settings.mains_hz or japan_mains_hz()}
           if is_wall(panel) else {}),
    }


SETTINGS = ("mode", "motion_sensor", "only_when_plugged", "resolution", "fps", "bitrate_kbps",
            "upside_down")
#: A wall's picture settings, where null is an answer ("the camera's own",
#: "automatic") and clears what was set.
CLEARABLE = ("sharpness", "mains_hz")


def update(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str = "admin",
    request: Any = None,
    tablet_only: bool = False,
) -> dict[str, Any]:
    """Change a screen's camera stream, a tablet's or a wall's. `sent` holds
    only what the admin sent: `url` absent keeps the stored one, `null`
    clears it. `tablet_only` is the tablet's own route, which a wall is not
    changed through."""
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    wall = is_wall(panel)
    if tablet_only and panel.platform != "android":
        raise Invalid("Only a tablet running the Homeframe app has a camera stream")
    if panel.platform != "android" and not wall:
        raise Invalid("Only a tablet running the Homeframe app, or a screen with the "
                      "Homeframe agent and a camera, has a camera stream")
    url_sent = "url" in sent
    new_url = None
    if url_sent and sent["url"] not in (None, ""):
        new_url = check_url(sent["url"], tls=wall)
    before = _settings(panel)
    merged = before.model_dump(mode="json")
    # A wall has no battery to mind and no motion sensor setting: both stay
    # as they are, whatever was sent.
    settings_sent = [key for key in SETTINGS
                     if not (wall and key in ("motion_sensor", "only_when_plugged"))]
    merged.update({key: sent[key] for key in settings_sent
                   if key in sent and sent[key] is not None})
    if wall:
        merged.update({key: sent[key] for key in CLEARABLE if key in sent})
    elif any(sent.get(key) is not None for key in CLEARABLE):
        raise Invalid("Only a screen with the Homeframe agent has picture settings")
    # `enabled` from a client that predates `mode`: off is off, and on keeps
    # the mode that is set, or is `always` from off.
    if sent.get("mode") is None and sent.get("enabled") is not None:
        if not sent["enabled"]:
            merged["mode"] = "off"
        elif merged["mode"] == "off":
            merged["mode"] = "always"
    try:
        settings = CameraStream.model_validate(merged)
    except ValueError as exc:
        raise Invalid(str(exc).splitlines()[0]) from exc
    if not wall:
        # A tablet's app sends at most full HD; the bigger sizes are a wall
        # camera's (its agent holds the frame rate down for them).
        width, height = (int(side) for side in settings.resolution.split("x"))
        if width > 1920 or height > 1920:
            raise Invalid("A tablet's stream is at most 1920x1920")
    has_url = new_url is not None if url_sent else stored_url(ctx, panel_id) is not None
    if settings.mode != "off" and not has_url:
        raise Invalid("Give the stream's RTSP URL before turning the camera on")
    if wall and settings.mode != "off" and before.mode == "off" and not has_camera(ctx, panel):
        raise Invalid("This screen does not report a camera. Plug one in, then turn the "
                      "house camera on")

    try:
        ctx.panels.update(panel_id, {"camera_stream": settings.model_dump(mode="json")})
    except RecordNotFound as exc:
        raise NotFound("Panel not found") from exc
    if url_sent:
        if new_url is None:
            ctx.secrets.delete(url_key(panel_id))
        else:
            ctx.secrets.set(url_key(panel_id), new_url)
    # Never the URL: whether it changed is the whole story for an audit.
    ctx.audit.record(
        actor=actor, action="panel.camera" if wall else "panel.android.camera",
        target=panel_id, request=request,
        detail={"mode": settings.mode, "motion_sensor": settings.motion_sensor,
                "url_changed": url_sent},
    )
    log.info("tablet_camera_set", panel=panel_id, mode=settings.mode,
             motion_sensor=settings.motion_sensor, url_changed=url_sent)
    # The app reads the camera from its config: ask it to read again now
    # (it also re-reads every few minutes, for a socket that was down).
    ctx.directives.send(panel_id, {"type": "agent_config"})
    updated = ctx.panels.get(panel_id) or panel
    if settings.mode != before.mode:
        # Whether the household's people are watched at all follows the
        # tablets in `away` (panels/tablet_presence.py).
        watcher = getattr(ctx, "tablet_presence", None)
        if watcher is not None:
            watcher.request_refresh()
    if wall:
        # Who's looking with this screen's camera stands down while the
        # stream has it at every hour (panels/looking_camera.py): now.
        from homeframe.panels import looking_camera

        ctx.directives.send(
            panel_id, {"type": "looking", "settings": looking_camera.agent_settings(updated, ctx)}
        )
        if settings.mode == "off":
            ctx.av.get(panel_id, {}).pop("house_camera", None)
    else:
        # binary_sensor.<tablet>_motion comes and goes with what can see motion.
        ctx.mqtt.announce(updated)
    return public(ctx, updated)


# --- a wall's stream, as its agent says it ---------------------------------------


class HouseCameraReport(BaseModel):
    """`house_camera` in a wall agent's report (agent camera.py): codes only,
    never an address."""

    state: Literal["off", "waiting", "starting", "live", "in_use", "failed"] = "off"
    why: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,32}$")
    # How the picture is made: the camera's own H.264, or an encoder's name.
    encoder: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,24}$")
    size: str | None = Field(default=None, pattern=r"^[0-9]{3,4}x[0-9]{3,4}$")
    # What the stream applied to the camera, e.g. `sharpness=4` or
    # `sharpness=rejected` (agent camstream.py).
    controls: str | None = Field(default=None, pattern=r"^[a-z_]{1,24}=[a-z0-9]{1,12}$")


def heard(ctx: AppContext, panel: Panel, report: Any) -> None:
    """A wall's `house_camera`. A shape this server does not know is not
    kept, and never refuses the heartbeat. Kept in memory, as the device list
    is; streaming starting, stopping or failing for another reason goes in
    the screen's history, as a tablet's does."""
    if not is_wall(panel):
        return
    try:
        now = HouseCameraReport.model_validate(report).model_dump(mode="json", exclude_none=True)
    except ValidationError:
        return
    kept = ctx.av.setdefault(panel.id, {})
    was = kept.get("house_camera") or {}
    kept["house_camera"] = now
    live, was_live = now["state"] == "live", was.get("state") == "live"
    if live != was_live or (not live and now["state"] == "failed"
                            and was.get("why") != now.get("why")):
        ctx.events.record(panel.id, "camera", streaming=live,
                          error=None if live else now.get("why"))


# --- a tablet's camera in a call, as the admin is told it --------------------------

#: The tablet app that first sends the front camera in an intercom call
#: (docs/TABLET-APP.md, "The camera in an intercom call").
CALL_CAMERA_SINCE = (0, 24, 0)
#: The app's own phrase (`camera_error`) while a call has the camera and the
#: security stream waits for it (tablet app AgentService).
PAUSED_FOR_CALL = "paused for a call"


def _said(holder: Any, key: str) -> Any:
    """A field of a record's part, which is a plain dict when the record was
    loaded without validation."""
    return holder.get(key) if isinstance(holder, dict) else getattr(holder, key, None)


def _app_version(text: Any) -> tuple[int, ...] | None:
    parts = (text if isinstance(text, str) else "").strip().split(".")
    if len(parts) < 2 or not all(part.isdigit() for part in parts[:3]):
        return None
    return tuple(int(part) for part in parts[:3])


def call_camera(panel: Panel) -> dict[str, Any] | None:
    """Whether a tablet can show its camera in a call, for the admin, which
    used to show the switch on and nothing happening (#242). None for
    anything but a tablet, iPhone or iPad with the app.

    `state` is `ready` (the app said it can), `no_camera` (the app said the
    tablet has no front camera), `app_too_old` (the app is older than the one
    that can, so it says nothing) or `unknown` (no report yet, or a version
    this cannot read: nothing is claimed). `needs` is the first app that can,
    and `paused_stream` says the security stream is waiting for a call to
    give the camera back."""
    if panel.platform not in ("android", "ios"):
        return None
    android = panel.android
    able = _said(android, "intercom_camera") if android is not None else None
    # The iPhone and iPad app said so from its first version that can; an
    # older one says nothing, which is `unknown` (its numbers are not the tablet's).
    version = (
        _app_version(_said(panel.health, "agent_version")) if panel.platform == "android" else None
    )
    if able is True:
        state = "ready"
    elif able is False:
        state = "no_camera"
    elif version is not None and version < CALL_CAMERA_SINCE:
        state = "app_too_old"
    else:
        state = "unknown"
    error = _said(android, "camera_error") if android is not None else None
    return {
        "state": state,
        "needs": ".".join(str(part) for part in CALL_CAMERA_SINCE),
        "paused_stream": error == PAUSED_FOR_CALL,
    }


def forget(ctx: AppContext, panel_id: str) -> None:
    """A deleted panel's stream URL goes with it."""
    ctx.secrets.delete(url_key(panel_id))


_RTSP_IN_TEXT = re.compile(r"rtsps?://\S*", re.I)


def scrub_error(text: str | None) -> str | None:
    """The app's `camera_error`, with anything shaped like a stream URL cut
    out: it should never send one, and the server never keeps one."""
    if not text:
        return None
    return _RTSP_IN_TEXT.sub("rtsp://…", text)[:120] or None
