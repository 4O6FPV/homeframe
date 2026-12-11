"""Subtitles out of a large film without the wait (#242, media/wallwatch.py).

Pinned:

- a page that says where the film is gets the part of the track around that
  moment at once, while the whole track is read in the background;
- the whole track, once read, is what every later ask gets, and the page can
  ask whether it is there yet;
- it is kept on disk: a server started again reads nothing;
- a part that cannot be had waits for the whole track, as before parts;
- a whole read that failed is not started again for every part;
- ffmpeg reads the part only, and its cues carry the film's times.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from homeframe.media import subtitle_extract
from homeframe.media.subtitle_cache import SubtitleCache
from homeframe.media.wallwatch import WINDOW_LEAD_S, WINDOW_S, WallWatchService
from tests.unit.test_wallwatch import Directives, FakePlex, _with_subtitles, panel

WHOLE = "WEBVTT\n\n00:01.000 --> 00:02.000\nthe whole track\n"


def service(extract, shelf: SubtitleCache | None = None) -> WallWatchService:
    screen = panel()
    return WallWatchService(
        panels=SimpleNamespace(get={screen.id: screen}.get),
        directives=Directives(),
        plex=lambda: FakePlex(_with_subtitles()),
        tier_of=lambda p: p.tier,
        extract=extract,
        shelf=shelf,
    )


class Reads:
    """ffmpeg's stand-in: a part answers at once, the whole when let."""

    def __init__(self, *, part_fails: bool = False, whole_fails: bool = False) -> None:
        self.asked: list[tuple] = []
        self.gate = asyncio.Event()
        self.part_fails = part_fails
        self.whole_fails = whole_fails

    async def __call__(self, fetch, index, codec="", start=None, length=None, timeout=None):
        self.asked.append((index, start, length))
        if start is not None:
            if self.part_fails:
                raise subtitle_extract.ExtractFailed("too_slow")
            return f"WEBVTT\n\npart from {start:g}\n"
        await self.gate.wait()
        if self.whole_fails:
            raise subtitle_extract.ExtractFailed("unreadable")
        return WHOLE


async def play(made: WallWatchService):
    answer = await made.play_plex("kitchen", media_type="movie", title="A", year=None)
    ticket = made.ticket(answer["ticket"], "kitchen")
    return answer, ticket, ticket.subtitle("12")


async def test_a_part_comes_at_once_while_the_whole_is_read_behind_it() -> None:
    reads = Reads()
    made = service(reads)
    answer, ticket, track = await play(made)
    # The page is told which tracks are still to be read out of the film.
    assert [t.get("slow", False) for t in answer["subtitles"]] == [False, True, False, False]

    text, whole = await made.subtitle_window(ticket, track, 1200.0)
    assert (text, whole) == (f"WEBVTT\n\npart from {1200 - WINDOW_LEAD_S:g}\n", False)
    await asyncio.sleep(0)
    # Two reads: the whole track (no part named) and the part around 20:00.
    assert sorted(reads.asked, key=str) == sorted(
        [(3, None, None), (3, 1200.0 - WINDOW_LEAD_S, WINDOW_S)], key=str)
    assert made.subtitle_state(ticket, track) == {"ready": False, "reading": True}

    # The film is sought elsewhere: another part, and no second whole read.
    assert (await made.subtitle_window(ticket, track, 5.0))[0] == "WEBVTT\n\npart from 0\n"
    assert [asked for asked in reads.asked if asked[1] is None] == [(3, None, None)]

    reads.gate.set()
    for _ in range(5):
        await asyncio.sleep(0)
    assert made.subtitle_state(ticket, track) == {"ready": True, "reading": False}
    # From now on every ask is the whole track, and nothing more is read.
    before = len(reads.asked)
    assert await made.subtitle_window(ticket, track, 1200.0) == (WHOLE, True)
    assert await made.subtitle_inside(ticket, track) == WHOLE
    assert len(reads.asked) == before
    # A replay is told the track is there.
    again, _, _ = await play(made)
    assert not any(t.get("slow") for t in again["subtitles"])


async def test_the_track_is_kept_on_disk_so_a_restarted_server_reads_nothing(tmp_path) -> None:
    reads = Reads()
    reads.gate.set()
    made = service(reads, SubtitleCache(tmp_path / "subtitles"))
    _, ticket, track = await play(made)
    assert await made.subtitle_inside(ticket, track) == WHOLE
    assert len(list((tmp_path / "subtitles").glob("*.vtt"))) == 1

    later = Reads()
    restarted = service(later, SubtitleCache(tmp_path / "subtitles"))
    answer, ticket, track = await play(restarted)
    assert not any(t.get("slow") for t in answer["subtitles"])
    assert restarted.subtitle_state(ticket, track) == {"ready": True, "reading": False}
    assert await restarted.subtitle_window(ticket, track, 600.0) == (WHOLE, True)
    assert later.asked == []
    # Another file of the same film (Plex's address of it changed) is read anew.
    ticket.part_key = "/library/parts/7/999/file.mkv"
    assert restarted.subtitle_state(ticket, track)["ready"] is False


async def test_a_part_that_cannot_be_had_waits_for_the_whole_track() -> None:
    reads = Reads(part_fails=True)
    made = service(reads)
    _, ticket, track = await play(made)
    waiting = asyncio.ensure_future(made.subtitle_window(ticket, track, 300.0))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not waiting.done()
    reads.gate.set()
    assert await waiting == (WHOLE, True)


async def test_a_whole_read_that_failed_is_not_started_again_for_every_part() -> None:
    reads = Reads(whole_fails=True)
    reads.gate.set()
    made = service(reads)
    _, ticket, track = await play(made)
    assert (await made.subtitle_window(ticket, track, 300.0))[1] is False
    for _ in range(5):
        await asyncio.sleep(0)
    # Failed: neither ready nor reading, and the page goes on with parts.
    assert made.subtitle_state(ticket, track) == {"ready": False, "reading": False}
    assert (await made.subtitle_window(ticket, track, 900.0))[1] is False
    for _ in range(5):
        await asyncio.sleep(0)
    assert [asked for asked in reads.asked if asked[1] is None] == [(3, None, None)]


async def test_a_stopped_film_drops_the_read_behind_its_part() -> None:
    reads = Reads()
    made = service(reads)
    _, ticket, track = await play(made)
    await made.subtitle_window(ticket, track, 60.0)
    await asyncio.sleep(0)
    made.report("kitchen", {"state": "idle"})
    for _ in range(5):
        await asyncio.sleep(0)
    assert made._extracting == {}  # noqa: SLF001 - nothing is left reading


def test_the_kept_copies_are_whole_webvtt_and_the_oldest_go(tmp_path) -> None:
    shelf = SubtitleCache(tmp_path, keep=2)
    assert shelf.get(("a", "1", "srt")) is None and not shelf.has(("a", "1", "srt"))
    for age, name in enumerate(("a", "b")):
        shelf.put((name, "1", "srt"), f"WEBVTT\n\n{name}\n")
        made = next(p for p in tmp_path.glob("*.vtt") if p.read_text().endswith(f"{name}\n"))
        os.utime(made, (1000 + age, 1000 + age))
    assert shelf.has(("a", "1", "srt")) and shelf.has(("b", "1", "srt"))
    # A third: the one used longest ago goes.
    shelf.put(("c", "1", "srt"), "WEBVTT\n\nc\n")
    assert shelf.get(("a", "1", "srt")) is None
    assert shelf.get(("b", "1", "srt")) == "WEBVTT\n\nb\n"
    assert shelf.get(("c", "1", "srt")) == "WEBVTT\n\nc\n"
    assert len(list(tmp_path.glob("*.vtt"))) == 2
    assert not list(tmp_path.glob("*.part"))
    # The track's number and format are part of the name; a spoiled copy is no copy.
    assert shelf.get(("c", "2", "srt")) is None and shelf.get(("c", "1", "ass")) is None
    for copy in tmp_path.glob("*.vtt"):
        copy.write_text("not subtitles")
    assert shelf.get(("b", "1", "srt")) is None and shelf.get(("c", "1", "srt")) is None
    # No folder: nothing is kept, and nothing fails.
    nowhere = SubtitleCache(None)
    nowhere.put(("a", "1", "srt"), WHOLE)
    assert nowhere.get(("a", "1", "srt")) is None and not nowhere.has(("a", "1", "srt"))


async def test_ffmpeg_reads_only_the_part_asked_for_with_the_films_times(tmp_path) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("no ffmpeg here")
    def clock(at: int) -> str:
        return f"00:{at // 60:02d}:{at % 60:02d},000"

    lines = "".join(
        f"{n + 1}\n{clock(at)} --> {clock(at + 1)}\ncue at {at}\n\n"
        for n, at in enumerate(range(2, 118, 4))
    )
    (tmp_path / "en.srt").write_text(lines)
    made = subprocess.run(  # noqa: S603 - a fixed command on files made here
        ["ffmpeg", "-nostdin", "-v", "error", "-y",  # noqa: S607
         "-f", "lavfi", "-i", "color=size=64x36:rate=5:duration=120",
         "-i", str(tmp_path / "en.srt"), "-map", "0:v", "-map", "1:s",
         "-c:v", "mpeg4", "-g", "10", "-c:s", "srt", str(tmp_path / "film.mkv")],
        capture_output=True, timeout=120, check=False,
    )
    if made.returncode != 0:
        pytest.skip("this ffmpeg cannot make the sample")
    film = (tmp_path / "film.mkv").read_bytes()

    async def fetch(wanted):  # noqa: ANN202 - subtitle_extract.Fetch
        first, last = 0, len(film) - 1
        if wanted:
            head, _, tail = wanted.removeprefix("bytes=").partition("-")
            first, last = int(head), int(tail) if tail else last

        async def body():
            yield film[first:last + 1]

        async def close() -> None:
            return None

        headers = {"content-length": str(last - first + 1), "accept-ranges": "bytes"}
        if wanted:
            headers["content-range"] = f"bytes {first}-{last}/{len(film)}"
        return (206 if wanted else 200), headers, body(), close

    text = await subtitle_extract.from_film(fetch, 1, codec="srt", start=60.0, length=20.0,
                                            timeout=60)
    said = [line for line in text.split("\n") if line.startswith("cue at ")]
    # The part and nothing after it (ffmpeg 6.1 read on to the end when the
    # length was said before the input), each cue at its own time in the film.
    assert said and all(58 <= int(line.removeprefix("cue at ")) <= 84 for line in said), said
    assert "cue at 62" in said and "cue at 114" not in said
    # 61 s is between two lines, and 58 s would be in the middle of one: either
    # way a cue keeps the film's time.
    assert "01:02.000 --> 01:03.000\ncue at 62" in text
    assert "01:18.000 --> 01:19.000\ncue at 78" in text
    whole = await subtitle_extract.from_film(fetch, 1, codec="srt", timeout=60)
    assert whole.count("-->") == 29
