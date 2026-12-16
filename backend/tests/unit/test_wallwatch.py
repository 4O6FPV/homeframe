"""Watching on the wall screen itself (media/wallwatch.py): which links are a
YouTube video, which files play as they are, who a ticket is for, and what
the house is told is playing."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from types import SimpleNamespace

import httpx
import pytest

from homeframe.media import subtitle_extract, wallwatch
from homeframe.media.wallwatch import (
    EXTRACTS_KEPT,
    STALE_S,
    TICKET_HOURS,
    WallWatchService,
    WatchRefused,
    audio_tracks,
    direct_playable,
    player_id,
    subtitle_tracks,
    to_webvtt,
    youtube_id,
    youtube_start,
)

VIDEO = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "link",
    [
        VIDEO,
        f"https://www.youtube.com/watch?v={VIDEO}",
        f"https://www.youtube.com/watch?v={VIDEO}&list=PL123&si=tracking",
        f"https://youtu.be/{VIDEO}?t=42",
        f"youtu.be/{VIDEO}",
        f"https://m.youtube.com/watch?v={VIDEO}",
        f"https://www.youtube.com/shorts/{VIDEO}",
        f"https://www.youtube.com/embed/{VIDEO}",
        f"https://www.youtube.com/live/{VIDEO}",
        f"https://www.youtube-nocookie.com/embed/{VIDEO}",
    ],
)
def test_a_youtube_link_gives_its_video_id_and_nothing_else(link: str) -> None:
    assert youtube_id(link) == VIDEO


@pytest.mark.parametrize(
    "link",
    [
        "",
        "https://example.com/watch?v=" + VIDEO,
        "https://youtube.com.example.com/watch?v=" + VIDEO,
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/playlist?list=PL123",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://www.youtube.com/watch?v=" + VIDEO + "\"><script>",
    ],
)
def test_anything_else_is_refused(link: str) -> None:
    assert youtube_id(link) is None


def test_a_links_start_time() -> None:
    assert youtube_start(f"https://youtu.be/{VIDEO}?t=90") == 90
    assert youtube_start(f"https://www.youtube.com/watch?v={VIDEO}&t=1m30s") == 90
    assert youtube_start(f"https://www.youtube.com/watch?v={VIDEO}&start=15") == 15
    assert youtube_start(f"https://youtu.be/{VIDEO}") == 0
    assert youtube_start(f"https://youtu.be/{VIDEO}?t=soon") == 0


def _media(container: str, video: str, audio: str) -> dict:
    return {"videoCodec": video, "audioCodec": audio,
            "Part": [{"key": "/library/parts/7/1/file", "container": container}]}


def test_what_the_browser_plays_as_it_is() -> None:
    assert direct_playable(_media("mp4", "h264", "aac"))
    assert direct_playable(_media("mkv", "h264", "aac"))
    assert direct_playable(_media("webm", "vp9", "opus"))
    # Converted by Plex: a codec or a container Chromium does not play.
    assert not direct_playable(_media("mkv", "hevc", "aac"))
    assert not direct_playable(_media("mkv", "h264", "dca"))
    assert not direct_playable(_media("mkv", "h264", "eac3"))
    assert not direct_playable(_media("avi", "mpeg4", "mp3"))
    assert not direct_playable({"videoCodec": "h264", "audioCodec": "aac", "Part": [{}]})


def _film(*codecs: str, container: str = "mkv", whole: str = "dca") -> dict:
    media = _media(container, "h264", whole)
    media["Part"][0]["Stream"] = [
        {"streamType": 2, "id": 30 + at, "codec": codec, "default": at == 1}
        for at, codec in enumerate(codecs)
    ]
    return media


def test_the_sound_is_judged_by_the_films_tracks_not_by_plexs_one_word_for_the_file() -> None:
    """#260: Plex's `audioCodec` for a film named its DTS track, and the film
    was converted although its first track was AAC, which a browser plays."""
    assert direct_playable(_film("aac", "dca", "ac3"))
    # Not the first, but the first a browser can decode: it plays that one.
    assert direct_playable(_film("dca", "aac"))
    # Nothing a browser decodes: Plex converts, whatever the one word says.
    assert not direct_playable(_film("dca", "dca", whole="aac"))
    assert not direct_playable(_film("truehd", "ac3"))
    assert direct_playable(_film("eac3", "aac", container="mp4"))


# --- the service ----------------------------------------------------------------


class Directives:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.connected = True

    def send(self, panel_id: str, directive: dict) -> int:
        self.sent.append((panel_id, directive))
        return 1 if self.connected else 0


class FakePlex:
    configured = True

    def __init__(self, media: dict, **node) -> None:
        self.node = {"ratingKey": "42", "title": "A Film", "duration": 5_400_000,
                     "thumb": "/library/metadata/42/thumb/1", "Media": [media], **node}
        self.asked = []
        self.asked_as = []
        self.listed = []
        self.deleted = []

    async def find_playable(self, media_type, title, year=None):
        return {"rating_key": "42", "title": title}

    def client(self):
        plex = self

        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def put(self, path, params=None):
                plex.asked.append(("PUT", path, dict(params or {})))
                plex.asked_as.append(None)
                return SimpleNamespace(status_code=plex.put_status)

            async def delete(self, path, headers=None):
                plex.deleted.append((path, (headers or {}).get("X-Plex-Client-Identifier")))
                gone = path.rsplit("/", 1)[-1]
                plex.listed = [k for k in plex.listed if k.rsplit("/", 1)[-1] != gone]
                return SimpleNamespace(status_code=204)

            async def get(self, path, params=None, headers=None):
                plex.asked.append(("GET", path, dict(params or {})))
                plex.asked_as.append((headers or {}).get("X-Plex-Client-Identifier"))
                if path.endswith("/decision"):
                    return SimpleNamespace(
                        status_code=plex.decision_status, json=lambda: plex.decision)
                return SimpleNamespace(status_code=200)

        return _Client()

    #: What was asked of Plex besides the title, and how a saved choice is answered.
    asked: list
    #: The client name each of those was asked under (None: the server's usual one).
    asked_as: list
    put_status = 200
    #: Plex's decision on a conversion: the tracks it will carry.
    decision: dict = {"MediaContainer": {}}  # noqa: RUF012
    decision_status = 200

    #: What Plex lists as converting (`TranscodeSession` keys), and the deletes sent.
    listed: list = []  # noqa: RUF012
    list_error: Exception | None = None
    deleted: list = []  # noqa: RUF012

    async def get(self, client, path, **params):
        if path == "/transcode/sessions":
            if self.list_error:
                raise self.list_error
            return {"TranscodeSession": [{"key": k} for k in self.listed]}
        assert path == "/library/metadata/42"
        return {"Metadata": [self.node]}


def panel(panel_id: str = "kitchen", *, enabled: bool = True, youtube: bool = True,
          tier: str = "max"):
    return SimpleNamespace(
        id=panel_id, tier=tier,
        wall_watch=SimpleNamespace(enabled=enabled, youtube=youtube, volume=40,
                                   youtube_captions=False),
    )


def service(*panels, plex=None, clock=None, extract=None):
    by_id = {p.id: p for p in panels}
    directives = Directives()
    made = WallWatchService(
        panels=SimpleNamespace(get=by_id.get),
        directives=directives,
        plex=lambda: plex,
        tier_of=lambda p: p.tier,
        **({"clock": clock} if clock else {}),
        **({"extract": extract} if extract else {}),
    )
    return made, directives


def test_a_screen_may_only_with_the_hardware_and_its_own_switch() -> None:
    made, _ = service()
    assert made.served(panel()) == {"youtube": True, "volume": 40, "youtube_captions": False}
    assert made.served(panel(enabled=False)) is None
    # The switch on a screen that is not the top tier does nothing.
    assert made.served(panel(tier="high")) is None
    assert made.served(None) is None


def test_youtube_needs_its_own_switch_and_a_real_link() -> None:
    made, directives = service(panel(), panel("hall", youtube=False), panel("pi", tier="high"))

    item = made.play_youtube("kitchen", f"https://youtu.be/{VIDEO}?t=30", by="user:admin")
    assert item == {"kind": "youtube", "video_id": VIDEO, "start_s": 30}
    assert directives.sent == [("kitchen", {"type": "watch", "action": "play", "item": item})]

    for screen, link, code in [
        ("hall", VIDEO, "youtube_off"),
        ("pi", VIDEO, "not_capable"),
        ("nowhere", VIDEO, "unknown_screen"),
        ("kitchen", "https://example.com/video", "not_youtube"),
    ]:
        with pytest.raises(WatchRefused) as refused:
            made.play_youtube(screen, link, by="user:admin")
        assert refused.value.code == code
    assert len(directives.sent) == 1


def test_a_screen_that_is_not_connected_is_said_so() -> None:
    made, directives = service(panel())
    directives.connected = False
    with pytest.raises(WatchRefused) as refused:
        made.play_youtube("kitchen", VIDEO, by="user:admin")
    assert refused.value.code == "offline"


async def test_play_here_gives_addresses_under_a_ticket_and_no_token() -> None:
    plex = FakePlex(_media("mp4", "h264", "aac"), viewOffset=1_200_000)
    made, _ = service(panel(), plex=plex)

    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)

    ticket = answer["ticket"]
    assert answer == {
        "kind": "plex",
        "ticket": ticket,
        "title": "A Film",
        "src": f"/api/media/here/{ticket}/file",
        "hls": False,
        "fallback": f"/api/media/here/{ticket}/hls/start.m3u8",
        "poster": f"/api/media/here/{ticket}/poster",
        "duration_ms": 5_400_000,
        "resume_ms": 1_200_000,
        "subtitles": [],
        "audio": [],
    }
    # Nothing of Plex's own addressing reaches the page.
    assert "/library/" not in str(answer) and "X-Plex" not in str(answer)
    assert made.ticket(ticket, "kitchen").part_key == "/library/parts/7/1/file"


SUBTITLE_STREAMS = [
    {"streamType": 1, "id": 1, "index": 0, "codec": "h264"},
    # A SubRip file beside the film, and Plex has it selected.
    {"streamType": 3, "id": 11, "key": "/library/streams/11", "codec": "srt",
     "displayTitle": "English (SRT External)", "language": "English", "languageTag": "en",
     "selected": True},
    # Inside the film's file (no key, its place among the file's streams).
    {"streamType": 3, "id": 12, "index": 3, "codec": "ass", "language": "French",
     "title": "Signs", "languageTag": "fr", "forced": True},
    # A picture subtitle: only Plex's converter can show it.
    {"streamType": 3, "id": 13, "index": 4, "codec": "pgs", "language": "English",
     "languageTag": "en"},
    # An address that is not a stream's is never fetched.
    {"streamType": 3, "id": 14, "key": "/library/parts/7/1/file", "codec": "srt"},
    # No language and no note: Plex's own line, without its bracketed format.
    {"streamType": 3, "id": 15, "key": "/library/streams/15", "codec": "vtt",
     "displayTitle": "Unknown (VTT External)"},
    # Closed captions carried in the picture, and a track with no place in the file.
    {"streamType": 3, "id": 16, "index": 5, "codec": "eia_608"},
    {"streamType": 3, "id": 17, "codec": "srt", "language": "German"},
]


def _track(ident: str, kind: str, label: str, **more) -> dict:
    return {"id": ident, "kind": kind, "key": "", "index": None, "codec": "srt", "label": label,
            "lang": "", "forced": False, "on": False, **more}


def test_a_films_subtitle_tracks_are_listed_by_how_they_reach_the_glass() -> None:
    assert subtitle_tracks({"Stream": SUBTITLE_STREAMS}) == [
        _track("11", "file", "English", key="/library/streams/11", lang="en", on=True),
        _track("12", "inside", "French · Signs", index=3, codec="ass", lang="fr", forced=True),
        # The second "English" is told apart from the first.
        _track("13", "picture", "English 2", codec="pgs", lang="en"),
        _track("15", "file", "Unknown", key="/library/streams/15", codec="vtt"),
    ]
    assert subtitle_tracks({}) == []


def test_subrip_becomes_webvtt_and_webvtt_is_left_alone() -> None:
    srt = (
        "﻿1\r\n00:00:01,000 --> 00:00:02,500\r\nHello, there\r\n\r\n"
        "2\r\n00:01:00,250 --> 00:01:01,000\r\nBye\r\n"
    )
    assert to_webvtt(srt, "srt") == (
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500\nHello, there\n\n"
        "2\n00:01:00.250 --> 00:01:01.000\nBye\n"
    )
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello\n"
    assert to_webvtt(vtt, "vtt") == vtt
    assert to_webvtt(vtt, "srt") == vtt  # a WebVTT file Plex calls SubRip


def _with_subtitles(container: str = "mp4", video: str = "h264", audio: str = "aac") -> dict:
    media = _media(container, video, audio)
    media["Part"][0]["Stream"] = SUBTITLE_STREAMS
    media["Part"][0]["id"] = 7
    return media


async def test_play_here_offers_the_films_subtitle_tracks_under_the_ticket() -> None:
    made, _ = service(panel(), plex=FakePlex(_with_subtitles()))
    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)
    ticket = answer["ticket"]
    base = f"/api/media/here/{ticket}/subtitles"
    assert answer["subtitles"] == [
        {"id": "11", "kind": "text", "src": f"{base}/11.vtt", "label": "English", "lang": "en",
         "forced": False, "on": True},
        # Inside the film's file, and not read out of it yet (`slow`).
        {"id": "12", "kind": "text", "src": f"{base}/12.vtt", "label": "French · Signs",
         "lang": "fr", "forced": True, "on": False, "slow": True},
        # A picture track has no file: it is asked for, and Plex draws it in.
        {"id": "13", "kind": "picture", "src": None, "label": "English 2", "lang": "en",
         "forced": False, "on": False},
        {"id": "15", "kind": "text", "src": f"{base}/15.vtt", "label": "Unknown", "lang": "",
         "forced": False, "on": False},
    ]
    assert "/library/" not in str(answer)
    kept = made.ticket(ticket, "kitchen")
    assert kept.subtitle("11")["key"] == "/library/streams/11"
    assert kept.subtitle("14") is None


async def test_a_picture_track_swaps_the_file_for_plexs_conversion_and_back() -> None:
    plex = FakePlex(_with_subtitles())
    made, _ = service(panel(), plex=plex)
    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)
    token = answer["ticket"]
    ticket = made.ticket(token, "kitchen")
    first_session = ticket.session
    assert made.hls_params(ticket)["subtitles"] == "none"

    # A text track: saved in Plex for the title, and the picture is left alone.
    chosen = await made.choose_subtitle(token, "kitchen", "12")
    assert chosen == {"src": f"/api/media/here/{token}/file", "hls": False,
                      "fallback": f"/api/media/here/{token}/hls/start.m3u8", "restart": False}
    assert plex.asked == [("PUT", "/library/parts/7", {"subtitleStreamID": "12", "allParts": 1})]
    assert ticket.session == first_session

    # A picture track: Plex's conversion, started anew with it burned in.
    plex.asked.clear()
    chosen = await made.choose_subtitle(token, "kitchen", "13")
    assert chosen == {"src": f"/api/media/here/{token}/hls/start.m3u8", "hls": True,
                      "fallback": None, "restart": True}
    assert plex.asked == [
        ("PUT", "/library/parts/7", {"subtitleStreamID": "13", "allParts": 1}),
        ("GET", "/video/:/transcode/universal/stop", {"session": first_session}),
    ]
    params = made.hls_params(ticket)
    assert params["subtitles"] == "burn" and params["directStream"] == 0
    assert params["session"] == ticket.session != first_session

    # Off: back to the file as it is, and Plex is told there is no choice.
    plex.asked.clear()
    chosen = await made.choose_subtitle(token, "kitchen", None)
    assert chosen["src"].endswith("/file") and chosen["restart"] is True
    assert plex.asked[0] == ("PUT", "/library/parts/7", {"subtitleStreamID": "0", "allParts": 1})
    assert made.hls_params(ticket)["subtitles"] == "none"


async def test_a_choice_is_only_of_the_tickets_tracks_and_a_picture_needs_plex_to_save_it() -> None:
    plex = FakePlex(_with_subtitles())
    made, _ = service(panel(), panel("hall"), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    for stream in ("14", "999"):
        with pytest.raises(WatchRefused) as refused:
            await made.choose_subtitle(token, "kitchen", stream)
        assert refused.value.code == "no_subtitles"
    with pytest.raises(WatchRefused) as refused:
        await made.choose_subtitle(token, "hall", "12")
    assert refused.value.code == "no_ticket"
    assert plex.asked == []

    # Plex refuses to save it: a text track shows anyway, a picture track cannot.
    plex.put_status = 403
    assert (await made.choose_subtitle(token, "kitchen", "12"))["restart"] is False
    with pytest.raises(WatchRefused) as refused:
        await made.choose_subtitle(token, "kitchen", "13")
    assert refused.value.code == "subtitles_failed"
    assert made.ticket(token, "kitchen").burn is None


async def test_a_track_inside_the_file_is_read_out_once_and_kept() -> None:
    reads: list[int] = []
    gate = asyncio.Event()

    async def extract(fetch, index, codec=""):
        reads.append(index)
        await gate.wait()
        return f"WEBVTT\n\nstream {index}\n"

    made, _ = service(panel(), plex=FakePlex(_with_subtitles()), extract=extract)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")
    track = ticket.subtitle("12")

    # Asked twice while it is read: one read, both answered.
    both = asyncio.gather(made.subtitle_inside(ticket, track), made.subtitle_inside(ticket, track))
    await asyncio.sleep(0)
    gate.set()
    assert await both == ["WEBVTT\n\nstream 3\n"] * 2
    assert reads == [3]
    # And kept: the next ask (a replay's new ticket included) reads nothing.
    again = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    kept = await made.subtitle_inside(made.ticket(again, "kitchen"), track)
    assert kept == "WEBVTT\n\nstream 3\n"
    assert reads == [3]
    assert EXTRACTS_KEPT >= 2


async def test_a_read_nobody_waits_for_is_dropped() -> None:
    started = asyncio.Event()
    dropped: list[bool] = []

    async def extract(fetch, index, codec=""):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            dropped.append(True)
            raise

    made, _ = service(panel(), plex=FakePlex(_with_subtitles()), extract=extract)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")
    waiting = asyncio.ensure_future(made.subtitle_inside(ticket, ticket.subtitle("12")))
    await started.wait()
    # The film is stopped: its ticket goes, and the read with it.
    made.report("kitchen", {"state": "idle"})
    with pytest.raises(subtitle_extract.ExtractFailed):
        await waiting
    assert dropped == [True]


# --- audio tracks ------------------------------------------------------------------

AUDIO_STREAMS = [
    {"streamType": 1, "id": 1, "index": 0, "codec": "h264"},
    # The film's first track: what a browser plays of the file as it is.
    {"streamType": 2, "id": 21, "index": 1, "codec": "aac", "channels": 2,
     "language": "English", "languageTag": "en", "default": True, "selected": True,
     "displayTitle": "English (AAC Stereo)"},
    {"streamType": 2, "id": 22, "index": 2, "codec": "ac3", "channels": 6,
     "language": "Japanese", "languageTag": "ja"},
    {"streamType": 2, "id": 23, "index": 3, "codec": "dca", "profile": "ma", "channels": 8,
     "language": "English", "title": "Commentary", "languageTag": "en"},
    # No number of its own: never listed.
    {"streamType": 2, "codec": "aac", "language": "German"},
]


def _sound(ident: str, label: str, **more) -> dict:
    return {"id": ident, "codec": "aac", "format": "AAC", "channels": 2, "label": label,
            "lang": "en", "default": False, "on": False, "direct": False, **more}


def test_a_films_audio_tracks_are_listed_with_the_one_a_browser_plays() -> None:
    assert audio_tracks({"Stream": AUDIO_STREAMS}, container="mkv") == [
        _sound("21", "English", default=True, on=True, direct=True),
        _sound("22", "Japanese", codec="ac3", format="Dolby Digital", channels=6, lang="ja"),
        _sound("23", "English · Commentary", codec="dca-ma", format="DTS-HD MA", channels=8),
    ]
    assert audio_tracks({}) == []


def _two(first: dict, second: dict) -> list[dict]:
    return [{"streamType": 2, "id": 1, "codec": "aac", **first},
            {"streamType": 2, "id": 2, "codec": "aac", **second}]


def _flags(tracks: list[dict]) -> list[tuple[bool, bool]]:
    return [(track["on"], track["direct"]) for track in tracks]


def test_which_track_a_browser_plays_and_which_plex_would() -> None:
    # Matroska: the first track, whatever the file calls its default. Plex
    # would play the default where the account has chosen nothing.
    tracks = audio_tracks({"Stream": _two({}, {"default": True})}, container="mkv")
    assert _flags(tracks) == [(False, True), (True, False)]
    # MP4: a track the file has switched off is skipped by the browser too.
    tracks = audio_tracks({"Stream": _two({}, {"default": True})}, container="mp4")
    assert _flags(tracks) == [(False, False), (True, True)]
    tracks = audio_tracks({"Stream": _two({"default": True}, {"default": True})}, container="mp4")
    assert _flags(tracks) == [(True, True), (False, False)]
    # A file that flags every track: one row at most reads "Default", the first.
    assert [track["default"] for track in tracks] == [True, False]
    # A track the browser cannot decode is skipped for the next it can.
    tracks = audio_tracks({"Stream": _two({"codec": "ac3"}, {})}, container="mkv")
    assert _flags(tracks) == [(True, False), (False, True)]
    # The account's own choice in Plex wins over the file's default.
    tracks = audio_tracks(
        {"Stream": _two({"default": True}, {"selected": True})}, container="mkv")
    assert _flags(tracks) == [(False, True), (True, False)]
    # Two the viewer could not tell apart are numbered.
    named = _two({"language": "English"}, {"language": "English"})
    assert [t["label"] for t in audio_tracks({"Stream": named})] == ["English", "English 2"]


def test_a_track_with_no_language_is_not_called_unknown() -> None:
    """Plex's "Unknown" says nothing in a picker: the file's own note stands
    in, and a track with neither is left for the picker to number."""
    streams = _two(
        {"language": "Unknown", "languageCode": "und", "displayTitle": "Unknown (AAC Stereo)"},
        {"language": "Unknown", "displayTitle": "Unknown (AAC 5.1)",
         "title": "Director's commentary"},
    )
    assert [t["label"] for t in audio_tracks({"Stream": streams})] == [
        "", "Director's commentary"]


def _with_audio(container: str = "mkv", video: str = "h264", audio: str = "aac") -> dict:
    media = _media(container, video, audio)
    media["Part"][0]["Stream"] = AUDIO_STREAMS
    media["Part"][0]["id"] = 7
    return media


async def test_another_audio_track_comes_from_plexs_conversion_and_the_files_own_goes_back(
) -> None:
    plex = FakePlex(_with_audio())
    made, _ = service(panel(), plex=plex)
    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)
    token = answer["ticket"]
    assert answer["src"].endswith("/file")
    assert answer["audio"] == [
        # `plays`: a track a browser decodes, so one a browser that lists a
        # file's tracks itself can switch to with nothing asked of Plex.
        {"id": "21", "label": "English", "lang": "en", "format": "AAC", "channels": 2,
         "default": True, "on": True, "direct": True, "plays": True},
        {"id": "22", "label": "Japanese", "lang": "ja", "format": "Dolby Digital", "channels": 6,
         "default": False, "on": False, "direct": False, "plays": False},
        {"id": "23", "label": "English · Commentary", "lang": "en", "format": "DTS-HD MA",
         "channels": 8, "default": False, "on": False, "direct": False, "plays": False},
    ]
    ticket = made.ticket(token, "kitchen")
    first_session = ticket.session

    # Another track: saved in Plex for the title, and played from its
    # conversion (the picture is copied where the browser plays it).
    chosen = await made.choose_audio(token, "kitchen", "22")
    assert chosen == {"src": f"/api/media/here/{token}/hls/start.m3u8", "hls": True,
                      "fallback": None, "restart": True}
    # No conversion ran before, so there is none to stop.
    # The subtitles the viewer has (none) are saved in the same request.
    assert plex.asked == [("PUT", "/library/parts/7", {
        "audioStreamID": "22", "subtitleStreamID": "0", "allParts": 1})]
    params = made.hls_params(ticket)
    assert params["directStream"] == 1 and params["subtitles"] == "none"
    assert params["session"] == ticket.session != first_session

    # A third: the conversion that ran is stopped, and a new one started.
    plex.asked.clear()
    second_session = ticket.session
    chosen = await made.choose_audio(token, "kitchen", "23")
    assert chosen["hls"] is True and chosen["restart"] is True
    assert plex.asked == [
        ("PUT", "/library/parts/7", {
            "audioStreamID": "23", "subtitleStreamID": "0", "allParts": 1}),
        ("GET", "/video/:/transcode/universal/stop", {"session": second_session}),
    ]
    # The stop is asked as the screen, like the conversion it ends.
    assert plex.asked_as[-2:] == [None, player_id("kitchen")]
    # The same one again changes nothing.
    assert (await made.choose_audio(token, "kitchen", "23"))["restart"] is False

    # The file's own track: the file as it is again.
    chosen = await made.choose_audio(token, "kitchen", "21")
    assert chosen == {"src": f"/api/media/here/{token}/file", "hls": False,
                      "fallback": f"/api/media/here/{token}/hls/start.m3u8", "restart": True}


async def test_an_audio_choice_is_only_of_the_tickets_tracks_and_needs_plex_to_save_it() -> None:
    plex = FakePlex(_with_audio())
    made, _ = service(panel(), panel("hall"), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    with pytest.raises(WatchRefused) as refused:
        await made.choose_audio(token, "kitchen", "999")
    assert refused.value.code == "no_audio"
    with pytest.raises(WatchRefused) as refused:
        await made.choose_audio(token, "hall", "22")
    assert refused.value.code == "no_ticket"
    assert plex.asked == []

    # Plex refuses to save it: its conversion would play the old track.
    plex.put_status = 403
    with pytest.raises(WatchRefused) as refused:
        await made.choose_audio(token, "kitchen", "22")
    assert refused.value.code == "audio_failed"
    ticket = made.ticket(token, "kitchen")
    assert ticket.heard == "21" and ticket.as_it_is()
    # The file's own track needs nothing of Plex.
    assert (await made.choose_audio(token, "kitchen", "21"))["restart"] is False


async def test_a_converted_film_plays_the_track_plex_has_selected_and_any_other_restarts_it(
) -> None:
    # No sound a browser decodes: Plex converts the whole film, with the
    # track it has selected.
    media = _with_audio(audio="dca")
    media["Part"][0]["Stream"] = [
        {**stream, "codec": "dca"} if stream["streamType"] == 2 else stream
        for stream in AUDIO_STREAMS
    ]
    plex = FakePlex(media)
    made, _ = service(panel(), plex=plex)
    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)
    token = answer["ticket"]
    assert answer["hls"] is True
    assert [(t["id"], t["on"], t["direct"]) for t in answer["audio"]] == [
        ("21", True, False), ("22", False, False), ("23", False, False)]
    # Converted whole: the browser is given none of the file's own tracks.
    assert not any(t["plays"] for t in answer["audio"])
    assert (await made.choose_audio(token, "kitchen", "21"))["restart"] is False
    chosen = await made.choose_audio(token, "kitchen", "22")
    assert chosen["hls"] is True and chosen["restart"] is True


async def test_audio_and_a_burned_in_picture_track_keep_out_of_each_others_way() -> None:
    media = _with_subtitles()
    media["Part"][0]["Stream"] = [*SUBTITLE_STREAMS, *AUDIO_STREAMS[1:3]]
    plex = FakePlex(media)
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")

    assert (await made.choose_audio(token, "kitchen", "22"))["hls"] is True
    # A text track leaves the picture alone; a picture track is burned in.
    assert (await made.choose_subtitle(token, "kitchen", "12"))["restart"] is False
    burned = await made.choose_subtitle(token, "kitchen", "13")
    assert burned["hls"] is True and burned["restart"] is True
    assert made.hls_params(ticket)["subtitles"] == "burn"
    # The file's own sound again, but the picture still has subtitles in it.
    back = await made.choose_audio(token, "kitchen", "21")
    assert back["hls"] is True and back["restart"] is True
    # Subtitles off: now it is the file as it is.
    off = await made.choose_subtitle(token, "kitchen", None)
    assert off["src"].endswith("/file") and off["restart"] is True


async def test_plexs_converter_is_asked_for_the_version_that_plays() -> None:
    # Two versions of the title: the second is the one a browser plays.
    plex = FakePlex(_media("mkv", "hevc", "dca"))
    plex.node["Media"].append(_with_audio())
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    assert made.hls_params(made.ticket(token, "kitchen"))["mediaIndex"] == 1


# --- what a real Plex server taught (#260) -------------------------------------------


def _decision(*streams: dict) -> dict:
    return {"MediaContainer": {"Metadata": [{"Media": [{"Part": [{"Stream": list(streams)}]}]}]}}


async def test_every_conversion_is_decided_first_with_the_starts_own_parameters() -> None:
    """Plex reads which tracks are chosen when it is asked for its decision,
    and a start without one reuses the last decision it made for the client
    and the title: the new audio track or picture subtitle was not in the
    stream. The decision is asked with exactly what the start is asked with,
    as the screen."""
    plex = FakePlex(_with_audio())
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")
    await made.choose_audio(token, "kitchen", "22")
    plex.asked.clear()
    plex.asked_as.clear()
    plex.decision = _decision({"streamType": 2, "id": "22", "decision": "transcode"})

    await made.prepare(ticket)

    assert plex.asked == [("GET", "/video/:/transcode/universal/decision",
                           made.hls_params(ticket))]
    assert plex.asked_as == [player_id("kitchen")]
    # Plex has no parameter that names a track: none is sent as if it had.
    assert not {"audioStreamID", "subtitleStreamID"} & set(made.hls_params(ticket))

    # A Plex that does not answer, or answers with an error, is the start's to say.
    plex.decision_status = 500
    await made.prepare(ticket)
    plex.decision_status, plex.decision = 200, {"unexpected": []}
    await made.prepare(ticket)


async def test_a_decision_that_is_not_what_the_picker_says_is_written_down(monkeypatch) -> None:
    plex = FakePlex(_with_audio())
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")
    await made.choose_audio(token, "kitchen", "22")
    seen: list[tuple[str, dict]] = []

    class Log:
        def info(self, event, **more):
            seen.append((event, more))

        warning = info

    monkeypatch.setattr(wallwatch, "log", Log())
    plex.decision = _decision({"streamType": 2, "id": "22", "decision": "transcode"})
    await made.prepare(ticket)
    assert seen == []
    # Plex would play the first track, and burn in a picture nobody chose.
    plex.decision = _decision(
        {"streamType": 2, "id": "21", "decision": "copy"},
        {"streamType": 3, "id": "13", "decision": "burn"})
    await made.prepare(ticket)
    assert seen == [("wall_watch_decision_differs", {"audio": False, "burn": False})]


async def test_the_screen_has_a_name_of_its_own_at_plex_and_never_reads_files_under_it() -> None:
    """Plex gives a client one playback: a film's file read by the client
    whose conversion is running ended that conversion within seconds (the
    subtitles being read out for it, on a real server). Each screen's
    conversions have a name of that screen's; files keep the server's."""
    assert player_id("kitchen") == player_id("kitchen") != player_id("hall")
    assert player_id("kitchen").startswith("homeframe-screen-")
    assert "kitchen" not in player_id("kitchen")
    plex = FakePlex(_with_subtitles())
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")
    assert ticket.as_player() == {"X-Plex-Client-Identifier": player_id("kitchen")}


async def test_a_text_track_leaves_a_running_conversion_alone() -> None:
    media = _with_subtitles(audio="dca")
    media["Part"][0]["Stream"] = [
        *SUBTITLE_STREAMS, {"streamType": 2, "id": 31, "codec": "dca", "language": "English"}]
    plex = FakePlex(media)
    made, _ = service(panel(), plex=plex)
    answer = await made.play_plex("kitchen", media_type="movie", title="A", year=None)
    assert answer["hls"] is True
    token = answer["ticket"]
    ticket = made.ticket(token, "kitchen")
    session, playback = ticket.session, ticket.playback

    chosen = await made.choose_subtitle(token, "kitchen", "12")

    # Saved for the next play, and nothing else: no stop, no new conversion.
    assert chosen["restart"] is False and chosen["hls"] is True
    assert plex.asked == [("PUT", "/library/parts/7", {"subtitleStreamID": "12", "allParts": 1})]
    assert (ticket.session, ticket.playback) == (session, playback)


async def test_one_playback_at_plex_however_many_conversions() -> None:
    """Plex lists what is playing by the playback's name: a new name with
    every choice left up to five lines there for one film."""
    plex = FakePlex(_with_audio())
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    ticket = made.ticket(token, "kitchen")
    playback = ticket.playback
    sessions = {ticket.session}
    for stream in ("22", "23", "21", "22"):
        await made.choose_audio(token, "kitchen", stream)
        params = made.hls_params(ticket)
        assert params["X-Plex-Session-Identifier"] == playback == ticket.playback
        sessions.add(params["session"])
    assert len(sessions) == 5 and playback not in sessions


async def test_an_audio_choice_saves_the_subtitles_the_viewer_has_with_it() -> None:
    """Plex may pick subtitles of its own for a new audio language. Told
    both in one request, it keeps what the picker shows."""
    media = _with_subtitles()
    media["Part"][0]["Stream"] = [*SUBTITLE_STREAMS, *AUDIO_STREAMS[1:3]]
    plex = FakePlex(media)
    made, _ = service(panel(), plex=plex)
    token = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    saved = lambda: [params for verb, _, params in plex.asked if verb == "PUT"][-1]  # noqa: E731

    # The one Plex had selected shows from the start, so it is what is kept.
    await made.choose_audio(token, "kitchen", "22")
    assert saved() == {"audioStreamID": "22", "subtitleStreamID": "11", "allParts": 1}
    await made.choose_subtitle(token, "kitchen", None)
    await made.choose_audio(token, "kitchen", "21")
    assert saved() == {"audioStreamID": "21", "subtitleStreamID": "0", "allParts": 1}
    await made.choose_subtitle(token, "kitchen", "13")
    await made.choose_audio(token, "kitchen", "22")
    assert saved() == {"audioStreamID": "22", "subtitleStreamID": "13", "allParts": 1}


async def test_the_next_play_ends_the_conversion_of_the_one_it_replaces() -> None:
    plex = FakePlex(_with_audio())
    made, _ = service(panel(), plex=plex)
    first = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    session = made.ticket(first, "kitchen").session
    second = (await made.play_plex("kitchen", media_type="movie", title="B", year=None))["ticket"]
    assert plex.asked == [("GET", "/video/:/transcode/universal/stop", {"session": session})]
    assert plex.asked_as == [player_id("kitchen")]

    # The last word of the playback that is over does not end the new one.
    assert made.report("kitchen", {"kind": "plex", "state": "idle"}, ticket=first) == {
        "state": "idle"}
    assert made.ticket(second, "kitchen").token == second
    # Its own last word does.
    made.report("kitchen", {"kind": "plex", "state": "idle"}, ticket=second)
    with pytest.raises(WatchRefused):
        made.ticket(second, "kitchen")


def _label(language: str, title: str, tag: str = "", **more) -> str:
    return audio_tracks({"Stream": [{
        "streamType": 2, "id": 1, "codec": "aac", "language": language, "title": title,
        "languageTag": tag, **more}]})[0]["label"]


def test_a_tracks_note_is_only_what_it_adds() -> None:
    # The language again, in English or as a code, says nothing.
    assert _label("Deutsch", "German", "de") == "Deutsch"
    assert _label("Türkçe", "tr--forced--", "tr") == "Türkçe"
    assert _label("Português", "BR--forced--", "pt") == "Português"
    assert _label("English", "ENG", "en", languageCode="eng") == "English"
    # Nor does the format, which the picker shows beside the name.
    assert _label("English", "DTS-MA 2.0", "en") == "English"
    assert _label("日本語", "DTS 5.1", "ja") == "日本語"
    assert _label("English", "Dolby Digital Plus 7.1 Atmos", "en") == "English"
    assert _label("English", "AC3 5.1 @ 640 kbps", "en") == "English"
    # What follows the language is what the note adds.
    assert _label("Español", "Spanish (Latin America)", "es") == "Español · Latin America"
    assert _label("English", "English [CC]", "en") == "English · CC"
    assert _label("English", "English - SDH", "en") == "English · SDH"
    # Anything else is the file's own word, kept whole.
    assert _label("English", "Commentary", "en") == "English · Commentary"
    assert _label("English", "Director's Commentary (DTS 5.1)", "en") == (
        "English · Director's Commentary (DTS 5.1)")
    assert _label("", "Commentary") == "Commentary"
    assert _label("Englisch", "English", "en") == "Englisch"


# --- ffmpeg itself, on a film made here (skipped where there is no ffmpeg) ------------

SRT = "1\n00:00:00,500 --> 00:00:01,500\nHello from inside the file\n"


@pytest.fixture(scope="module")
def film(tmp_path_factory) -> bytes:
    """Two seconds of test picture with a SubRip track inside, as MP4 (its
    index at the end, so reading it means seeking)."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("no ffmpeg here")
    folder = tmp_path_factory.mktemp("film")
    (folder / "en.srt").write_text(SRT)
    made = subprocess.run(  # noqa: S603 - a fixed command on files made here
        ["ffmpeg", "-nostdin", "-v", "error", "-y",  # noqa: S607
         "-f", "lavfi", "-i", "color=size=64x36:rate=5:duration=2",
         "-i", str(folder / "en.srt"), "-map", "0:v", "-map", "1:s",
         "-c:v", "mpeg4", "-c:s", "mov_text", str(folder / "film.mp4")],
        capture_output=True, timeout=60, check=False,
    )
    if made.returncode != 0:
        pytest.skip("this ffmpeg cannot make the sample")
    return (folder / "film.mp4").read_bytes()


async def test_ffmpeg_reads_a_track_out_of_a_film_behind_plexs_token(film: bytes) -> None:
    asked: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Plex-Token"] == "sample-token"
        wanted = request.headers.get("range")
        asked.append(wanted)
        if not wanted:
            return httpx.Response(200, content=film)
        first, _, last = wanted.removeprefix("bytes=").partition("-")
        end = int(last) if last else len(film) - 1
        return httpx.Response(206, content=film[int(first):end + 1], headers={
            "Content-Range": f"bytes {first}-{end}/{len(film)}", "Accept-Ranges": "bytes"})

    class Plex:
        def client(self) -> httpx.AsyncClient:
            return httpx.AsyncClient(
                base_url="http://plex.test:32400", transport=httpx.MockTransport(handler),
                headers={"X-Plex-Token": "sample-token"})

    fetch = subtitle_extract.plex_fetch(Plex(), "/library/parts/7/1/film.mp4")
    text = await subtitle_extract.from_film(fetch, 1, timeout=60)
    assert text.startswith("WEBVTT")
    assert "00:00.500 --> 00:01.500\nHello from inside the file" in text
    assert asked  # every byte came through the stand-in for Plex
    # The picture is not a subtitle track.
    with pytest.raises(subtitle_extract.ExtractFailed):
        await subtitle_extract.from_film(fetch, 0, timeout=60)


async def test_ffmpeg_reads_an_ass_track_out_with_its_styling_for_the_converter(
    tmp_path,
) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("no ffmpeg here")
    (tmp_path / "in.ass").write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResY: 720\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        # The format's own word. us-spelling: ignore
        "Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,{\\an8\\fs40}An {\\i1}italic{\\i0} sign\n"  # us-spelling: ignore  # noqa: E501
        "Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,{\\p1}m 0 0 l 9 0 9 9{\\p0}\n"  # us-spelling: ignore  # noqa: E501
    )
    made = subprocess.run(  # noqa: S603 - a fixed command on files made here
        ["ffmpeg", "-nostdin", "-v", "error", "-y",  # noqa: S607
         "-f", "lavfi", "-i", "color=size=64x36:rate=5:duration=2",
         "-i", str(tmp_path / "in.ass"), "-map", "0:v", "-map", "1:s",
         "-c:v", "mpeg4", "-c:s", "ass", str(tmp_path / "film.mkv")],
        capture_output=True, timeout=60, check=False,
    )
    if made.returncode != 0:
        pytest.skip("this ffmpeg cannot make the sample")
    film = (tmp_path / "film.mkv").read_bytes()

    async def fetch(wanted):  # noqa: ANN202 - subtitle_extract.Fetch
        async def body():  # noqa: ANN202
            yield film

        async def close() -> None:
            return None

        return 200, {"content-length": str(len(film))}, body(), close

    text = await subtitle_extract.from_film(fetch, 1, codec="ass", timeout=60)
    # Its size, its place at the top, its italics; the drawing is left out.
    assert text.startswith("WEBVTT\n\nSTYLE\n")
    assert "::cue(.s0) { color: #ffffff; font-size: 97%;" in text
    assert text.endswith(
        "\n\n00:00:00.500 --> 00:00:01.500 line:1.389%,start\n<c.s0>An <i>italic</i> sign</c>\n"
    )


async def test_an_ass_file_becomes_webvtt_with_its_placement() -> None:
    ass = (
        "[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        # The format's own word. us-spelling: ignore
        "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\an8}Up here\n"  # us-spelling: ignore
    )
    text = await subtitle_extract.from_text(ass.encode(), "ass")
    assert "00:00:01.000 --> 00:00:03.000 line:3.472%,start\n<c.s0>Up here</c>" in text
    with pytest.raises(subtitle_extract.ExtractFailed):
        await subtitle_extract.from_text(b"1\n00:00:01,000 --> 00:00:02,000\nNot ASS\n", "ass")
    with pytest.raises(subtitle_extract.ExtractFailed):
        await subtitle_extract.from_text(b"x", "pgs")


async def test_a_file_the_browser_cannot_play_is_asked_of_plex_converted() -> None:
    made, _ = service(panel(), plex=FakePlex(_media("mkv", "hevc", "eac3")))
    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)
    assert answer["hls"] is True and answer["fallback"] is None
    assert answer["src"].endswith("/hls/start.m3u8")
    params = made.hls_params(made.ticket(answer["ticket"], "kitchen"))
    assert params["path"] == "/library/metadata/42" and params["protocol"] == "hls"


async def test_an_episode_is_named_with_its_show_and_the_last_moments_do_not_resume() -> None:
    plex = FakePlex(_media("mp4", "h264", "aac"), type="episode", title="Pilot",
                    grandparentTitle="A Show", viewOffset=5_300_000)
    made, _ = service(panel(), plex=plex)
    answer = await made.play_plex("kitchen", media_type="tv", title="A Show", year=None)
    assert answer["title"] == "A Show: Pilot"
    assert answer["resume_ms"] == 0


async def test_a_ticket_is_for_its_screen_one_title_and_a_while() -> None:
    now = [0.0]
    plex = FakePlex(_media("mp4", "h264", "aac"))
    made, _ = service(panel(), panel("hall"), plex=plex, clock=lambda: now[0])
    first = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]

    with pytest.raises(WatchRefused):
        made.ticket(first, "hall")  # another screen's token does not open it
    with pytest.raises(WatchRefused):
        made.ticket("made-up", "kitchen")

    second = (await made.play_plex("kitchen", media_type="movie", title="B", year=None))["ticket"]
    with pytest.raises(WatchRefused):
        made.ticket(first, "kitchen")  # the next play ended it
    now[0] = TICKET_HOURS * 3600 + 1
    with pytest.raises(WatchRefused):
        made.ticket(second, "kitchen")


async def test_play_here_is_refused_where_the_screen_may_not() -> None:
    plex = FakePlex(_media("mp4", "h264", "aac"))
    made, _ = service(panel(enabled=False), panel("pi", tier="high"), plex=plex)
    for screen, code in [("kitchen", "off"), ("pi", "not_capable")]:
        with pytest.raises(WatchRefused) as refused:
            await made.play_plex(screen, media_type="movie", title="A", year=None)
        assert refused.value.code == code
    made, _ = service(panel(), plex=None)
    with pytest.raises(WatchRefused) as refused:
        await made.play_plex("kitchen", media_type="movie", title="A", year=None)
    assert refused.value.code == "plex_not_configured"


def test_what_a_screen_plays_is_kept_moves_on_and_goes_stale() -> None:
    now = [100.0]
    made, _ = service(panel(), clock=lambda: now[0])
    assert made.session("kitchen") is None

    made.report("kitchen", {"kind": "plex", "state": "playing", "title": "A Film",
                            "position_s": 60, "duration_s": 5400, "volume": 40})
    now[0] += 10
    playing = made.session("kitchen")
    assert playing["state"] == "playing" and playing["title"] == "A Film"
    assert playing["position_s"] == 70  # where it is by now
    assert made.sessions() == {"kitchen": playing}

    made.report("kitchen", {"kind": "plex", "state": "paused", "position_s": 75,
                            "duration_s": 5400})
    now[0] += 10
    assert made.session("kitchen")["position_s"] == 75  # paused: it stays

    now[0] += STALE_S + 1
    assert made.session("kitchen") is None  # a page that went quiet is not playing


def test_idle_forgets_the_session() -> None:
    made, _ = service(panel())
    made.report("kitchen", {"kind": "youtube", "state": "playing", "title": "x"})
    assert made.report("kitchen", {"state": "idle"}) == {"state": "idle"}
    assert made.session("kitchen") is None


def test_commands_reach_the_page_as_a_watch_directive() -> None:
    made, directives = service(panel())
    assert made.command("kitchen", "pause") is True
    made.command("kitchen", "seek", 9e9)
    made.command("kitchen", "volume", 250)
    made.command("kitchen", "mute", True)
    assert [d for _, d in directives.sent] == [
        {"type": "watch", "action": "pause"},
        {"type": "watch", "action": "seek", "value": 172_800},
        {"type": "watch", "action": "volume", "value": 100},
        {"type": "watch", "action": "mute", "value": True},
    ]
    with pytest.raises(WatchRefused):
        made.command("kitchen", "navigate", "https://example.com")


def test_switching_it_off_tells_the_page_and_forgets_what_played() -> None:
    made, directives = service(panel())
    made.report("kitchen", {"kind": "youtube", "state": "playing", "title": "x"})
    made.settings_changed(panel(enabled=False))
    assert directives.sent == [
        ("kitchen", {"type": "watch", "action": "settings", "settings": None})
    ]
    assert made.session("kitchen") is None


def test_play_here_is_held_to_the_screens_profile_like_watch_on_tv() -> None:
    """A Kid screen outside its TV hours, or a profile with no media, is
    refused before the route runs (permissions/http.py)."""
    from homeframe.permissions.http import categories

    assert categories("POST", "/api/media/here/play") == categories("POST", "/api/media/watch")
    assert "media" in categories("POST", "/api/media/here/play")
    # Saying what plays, and fetching the film, are not new acts to permit.
    assert categories("POST", "/api/media/here/state") == []
    assert categories("GET", "/api/media/here/abc/file") == []


# --- a conversion Plex keeps after a stop ------------------------------------


@pytest.fixture(autouse=True)
def _no_reaping_unless_asked(monkeypatch) -> None:
    monkeypatch.setattr(wallwatch, "REAP_GRACE_S", 3600.0)


async def _stopped(plex, monkeypatch):
    """A film's conversion ended by the next play; the background look has run."""
    monkeypatch.setattr(wallwatch, "REAP_GRACE_S", 0.0)
    made, _ = service(panel(), plex=plex)
    first = (await made.play_plex("kitchen", media_type="movie", title="A", year=None))["ticket"]
    session = made.ticket(first, "kitchen").session
    plex.listed = [f"/transcode/sessions/{session}", "someone-elses-session"]
    await made.play_plex("kitchen", media_type="movie", title="B", year=None)
    await asyncio.gather(*made._reaping)
    return session


async def test_a_conversion_still_listed_after_a_stop_is_ended_alone(monkeypatch) -> None:
    plex = FakePlex(_with_audio())
    session = await _stopped(plex, monkeypatch)
    assert plex.deleted == [(f"/transcode/sessions/{session}", player_id("kitchen"))]


async def test_nothing_listed_means_nothing_is_deleted(monkeypatch) -> None:
    plex = FakePlex(_with_audio())
    monkeypatch.setattr(wallwatch, "REAP_GRACE_S", 0.0)
    made, _ = service(panel(), plex=plex)
    await made.play_plex("kitchen", media_type="movie", title="A", year=None)
    await made.play_plex("kitchen", media_type="movie", title="B", year=None)
    await asyncio.gather(*made._reaping)
    assert plex.deleted == []


async def test_another_clients_conversion_is_left_alone(monkeypatch) -> None:
    plex = FakePlex(_with_audio())
    monkeypatch.setattr(wallwatch, "REAP_GRACE_S", 0.0)
    made, _ = service(panel(), plex=plex)
    await made.play_plex("kitchen", media_type="movie", title="A", year=None)
    plex.listed = ["/transcode/sessions/not-ours", "also-not-ours"]
    await made.play_plex("kitchen", media_type="movie", title="B", year=None)
    await asyncio.gather(*made._reaping)
    assert plex.deleted == []


async def test_a_plex_error_in_the_look_is_swallowed_and_written_down(monkeypatch) -> None:
    plex = FakePlex(_with_audio())
    plex.list_error = RuntimeError("down")
    seen = []
    monkeypatch.setattr(wallwatch.log, "info", lambda event, **kw: seen.append(event))
    await _stopped(plex, monkeypatch)
    assert plex.deleted == []
    assert "wall_watch_reap_failed" in seen
