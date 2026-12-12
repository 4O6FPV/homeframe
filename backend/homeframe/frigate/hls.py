"""A camera's live stream as HLS, for a player that takes nothing else.

Apple TV's player (AVPlayer) plays HLS and neither RTSP, WebRTC signaling
through a relay, nor go2rtc's MSE socket. go2rtc can write HLS itself, but
Frigate does not route that endpoint through its web port (only the WebRTC and
MSE ones), so it cannot be relayed the way MSE is. What every Frigate does
offer is go2rtc's RTSP restream, the one `mjpeg_live` already reads; this
repackages it with ffmpeg into HLS segments, video copied as it is: no
decoding, no encoding (unlike `mjpeg_live`, which re-encodes every frame).

One ffmpeg per stream, however many are watching, started by the first
request and stopped a few seconds after the last (a player asks for the
playlist again every second or two; one that stopped asking has gone). The
segments live in a temporary folder that goes with the ffmpeg.

Sound is left out: a camera's audio is often a codec HLS does not carry
(G.711), and copying only what fits would need a probe per stream.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from homeframe.core.logging import get_logger

log = get_logger(__name__)

PLAYLIST = "live.m3u8"
INIT = "init.mp4"
#: A segment's file name, and the only other file a player may ask for.
SEGMENT = re.compile(r"^seg\d{1,9}\.m4s$")
#: A go2rtc stream name as Frigate declares it: it ends an RTSP address's path,
#: so nothing that could change the address (a slash, a query, a login, "..").
STREAM_NAME = re.compile(r"^(?!.*\.\.)[A-Za-z0-9_.\-]{1,128}$")
#: What the playlist's addresses are put under, relative to the playlist's own.
SEGMENT_PREFIX = "live/"
#: Seconds a segment aims for. With the video copied, a segment ends at the
#: camera's next keyframe, so a camera with a long keyframe interval has
#: longer segments (and is that much further behind live).
SEGMENT_SECONDS = 1
SEGMENTS_LISTED = 6
#: How long the first playlist may take: ffmpeg connecting, then two keyframes.
START_SECONDS = 15.0
#: A stream nobody asked for in this long is stopped.
IDLE_SECONDS = 20.0
#: Streams repackaged at once: each is a process and a camera connection.
MAX_STREAMS = 4

PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
MEDIA_TYPES = {".mp4": "video/mp4", ".m4s": "video/iso.segment"}


class HlsUnavailable(Exception):
    """No HLS for this stream just now; the message says why."""


class HlsBusy(HlsUnavailable):
    """Too many streams are being repackaged already."""


@dataclass
class _Stream:
    name: str
    folder: Path
    process: asyncio.subprocess.Process
    used: float = field(default_factory=time.monotonic)


def ffmpeg_args(source: str, folder: Path, *, hevc: bool = False) -> list[str]:
    """The ffmpeg that repackages `source` (an RTSP address) into `folder`."""
    return [
        "ffmpeg", "-nostdin", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", source,
        "-an", "-c:v", "copy",
        # Apple's players want HEVC in fMP4 marked hvc1, not ffmpeg's default hev1.
        *(["-tag:v", "hvc1"] if hevc else []),
        "-f", "hls", "-hls_time", str(SEGMENT_SECONDS), "-hls_list_size", str(SEGMENTS_LISTED),
        "-hls_flags", "delete_segments+omit_endlist+independent_segments",
        "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", INIT,
        "-hls_segment_filename", str(folder / "seg%05d.m4s"),
        str(folder / PLAYLIST),
    ]


def rewrite_playlist(text: str) -> str:
    """ffmpeg's playlist with every address under `SEGMENT_PREFIX`, and nothing
    in it that is not one of this stream's own files: a line that names
    anything else is left out."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-MAP:"):
            out.append(f'#EXT-X-MAP:URI="{SEGMENT_PREFIX}{INIT}"')
        elif line.startswith("#"):
            if "URI=" not in line:
                out.append(line)
        elif SEGMENT.match(line):
            out.append(SEGMENT_PREFIX + line)
        elif out and out[-1].startswith("#EXTINF"):
            out.pop()  # the length of a segment that is not listed
    return "\n".join(out) + "\n"


class HlsRestreams:
    """The streams being repackaged, by go2rtc stream name."""

    def __init__(
        self,
        source: Callable[[str], str | None],
        *,
        codec: Callable[[str], Awaitable[str | None]] | None = None,
        idle_seconds: float = IDLE_SECONDS,
        start_seconds: float = START_SECONDS,
        max_streams: int = MAX_STREAMS,
    ) -> None:
        # `source`: a stream's RTSP address (a secret when it carries a login:
        # it goes to ffmpeg and nowhere else).
        self._source = source
        self._probe = codec or probe_codec
        self._idle_seconds = idle_seconds
        self._start_seconds = start_seconds
        self._max_streams = max_streams
        self._streams: dict[str, _Stream] = {}
        self._starting: dict[str, asyncio.Lock] = {}
        self._codecs: dict[str, str] = {}
        # Streams past the count check and not yet running: different streams
        # start side by side (each has its own lock), and the probe and the
        # spawn wait, so the count holds only with these counted too.
        self._reserved: set[str] = set()
        self._reaper: asyncio.Task | None = None

    @staticmethod
    def available() -> bool:
        return shutil.which("ffmpeg") is not None

    def running(self) -> list[str]:
        return sorted(self._streams)

    async def playlist(self, stream: str) -> str:
        """The stream's playlist, starting its ffmpeg if nobody is watching it
        yet (then this waits for the first segments)."""
        live = await self._ensure(stream)
        path = live.folder / PLAYLIST
        deadline = time.monotonic() + self._start_seconds
        while True:
            live.used = time.monotonic()
            if path.exists():
                text = rewrite_playlist(await asyncio.to_thread(path.read_text))
                if "#EXTINF" in text:
                    return text
            if live.process.returncode is not None:
                await self._stop(stream)
                raise HlsUnavailable(f"stream {stream!r} gave no picture")
            if time.monotonic() > deadline:
                await self._stop(stream)
                raise HlsUnavailable(f"stream {stream!r} timed out")
            await asyncio.sleep(0.2)

    async def segment(self, stream: str, name: str) -> tuple[bytes, str]:
        """One of a running stream's files (`init.mp4` or a segment) and its type."""
        live = self._streams.get(stream)
        if live is None or not (name == INIT or SEGMENT.match(name)):
            raise HlsUnavailable("no such segment")
        live.used = time.monotonic()
        path = live.folder / name
        try:
            body = await asyncio.to_thread(path.read_bytes)
        except OSError as exc:
            raise HlsUnavailable("no such segment") from exc
        return body, MEDIA_TYPES[path.suffix]

    async def _ensure(self, stream: str) -> _Stream:
        async with self._starting.setdefault(stream, asyncio.Lock()):
            live = self._streams.get(stream)
            if live is not None and live.process.returncode is None:
                return live
            if live is not None:
                await self._stop(stream)
            if not STREAM_NAME.match(stream):
                raise HlsUnavailable("not a stream name")
            if not self.available():
                raise HlsUnavailable("ffmpeg is not installed")
            if len(self._streams) + len(self._reserved) >= self._max_streams:
                raise HlsBusy("too many live streams at once")
            self._reserved.add(stream)
            try:
                return await self._spawn(stream)
            finally:
                self._reserved.discard(stream)

    async def _spawn(self, stream: str) -> _Stream:
        """Start `stream`'s ffmpeg (its lock held, its place reserved)."""
        source = self._source(stream)
        if not source:
            raise HlsUnavailable("no restream address")
        if stream not in self._codecs:
            found = await self._probe(source)
            if found:
                self._codecs[stream] = found
        folder = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="homeframe-hls-"))
        try:
            process = await asyncio.create_subprocess_exec(
                *ffmpeg_args(source, folder, hevc=self._codecs.get(stream) == "hevc"),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise HlsUnavailable("ffmpeg did not start") from exc
        live = _Stream(name=stream, folder=folder, process=process)
        self._streams[stream] = live
        log.info("hls_restream_started", stream=stream)
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.get_running_loop().create_task(self._reap())
        return live

    async def _stop(self, stream: str) -> None:
        live = self._streams.pop(stream, None)
        if live is None:
            return
        if live.process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                live.process.kill()
            await live.process.wait()
        await asyncio.to_thread(shutil.rmtree, live.folder, True)
        log.info("hls_restream_stopped", stream=stream)

    async def _reap(self) -> None:
        """Stop what nobody watches; ends itself when nothing is left."""
        while self._streams:
            await asyncio.sleep(min(2.0, self._idle_seconds / 2))
            now = time.monotonic()
            for name, live in list(self._streams.items()):
                if now - live.used > self._idle_seconds or live.process.returncode is not None:
                    await self._stop(name)

    async def close(self) -> None:
        """Stop every stream (the server is going)."""
        for name in list(self._streams):
            await self._stop(name)
        if self._reaper is not None:
            self._reaper.cancel()
            self._reaper = None


async def probe_codec(source: str) -> str | None:
    """The video codec of an RTSP stream ("h264", "hevc"), or None when it
    cannot be told (no ffprobe, or the stream did not answer in time): the
    stream is then repackaged as H.264 would be."""
    if not shutil.which("ffprobe"):
        return None
    try:
        process = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name", "-of", "csv=p=0", source,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return None
    try:
        out, _ = await asyncio.wait_for(process.communicate(), timeout=8)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        return None
    name = out.decode(errors="replace").strip().splitlines()
    return name[0].strip().lower() if name and name[0].strip() else None
