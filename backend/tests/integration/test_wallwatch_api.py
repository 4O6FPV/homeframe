"""Watching on the wall screen itself, over the routes (api/wallwatch.py): the
screen's settings, who may ask for what, and Plex relayed with the token
added by the server and seen by nobody else."""

from __future__ import annotations

import httpx
import pytest

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from homeframe.media import subtitle_extract
from tests.conftest import AdminClient, without_session

CSRF = "test-csrf-value"
PLEX_TOKEN = "plex-secret-token"
VIDEO = "dQw4w9WgXcQ"


def as_panel(raw, token: str) -> dict:
    raw.cookies.set(CSRF_COOKIE_NAME, CSRF)
    return {"X-Panel-Token": token, CSRF_HEADER_NAME: CSRF}


def screen(admin: AdminClient, panel_id: str, **fields) -> str:
    made = admin.post("/api/panels", json={"id": panel_id, "name": panel_id.title(), **fields})
    assert made.status_code == 201, made.text
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def patch(admin: AdminClient, panel_id: str, **fields) -> dict:
    answer = admin.patch(f"/api/panels/{panel_id}", json=fields)
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.fixture
def plex(admin_client: AdminClient):
    """A Plex that answers one film, and writes down every request it got."""
    seen: list[httpx.Request] = []
    film = bytes(range(256)) * 4

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("X-Plex-Token") != PLEX_TOKEN:
            return httpx.Response(401)
        path = request.url.path
        if path == "/search":
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [
                {"type": "movie", "title": "A Film", "ratingKey": "42", "year": 2020}]}})
        if path == "/library/metadata/42":
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [{
                "ratingKey": "42", "title": "A Film", "type": "movie", "duration": 5_400_000,
                "viewOffset": 600_000,
                "Media": [{"videoCodec": "h264", "audioCodec": "aac", "container": "mp4",
                           "Part": [{"key": "/library/parts/7/1/file.mp4",
                                     "container": "mp4", "id": 7,
                                     "Stream": [
                                         {"streamType": 2, "id": 21, "codec": "aac",
                                          "index": 1, "channels": 2, "default": True,
                                          "language": "English", "languageTag": "en"},
                                         {"streamType": 2, "id": 22, "codec": "ac3",
                                          "index": 4, "channels": 6,
                                          "language": "French", "languageTag": "fr"},
                                         {"streamType": 3, "id": 11, "codec": "srt",
                                          "key": "/library/streams/11",
                                          "displayTitle": "English", "languageTag": "en"},
                                         {"streamType": 3, "id": 12, "codec": "srt",
                                          "index": 2, "language": "French",
                                          "languageTag": "fr"},
                                         {"streamType": 3, "id": 13, "codec": "pgs",
                                          "index": 3, "language": "German",
                                          "languageTag": "de"},
                                         {"streamType": 3, "id": 14, "codec": "srt",
                                          "displayTitle": "No place in the file"}]}]}]}]}})
        if path == "/library/parts/7" and request.method == "PUT":
            return httpx.Response(200)
        if path == "/library/streams/11":
            return httpx.Response(
                200, content=b"1\r\n00:00:01,000 --> 00:00:02,000\r\nCaf\xe9\r\n",
                headers={"Set-Cookie": "plex=1"})
        if path == "/library/parts/7/1/file.mp4":
            wanted = request.headers.get("range")
            if wanted:
                start, end = (int(n) for n in wanted.removeprefix("bytes=").split("-"))
                return httpx.Response(
                    206, content=film[start:end + 1],
                    headers={"Content-Type": "video/mp4",
                             "Content-Range": f"bytes {start}-{end}/{len(film)}",
                             "Set-Cookie": "plex=1", "X-Plex-Protocol": "1.0"})
            return httpx.Response(200, content=film, headers={"Content-Type": "video/mp4"})
        if path == "/video/:/transcode/universal/decision":
            return httpx.Response(200, json={"MediaContainer": {"Metadata": [{"Media": [{
                "Part": [{"Stream": [{"streamType": 2, "id": "22", "decision": "transcode"}]}],
            }]}]}})
        if path == "/video/:/transcode/universal/start.m3u8":
            return httpx.Response(200, text="#EXTM3U\nsession/abc/base/index.m3u8\n",
                                  headers={"Content-Type": "application/vnd.apple.mpegurl"})
        if path == "/video/:/transcode/universal/session/abc/base/index.m3u8":
            return httpx.Response(200, text="#EXTM3U\n00000.ts\n")
        if path in ("/:/timeline", "/:/scrobble", "/video/:/transcode/universal/stop"):
            return httpx.Response(200, json={"MediaContainer": {}})
        return httpx.Response(404)

    library = admin_client.raw.app.state.ctx.seasons.library
    library._base_url = lambda: "http://plex.test:32400"  # noqa: SLF001
    library._token = lambda: PLEX_TOKEN  # noqa: SLF001
    library._transport = httpx.MockTransport(handler)  # noqa: SLF001
    return seen


@pytest.fixture
def kitchen(admin_client: AdminClient) -> str:
    """A screen pinned to the top tier with Watch on this screen switched on."""
    token = screen(admin_client, "kitchen", performance_tier="max")
    patch(admin_client, "kitchen", wall_watch={"enabled": True, "youtube": True, "volume": 35})
    return token


# --- the setting ------------------------------------------------------------------


def test_it_is_off_until_switched_on_and_says_why_a_screen_cannot(
    admin_client: AdminClient,
) -> None:
    screen(admin_client, "hall")
    seen = admin_client.get("/api/panels/hall").json()
    assert seen["wall_watch"] == {"enabled": False, "youtube": False, "volume": 40,
                                  "youtube_captions": False}
    assert seen["watch_capable"] is False
    assert seen["watch_why_not"] == "not-measured"

    screen(admin_client, "kitchen", performance_tier="max")
    seen = admin_client.get("/api/panels/kitchen").json()
    assert seen["watch_capable"] is True and seen["watch_why_not"] is None
    assert seen["wall_watch"]["enabled"] is False  # capable is not on

    saved = patch(admin_client, "kitchen", wall_watch={"enabled": True, "volume": 55})
    assert saved["wall_watch"] == {"enabled": True, "youtube": False, "volume": 55,
                                   "youtube_captions": False}


def test_the_admin_is_told_when_the_screen_has_a_speaker_level_of_its_own(
    admin_client: AdminClient,
) -> None:
    """Video plays at the speaker's level there, so "Starting volume" is not used."""
    token = screen(admin_client, "kitchen", performance_tier="max")
    assert admin_client.get("/api/panels/kitchen").json()["watch_own_volume"] is False
    speaker = {"id": "alsa_output.usb-Acme", "name": "Acme", "bus": "usb"}
    with without_session(admin_client) as anon:
        said = anon.post(
            "/api/agent/report", headers={"X-Panel-Token": token},
            json={"screen_state": "on", "agent_version": "0.7.6", "av": {
                "audio": {"ok": True, "inputs": [], "outputs": [speaker]}, "cameras": [],
                "picked": {"speaker": speaker["id"]}, "levels": {"speaker": 60}}})
    assert said.status_code == 200, said.text
    assert admin_client.get("/api/panels/kitchen").json()["watch_own_volume"] is True
    # A speaker whose level nobody knows yet is not one a video can follow.
    hall = screen(admin_client, "hall", performance_tier="max")
    with without_session(admin_client) as anon:
        anon.post(
            "/api/agent/report", headers={"X-Panel-Token": hall},
            json={"screen_state": "on", "agent_version": "0.7.6", "av": {
                "audio": {"ok": True, "inputs": [], "outputs": [speaker]}, "cameras": [],
                "picked": {"speaker": speaker["id"]}}})
    assert admin_client.get("/api/panels/hall").json()["watch_own_volume"] is False


def test_home_assistant_sees_a_media_player_only_where_a_screen_may(
    admin_client: AdminClient, kitchen: str
) -> None:
    screen(admin_client, "hall")
    ctx = admin_client.raw.app.state.ctx
    from homeframe.automation.targets import screens_listing

    listed = {s["id"]: s for s in screens_listing(ctx)["screens"]}
    assert listed["kitchen"]["watch"] == {"youtube": True, "volume": 35,
                                         "youtube_captions": False, "playing": None}
    assert listed["hall"]["watch"] is None


# --- sending a video to a screen ------------------------------------------------------


def test_the_admin_sends_a_youtube_link_only_where_it_may_play(
    admin_client: AdminClient, kitchen: str
) -> None:
    screen(admin_client, "hall")
    ctx = admin_client.raw.app.state.ctx
    got: list[dict] = []
    ctx.directives.subscribe("kitchen", got.append)

    sent = admin_client.post("/api/panels/kitchen/watch",
                             json={"url": f"https://youtu.be/{VIDEO}?t=5"})
    assert sent.status_code == 200, sent.text
    assert got == [{"type": "watch", "action": "play",
                    "item": {"kind": "youtube", "video_id": VIDEO, "start_s": 5}}]

    refused = admin_client.post("/api/panels/hall/watch", json={"url": VIDEO})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "not_capable"
    refused = admin_client.post("/api/panels/kitchen/watch",
                                json={"url": "https://example.com/v"})
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "not_youtube"

    patch(admin_client, "kitchen", wall_watch={"enabled": True, "youtube": False})
    refused = admin_client.post("/api/panels/kitchen/watch", json={"url": VIDEO})
    assert refused.json()["detail"]["code"] == "youtube_off"
    # Switching it changed the page's settings at once.
    assert got[-1] == {"type": "watch", "action": "settings",
                       "settings": {"youtube": False, "volume": 40,
                                    "youtube_captions": False}}
    # So did a tier chosen for the screen: lower, it may not watch any more;
    # back to the top one, it may again. (Seen on the first real mini PC: the page
    # learned it only at its next reload.)
    patch(admin_client, "kitchen", performance_tier="standard")
    assert got[-1] == {"type": "watch", "action": "settings", "settings": None}
    patch(admin_client, "kitchen", performance_tier="max")
    assert got[-1] == {"type": "watch", "action": "settings",
                       "settings": {"youtube": False, "volume": 40,
                                    "youtube_captions": False}}


def test_commands_from_the_admin_reach_the_page(admin_client: AdminClient, kitchen: str) -> None:
    ctx = admin_client.raw.app.state.ctx
    got: list[dict] = []
    ctx.directives.subscribe("kitchen", got.append)
    answer = admin_client.post("/api/panels/kitchen/watch/command",
                               json={"action": "volume", "value": 20})
    assert answer.json() == {"ok": True}
    assert got == [{"type": "watch", "action": "volume", "value": 20}]
    # A seek is to a place in the film, in seconds, however it is played.
    admin_client.post("/api/panels/kitchen/watch/command", json={"action": "seek", "value": 3000})
    assert got[-1] == {"type": "watch", "action": "seek", "value": 3000.0}


# --- Plex, played here ---------------------------------------------------------------


def test_a_subtitle_file_is_served_as_webvtt_only_from_the_tickets_list(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    hall = screen(admin_client, "hall", performance_tier="max")
    patch(admin_client, "hall", wall_watch={"enabled": True})
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
        base = f"/api/media/here/{play['ticket']}"
        assert play["subtitles"] == [
            {"id": "11", "kind": "text", "src": f"{base}/subtitles/11.vtt", "label": "English",
             "lang": "en", "forced": False, "on": False},
            # Inside the film's file, and not read out of it yet.
            {"id": "12", "kind": "text", "src": f"{base}/subtitles/12.vtt", "label": "French",
             "lang": "fr", "forced": False, "on": False, "slow": True},
            {"id": "13", "kind": "picture", "src": None, "label": "German", "lang": "de",
             "forced": False, "on": False}]

        got = raw.get(play["subtitles"][0]["src"], headers=me)
        assert got.status_code == 200
        assert got.headers["content-type"].startswith("text/vtt")
        # SubRip in an old code page, as WebVTT; Plex's cookie stays behind.
        assert got.text == "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\nCaf\u00e9\n"
        assert "set-cookie" not in got.headers
        assert PLEX_TOKEN not in got.text

        # A stream the ticket did not list (no place in the file, or made up) is not
        # fetched, and a picture track has no file to give.
        before = len(plex)
        for stream in ("13", "14", "999"):
            assert raw.get(f"{base}/subtitles/{stream}.vtt", headers=me).status_code == 404
        assert len(plex) == before
        # Another screen has no use for this one's ticket.
        assert raw.get(f"{base}/subtitles/11.vtt", headers=as_panel(raw, hall)).status_code == 404


def test_a_page_that_says_where_the_film_is_gets_that_part_at_once(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    read: list[tuple] = []

    async def extract(fetch, index, codec="", start=None, length=None, timeout=None):
        read.append((index, start, length))
        if start is None:
            return "WEBVTT\n\n00:01.000 --> 00:02.000\nthe whole track\n"
        return "WEBVTT\n\n20:01.000 --> 20:02.000\na part\n"

    watch = admin_client.raw.app.state.ctx.wall_watch
    watch._extract = extract  # noqa: SLF001 - ffmpeg itself is the unit tests'
    hall = screen(admin_client, "hall", performance_tier="max")
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
        base = f"/api/media/here/{play['ticket']}/subtitles"
        got = raw.get(f"{base}/12.vtt", params={"at": 1200.5}, headers=me)
        assert got.status_code == 200 and got.headers["content-type"].startswith("text/vtt")
        assert got.text.endswith("a part\n")
        assert got.headers["x-homeframe-subtitles"] == "part"
        assert got.headers["cache-control"] == "private, no-store"
        # The part around that moment was read, and the whole track behind it.
        assert (2, 1185.5, 180.0) in read
        # A track that is a file of its own needs no reading; a picture track has no state.
        assert raw.get(f"{base}/11/state", headers=me).json() == {"ready": True, "reading": False}
        assert raw.get(f"{base}/13/state", headers=me).status_code == 404
        assert raw.get(f"{base}/999/state", headers=me).status_code == 404
        assert raw.get(f"{base}/12/state", headers=as_panel(raw, hall)).status_code == 404
        # A place that is no place in a film is refused before anything is read.
        assert raw.get(f"{base}/12.vtt", params={"at": -1}, headers=me).status_code == 422
        assert raw.get(f"{base}/12.vtt", params={"at": "soon"}, headers=me).status_code == 422


def test_a_track_inside_the_file_is_read_out_by_the_server(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    read: list[int] = []

    async def extract(fetch, index, codec=""):
        read.append(index)
        if index != 2:
            raise subtitle_extract.ExtractFailed("unreadable")
        return "WEBVTT\n\n00:01.000 --> 00:02.000\nBonjour\n"

    watch = admin_client.raw.app.state.ctx.wall_watch
    watch._extract = extract  # noqa: SLF001 - ffmpeg itself is tests/unit/test_wallwatch.py's
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
        got = raw.get(play["subtitles"][1]["src"], headers=me)
        assert got.status_code == 200 and got.headers["content-type"].startswith("text/vtt")
        assert got.text.endswith("Bonjour\n")
        assert got.headers["cache-control"] == "private, no-store"
        assert read == [2]

        # Read once: the page is told it is there, and asking with a place in
        # the film gets the whole track, not a part of it.
        state = raw.get(f"/api/media/here/{play['ticket']}/subtitles/12/state", headers=me)
        assert state.json() == {"ready": True, "reading": False}
        again = raw.get(play["subtitles"][1]["src"], params={"at": 1200}, headers=me)
        assert again.text.endswith("Bonjour\n")
        assert again.headers["x-homeframe-subtitles"] == "whole"
        assert read == [2]

        # A read that fails is said plainly, with nothing of ffmpeg's or Plex's in it.
        ticket = watch.ticket(play["ticket"], "kitchen")
        ticket.subtitle("12")["index"] = 9
        ticket.subtitles[1]["id"] = "112"
        failed = raw.get(play["subtitles"][1]["src"].replace("12.vtt", "112.vtt"), headers=me)
        assert failed.status_code == 502
        assert failed.json()["detail"]["code"] == "subtitles_failed"


def test_choosing_a_picture_track_asks_plex_to_burn_it_in(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    hall = screen(admin_client, "hall", performance_tier="max")
    patch(admin_client, "hall", wall_watch={"enabled": True})
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
        base = f"/api/media/here/{play['ticket']}"

        chosen = raw.post(f"{base}/subtitles", headers=me, json={"id": "13"})
        assert chosen.status_code == 200, chosen.text
        assert chosen.json() == {"src": f"{base}/hls/start.m3u8", "hls": True, "fallback": None,
                                 "restart": True}
        assert PLEX_TOKEN not in chosen.text
        saved = next(r for r in plex if r.method == "PUT")
        assert saved.url.path == "/library/parts/7"
        assert saved.url.params["subtitleStreamID"] == "13"
        # The file is no longer what plays; the conversion carries the subtitles.
        assert raw.get(f"{base}/file", headers=me).status_code == 200  # still the ticket's file
        assert raw.get(f"{base}/hls/start.m3u8", headers=me).status_code == 200
        started = [r for r in plex if r.url.path.endswith("start.m3u8")][-1]
        assert started.url.params["subtitles"] == "burn"
        assert started.url.params["directStream"] == "0"

        # Off: the file again, and Plex told there is no choice.
        off = raw.post(f"{base}/subtitles", headers=me, json={"id": None}).json()
        assert off["src"] == f"{base}/file" and off["restart"] is True
        assert [r.url.params["subtitleStreamID"] for r in plex if r.method == "PUT"] == ["13", "0"]

        # Only the ticket's own tracks, only its own screen, and only a number.
        assert raw.post(f"{base}/subtitles", headers=me, json={"id": "999"}).status_code == 404
        assert raw.post(f"{base}/subtitles", headers=me, json={"id": "../1"}).status_code == 422
        other = as_panel(raw, hall)
        assert raw.post(f"{base}/subtitles", headers=other, json={"id": "13"}).status_code == 404


def test_choosing_an_audio_track_saves_it_in_plex_and_plays_plexs_conversion(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    hall = screen(admin_client, "hall", performance_tier="max")
    patch(admin_client, "hall", wall_watch={"enabled": True})
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
        base = f"/api/media/here/{play['ticket']}"
        assert play["audio"] == [
            {"id": "21", "label": "English", "lang": "en", "format": "AAC", "channels": 2,
             "default": True, "on": True, "direct": True, "plays": True},
            {"id": "22", "label": "French", "lang": "fr", "format": "Dolby Digital",
             "channels": 6, "default": False, "on": False, "direct": False, "plays": False},
        ]

        chosen = raw.post(f"{base}/audio", headers=me, json={"id": "22"})
        assert chosen.status_code == 200, chosen.text
        assert chosen.json() == {"src": f"{base}/hls/start.m3u8", "hls": True, "fallback": None,
                                 "restart": True}
        assert PLEX_TOKEN not in chosen.text
        saved = next(r for r in plex if r.method == "PUT")
        assert saved.url.path == "/library/parts/7"
        assert saved.url.params["audioStreamID"] == "22"
        # The conversion copies the picture and carries the chosen sound.
        assert raw.get(f"{base}/hls/start.m3u8", headers=me).status_code == 200
        started = [r for r in plex if r.url.path.endswith("start.m3u8")][-1]
        assert started.url.params["directStream"] == "1"
        assert started.url.params["subtitles"] == "none"

        # The file's own track: the file as it is again.
        back = raw.post(f"{base}/audio", headers=me, json={"id": "21"}).json()
        assert back["src"] == f"{base}/file" and back["restart"] is True

        # Only the ticket's own tracks, only its own screen, only a number, never nothing.
        assert raw.post(f"{base}/audio", headers=me, json={"id": "999"}).status_code == 404
        assert raw.post(f"{base}/audio", headers=me, json={"id": "../1"}).status_code == 422
        assert raw.post(f"{base}/audio", headers=me, json={"id": None}).status_code == 422
        other = as_panel(raw, hall)
        assert raw.post(f"{base}/audio", headers=other, json={"id": "22"}).status_code == 404


def test_plex_is_asked_for_a_conversion_the_way_a_real_server_needs(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    """#260, each line of it seen on a real Plex server: a decision before
    every start, with the start's own parameters (else the stream carries
    the tracks of the last decision); the conversion asked under the
    screen's own client name and files under the server's (a client that
    reads a file ends its own conversion); one playback name for Plex's
    "now playing" across conversions (else one line per choice)."""
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
        base = f"/api/media/here/{play['ticket']}"
        assert raw.post(f"{base}/audio", headers=me, json={"id": "22"}).json()["hls"] is True
        assert raw.get(f"{base}/hls/start.m3u8", headers=me).status_code == 200
        assert raw.get(f"{base}/hls/session/abc/base/index.m3u8", headers=me).status_code == 200
        raw.post("/api/media/here/state", headers=me, json={
            "kind": "plex", "state": "playing", "title": "A Film", "position_s": 700,
            "duration_s": 5400, "volume": 35, "ticket": play["ticket"]})
        # A text track while the conversion runs: read as the server, and the
        # conversion is neither stopped nor started again.
        chosen = raw.post(f"{base}/subtitles", headers=me, json={"id": "11"}).json()
        assert chosen["restart"] is False
        assert raw.get(f"{base}/subtitles/11.vtt", headers=me).status_code == 200
        assert not [r for r in plex if r.url.path.endswith("/stop")]
        # A picture track: another conversion of the same playback.
        assert raw.post(f"{base}/subtitles", headers=me, json={"id": "13"}).json()["restart"]
        assert raw.get(f"{base}/hls/start.m3u8", headers=me).status_code == 200
        raw.post("/api/media/here/state", headers=me, json={
            "kind": "plex", "state": "idle", "position_s": 710, "duration_s": 5400,
            "ticket": play["ticket"]})

    converter = [r for r in plex
                 if "/transcode/universal/" in r.url.path or r.url.path == "/:/timeline"]
    name = converter[0].headers["X-Plex-Client-Identifier"]
    assert name.startswith("homeframe-screen-") and "kitchen" not in name
    assert {r.headers["X-Plex-Client-Identifier"] for r in converter} == {name}
    others = [r for r in plex if all(r is not c for c in converter)]
    assert {r.url.path for r in others} >= {"/library/parts/7", "/library/streams/11"}
    assert {r.headers["X-Plex-Client-Identifier"] for r in others} == {"homeframe-seasons"}

    paths = [r.url.path.rsplit("/", 1)[-1] for r in converter]
    assert paths == ["decision", "start.m3u8", "index.m3u8", "timeline", "stop",
                     "decision", "start.m3u8", "timeline", "stop"]
    starts = [r for r in converter if r.url.path.endswith("start.m3u8")]
    for start in starts:
        decided = converter[converter.index(start) - 1]
        assert decided.url.path.endswith("/decision")
        assert decided.url.query == start.url.query
    first, second = (r.url.params for r in starts)
    assert first["session"] != second["session"]
    assert (first["subtitles"], second["subtitles"]) == ("none", "burn")
    # One playback, by one name, from the first report to the stop.
    playback = first["X-Plex-Session-Identifier"]
    assert second["X-Plex-Session-Identifier"] == playback not in (
        first["session"], second["session"])
    reports = [r.url.params for r in converter if r.url.path == "/:/timeline"]
    assert [r["X-Plex-Session-Identifier"] for r in reports] == [playback, playback]
    assert [r["state"] for r in reports] == ["playing", "stopped"]
    stops = [r.url.params["session"] for r in converter if r.url.path.endswith("/stop")]
    assert stops == [first["session"], second["session"]]
    # Both choices were saved in Plex: the audio with the subtitles shown then.
    saved = [dict(r.url.params) for r in plex if r.method == "PUT"]
    assert saved == [
        {"audioStreamID": "22", "subtitleStreamID": "0", "allParts": "1"},
        {"subtitleStreamID": "11", "allParts": "1"},
        {"subtitleStreamID": "13", "allParts": "1"},
    ]


def test_a_film_with_a_track_the_browser_plays_is_not_converted_for_its_other_tracks(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    """Plex's one word for the file's sound can name a track the browser
    would never play (here, like a real film: "dca" for AAC then DTS)."""
    library = admin_client.raw.app.state.ctx.seasons.library
    inner = library._transport.handler  # noqa: SLF001

    def handler(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.url.path == "/library/metadata/42":
            body = answer.json()
            body["MediaContainer"]["Metadata"][0]["Media"][0]["audioCodec"] = "dca"
            return httpx.Response(200, json=body)
        return answer

    library._transport = httpx.MockTransport(handler)  # noqa: SLF001
    with without_session(admin_client) as raw:
        play = raw.post("/api/media/here/play", headers=as_panel(raw, kitchen),
                        json={"media_type": "movie", "title": "A Film", "year": 2020}).json()
    assert play["hls"] is False and play["src"].endswith("/file")
    assert [(t["id"], t["direct"]) for t in play["audio"]] == [("21", True), ("22", False)]


def test_play_here_relays_plex_and_the_token_never_reaches_the_page(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    hall = screen(admin_client, "hall", performance_tier="max")
    patch(admin_client, "hall", wall_watch={"enabled": True})
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        answer = raw.post("/api/media/here/play", headers=me,
                          json={"media_type": "movie", "title": "A Film", "year": 2020})
        assert answer.status_code == 200, answer.text
        play = answer.json()
        assert play["src"].endswith("/file") and play["resume_ms"] == 600_000
        assert PLEX_TOKEN not in answer.text and "plex.test" not in answer.text

        part = raw.get(play["src"], headers={**me, "Range": "bytes=10-19"})
        assert part.status_code == 206
        assert part.content == bytes(range(10, 20))
        assert part.headers["content-range"] == "bytes 10-19/1024"
        assert part.headers["cache-control"] == "private, no-store"
        # Plex's own cookies and headers stay behind.
        assert "set-cookie" not in part.headers and "x-plex-protocol" not in part.headers
        assert PLEX_TOKEN not in str(part.headers)

        # Plex's converted stream, its playlists resolving under the same ticket.
        playlist = raw.get(play["fallback"], headers=me)
        assert playlist.status_code == 200 and "session/abc/base/index.m3u8" in playlist.text
        inner = raw.get(play["fallback"].replace("start.m3u8", "session/abc/base/index.m3u8"),
                        headers=me)
        assert inner.status_code == 200
        started = next(r for r in plex if r.url.path.endswith("start.m3u8"))
        assert started.url.params["path"] == "/library/metadata/42"

        # Only that stream's own parts: nothing else of Plex through a ticket.
        base = play["fallback"].removesuffix("start.m3u8")
        for elsewhere in ("../../../library/sections", "session/abc/../../../../identity",
                          "decision", "session/abc"):
            assert raw.get(base + elsewhere, headers=me).status_code == 404

        # Another screen's token does not open this screen's ticket.
        other = as_panel(raw, hall)
        assert raw.get(play["src"], headers=other).status_code == 404
        # And nobody without a screen's token at all.
        raw.cookies.clear()
        assert raw.get(play["src"]).status_code == 401
    assert all(r.headers["X-Plex-Token"] == PLEX_TOKEN for r in plex)


def test_the_screen_says_what_it_plays_and_plex_hears_the_position(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        play = raw.post("/api/media/here/play", headers=me,
                        json={"media_type": "movie", "title": "A Film"}).json()
        said = raw.post("/api/media/here/state", headers=me, json={
            "kind": "plex", "state": "playing", "title": "A Film", "position_s": 700,
            "duration_s": 5400, "volume": 35, "ticket": play["ticket"]})
        assert said.status_code == 200, said.text
    timeline = next(r for r in plex if r.url.path == "/:/timeline")
    assert timeline.url.params["state"] == "playing"
    assert timeline.url.params["time"] == "700000"
    assert timeline.url.params["ratingKey"] == "42"

    now = admin_client.get("/api/panels/kitchen/watch").json()["playing"]
    assert now["title"] == "A Film" and now["state"] == "playing" and now["kind"] == "plex"

    # After a seek the page is loading that part: Plex hears the new place at
    # once (only "playing" is held to one report in ten seconds), and so does
    # whoever reads what the screen plays.
    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        raw.post("/api/media/here/state", headers=me, json={
            "kind": "plex", "state": "loading", "title": "A Film", "position_s": 3000,
            "duration_s": 5400, "volume": 35, "ticket": play["ticket"]})
    sought = [r for r in plex if r.url.path == "/:/timeline"][-1]
    assert sought.url.params["state"] == "buffering" and sought.url.params["time"] == "3000000"
    now = admin_client.get("/api/panels/kitchen/watch").json()["playing"]
    assert now["state"] == "buffering" and now["position_s"] == 3000

    with without_session(admin_client) as raw:
        me = as_panel(raw, kitchen)
        raw.post("/api/media/here/state", headers=me, json={
            "kind": "plex", "state": "idle", "position_s": 5390, "duration_s": 5400,
            "ticket": play["ticket"], "ended": True})
        # Played to its end: watched at Plex, the ticket spent.
        assert any(r.url.path == "/:/scrobble" for r in plex)
        assert raw.get(play["src"], headers=me).status_code == 404
    assert admin_client.get("/api/panels/kitchen/watch").json()["playing"] is None


def test_play_here_is_refused_on_a_screen_that_may_not(
    admin_client: AdminClient, plex: list
) -> None:
    hall = screen(admin_client, "hall")
    with without_session(admin_client) as raw:
        answer = raw.post("/api/media/here/play", headers=as_panel(raw, hall),
                          json={"media_type": "movie", "title": "A Film"})
    assert answer.status_code == 409
    assert answer.json()["detail"]["code"] == "not_capable"
    assert plex == []  # Plex was never asked


def test_the_screens_youtube_captions_are_kept_on_the_server(
    admin_client: AdminClient, kitchen: str
) -> None:
    ctx = admin_client.raw.app.state.ctx
    got: list[dict] = []
    ctx.directives.subscribe("kitchen", got.append)
    with without_session(admin_client) as raw:
        answer = raw.put("/api/media/here/youtube-captions", headers=as_panel(raw, kitchen),
                         json={"on": True})
    assert answer.status_code == 200 and answer.json() == {"on": True}
    seen = admin_client.get("/api/panels/kitchen").json()["wall_watch"]
    assert seen["youtube_captions"] is True
    # The hello's `watch` carries it to the page after a reload.
    assert ctx.wall_watch.served(ctx.panels.get("kitchen"))["youtube_captions"] is True
    # The page said so itself: it is not told again.
    assert got == []
    # An admin's later save of the other settings keeps it.
    patch(admin_client, "kitchen", wall_watch={**seen, "volume": 50})
    assert admin_client.get("/api/panels/kitchen").json()["wall_watch"]["youtube_captions"]

    # A save from an admin page opened before CC was pressed (its stale
    # wall_watch says off) changes the volume and leaves the screen's choice.
    stale = {**seen, "youtube_captions": False, "volume": 60}
    patch(admin_client, "kitchen", wall_watch=stale)
    kept = admin_client.get("/api/panels/kitchen").json()["wall_watch"]
    assert kept["volume"] == 60 and kept["youtube_captions"] is True

    # A person's session has no screen to keep it for.
    assert admin_client.put("/api/media/here/youtube-captions",
                            json={"on": False}).status_code == 401
    # A screen without YouTube keeps nothing.
    patch(admin_client, "kitchen", wall_watch={"enabled": True, "youtube": False})
    with without_session(admin_client) as raw:
        answer = raw.put("/api/media/here/youtube-captions", headers=as_panel(raw, kitchen),
                         json={"on": False})
    assert answer.status_code == 409 and answer.json()["detail"]["code"] == "youtube_off"


def test_a_persons_session_cannot_play_here(admin_client: AdminClient, kitchen: str) -> None:
    answer = admin_client.post("/api/media/here/play",
                               json={"media_type": "movie", "title": "A Film"})
    assert answer.status_code == 401


# --- Home Assistant -----------------------------------------------------------------


def test_home_assistant_plays_and_pauses_through_the_integration_route(
    admin_client: AdminClient, kitchen: str
) -> None:
    token = admin_client.post("/api/integration/tokens", json={"name": "ha"}).json()["token"]
    ctx = admin_client.raw.app.state.ctx
    got: list[dict] = []
    ctx.directives.subscribe("kitchen", got.append)
    headers = {"Authorization": f"Bearer {token}"}
    with without_session(admin_client) as raw:
        played = raw.post("/api/integration/v1/screen_watch", headers=headers, json={
            "screen": "kitchen", "action": "play",
            "url": f"https://www.youtube.com/watch?v={VIDEO}"})
        assert played.status_code == 200, played.text
        paused = raw.post("/api/integration/v1/screen_watch", headers=headers,
                          json={"screen": "kitchen", "action": "pause"})
        assert paused.json() == {"ok": True}
        refused = raw.post("/api/integration/v1/screen_watch", headers=headers, json={
            "screen": "kitchen", "action": "play", "url": "https://example.com/x"})
        assert refused.status_code == 422
    assert [d["action"] for d in got] == ["play", "pause"]


def test_the_pages_loading_is_kept_as_buffering(
    admin_client: AdminClient, kitchen: str, plex: list
) -> None:
    with without_session(admin_client) as raw:
        said = raw.post("/api/media/here/state", headers=as_panel(raw, kitchen), json={
            "kind": "youtube", "state": "loading", "title": "A Clip"})
    assert said.status_code == 200, said.text
    assert said.json()["state"] == "buffering"
