"""A camera's restream repackaged as HLS (frigate/hls.py), with a stand-in for ffmpeg."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from homeframe.frigate import hls
from homeframe.frigate.hls import HlsBusy, HlsRestreams, HlsUnavailable

PLAYLIST = """#EXTM3U
#EXT-X-VERSION:7
#EXT-X-TARGETDURATION:1
#EXT-X-MEDIA-SEQUENCE:3
#EXT-X-INDEPENDENT-SEGMENTS
#EXT-X-MAP:URI="init.mp4"
#EXTINF:1.000000,
seg00003.m4s
#EXTINF:1.000000,
seg00004.m4s
#EXTINF:0.533333,
seg00005.m4s
"""


class FakeFfmpeg:
    """Writes what ffmpeg would, at once; `kill` ends it."""

    started: list[list[str]] = []

    def __init__(self, args: list[str], *, write: bool = True, dies: bool = False) -> None:
        self.args = args
        self.returncode: int | None = 1 if dies else None
        folder = Path(args[-1]).parent
        if write and not dies:
            (folder / "live.m3u8").write_text(PLAYLIST)
            (folder / "init.mp4").write_bytes(b"init")
            (folder / "seg00003.m4s").write_bytes(b"three")

    def kill(self) -> None:
        self.returncode = -9

    async def wait(self) -> int:
        return self.returncode or 0


@pytest.fixture
def ffmpeg(monkeypatch):
    started: list[FakeFfmpeg] = []
    behavior = {"write": True, "dies": False}

    async def spawn(*args, **_kwargs):
        process = FakeFfmpeg(list(args), **behavior)
        started.append(process)
        return process

    monkeypatch.setattr(hls.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(hls.shutil, "which", lambda name: f"/usr/bin/{name}")
    return started, behavior


async def no_probe(_source: str) -> str | None:
    return None


def restreams(**kwargs) -> HlsRestreams:
    return HlsRestreams(lambda stream: f"rtsp://nvr.example:8554/{stream}", codec=no_probe,
                        **kwargs)


def test_the_playlist_names_only_this_streams_own_files():
    text = hls.rewrite_playlist(PLAYLIST)
    assert '#EXT-X-MAP:URI="live/init.mp4"' in text
    assert "\nlive/seg00003.m4s\n" in text and "\nlive/seg00004.m4s\n" in text
    assert "#EXT-X-TARGETDURATION:1" in text
    # Anything else a playlist could name is left out, with its length.
    odd = PLAYLIST + '#EXTINF:1.0,\nhttp://elsewhere.example/x.m4s\n#EXTINF:1.0,\n../secret\n' \
        '#EXT-X-KEY:METHOD=AES-128,URI="http://elsewhere.example/key"\n'
    cleaned = hls.rewrite_playlist(odd)
    assert "elsewhere" not in cleaned and "secret" not in cleaned
    assert cleaned.count("#EXTINF") == 3


def test_the_video_is_copied_and_hevc_is_marked_for_apple(tmp_path):
    args = hls.ffmpeg_args("rtsp://nvr.example:8554/porch", tmp_path)
    assert args[args.index("-c:v") + 1] == "copy" and "-an" in args
    assert args[args.index("-i") + 1] == "rtsp://nvr.example:8554/porch"
    assert "-tag:v" not in args
    hevc = hls.ffmpeg_args("rtsp://nvr.example:8554/porch", tmp_path, hevc=True)
    assert hevc[hevc.index("-tag:v") + 1] == "hvc1"


async def test_one_ffmpeg_serves_every_watcher_and_stops_when_they_go(ffmpeg):
    started, _ = ffmpeg
    live = restreams(idle_seconds=0.2)
    first = await live.playlist("porch")
    again = await live.playlist("porch")
    assert first == again and "live/seg00003.m4s" in first
    assert len(started) == 1, "the second watcher shares the first's ffmpeg"
    assert started[0].args[started[0].args.index("-i") + 1] == "rtsp://nvr.example:8554/porch"
    assert await live.segment("porch", "init.mp4") == (b"init", "video/mp4")
    assert await live.segment("porch", "seg00003.m4s") == (b"three", "video/iso.segment")
    folder = Path(started[0].args[-1]).parent
    for name in ("../etc/passwd", "live.m3u8", "seg1.ts", "seg00009.m4s"):
        with pytest.raises(HlsUnavailable):
            await live.segment("porch", name)
    with pytest.raises(HlsUnavailable):
        await live.segment("garden", "init.mp4")  # not running
    # Nobody asks any more: it is stopped and its folder goes.
    # (`running()` empties before the folder is removed in a thread: wait for both.)
    for _ in range(40):
        await asyncio.sleep(0.1)
        if not live.running() and not folder.exists():
            break
    assert live.running() == []
    assert started[0].returncode == -9 and not folder.exists()
    await live.close()


async def test_a_stream_that_gives_nothing_is_said_and_cleaned_up(ffmpeg):
    started, behavior = ffmpeg
    behavior["dies"] = True
    live = restreams()
    with pytest.raises(HlsUnavailable, match="no picture"):
        await live.playlist("porch")
    assert live.running() == [] and not Path(started[0].args[-1]).parent.exists()
    await live.close()
    behavior.update(dies=False, write=False)
    slow = restreams(start_seconds=0.3)
    with pytest.raises(HlsUnavailable, match="timed out"):
        await slow.playlist("porch")
    assert slow.running() == [] and started[-1].returncode == -9
    await slow.close()


async def test_only_so_many_streams_at_once(ffmpeg):
    live = restreams(max_streams=2)
    await live.playlist("porch")
    await live.playlist("garden")
    with pytest.raises(HlsBusy):
        await live.playlist("drive")
    assert live.running() == ["garden", "porch"]
    await live.close()
    assert live.running() == []


async def test_hevc_is_probed_once_per_stream(ffmpeg):
    started, _ = ffmpeg
    probes: list[str] = []

    async def probe(source: str) -> str | None:
        probes.append(source)
        return "hevc"

    live = HlsRestreams(lambda stream: f"rtsp://nvr.example:8554/{stream}", codec=probe,
                        idle_seconds=60)
    await live.playlist("porch")
    await live.close()
    await live.playlist("porch")
    assert len(probes) == 1 and all("-tag:v" in p.args for p in started)
    await live.close()


async def test_without_ffmpeg_or_an_address_there_is_no_hls(ffmpeg, monkeypatch):
    with pytest.raises(HlsUnavailable, match="address"):
        await HlsRestreams(lambda stream: None, codec=no_probe).playlist("porch")
    monkeypatch.setattr(hls.shutil, "which", lambda name: None)
    assert HlsRestreams.available() is False
    with pytest.raises(HlsUnavailable, match="ffmpeg"):
        await restreams().playlist("porch")


async def test_the_limit_holds_when_streams_start_side_by_side(ffmpeg):
    started, _ = ffmpeg

    async def slow_probe(_source: str) -> str | None:
        await asyncio.sleep(0.05)
        return None

    live = HlsRestreams(lambda stream: f"rtsp://nvr.example:8554/{stream}", codec=slow_probe,
                        max_streams=2, idle_seconds=60)
    results = await asyncio.gather(*(live.playlist(n) for n in ("porch", "garden", "drive")),
                                   return_exceptions=True)
    assert sum(isinstance(r, HlsBusy) for r in results) == 1
    assert len(live.running()) == 2 and len(started) == 2
    await live.close()


async def test_a_stream_name_that_would_change_the_address_is_refused(ffmpeg):
    started, _ = ffmpeg
    live = restreams()
    for name in ("porch/../admin", "porch?x=1", "user@elsewhere", "..", "a b", ""):
        with pytest.raises(HlsUnavailable, match="not a stream name"):
            await live.playlist(name)
    assert started == [] and live.running() == []
    await live.close()
