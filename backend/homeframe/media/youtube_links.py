"""YouTube links, in every form a person pastes or a phone shares.

One reader for the screens' YouTube part, the phone's "Send to a screen" page
and music mode: a video (`watch?v=`, `youtu.be/`, `shorts/`, `embed/`,
`live/`, `v/`), a playlist (`playlist?list=`, or a video in one:
`watch?v=..&list=..`), on youtube.com, m.youtube.com, music.youtube.com,
youtube-nocookie.com or youtu.be, with or without `https://`. A phone's
share sheet sends words around the link ("Check this out https://youtu.be/..."),
so the first YouTube link in a text is the one read.

Only ids come out of it, never the link: what is played is rebuilt from them
(the embed on a screen, `music_uri` for Music Assistant). A list YouTube keeps
per account (Watch later, Liked) plays nowhere but the account's own YouTube
and is dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from homeframe.media.wallwatch import youtube_start

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
#: YouTube's list ids: PL…, OLAK5uy_… (an album), UU… (a channel's uploads), RD… (a mix).
_LIST_ID = re.compile(r"[A-Za-z0-9_-]{12,64}")
#: Lists that are one account's own: they never play signed out.
_PRIVATE_LISTS = frozenset({"WL", "LL", "LM"})
_HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be", "www.youtu.be",
})
_VIDEO_PATHS = frozenset({"shorts", "embed", "live", "v"})
#: A link inside words: the first run that starts like one of YouTube's addresses.
_IN_TEXT = re.compile(
    r"(?:https?://)?(?:(?:www|m|music)\.)?(?:youtube(?:-nocookie)?\.com|youtu\.be)/[^\s<>\"']*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class YouTubeLink:
    """What a link names: a video, a playlist, or a video in a playlist."""

    video_id: str | None = None
    list_id: str | None = None
    start_s: int = 0
    #: It came from music.youtube.com.
    music: bool = False

    @property
    def kind(self) -> str:
        return "playlist" if self.list_id and not self.video_id else "video"

    def as_dict(self) -> dict[str, object]:
        out: dict[str, object] = {"kind": self.kind, "music": self.music}
        if self.video_id:
            out["video_id"] = self.video_id
        if self.list_id:
            out["list_id"] = self.list_id
        if self.start_s:
            out["start_s"] = self.start_s
        return out


def _list(value: str) -> str | None:
    found = value.strip()
    if found.startswith("VL"):  # music.youtube.com/browse/VLPL… is the playlist PL…
        found = found[2:]
    if found in _PRIVATE_LISTS or not _LIST_ID.fullmatch(found):
        return None
    return found


def link_in(text: str | None) -> str | None:
    """The first YouTube link in `text` (a share's words, a pasted line), or
    the text itself when it is a bare video id; None when there is neither."""
    words = (text or "").strip()[:2000]
    if _VIDEO_ID.fullmatch(words):
        return words
    found = _IN_TEXT.search(words)
    return found.group(0).rstrip(".,;:!?)]}") if found else None


def parse(text: str | None) -> YouTubeLink | None:
    """What the YouTube link in `text` names, or None (no link, or one to
    something that is not a video or a playlist: a channel, the home page)."""
    link = link_in(text)
    if link is None:
        return None
    if _VIDEO_ID.fullmatch(link):
        return YouTubeLink(video_id=link)
    try:
        parts = urlsplit(link if "://" in link else "https://" + link)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or host not in _HOSTS:
        return None
    path = [piece for piece in parts.path.split("/") if piece]
    query = parse_qs(parts.query)
    video = ""
    if host.endswith("youtu.be"):
        video = path[0] if path else ""
    elif path[:1] == ["watch"]:
        video = (query.get("v") or [""])[0]
    elif len(path) >= 2 and path[0] in _VIDEO_PATHS:
        video = path[1]
    elif len(path) >= 2 and path[0] == "browse":
        listed = _list(path[1])
        return YouTubeLink(list_id=listed, music=host == "music.youtube.com") if listed else None
    elif path and path[0] not in ("playlist", "watch"):
        return None
    listed = _list((query.get("list") or [""])[0])
    video_id = video if _VIDEO_ID.fullmatch(video) else None
    if not video_id and not listed:
        return None
    # `t=`/`start=` only means something with a video.
    start = youtube_start(link) if video_id else 0
    return YouTubeLink(video_id=video_id, list_id=listed, start_s=start,
                       music=host == "music.youtube.com")


def music_uri(link: YouTubeLink) -> str:
    """The address Music Assistant's YouTube Music provider reads (its share-link
    parser: `watch?v=` a song, `playlist?list=` a playlist or, OLAK5uy_…, an album).
    A video in a list is the video: a song, not the whole list."""
    if link.video_id:
        return f"https://music.youtube.com/watch?v={link.video_id}"
    return f"https://music.youtube.com/playlist?list={link.list_id}"
