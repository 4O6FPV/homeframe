"""YouTube links in every form a person pastes or a phone shares
(media/youtube_links.py): videos, Shorts, playlists, YouTube Music's, and a
link inside a share's words."""

from __future__ import annotations

import pytest

from homeframe.media.youtube_links import YouTubeLink, link_in, music_uri, parse

VIDEO = "dQw4w9WgXcQ"
LIST = "PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"
ALBUM = "OLAK5uy_kq8UEFbkb3BJhJ3sNsDdq8oN1u1Xvs1zM"


@pytest.mark.parametrize("text", [
    VIDEO,
    f"https://www.youtube.com/watch?v={VIDEO}",
    f"youtube.com/watch?v={VIDEO}&feature=share",
    f"https://m.youtube.com/watch?v={VIDEO}",
    f"https://youtu.be/{VIDEO}?si=abcdEFGH",
    f"https://www.youtube.com/shorts/{VIDEO}",
    f"https://www.youtube.com/live/{VIDEO}?si=x",
    f"https://www.youtube-nocookie.com/embed/{VIDEO}",
    f"Check this out! https://youtu.be/{VIDEO}?si=abc.",
])
def test_every_form_of_a_video_link_is_the_video(text: str) -> None:
    assert parse(text) == YouTubeLink(video_id=VIDEO)


def test_a_start_time_comes_with_the_video() -> None:
    assert parse(f"https://youtu.be/{VIDEO}?t=1m30s").start_s == 90


def test_playlists_and_a_video_in_one() -> None:
    alone = parse(f"https://www.youtube.com/playlist?list={LIST}")
    assert alone == YouTubeLink(list_id=LIST) and alone.kind == "playlist"
    within = parse(f"https://www.youtube.com/watch?v={VIDEO}&list={LIST}&index=3")
    assert within == YouTubeLink(video_id=VIDEO, list_id=LIST) and within.kind == "video"


def test_youtube_musics_links_say_so() -> None:
    assert parse(f"https://music.youtube.com/watch?v={VIDEO}&si=x") == YouTubeLink(
        video_id=VIDEO, music=True)
    assert parse(f"https://music.youtube.com/playlist?list={ALBUM}") == YouTubeLink(
        list_id=ALBUM, music=True)
    assert parse(f"https://music.youtube.com/browse/VL{LIST}") == YouTubeLink(
        list_id=LIST, music=True)


@pytest.mark.parametrize("text", [
    "", "dj set", "https://example.com/watch?v=" + VIDEO, "https://www.youtube.com/",
    "https://www.youtube.com/@somechannel", "https://www.youtube.com/playlist?list=WL",
    "https://www.youtube.com/playlist?list=LL", "https://www.youtube.com/watch?v=short",
])
def test_anything_else_is_not_a_link(text: str) -> None:
    assert parse(text) is None


def test_only_ids_come_out_of_whatever_is_around_the_link() -> None:
    """A link inside other words (or another scheme) is read for its ids alone:
    nothing of the words, the scheme or the link's other parameters goes on."""
    for text in (f"javascript:alert(1)//youtube.com/watch?v={VIDEO}&x=<b>",
                 f"ftp://youtube.com/watch?v={VIDEO}"):
        assert parse(text) == YouTubeLink(video_id=VIDEO)


def test_the_first_link_in_a_share_is_read() -> None:
    shared = f"Two songs: https://youtu.be/{VIDEO} and https://youtu.be/bbbbbbbbbbb"
    assert link_in(shared) == f"https://youtu.be/{VIDEO}"
    assert link_in("no link here") is None


def test_music_assistant_is_given_youtube_musics_own_address() -> None:
    assert music_uri(YouTubeLink(video_id=VIDEO, list_id=LIST)) == (
        f"https://music.youtube.com/watch?v={VIDEO}")
    assert music_uri(YouTubeLink(list_id=ALBUM)) == (
        f"https://music.youtube.com/playlist?list={ALBUM}")
    assert YouTubeLink(video_id=VIDEO, start_s=5).as_dict() == {
        "kind": "video", "music": False, "video_id": VIDEO, "start_s": 5}
