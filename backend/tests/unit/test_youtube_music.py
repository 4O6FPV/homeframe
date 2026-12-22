"""YouTube Music through Music Assistant (music/youtube_music.py): offered
only where Music Assistant has the provider, its search keeps only YouTube
Music's answers, and a pasted link becomes the address the provider reads."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from homeframe.music.client import MusicError
from homeframe.music.youtube_music import KEPT_S, YouTubeMusic

VIDEO = "dQw4w9WgXcQ"


class Music:
    configured = True

    def __init__(self, providers: list[dict] | Exception, answers: dict | None = None) -> None:
        self.providers = providers
        self.answers = answers or {}
        self.asked: list[tuple[str, dict | None]] = []

    async def command(self, command: str, args: dict | None = None) -> Any:
        self.asked.append((command, args))
        if command == "providers":
            if isinstance(self.providers, Exception):
                raise self.providers
            return self.providers
        found = self.answers.get(command)
        if isinstance(found, Exception):
            raise found
        return found


YT = [{"domain": "ytmusic", "instance_id": "ytmusic--abc", "available": True}]


def test_it_is_offered_only_where_music_assistant_has_youtube_music() -> None:
    clock = [0.0]
    music = Music([{"domain": "spotify", "available": True}])
    it = YouTubeMusic(music, clock=lambda: clock[0])
    assert asyncio.run(it.available()) is False
    music.providers = YT
    assert asyncio.run(it.available()) is False  # kept a while
    clock[0] = KEPT_S + 1
    assert asyncio.run(it.available()) is True
    away = Music(MusicError("x", code="not_connected"))
    assert asyncio.run(YouTubeMusic(away).available()) is False
    unset = Music(YT)
    unset.configured = False
    assert asyncio.run(YouTubeMusic(unset).available()) is False and unset.asked == []


def test_search_keeps_only_youtube_musics_answers() -> None:
    music = Music(YT, {"music/search": {
        "tracks": [
            {"uri": "ytmusic://track/a", "name": "Song", "provider": "ytmusic--abc",
             "artists": [{"name": "Band"}]},
            {"uri": "spotify://track/b", "name": "Other", "provider": "spotify--x"},
            {"uri": "library://track/7", "name": "Kept", "provider": "library",
             "provider_mappings": [{"provider_domain": "ytmusic"}]},
        ],
        "playlists": [{"uri": "ytmusic://playlist/p", "name": "Mix", "provider": "ytmusic"}],
    }})
    found = asyncio.run(YouTubeMusic(music).search("  a  song "))
    assert [i["uri"] for i in found["results"]["tracks"]] == ["ytmusic://track/a", "library://track/7"]
    assert found["results"]["playlists"][0]["name"] == "Mix"
    assert music.asked[-1] == ("music/search", {
        "search_query": "a song", "limit": 12,
        "media_types": ["track", "album", "playlist", "artist"]})


def test_without_the_provider_search_and_links_say_so() -> None:
    it = YouTubeMusic(Music([]))
    for call in (it.search("song"), it.resolve(f"https://youtu.be/{VIDEO}")):
        with pytest.raises(MusicError) as failed:
            asyncio.run(call)
        assert failed.value.code == "no_youtube_music"
    with pytest.raises(MusicError) as failed:
        asyncio.run(YouTubeMusic(Music(YT)).resolve("not a link"))
    assert failed.value.code == "not_youtube"


def test_a_link_is_played_by_youtube_musics_own_address_and_named_where_it_can_be() -> None:
    music = Music(YT, {"music/item_by_uri": {
        "uri": f"ytmusic://track/{VIDEO}", "name": "Never", "media_type": "track",
        "artists": [{"name": "Singer"}]}})
    found = asyncio.run(YouTubeMusic(music).resolve(f"Listen https://youtu.be/{VIDEO}?si=x"))
    assert music.asked[-1] == ("music/item_by_uri", {"uri": f"https://music.youtube.com/watch?v={VIDEO}"})
    assert found["item"]["uri"] == f"ytmusic://track/{VIDEO}"
    assert found["item"]["name"] == "Never" and found["item"]["artist"] == "Singer"
    assert found["link"] == {"kind": "video", "music": False, "video_id": VIDEO}
    # Music Assistant could not say: played as it is, by the address.
    quiet = Music(YT, {"music/item_by_uri": MusicError("x", code="rejected")})
    album = asyncio.run(YouTubeMusic(quiet).resolve(
        "https://music.youtube.com/playlist?list=OLAK5uy_kq8UEFbkb3BJhJ3sNsDdq8oN1u1Xvs1zM"))
    assert album["item"]["kind"] == "album"
    assert album["item"]["uri"].startswith("https://music.youtube.com/playlist?list=OLAK5uy_")
