"""Watching on the wall screen itself (media/wallwatch.py): which links are a
YouTube video, which files play as they are, who a ticket is for, and what
the house is told is playing."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from homeframe.media.wallwatch import (
    STALE_S,
    TICKET_HOURS,
    WallWatchService,
    WatchRefused,
    direct_playable,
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

    async def find_playable(self, media_type, title, year=None):
        return {"rating_key": "42", "title": title}

    def client(self):
        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        return _Client()

    async def get(self, client, path, **params):
        assert path == "/library/metadata/42"
        return {"Metadata": [self.node]}


def panel(panel_id: str = "kitchen", *, enabled: bool = True, youtube: bool = True,
          tier: str = "max"):
    return SimpleNamespace(
        id=panel_id, tier=tier,
        wall_watch=SimpleNamespace(enabled=enabled, youtube=youtube, volume=40),
    )


def service(*panels, plex=None, clock=None):
    by_id = {p.id: p for p in panels}
    directives = Directives()
    made = WallWatchService(
        panels=SimpleNamespace(get=by_id.get),
        directives=directives,
        plex=lambda: plex,
        tier_of=lambda p: p.tier,
        **({"clock": clock} if clock else {}),
    )
    return made, directives


def test_a_screen_may_only_with_the_hardware_and_its_own_switch() -> None:
    made, _ = service()
    assert made.served(panel()) == {"youtube": True, "volume": 40}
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
    }
    # Nothing of Plex's own addressing reaches the page.
    assert "/library/" not in str(answer) and "X-Plex" not in str(answer)
    assert made.ticket(ticket, "kitchen").part_key == "/library/parts/7/1/file"


SUBTITLE_STREAMS = [
    {"streamType": 1, "id": 1, "codec": "h264"},
    # A SubRip file beside the film: passed on, and Plex has it selected.
    {"streamType": 3, "id": 11, "key": "/library/streams/11", "codec": "srt",
     "displayTitle": "English (SRT External)", "languageTag": "en", "selected": True},
    # Inside the film's file (no key), and a picture subtitle: not passed on.
    {"streamType": 3, "id": 12, "codec": "srt", "displayTitle": "French"},
    {"streamType": 3, "id": 13, "key": "/library/streams/13", "codec": "pgs"},
    # An address that is not a stream's is never fetched.
    {"streamType": 3, "id": 14, "key": "/library/parts/7/1/file", "codec": "srt"},
    {"streamType": 3, "id": 15, "key": "/library/streams/15", "codec": "vtt",
     "language": "Deutsch"},
]


def test_only_subtitle_files_of_their_own_are_passed_on() -> None:
    assert subtitle_tracks({"Stream": SUBTITLE_STREAMS}) == [
        {"id": "11", "key": "/library/streams/11", "codec": "srt",
         "label": "English (SRT External)", "lang": "en", "on": True},
        {"id": "15", "key": "/library/streams/15", "codec": "vtt",
         "label": "Deutsch", "lang": "", "on": False},
    ]
    assert subtitle_tracks({}) == []


def test_subrip_becomes_webvtt_and_webvtt_is_left_alone() -> None:
    srt = (
        "\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\nHello, there\r\n\r\n"
        "2\r\n00:01:00,250 --> 00:01:01,000\r\nBye\r\n"
    )
    assert to_webvtt(srt, "srt") == (
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500\nHello, there\n\n"
        "2\n00:01:00.250 --> 00:01:01.000\nBye\n"
    )
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello\n"
    assert to_webvtt(vtt, "vtt") == vtt
    assert to_webvtt(vtt, "srt") == vtt  # a WebVTT file Plex calls SubRip


async def test_play_here_offers_the_films_subtitle_files_under_the_ticket() -> None:
    media = _media("mp4", "h264", "aac")
    media["Part"][0]["Stream"] = SUBTITLE_STREAMS
    made, _ = service(panel(), plex=FakePlex(media))
    answer = await made.play_plex("kitchen", media_type="movie", title="A Film", year=None)
    ticket = answer["ticket"]
    assert answer["subtitles"] == [
        {"id": "11", "src": f"/api/media/here/{ticket}/subtitles/11.vtt",
         "label": "English (SRT External)", "lang": "en", "on": True},
        {"id": "15", "src": f"/api/media/here/{ticket}/subtitles/15.vtt",
         "label": "Deutsch", "lang": "", "on": False},
    ]
    assert "/library/" not in str(answer)
    kept = made.ticket(ticket, "kitchen")
    assert kept.subtitle("11")["key"] == "/library/streams/11"
    assert kept.subtitle("12") is None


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
