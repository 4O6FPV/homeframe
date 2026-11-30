"""Scripted mock Frigate: returns canned streams and events.

Implements the surface the camera widget actually uses:

- `/api/config`      camera list, and which streams each camera exposes. This
                     is where the **substream** lives (NFR-3: "use Frigate
                     substreams / lower resolution for grid/tiled views"), so
                     the config shape matters as much as the endpoints.
- `/api/events`      recent detections, with the filters the widget passes.
- `/api/<cam>/latest.jpg` and event snapshots/thumbnails.
- go2rtc `/api/webrtc` (WHEP offer/answer) and `/api/ws` (MSE), stubbed at the
  signalling level — real media needs a browser, so the e2e layer covers that
  and this layer covers negotiation, fallback order, and stream accounting.

Fault injection covers the M2 adversarial list: dead camera, stream
exhaustion, malicious stream URL, reconnect flapping, auth failure.
"""

from __future__ import annotations

import asyncio
import base64
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web

# A real 1x1 JPEG, so a snapshot test exercises actual image bytes (magic
# number, content type) without shipping a binary fixture.
TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAAB"
    "AAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
)

DEFAULT_USERNAME = "frigate"
DEFAULT_PASSWORD = "frigate-password"  # noqa: S105 - test fixture


@dataclass
class MockFrigateState:
    cameras: dict[str, dict[str, Any]] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    # go2rtc streams include entries with no matching camera (birdseye), so
    # this is deliberately not derived from `cameras`.
    go2rtc_streams: dict[str, Any] = field(default_factory=dict)


class MockFrigate:
    """A fake Frigate + go2rtc, running on its own thread."""

    def __init__(
        self,
        *,
        state: MockFrigateState | None = None,
        require_auth: bool = False,
        username: str = DEFAULT_USERNAME,
        password: str = DEFAULT_PASSWORD,
    ) -> None:
        self.state = state or build_default_frigate_state()
        self.require_auth = require_auth
        self.username = username
        self.password = password

        # Observability.
        self.requests: list[tuple[str, str]] = []
        self.webrtc_offers: list[dict[str, Any]] = []
        self.active_streams: dict[str, int] = {}
        self.peak_concurrent_streams = 0

        # Every `latest.jpg` URL this instance was asked for, in order.
        self.latest_requests: list[str] = []
        # Fault injection.
        self.dead_cameras: set[str] = set()
        self.fail_config = False
        self.response_delay = 0.0
        self.reject_webrtc = False
        # Flip on to model a pre-0.14 Frigate, which served go2rtc at the top level.
        self.legacy_go2rtc_paths = False
        # Beyond this many concurrent streams go2rtc starts refusing, as a real
        # box under load would.
        self.max_concurrent_streams: int | None = None

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._runner: web.AppRunner | None = None
        self._ready = threading.Event()
        self._port = 0

    # --- lifecycle ---------------------------------------------------------

    def start(self) -> MockFrigate:
        self._thread = threading.Thread(target=self._run, daemon=True, name="mock-frigate")
        self._thread.start()
        if not self._ready.wait(timeout=10):
            raise RuntimeError("Mock Frigate failed to start")
        return self

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._start_server())
        self._ready.set()
        self._loop.run_forever()

    async def _start_server(self) -> None:
        app = web.Application(middlewares=[self._middleware])
        app.add_routes(
            [
                web.get("/api/config", self._config),
                web.get("/api/go2rtc/streams", self._go2rtc_streams),
                web.get("/api/events", self._events),
                web.get("/api/events/{event_id}/snapshot.jpg", self._event_snapshot),
                web.get("/api/events/{event_id}/thumbnail.jpg", self._event_snapshot),
                web.get("/api/{camera}/latest.jpg", self._latest),
                # Frigate 0.16 routes go2rtc under /api/go2rtc/ and returns
                # 405 for the bare path. Modelled exactly, because a mock that
                # answered the old path is what let the client sit on a
                # more expensive transport against the real instance without
                # a single test noticing.
                web.post("/api/go2rtc/webrtc", self._webrtc),
                web.post("/api/webrtc", self._legacy_webrtc),
                web.get("/api/ws", self._mse_websocket),
                web.get("/api/{camera}", self._camera_mjpeg),
            ]
        )
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self._port = site._server.sockets[0].getsockname()[1]  # noqa: SLF001

    def stop(self) -> None:
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._runner.cleanup(), self._loop).result(timeout=10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
        self._loop.close()
        self._loop = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    # --- middleware --------------------------------------------------------

    @web.middleware
    async def _middleware(self, request: web.Request, handler):
        self.requests.append((request.method, str(request.rel_url)))

        if self.response_delay:
            await asyncio.sleep(self.response_delay)

        if self.require_auth:
            header = request.headers.get("Authorization", "")
            if not header.startswith("Basic "):
                return web.json_response({"message": "Unauthorized"}, status=401)
            try:
                decoded = base64.b64decode(header[6:]).decode()
                user, _, password = decoded.partition(":")
            except Exception:  # noqa: BLE001
                return web.json_response({"message": "Bad credentials"}, status=401)
            if user != self.username or password != self.password:
                return web.json_response({"message": "Bad credentials"}, status=401)

        return await handler(request)

    # --- endpoints ---------------------------------------------------------

    async def _config(self, _request: web.Request) -> web.Response:
        if self.fail_config:
            return web.json_response({"message": "config unavailable"}, status=500)
        return web.json_response(
            {
                "version": "0.16-0",
                "cameras": self.state.cameras,
                "go2rtc": {"streams": self.state.go2rtc_streams},
                "birdseye": {"enabled": True, "restream": True},
                "auth": {"enabled": self.require_auth},
            }
        )

    async def _go2rtc_streams(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {name: {"producers": [], "consumers": []} for name in self.state.go2rtc_streams}
        )

    async def _events(self, request: web.Request) -> web.Response:
        camera = request.query.get("camera")
        limit = int(request.query.get("limit", "20"))
        label = request.query.get("label")

        events = self.state.events
        if camera:
            events = [event for event in events if event["camera"] == camera]
        if label:
            events = [event for event in events if event["label"] == label]
        return web.json_response(events[:limit])

    async def _event_snapshot(self, request: web.Request) -> web.Response:
        event_id = request.match_info["event_id"]
        if not any(event["id"] == event_id for event in self.state.events):
            return web.json_response({"message": "not found"}, status=404)
        return web.Response(body=TINY_JPEG, content_type="image/jpeg")

    async def _latest(self, request: web.Request) -> web.Response:
        camera = request.match_info["camera"]
        # Remember exactly what was asked for. A live still fetched at one
        # fixed URL is cacheable, and the reverse proxy in front of the real
        # instance duly cached it for the better part of seven hours — six
        # cameras serving one frame each to every panel in the house. The URL
        # is the fix, so the URL is what a test has to be able to see.
        self.latest_requests.append(str(request.rel_url))
        if camera in self.dead_cameras:
            return web.json_response({"message": "camera offline"}, status=502)
        if camera not in self.state.cameras:
            return web.json_response({"message": "unknown camera"}, status=404)
        return web.Response(body=TINY_JPEG, content_type="image/jpeg")

    async def _legacy_webrtc(self, request: web.Request) -> web.Response:
        """What a 0.16 instance actually says at the pre-0.14 path."""
        if self.legacy_go2rtc_paths:
            return await self._webrtc(request)
        return web.Response(status=405, text="Method Not Allowed")

    async def _webrtc(self, request: web.Request) -> web.Response:
        """go2rtc WHEP: the panel offers SDP, go2rtc answers."""
        stream = request.query.get("src", "")
        body = await request.json() if request.can_read_body else {}
        self.webrtc_offers.append({"src": stream, "body": body})

        if self.reject_webrtc:
            return web.json_response({"error": "webrtc unavailable"}, status=503)
        if stream in self.dead_cameras:
            return web.json_response({"error": "camera offline"}, status=502)
        if self.max_concurrent_streams is not None:
            live = sum(self.active_streams.values())
            if live >= self.max_concurrent_streams:
                return web.json_response({"error": "too many streams"}, status=429)

        self._open_stream(stream)
        return web.json_response({"type": "answer", "sdp": f"v=0\r\no=- mock {stream}\r\n"})

    async def _mse_websocket(self, request: web.Request) -> web.WebSocketResponse:
        stream = request.query.get("src", "")
        websocket = web.WebSocketResponse()
        await websocket.prepare(request)
        self._open_stream(stream)
        try:
            await websocket.send_json({"type": "mse", "value": "mock-codec-string"})
            async for _message in websocket:
                pass
        finally:
            self._close_stream(stream)
        return websocket

    async def _camera_mjpeg(self, request: web.Request) -> web.Response:
        """The CPU-bound fallback NFR-3 wants used only as a last resort."""
        camera = request.match_info["camera"]
        if camera in self.dead_cameras:
            return web.json_response({"message": "camera offline"}, status=502)
        self.mjpeg_queries = [*getattr(self, "mjpeg_queries", []), dict(request.query)]
        self._open_stream(camera)
        return web.Response(
            body=TINY_JPEG,
            content_type="multipart/x-mixed-replace",
            headers={"X-Mock-Stream": "mjpeg"},
        )

    # --- stream accounting -------------------------------------------------

    def _open_stream(self, stream: str) -> None:
        self.active_streams[stream] = self.active_streams.get(stream, 0) + 1
        self.peak_concurrent_streams = max(
            self.peak_concurrent_streams, sum(self.active_streams.values())
        )

    def _close_stream(self, stream: str) -> None:
        if stream in self.active_streams:
            self.active_streams[stream] -= 1
            if self.active_streams[stream] <= 0:
                del self.active_streams[stream]

    def reset(self) -> None:
        self.requests.clear()
        self.webrtc_offers.clear()
        self.active_streams.clear()
        self.peak_concurrent_streams = 0
        self.dead_cameras.clear()
        self.fail_config = False
        self.reject_webrtc = False
        # Flip on to model a pre-0.14 Frigate, which served go2rtc at the top level.
        self.legacy_go2rtc_paths = False
        self.response_delay = 0.0
        self.max_concurrent_streams = None


@contextmanager
def mock_frigate(**kwargs: Any) -> Iterator[MockFrigate]:
    server = MockFrigate(**kwargs).start()
    try:
        yield server
    finally:
        server.stop()


def build_default_frigate_state() -> MockFrigateState:
    """Cameras shaped like the real deployment's Frigate **0.16** config.

    Verified against the live instance rather than assumed. Two shape details
    matter and were wrong in the first draft of this double:

    1. **`live.streams` is a mapping**, `{"Main": "<stream>", "Sub": "<stream>"}`,
       not a single `live.stream_name`. That older shape is pre-0.14. Getting it
       wrong would have made every M2 test pass against a fake Frigate that does
       not resemble the real one — the exact divergence that turns a phase gate
       into theatre.
    2. Substream selection therefore means *picking the "Sub" key*, which is
       what NFR-3's "use Frigate substreams for tiled views" translates to
       concretely.

    Camera names mirror the real deployment so fixtures read like the house.
    """
    camera_names = [
        "front_porch",
        "living_room",
        "living_room_2",
        "dogs_kennel",
        "frontdoor",
        "driveway",
    ]

    cameras = {}
    for name in camera_names:
        # `living_room_2`'s streams are suffixed after the role, matching the
        # real config's `living_room_main_2` rather than `living_room_2_main`.
        if name.endswith("_2"):
            base = name[:-2].rstrip("_")
            main, sub = f"{base}_main_2", f"{base}_sub_2"
        else:
            main, sub = f"{name}_main", f"{name}_sub"

        cameras[name] = {
            "name": name,
            "enabled": True,
            "detect": {"width": 1280, "height": 720, "fps": 10},
            "live": {"streams": {"Main": main, "Sub": sub}, "height": 720, "quality": 1},
            "ui": {"order": 0, "dashboard": True},
            "audio": {"enabled": True},
            "record": {"enabled": True},
            "snapshots": {"enabled": True},
        }

    # Birdseye is a restreamed composite, not a camera entry — it appears in
    # go2rtc but not under `cameras`, so a widget must not assume the two lists
    # are the same.
    go2rtc_streams = {}
    for camera in cameras.values():
        for stream in camera["live"]["streams"].values():
            go2rtc_streams[stream] = "rtsp://mock/stream"
    go2rtc_streams["birdseye"] = "rtsp://mock/birdseye"

    events = [
        {
            "id": f"1721000000.0-{index}",
            "camera": camera,
            "label": label,
            "sub_label": None,
            "start_time": 1721000000.0 + index * 60,
            "end_time": 1721000030.0 + index * 60,
            "has_snapshot": True,
            "has_clip": True,
            "false_positive": False,
            "top_score": 0.87,
            "zones": zones,
            "box": [0.1, 0.2, 0.3, 0.4],
            "data": {"score": 0.87, "type": "object"},
        }
        for index, (camera, label, zones) in enumerate(
            [
                ("frontdoor", "person", ["door_area"]),
                ("frontdoor", "package", ["door_area"]),
                ("driveway", "car", ["driveway_area"]),
                ("dogs_kennel", "dog", ["pepper_kennel"]),
                ("front_porch", "person", ["porch_area"]),
            ]
        )
    ]

    state = MockFrigateState(cameras=cameras, events=events)
    state.go2rtc_streams = go2rtc_streams
    return state
