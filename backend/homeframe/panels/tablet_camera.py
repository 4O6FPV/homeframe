"""A tablet's front camera as a security camera (docs/TABLET-APP.md).

The Homeframe tablet app can push its front camera, H.264 over RTSP, to a
go2rtc server; Frigate then takes that stream as one more camera, for
detection, recording and face recognition. Nothing is recorded on the
tablet, and this server never touches the video: it keeps the settings and
hands them to the tablet.

The publish URL (`rtsp://<go2rtc host>:8554/<stream name>`) may carry a user
and password, so the whole URL is a secret:

- it lives in the encrypted secret store under `tablet.<id>.camera_url`,
  never in the panel record, a log line or the audit detail;
- the admin only ever sees it masked: host, port and path, credentials as
  `***`;
- it leaves the server in one place, the tablet's own `GET /api/agent/config`
  (api/agent.py);
- a URL that does not validate is refused with a reason that does not repeat
  it (the route takes it untyped, so FastAPI's 422 never echoes it either).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from homeframe.core.errors import Invalid, NotFound
from homeframe.core.logging import get_logger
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


def check_url(url: Any) -> str:
    """The URL, if it is an RTSP publish URL this app can push to; otherwise
    `Invalid`, saying what is wrong without saying the URL."""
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
    if parts.scheme.lower() != "rtsp":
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
        return f"rtsp://{creds}{hostport}{parts.path}"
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
    }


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
        "enabled": mode == "always" or (mode == "away" and house_empty is True),
        "mode": mode,
        "house_empty": house_empty,
        "motion_sensor": settings.motion_sensor,
        "url": url,
        "only_when_plugged": settings.only_when_plugged,
        "resolution": settings.resolution,
        "fps": settings.fps,
        "bitrate_kbps": settings.bitrate_kbps,
    }


SETTINGS = ("mode", "motion_sensor", "only_when_plugged", "resolution", "fps", "bitrate_kbps")


def update(
    ctx: AppContext,
    panel_id: str,
    sent: dict[str, Any],
    *,
    actor: str = "admin",
    request: Any = None,
) -> dict[str, Any]:
    """Change a tablet's camera stream. `sent` holds only what the admin sent:
    `url` absent keeps the stored one, `null` clears it."""
    panel = ctx.panels.get(panel_id)
    if panel is None:
        raise NotFound("Panel not found")
    if panel.platform != "android":
        raise Invalid("Only a tablet running the Homeframe app has a camera stream")
    url_sent = "url" in sent
    new_url = None
    if url_sent and sent["url"] not in (None, ""):
        new_url = check_url(sent["url"])
    before = _settings(panel)
    merged = before.model_dump(mode="json")
    merged.update({key: sent[key] for key in SETTINGS if key in sent and sent[key] is not None})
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
    has_url = new_url is not None if url_sent else stored_url(ctx, panel_id) is not None
    if settings.mode != "off" and not has_url:
        raise Invalid("Give the stream's RTSP URL before turning the camera on")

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
        actor=actor, action="panel.android.camera", target=panel_id, request=request,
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
    # binary_sensor.<tablet>_motion comes and goes with what can see motion.
    ctx.mqtt.announce(updated)
    return public(ctx, updated)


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
