"""Subtitles as WebVTT, by ffmpeg (#242, media/wallwatch.py).

Two jobs, both text subtitles only (picture subtitles cannot become text:
Plex burns those into a converted picture):

- `from_film`: a subtitle track *inside* the film's file. ffmpeg reads the
  file and writes that one track as WebVTT. The file is Plex's, behind its
  token, and ffmpeg must be able to seek in it (an MP4 keeps its index at
  either end), so ffmpeg is pointed at a door on this machine's loopback
  that exists for this one read (`_Door`): a random path, relayed by this
  process, which adds the token. The token is never in ffmpeg's arguments,
  where any process on the machine could read it.
- `from_text`: a subtitle file of its own in a format a browser does not
  read (ASS/SSA).

ASS and SSA carry styling that ffmpeg's own WebVTT writer flattens badly (it
loses the placement and writes drawn shapes out as text), so those are read
out as ASS and turned into styled WebVTT here (media/subtitle_ass.py):
fonts, sizes, colors, outlines, exact positions and karaoke are kept;
animation, rotation and drawn shapes are dropped.

Reading a track out of a Matroska file means reading the file from end to
end (its subtitles lie between the picture's packets), at the speed of the
disk and the network between Plex and this server: seconds for an episode,
a minute or more for a large film. No picture or sound is decoded. So the
whole track is read once and kept (media/subtitle_cache.py), and until it is
there the page is given the few minutes around where the film is
(`from_film` with `start` and `length`), which is a read of that part only.
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.media import subtitle_ass

log = get_logger(__name__)

#: The longest a track may take to read out of a film.
EXTRACT_TIMEOUT_S = 900.0
#: More WebVTT than this is not a subtitle track.
MAX_OUTPUT_BYTES = 8_000_000
_HEAD_BYTES = 16_384
_PASS = ("content-type", "content-length", "content-range", "accept-ranges")

#: One read of the film: `(range header or None)` gives the answer's status,
#: its headers, its bytes, and how to close it.
Fetch = Callable[
    [str | None],
    Awaitable[tuple[int, dict[str, str], AsyncIterator[bytes], Callable[[], Awaitable[None]]]],
]


class ExtractFailed(Exception):
    """ffmpeg is missing, was too slow, or could not read the track."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def available() -> bool:
    return shutil.which("ffmpeg") is not None


class _Door:
    """The film, on this machine's loopback, for one ffmpeg and one read.

    Speaks just enough HTTP for ffmpeg: GET with an optional Range, answered
    from `fetch` and closed. Any other path or method is refused."""

    def __init__(self, fetch: Fetch) -> None:
        self._fetch = fetch
        self._path = f"/{secrets.token_urlsafe(24)}/film"
        self._server: asyncio.Server | None = None
        self.url = ""

    async def __aenter__(self) -> _Door:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}{self._path}"
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 2)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        close: Callable[[], Awaitable[None]] | None = None
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            if len(head) > _HEAD_BYTES:
                return
            lines = head.decode("latin-1").split("\r\n")
            method, _, rest = lines[0].partition(" ")
            path = rest.rsplit(" ", 1)[0]
            if method != "GET" or not secrets.compare_digest(path, self._path):
                writer.write(
                    b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                await writer.drain()
                return
            wanted = None
            for line in lines[1:]:
                name, _, value = line.partition(":")
                if name.strip().lower() == "range":
                    wanted = value.strip()
            status, headers, body, close = await self._fetch(wanted)
            reason = {200: "OK", 206: "Partial Content"}.get(status, "Error")
            out = [f"HTTP/1.1 {status} {reason}"]
            out += [f"{name}: {headers[name]}" for name in _PASS if name in headers]
            out += ["Connection: close", "", ""]
            writer.write("\r\n".join(out).encode("latin-1"))
            async for chunk in body:
                writer.write(chunk)
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                TimeoutError):
            pass  # ffmpeg went elsewhere in the file, or is done
        except Exception as exc:  # noqa: BLE001 - one read failed; ffmpeg reports it
            log.info("subtitle_door_failed", error=type(exc).__name__)
        finally:
            if close is not None:
                with contextlib.suppress(Exception):
                    await close()
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


async def _ffmpeg(
    args: list[str], *, stdin: bytes | None, timeout: float, starts: str = "WEBVTT"
) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise ExtractFailed("no_ffmpeg") from exc
    try:
        out, _ = await asyncio.wait_for(process.communicate(stdin), timeout)
    except TimeoutError as exc:
        raise ExtractFailed("too_slow") from exc
    finally:
        # Also where the asker went away (canceled): nothing reads on.
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            with contextlib.suppress(Exception):
                await process.wait()
    if process.returncode != 0 or len(out) > MAX_OUTPUT_BYTES:
        raise ExtractFailed("unreadable")
    text = out.decode("utf-8", errors="replace")
    if not text.lstrip("\ufeff").lstrip().startswith(starts):
        raise ExtractFailed("unreadable")
    return text


#: Plex's names for the styled formats that are turned into WebVTT here.
STYLED = frozenset({"ass", "ssa"})


def _styled(script: str) -> str:
    try:
        return subtitle_ass.to_webvtt(script)
    except subtitle_ass.NotAss as exc:
        raise ExtractFailed("unreadable") from exc


async def from_film(
    fetch: Fetch, index: int, *, codec: str = "", timeout: float = EXTRACT_TIMEOUT_S,
    start: float | None = None, length: float | None = None,
) -> str:
    """Stream `index` of the film (ffmpeg's numbering, which is Plex's), as
    WebVTT. `codec` is Plex's name for the track's format: an ASS/SSA track is
    read out as it is and converted here, with what of its styling WebVTT
    can say.

    `start` and `length` (seconds) read only that part of the film: ffmpeg
    goes to `start` by the file's own index and stops `length` later, so a
    few minutes of a two-hour film are a few seconds' read, not the whole
    file's. Its cues carry the film's times, as the whole track's do."""
    styled = codec in STYLED
    fmt = "ass" if styled else "webvtt"
    # ffmpeg goes to `start` by the file's index (`-ss` before the input)
    # and stops at `start + length` (`-to` after it), keeping the film's own
    # times (`-copyts`). Each of the three was measured on ffmpeg 6.1: a
    # length said before the input read a subtitle track on to the film's
    # end, and without `-copyts` a line being said at `start` moved every
    # cue after it later by as long as it had been showing.
    seek: list[str] = []
    stop: list[str] = []
    if start is not None and length is not None:
        start = max(0.0, float(start))
        seek = ["-copyts", "-ss", f"{start:.3f}"]
        stop = ["-to", f"{start + max(1.0, float(length)):.3f}"]
    async with _Door(fetch) as door:
        text = await _ffmpeg(
            [*seek, "-i", door.url, *stop, "-map", f"0:{int(index)}", "-c:s", fmt, "-f", fmt,
             "pipe:1"],
            stdin=None, timeout=timeout, starts="[Script Info]" if styled else "WEBVTT",
        )
    return _styled(text) if styled else text


async def from_text(raw: bytes, codec: str) -> str:
    """A subtitle file a browser does not read (ASS/SSA), as WebVTT
    (media/subtitle_ass.py: what of its styling WebVTT can say is kept)."""
    if codec not in STYLED:
        raise ExtractFailed("unreadable")
    return _styled(raw.decode("utf-8", errors="replace"))


def plex_fetch(plex: Any, part_key: str) -> Fetch:
    """`Fetch` for one of Plex's files: each read is a request with the token."""

    async def fetch(wanted: str | None):  # noqa: ANN202 - Fetch
        client = plex.client()
        headers = {"Accept": "*/*", "Accept-Encoding": "identity"}
        if wanted:
            headers["Range"] = wanted
        try:
            upstream = await client.send(
                client.build_request("GET", part_key, headers=headers), stream=True
            )
        except BaseException:
            await client.aclose()
            raise

        async def close() -> None:
            await upstream.aclose()
            await client.aclose()

        return upstream.status_code, dict(upstream.headers), upstream.aiter_bytes(), close

    return fetch
