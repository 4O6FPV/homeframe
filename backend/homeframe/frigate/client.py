"""Frigate HTTP client (the Frigate proxy) — FR-SEC-3, NFR-3.

The panel never talks to Frigate directly and never learns its credentials;
everything goes through here. That is the same rule as the HA token, and it
matters more than it looks: a Frigate `/api/config` response contains the
go2rtc stream definitions, and in a typical deployment those RTSP URLs have
camera credentials embedded in them. Proxying lets us hand a panel the *camera
list* without ever handing it that config blob.

Camera metadata is cached because `/api/config` is large — the real instance
returns full detector, zone, and object configuration for every camera — and a
panel opening a dashboard must not trigger a fetch of it.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from urllib.parse import quote, urlparse, urlsplit

import httpx
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import WebSocketException

from homeframe.core.logging import get_logger
from homeframe.core.redirects import same_host_redirects
from homeframe.frigate.config import Camera, FrigateConfigStore, parse_cameras
from homeframe.frigate.hls import HlsRestreams

log = get_logger(__name__)

CAMERA_CACHE_TTL_SECONDS = 300.0
# How long a cold cache remembers that Frigate did not answer, so six panels
# opening the same board do not each pay a 10s timeout in turn.
CAMERA_NEGATIVE_TTL_SECONDS = 30.0

# Frigate can return a large snapshot; cap what we will relay so a hostile or
# misbehaving instance cannot exhaust us (resource exhaustion).
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT = 10.0


def mask_rtsp_url(url: str | None) -> str | None:
    """An RTSP URL fit for a log line: host, port and path, any login `***`
    (the same shape panels/tablet_camera.py's `mask` gives the admin)."""
    if not url:
        return None
    try:
        parts = urlsplit(url)
        _login, at, hostport = parts.netloc.rpartition("@")
        return f"{parts.scheme}://{'***@' if at else ''}{hostport}{parts.path}"
    except ValueError:
        return "rtsp://***"


class FrigateError(Exception):
    """Frigate could not be reached or returned an error."""


# Frigate 0.16 routes go2rtc under /api/go2rtc/; older builds exposed it at the
# top level. Newest first.
WEBRTC_PATHS = ("/api/go2rtc/webrtc", "/api/webrtc")

# How long `warm` holds a stream open, and the one request go2rtc needs before
# it connects to the camera and starts sending (the codecs a player accepts).
WARM_SECONDS = 12.0
WARM_REQUEST = '{"type":"mse","value":"avc1.640029,hvc1.1.6.L153.B0,mp4a.40.2"}'
MAX_WARM_STREAMS = 4


class FrigateClient:
    def __init__(self, config: FrigateConfigStore, *, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._config = config
        self._timeout = timeout
        self._cameras: list[Camera] = []
        # Frigate's face_recognition.enabled at the last config read; None before one.
        self.face_recognition: bool | None = None
        # The names in Frigate's face library (GET /api/faces), read after each
        # config read that has face recognition on; None before one has been
        # read. Frigate's "train" folder (unnamed attempts) is left out.
        self.face_names: list[str] | None = None
        self._faces_task: asyncio.Task | None = None
        self._cached_at: float | None = None
        self.config_raw: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._last_error: str | None = None
        # The stale-while-revalidate machinery: one background refresh at a
        # time, when the last one failed, and whether that has been said.
        self._refresh_task: asyncio.Task | None = None
        self._failed_at: float | None = None
        self._stale_logged = False
        # Remembered after the first successful negotiation so the fallback is
        # not re-walked on every camera tap.
        self._webrtc_path: str | None = None
        # A stream repackaged as HLS for a player that takes nothing else
        # (an Apple TV): go2rtc's RTSP restream through ffmpeg (frigate/hls.py).
        self.hls = HlsRestreams(self._restream_url)
        # The streams being held open ahead of a viewer (`warm`), by name.
        self._warming: dict[str, asyncio.Task] = {}
        # Told when the cameras Frigate has change (a camera added, removed,
        # enabled, disabled or moved): the TVs that follow Frigate's list.
        self._on_change: list[Callable[[], Awaitable[Any]]] = []

    # --- plumbing ----------------------------------------------------------

    def _auth(self) -> httpx.BasicAuth | None:
        credentials = self._config.credentials()
        return httpx.BasicAuth(*credentials) if credentials else None

    def _base_url(self) -> str:
        connection = self._config.get()
        if connection is None:
            raise FrigateError("Frigate is not configured")
        return connection.base_url.rstrip("/")

    async def _request(
        self, method: str, path: str, *, track_error: bool = True, **kwargs: Any
    ) -> httpx.Response:
        """One request. `track_error=False`: a side read (the face library)
        whose outcome is not Frigate's state, so `last_error` is left alone."""
        url = f"{self._base_url()}{path}"
        error: str | None = None
        settled = False  # an outcome that says how Frigate is (not a cancel, not a bug)
        try:
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    auth=self._auth(),
                    follow_redirects=True,
                    # httpx already drops BasicAuth off-origin; one rule for every
                    # credentialed client (and no https -> http hop) all the same.
                    event_hooks=same_host_redirects(),
                ) as client:
                    response = await client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                error, settled = str(exc), True
                raise FrigateError(f"Could not reach Frigate: {exc}") from exc
            settled = True

            if response.status_code == 401:
                error = "Frigate rejected the credentials"
                raise FrigateError(error)
            if response.status_code >= 500:
                error = f"Frigate returned {response.status_code}"
                raise FrigateError(error)
            return response
        finally:
            if track_error and settled:
                self._last_error = error

    @property
    def last_error(self) -> str | None:
        return self._last_error

    # --- cameras -----------------------------------------------------------

    def _fresh(self) -> bool:
        return (
            self._cached_at is not None
            and (time.monotonic() - self._cached_at) < CAMERA_CACHE_TTL_SECONDS
        )

    def _failed_recently(self) -> bool:
        return (
            self._failed_at is not None
            and (time.monotonic() - self._failed_at) < CAMERA_NEGATIVE_TTL_SECONDS
        )

    async def cameras(self, *, force: bool = False) -> list[Camera]:
        """The camera list: fresh from cache, stale while it revalidates, or
        fetched when there is nothing to serve.

        The lock used to be held across the upstream fetch on *every* miss.
        With Frigate slow or down, every snapshot poll from every panel
        queued behind a 10s timeout in turn, and the camera tiles showed
        nothing for as long as it lasted — although the list they wanted had
        not changed in a month. A stale list is served at once and refreshed
        in the background; only a cold cache waits, and a cold cache that
        just failed does not try again for CAMERA_NEGATIVE_TTL_SECONDS.
        """
        if not force:
            if self._cameras and self._fresh():
                return self._cameras
            if self._cameras:
                if not self._failed_recently():
                    self._kick_refresh()
                return self._cameras
            if self._failed_recently():
                raise FrigateError(self._last_error or "Frigate unreachable (cached)")

        async with self._lock:
            # A caller that queued behind the fetch finds it done.
            if self._cameras and self._fresh() and not force:
                return self._cameras
            return await self._fetch_cameras()

    def cached_cameras(self) -> list[Camera] | None:
        """The camera list as last fetched, without waiting: None before any fetch has
        succeeded. A stale list starts a refresh in the background, as `cameras` does."""
        if self._cached_at is None:
            return None
        if not self._fresh() and not self._failed_recently():
            self._kick_refresh()
        return self._cameras

    def on_change(self, callback: Callable[[], Awaitable[Any]]) -> None:
        """Call `callback` whenever a fetch finds the cameras changed."""
        self._on_change.append(callback)

    def _changed(self) -> None:
        for callback in self._on_change:
            try:
                task = asyncio.get_running_loop().create_task(callback())
            except RuntimeError:
                return  # no loop: nobody to tell
            task.add_done_callback(_log_failure)

    def _kick_refresh(self) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            return
        try:
            self._refresh_task = asyncio.get_running_loop().create_task(
                self._refresh_cameras()
            )
        except RuntimeError:
            # No loop — a synchronous caller. The stale list is still right.
            self._refresh_task = None

    async def _refresh_cameras(self) -> None:
        """The background half: refresh under the lock, keep the old list on
        failure, and say once per episode that it is stale."""
        async with self._lock:
            if self._fresh():
                return
            try:
                await self._fetch_cameras()
            except FrigateError as exc:
                if not self._stale_logged:
                    log.warning(
                        "frigate_cameras_stale",
                        error=str(exc),
                        cameras=len(self._cameras),
                    )
                    self._stale_logged = True

    async def _fetch_cameras(self) -> list[Camera]:
        """One fetch and parse, under the caller's lock."""
        try:
            response = await self._request("GET", "/api/config")
            try:
                config = response.json()
            except ValueError as exc:
                self._last_error = "Frigate returned a non-JSON config"
                raise FrigateError(self._last_error) from exc
        except FrigateError:
            self._failed_at = time.monotonic()
            raise

        before = [camera.name for camera in self._cameras]
        shape_before = _shape(self._cameras) if self._cached_at is not None else None
        self._cameras = parse_cameras(config)
        # Whether Frigate puts names to faces (0.16+): without it, greeting by
        # name has nothing to go on and is silently never shown.
        face = config.get("face_recognition") if isinstance(config, dict) else None
        self.face_recognition = bool(face.get("enabled")) if isinstance(face, dict) else False
        if self.face_recognition:
            self._kick_faces()
        else:
            self.face_names = None
        # The whole config, for the feature detection's frigate_config checks
        # (go2rtc streams, face recognition, MQTT): read, never written back.
        self.config_raw = config if isinstance(config, dict) else None
        self._cached_at = time.monotonic()
        self._failed_at = None
        self._stale_logged = False
        names = [camera.name for camera in self._cameras]
        if _shape(self._cameras) != shape_before:
            self._changed()
        if names != before:
            # The set moving is the news — which cameras, not just how
            # many, because "still 6" and "one renamed" count the same.
            log.info("frigate_cameras_synced", count=len(names), cameras=names)
        else:
            # The cache-expiry refresh re-reads an unchanged config most
            # of its life; logging it at info wrote the identical line
            # every 330s, 1,893 times in a week, saying nothing.
            log.debug("frigate_cameras_synced", count=len(names))
        return self._cameras

    def _kick_faces(self) -> None:
        """Read the face library in the background: a camera list never waits
        for it."""
        if self._faces_task is not None and not self._faces_task.done():
            return
        try:
            self._faces_task = asyncio.get_running_loop().create_task(self.refresh_faces())
        except RuntimeError:
            self._faces_task = None
        else:
            self._faces_task.add_done_callback(_log_faces_failure)

    async def refresh_faces(self) -> list[str] | None:
        """The face library's names, read now; the last read is kept on a failure.
        A failure here is not Frigate failing: `last_error` (the cameras') is
        not touched."""
        try:
            response = await self._request("GET", "/api/faces", track_error=False)
            data = response.json() if response.status_code == 200 else None
        except (FrigateError, ValueError):
            data = None
        if isinstance(data, dict):
            self.face_names = sorted(
                name for name, images in data.items()
                if isinstance(name, str) and name.strip() and name != "train" and images
            )
        return self.face_names

    async def recognize_face(self, image: bytes) -> tuple[str, float] | None:
        """Whose face is in this one picture, by Frigate's own recognizer:
        (name, score), or None for no face and for a face it has no name for.

        `POST /api/faces/recognize` (Frigate 0.16 and later; read in 0.16.0 and
        in the development branch, `frigate/api/classification.py` and
        `frigate/data_processing/real_time/face.py`): the picture is decoded
        in memory, the largest face classified against the face library, and
        the answer is `{"success": true, "score": 0.93, "face_name": "alex"}`;
        Frigate writes nothing to its disk for it. No face, or face
        recognition off, is a 400 with `success: false`.

        Raises `FrigateError` when Frigate cannot be asked at all. Like the
        face library's read, the outcome is not Frigate's state: `last_error`
        is left alone.
        """
        read = await self.read_face(image)
        if read["name"] is None or read["score"] is None:
            return None
        return read["name"], read["score"]

    async def read_face(self, image: bytes) -> dict[str, Any]:
        """What Frigate's recognizer makes of one picture, in three parts, for
        a caller that says why nobody was greeted (panels/looking_camera.py):

        - `face`: whether it found a face at all;
        - `name`: the face library's name for it, or None (no face, a face it
          has no name for, an answer that makes no sense);
        - `score`: how sure it is, 0 to 1, or None.

        Frigate says "No face was detected." (no face) or "No face was
        recognized." (a face, nobody's) with `success: false`, and a face
        under its own unknown score as `face_name: "unknown"`.

        Raises `FrigateError` when Frigate cannot be asked at all.
        """
        response = await self._request(
            "POST", "/api/faces/recognize", track_error=False,
            files={"file": ("face.jpg", image, "image/jpeg")},
        )
        try:
            data = response.json()
        except ValueError:
            data = None
        if response.status_code not in (200, 400) or not isinstance(data, dict):
            raise FrigateError(f"Frigate returned {response.status_code}")
        if not data.get("success"):
            said = str(data.get("message") or "").casefold()
            return {"face": "recognized" in said, "name": None, "score": None}
        name, score = data.get("face_name"), data.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
            return {"face": True, "name": None, "score": None}
        if not isinstance(name, str) or not name.strip() or name.strip().casefold() == "unknown":
            return {"face": True, "name": None, "score": float(score)}
        return {"face": True, "name": name.strip(), "score": float(score)}

    async def camera(self, name: str) -> Camera | None:
        return next((c for c in await self.cameras() if c.name == name), None)

    async def known_streams(self) -> set[str]:
        """Every stream name Frigate declares.

        This is the allowlist that stops a dashboard from naming an arbitrary
        stream: a widget may only ask for something Frigate itself published
        ("malicious stream URL").
        """
        streams: set[str] = set()
        for camera in await self.cameras():
            for stream in camera.streams:
                streams.add(stream.stream)
        return streams

    # --- events ------------------------------------------------------------

    async def events(
        self,
        *,
        camera: str | None = None,
        label: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": max(1, min(limit, 100))}
        if camera:
            params["camera"] = camera
        if label:
            params["label"] = label

        response = await self._request("GET", "/api/events", params=params)
        try:
            events = response.json()
        except ValueError as exc:
            raise FrigateError("Frigate returned non-JSON events") from exc
        if not isinstance(events, list):
            raise FrigateError("Frigate returned an unexpected events shape")

        # Relay only the fields the widget renders. Frigate's event objects
        # carry embeddings and internal ids that a panel has no use for and
        # that would bloat every event poll.
        return [_public_event(event) for event in events if isinstance(event, dict)]

    # --- images ------------------------------------------------------------

    async def snapshot(self, camera: str, *, height: int | None = None) -> tuple[bytes, str]:
        """Latest still for a camera. Used by tiles that are not streaming.

        `height` asks Frigate to resize before sending. A tile ~600px wide was
        being handed 1280x720 and decoding every pixel of it — six of those on
        the Cameras page, decoded on arrival and discarded on the way out.
        MEASURED: leaving that page cost 318-414ms whatever you tapped next,
        against 52-81ms for leaving Media, and Chromium's profiler put 97.8% of
        it outside JavaScript entirely. Fewer pixels is the only lever that
        touches decode, bytes on the wire, and the memory freed on the way out
        at the same time.

        The cache-buster is the whole point of this method, not a detail.

        Frigate sits behind a reverse proxy, and that proxy serves
        `latest.jpg` with `cache-control: max-age=24153` — the better part of
        seven hours on a picture whose entire purpose is to be current. The
        panel already appends `?t=<now>` to its own request, but that dies at
        our API boundary: everything downstream of here asked for one fixed
        URL, so the edge answered every panel in the house from one copy.

        Measured: the same URL returned byte-identical JPEGs across 45 seconds
        for all six cameras at once, while the same URL with a unique query
        returned a different picture every time. On the wall that looked like
        a live feed showing someone in a room they had left an hour ago.
        """
        if await self.camera(camera) is None:
            raise FrigateError(f"Unknown camera: {camera!r}")
        params: dict[str, str] = {"_": str(int(time.time() * 1000))}
        if height:
            # `height`, not `h`. Frigate accepts the long name and silently
            # ignores the short one — verified against the live instance:
            # `?height=480` returns 53819 bytes where `?h=480` returns 92520,
            # the same as no parameter at all. A resize that is quietly
            # declined looks exactly like a resize that worked until you
            # measure the decoded bitmap, which is how this shipped once
            # already.
            #
            # Bounded rather than trusted: it ends up in an upstream query, and
            # a panel asking for a 40000px-tall frame is broken or hostile. 180
            # is smaller than the smallest tile we author.
            params["height"] = str(max(180, min(int(height), 1080)))
        response = await self._request(
            "GET",
            f"/api/{camera}/latest.jpg",
            params=params,
            headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
        )
        return _bounded_image(response)

    async def event_snapshot(self, event_id: str, *, thumbnail: bool = False) -> tuple[bytes, str]:
        kind = "thumbnail" if thumbnail else "snapshot"
        response = await self._request("GET", f"/api/events/{event_id}/{kind}.jpg")
        if response.status_code == 404:
            raise FrigateError(f"No snapshot for event {event_id!r}")
        return _bounded_image(response)

    # --- live negotiation --------------------------------------------------

    async def webrtc_offer(self, stream: str, offer: dict[str, Any]) -> dict[str, Any]:
        """Relay a WHEP offer to go2rtc and return its answer.

        Only signaling passes through us. The media itself flows directly
        between go2rtc and the panel, which is what keeps a Pi's decode
        hardware-accelerated and keeps us out of the video path entirely.
        """
        if stream not in await self.known_streams():
            raise FrigateError(f"Unknown stream: {stream!r}")

        # Frigate moved go2rtc behind `/api/go2rtc/` — on 0.16 the bare
        # `/api/webrtc` is a 405, which our client took as "WebRTC refused" and
        # fell down the ladder to MSE. Every camera still showed a picture, so
        # nothing looked wrong; the panel was just using a more expensive
        # transport than NFR-3 asks for, on every tile, forever.
        #
        # Both paths are tried and the working one is remembered, so an older
        # Frigate keeps working — but which rung answered is *logged*, because
        # a silent fallback is how this went unnoticed in the first place.
        paths = [self._webrtc_path] if self._webrtc_path else WEBRTC_PATHS
        last_status = None
        for path in paths:
            response = await self._request(
                "POST", path, params={"src": stream}, json=offer
            )
            if response.status_code < 400:
                if self._webrtc_path != path:
                    log.info("webrtc_path_selected", path=path)
                    self._webrtc_path = path
                try:
                    return response.json()
                except ValueError as exc:
                    raise FrigateError("go2rtc returned a non-JSON answer") from exc
            last_status = response.status_code
            # A 404/405 means this build does not route that path at all; any
            # other status is go2rtc itself objecting, and retrying elsewhere
            # would just produce a second, more confusing error.
            if response.status_code not in (404, 405):
                break

        self._webrtc_path = None
        raise FrigateError(f"go2rtc refused the stream ({last_status})")

    def _restream_url(self, stream: str) -> str | None:
        """go2rtc's RTSP restream of `stream`, on the Frigate host (its RTSP port, 8554
        unless the connection says otherwise).

        Carries go2rtc's RTSP login (`user:pass@`, each half percent-encoded)
        when the house has turned one on. The URL is then a secret: it goes to
        ffmpeg and nowhere else — log it only through `mask_rtsp_url`."""
        host = urlparse(self._base_url()).hostname
        if not host:
            return None
        if ":" in host:  # an IPv6 literal goes back in its brackets
            host = f"[{host}]"
        rtsp_credentials = getattr(self._config, "rtsp_credentials", None)
        login = rtsp_credentials() if rtsp_credentials else None
        userinfo = f"{quote(login[0], safe='')}:{quote(login[1], safe='')}@" if login else ""
        port_of = getattr(self._config, "rtsp_port", None)
        port = port_of() if callable(port_of) else 8554
        return f"rtsp://{userinfo}{host}:{port}/{stream}"

    async def mjpeg_live(self, stream: str) -> AsyncIterator[bytes]:
        """MJPEG from go2rtc's restream of the camera itself, re-encoded here.

        Frigate's own MJPEG is built from its *detection* frames: 3 fps by
        default, and when the front door's detect pipeline froze it served one
        picture from 09:35 the day before for 26 hours while go2rtc (the TVs'
        and the kitchen's source) stayed live (2026-10-28). The desk's only live
        transport is MJPEG, so it takes the camera's own stream instead: 12 fps,
        480 high, one ffmpeg per watcher, ended when the watcher goes.
        """
        url = self._restream_url(stream)
        if not url or not shutil.which("ffmpeg"):
            raise FrigateError("no restream MJPEG here")
        log.debug("mjpeg_restream_open", url=mask_rtsp_url(url))
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", url,
            "-an", "-vf", "fps=12,scale=-2:480", "-q:v", "7",
            "-f", "mpjpeg", "-boundary_tag", "frame", "-",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            first = await asyncio.wait_for(proc.stdout.read(65536), timeout=8)
            if not first:
                raise FrigateError(f"restream {stream!r} gave no picture")
            yield first
            while chunk := await proc.stdout.read(65536):
                yield chunk
        except TimeoutError as exc:
            raise FrigateError(f"restream {stream!r} timed out") from exc
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    async def mjpeg(self, camera: str) -> AsyncIterator[bytes]:
        """Stream Frigate's MJPEG multipart response through to a panel.

        Chunks are relayed as they arrive rather than buffered — an MJPEG
        response never ends, so accumulating it would grow without bound.
        """
        # Frigate's MJPEG defaults to 3 fps: on the desk (MJPEG is the low tier's
        # only live transport) the "live" camera read as a slideshow
        # (2026-10-28). Ten reads as live, and one 480p stream at ten is well
        # within a Pi 3.
        url = f"{self._base_url()}/api/{camera}?fps=10&height=480"
        # Connect and write stay bounded; only `read` is unbounded, because an
        # MJPEG response is an endless stream and any read deadline would tear
        # a working camera down at that interval.
        timeout = httpx.Timeout(connect=self._timeout, read=None, write=self._timeout,
                                pool=self._timeout)
        try:
            async with httpx.AsyncClient(timeout=timeout, auth=self._auth()) as client:
                async with client.stream("GET", url) as response:
                    if response.status_code >= 400:
                        raise FrigateError(
                            f"Frigate returned {response.status_code} for {camera!r}"
                        )
                    async for chunk in response.aiter_bytes():
                        yield chunk
        except httpx.HTTPError as exc:
            raise FrigateError(f"MJPEG stream failed: {exc}") from exc

    def _mse_upstream(self, stream: str) -> tuple[str, dict[str, str]]:
        """go2rtc's MSE WebSocket for `stream`, and the login it wants."""
        base = self._base_url()
        ws_url = base.replace("https://", "wss://").replace("http://", "ws://")
        headers: dict[str, str] = {}
        credentials = self._config.credentials()
        if credentials:
            import base64

            token = base64.b64encode(f"{credentials[0]}:{credentials[1]}".encode()).decode()
            headers["Authorization"] = f"Basic {token}"
        return f"{ws_url}/api/ws?src={quote(stream, safe='')}", headers

    def warm(self, stream: str, seconds: float = WARM_SECONDS) -> bool:
        """Keep go2rtc's connection to the camera up for a few seconds, so the
        stream a person is about to open (a doorbell that just rang, a camera
        tile that was touched) starts from a camera that is already answering.

        go2rtc connects to a camera when the first viewer arrives and drops it
        soon after the last leaves; that connect is most of the wait before the
        first frame. This is one viewer that reads and discards, for `seconds`:
        the server's own LAN traffic, no decode anywhere. Not awaited. False
        when it is already warm, there are too many already, or there is no
        running loop to hold it on.
        """
        task = self._warming.get(stream)
        if (task is not None and not task.done()) or len(self._warming) >= MAX_WARM_STREAMS:
            return False
        try:
            task = asyncio.get_running_loop().create_task(self._hold_warm(stream, seconds))
        except RuntimeError:
            return False
        self._warming[stream] = task
        task.add_done_callback(lambda _t, name=stream: self._warming.pop(name, None))
        return True

    async def _hold_warm(self, stream: str, seconds: float) -> None:
        try:
            url, headers = self._mse_upstream(stream)
            async with asyncio.timeout(seconds):
                async with ws_connect(url, additional_headers=headers) as upstream:
                    await upstream.send(WARM_REQUEST)
                    async for _message in upstream:
                        pass
        except (TimeoutError, OSError, WebSocketException, FrigateError) as exc:
            # The hold ends by its own timeout; anything else is a camera that
            # would not start, which the real viewer will find out for itself.
            log.debug("stream_warm_ended", stream=stream, error=str(exc)[:120])

    async def relay_mse(self, stream: str, client_socket: Any) -> None:
        """Bridge a panel's WebSocket to go2rtc's MSE WebSocket.

        Bidirectional because go2rtc expects the client to announce which
        codecs it supports before it starts sending segments.
        """
        upstream_url, headers = self._mse_upstream(stream)

        try:
            async with ws_connect(upstream_url, additional_headers=headers) as upstream:

                async def to_client() -> None:
                    async for message in upstream:
                        if isinstance(message, bytes):
                            await client_socket.send_bytes(message)
                        else:
                            await client_socket.send_text(message)

                async def to_upstream() -> None:
                    while True:
                        message = await client_socket.receive_text()
                        await upstream.send(message)

                # Whichever side closes first ends the relay.
                done, pending = await asyncio.wait(
                    [asyncio.create_task(to_client()), asyncio.create_task(to_upstream())],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
        except (OSError, WebSocketException) as exc:
            raise FrigateError(f"MSE relay failed: {exc}") from exc

    async def test_connection(self) -> dict[str, Any]:
        """Wizard "Test connection" — never raises, always a message."""
        try:
            cameras = await self.cameras(force=True)
        except FrigateError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "camera_count": len(cameras),
            "cameras": [camera.name for camera in cameras],
        }


def _shape(cameras: list[Camera]) -> list[tuple[str, bool]]:
    """What a change to the camera list is: which, in what order, and which are on."""
    return [(camera.name, camera.enabled) for camera in cameras]


def _log_faces_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("frigate_faces_read_failed", error=str(task.exception()))


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("frigate_cameras_change_failed", error=str(task.exception()))


def _bounded_image(response: httpx.Response) -> tuple[bytes, str]:
    body = response.content
    if len(body) > MAX_SNAPSHOT_BYTES:
        raise FrigateError("Frigate returned an oversized image")
    content_type = response.headers.get("content-type", "image/jpeg")
    if not content_type.startswith("image/"):
        # Refuse to relay something that is not an image under an image URL.
        raise FrigateError(f"Unexpected content type from Frigate: {content_type}")
    return body, content_type


def _public_event(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": event.get("id"),
        "camera": event.get("camera"),
        "label": event.get("label"),
        "sub_label": event.get("sub_label"),
        "start_time": event.get("start_time"),
        "end_time": event.get("end_time"),
        "has_snapshot": bool(event.get("has_snapshot")),
        "has_clip": bool(event.get("has_clip")),
        "top_score": event.get("top_score") or (event.get("data") or {}).get("score"),
        "zones": event.get("zones") or [],
    }
