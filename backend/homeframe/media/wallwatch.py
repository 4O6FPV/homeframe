"""Watching on the wall screen itself (#234).

A capable mini PC (the `onscreen_video` capability, models/tiers.py) may play
a film from Plex or a YouTube video on its own glass, where every other
screen hands playback to a TV (media/watch.py). This is the server's half:

- **Whether a screen may** (`served`): the hardware's capability and the
  screen's own "Watch on this screen" (models/panel.py `WallWatch`), both.
- **Plex, without the token leaving the server.** "Play here" finds the title
  as "Watch on <room>" does, reads its file's codecs, and mints a *ticket*: a
  random name for this one playback on this one screen. The page is given
  addresses under `/api/media/here/<ticket>/...` and nothing else; the routes
  (api/wallwatch.py) check that the caller is the screen the ticket was made
  for and fetch from Plex with the token themselves. A ticket names one title
  and dies with the next play, a stop, or `TICKET_HOURS`.
- **Direct play or Plex's own conversion.** A file Chromium plays as it is
  (H.264 or VP9/AV1 video, AAC/MP3/Opus/Vorbis/FLAC audio, in MP4, MKV or
  WebM) is relayed byte for byte with range requests. Anything else is
  asked of Plex as HLS (its universal transcoder), relayed the same way.
- **Subtitles, every kind (#242).** The page is given the film's subtitle
  tracks for its picker (`subtitle_tracks`), and each reaches the glass the
  cheapest way that works:
  - a text file Plex keeps beside the film (`file`) is fetched from Plex
    and served as WebVTT;
  - a text track inside the film's file (`inside`) is read out of it by
    ffmpeg on this server (media/subtitle_extract.py), once, and kept for
    the next time it is asked for, on disk (media/subtitle_cache.py). The
    read of a large film takes 30 seconds to two minutes and goes on in the
    background: until it is done the page is given the few minutes of the
    track around where the film is (`subtitle_window`), read in a second
    or two, and asks when the whole is there (`subtitle_state`);
  - a picture track (PGS, VobSub, DVB: `picture`) cannot become text. Plex
    burns it into a converted picture, so choosing one swaps a file that was
    playing as it is for Plex's conversion, and choosing anything else
    swaps back.
  The choice is saved in Plex for that title (`choose_subtitle`), as
  choosing it in a Plex app does: that is where the next play, here or on a
  TV, reads it from (`on`), and it is how Plex's converter is told which
  track to burn. An ASS/SSA track keeps its fonts, sizes, colors, outlines,
  exact positions and karaoke as styled WebVTT (media/subtitle_ass.py);
  animation, rotation and drawn shapes need a renderer a browser's own
  subtitles do not have.
- **Audio tracks (#242).** The page is given the film's audio tracks for the
  same picker (`audio_tracks`). A browser plays one track of a file and has
  no way to be told another (Chromium: the first it can decode, in an MP4
  the first that is switched on), so that one (`direct`) is what the file
  itself gives, and any other comes from Plex's conversion: the picture is
  copied as it is where the browser plays it, and the chosen sound is
  converted with it. Plex's converter plays the track saved for the title,
  so the choice is saved in Plex (`choose_audio`), as choosing it in a Plex
  app does, and a film Plex has another track selected for starts with it
  where the screen's browser plays a converted stream.
- **How Plex's converter is asked (#260).** Three things a real server
  taught, each with a test beside it:
  - Plex decides what a conversion carries (which sound, whether a picture
    track is drawn in) when it is asked for its *decision*, and keeps that
    answer for the client and the title: a start that was not preceded by
    a decision reuses the last one, whatever was chosen since. So every
    start is preceded by a decision with the same parameters (`prepare`).
  - Plex gives a client one playback. A client that reads a film's file
    while its own conversion runs ends that conversion. So the conversion
    is asked under a name of the screen's own (`player_id`), and files are
    read (the film as it is, a subtitle track read out by ffmpeg) under the
    server's usual name.
  - What Plex lists as playing is named by the playback (`Ticket.playback`),
    not by the conversion: a conversion started anew for another track is
    the same playback, so it is one line there and not one per choice.
- **YouTube** is only ever the official embedded player on the
  privacy-enhanced host: this module's part is to turn a link into a video
  id and refuse anything that is not one. Nothing is fetched from YouTube
  by the server.
- **What is playing** (`report`, `sessions`): each screen says what it plays,
  the server keeps the latest per screen for Home Assistant's media player
  entity and the admin, and passes Plex the position (resume, watched).
- **Commands** (`command`): pause, resume, stop, seek and volume reach the
  page as a `watch` directive, whoever asked (another screen, the admin,
  Home Assistant).
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from homeframe.core.logging import get_logger
from homeframe.media import subtitle_extract
from homeframe.media.subtitle_cache import SubtitleCache
from homeframe.models.tiers import capabilities_for

log = get_logger(__name__)

#: A ticket outlives a long film with a pause for dinner, and not the night.
TICKET_HOURS = 8
#: A screen that has not said anything for this long is not playing.
STALE_S = 45

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_HOSTS = frozenset(
    {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
     "youtube-nocookie.com", "www.youtube-nocookie.com"}
)

#: What Chromium's <video> plays without conversion, on Debian's build.
DIRECT_CONTAINERS = frozenset({"mp4", "m4v", "mov", "mkv", "matroska", "webm"})
DIRECT_VIDEO = frozenset({"h264", "vp9", "vp8", "av1"})
DIRECT_AUDIO = frozenset({"aac", "mp3", "opus", "vorbis", "flac"})

#: Text subtitles: served to the page as WebVTT. The first set is rewritten
#: here; the rest go through ffmpeg (media/subtitle_extract.py).
SUBTITLE_CODECS = frozenset({"srt", "subrip", "vtt", "webvtt"})
TEXT_CODECS = SUBTITLE_CODECS | frozenset({"ass", "ssa", "mov_text", "tx3g", "text"})
#: Picture subtitles: only Plex's converter can show them, burned in.
PICTURE_CODECS = frozenset(
    {"pgs", "hdmv_pgs_subtitle", "vobsub", "dvd_subtitle", "dvdsub", "dvb_subtitle", "dvbsub"}
)
#: No film has more subtitle tracks than this worth listing; a subtitle file
#: larger than `SUBTITLE_BYTES` is not one.
SUBTITLE_LIMIT = 40
SUBTITLE_BYTES = 2_000_000
#: Tracks read out of films, kept for the next ask (a replay, a second screen).
EXTRACTS_KEPT = 8
#: Until a track is read out whole, the page is given the part of it around
#: where the film is: from `WINDOW_LEAD_S` before that moment (the line being
#: said now), `WINDOW_S` long. Reading a part is a read of that part of the
#: file only, so it is there in a second or two (frontend player.js has the
#: same two numbers). A part that takes longer than `WINDOW_TIMEOUT_S` is
#: given up, and the whole track waited for, as before.
WINDOW_S = 180.0
WINDOW_LEAD_S = 15.0
WINDOW_TIMEOUT_S = 45.0

#: No film has more audio tracks than this worth listing.
AUDIO_LIMIT = 40
#: An MP4 can switch a track off, and a browser skips it; Matroska cannot.
_MP4_FAMILY = frozenset({"mp4", "m4v", "mov"})
#: What a viewer reads for a track's format.
_AUDIO_FORMATS = {
    "aac": "AAC", "ac3": "Dolby Digital", "eac3": "Dolby Digital Plus",
    "truehd": "Dolby TrueHD", "dca": "DTS", "dts": "DTS", "dca-ma": "DTS-HD MA",
    "flac": "FLAC", "mp3": "MP3", "mp2": "MP2", "opus": "Opus", "vorbis": "Vorbis",
    "pcm": "PCM", "alac": "ALAC",
}

COMMANDS = frozenset({"pause", "resume", "stop", "seek", "volume", "mute"})
STATES = frozenset({"playing", "paused", "buffering", "idle"})


class WatchRefused(Exception):
    """This screen may not, or the thing asked for cannot be played here."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def youtube_id(value: str) -> str | None:
    """The video id in a YouTube link (watch, youtu.be, shorts, embed, live)
    or a bare id; None for anything else. Only the id is ever used: the link's
    other parameters (playlists, tracking) are dropped."""
    text = (value or "").strip()
    if _VIDEO_ID.match(text):
        return text
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    path = [piece for piece in parts.path.split("/") if piece]
    found = ""
    if host == "youtu.be" and path:
        found = path[0]
    elif host in _YOUTUBE_HOSTS:
        if path[:1] == ["watch"]:
            found = (parse_qs(parts.query).get("v") or [""])[0]
        elif len(path) >= 2 and path[0] in ("shorts", "embed", "live", "v"):
            found = path[1]
    return found if _VIDEO_ID.match(found) else None


def youtube_start(value: str) -> int:
    """Seconds into the video a link asks to start at (`t=90`, `t=1m30s`, `start=90`)."""
    try:
        query = parse_qs(urlsplit(value if "://" in value else "https://" + value).query)
    except ValueError:
        return 0
    raw = (query.get("t") or query.get("start") or [""])[0]
    if raw.isdigit():
        return min(int(raw), 86_400)
    match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", raw)
    if not match or not raw:
        return 0
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return min(hours * 3600 + minutes * 60 + seconds, 86_400)


def direct_playable(media: dict[str, Any]) -> bool:
    """Whether one of Plex's `Media` entries plays in the browser as it is.

    The sound is judged by the file's own tracks where Plex lists them: a
    browser plays the first one it can decode (`audio_tracks`), so a film
    with an AAC track beside a DTS one plays as it is. Plex's `audioCodec`
    for the whole file names only one of them, and is used where the tracks
    are not listed."""
    part = (media.get("Part") or [{}])[0]
    container = str(part.get("container") or media.get("container") or "").lower()
    video = str(media.get("videoCodec") or "").lower()
    sounds = audio_tracks(part, container=container)
    if sounds:
        heard = any(track["direct"] for track in sounds)
    else:
        audio = str(media.get("audioCodec") or "").lower()
        heard = not audio or audio in DIRECT_AUDIO
    return (
        container in DIRECT_CONTAINERS
        and video in DIRECT_VIDEO
        and heard
        and bool(part.get("key"))
    )


#: A language's English names by its two-letter tag: a track's own note that
#: only repeats its language ("Deutsch" with the note "German") says nothing.
_LANGUAGE_NAMES = {
    "ar": ("arabic",), "bg": ("bulgarian",), "ca": ("catalan",), "cs": ("czech",),
    "da": ("danish",), "de": ("german",), "el": ("greek",), "en": ("english",),
    "es": ("spanish", "castilian"), "et": ("estonian",), "fa": ("persian", "farsi"),
    "fi": ("finnish",), "fr": ("french",), "he": ("hebrew",), "hi": ("hindi",),
    "hr": ("croatian",), "hu": ("hungarian",), "id": ("indonesian",), "is": ("icelandic",),
    "it": ("italian",), "ja": ("japanese",), "ko": ("korean",), "lt": ("lithuanian",),
    "lv": ("latvian",), "ms": ("malay",), "nb": ("norwegian",), "nl": ("dutch", "flemish"),
    "no": ("norwegian",), "pl": ("polish",), "pt": ("portuguese",), "ro": ("romanian",),
    "ru": ("russian",), "sk": ("slovak",), "sl": ("slovenian", "slovene"),
    "sr": ("serbian",), "sv": ("swedish",), "th": ("thai",), "tr": ("turkish",),
    "uk": ("ukrainian",), "vi": ("vietnamese",), "zh": ("chinese", "mandarin", "cantonese"),
}
#: Words of a note that the picker says itself: the track's format and
#: channels (beside an audio track's name) and "forced" (after a subtitle's).
_SAID_ELSEWHERE = frozenset(
    "aac ac3 ac 3 eac3 e dd ddp dolby digital plus truehd true hd atmos dts dca ma es x hra "
    "hr master audio flac mp3 mp2 opus vorbis pcm lpcm alac stereo mono surround lossless ch "
    "channel channels kbps kb khz bit srt subrip pgs sup ass ssa vobsub webvtt vtt forced".split()
)
_NOTE_WORD = re.compile(r"[^\W_]+(?:\.\d+)?")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
#: A muxing tool's tag left as the title ("tr--forced--", "pt-BR--forced--").
_TAG_NOTE = re.compile(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,4})?--[A-Za-z]*--")


def _note(stream: dict[str, Any], language: str) -> str:
    """What a track's own title adds to its language, or nothing: not the
    language again in another tongue or as a code ("German", "tr"), not the
    format ("DTS-MA 2.0") and not "forced", which the picker says itself.
    A note that leads with the language keeps what follows it ("Spanish
    (Latin America)" is "Latin America", "English [CC]" is "CC")."""
    note = str(stream.get("title") or "").strip()
    if not note or _TAG_NOTE.fullmatch(note):
        return ""
    tag = str(stream.get("languageTag") or "").lower().split("-")[0]
    names = {language.casefold(), tag, str(stream.get("languageCode") or "").lower(),
             *_LANGUAGE_NAMES.get(tag, ())} - {""}
    words = _NOTE_WORD.findall(note.casefold())
    if not [w for w in words
            if w not in names and w not in _SAID_ELSEWHERE and not _NUMBER.fullmatch(w)]:
        return ""
    folded = note.casefold()
    for name in sorted(names, key=len, reverse=True):
        rest = note[len(name):]
        if not folded.startswith(name) or not rest or rest[0].isalnum():
            continue
        rest = rest.lstrip(" -\u2013:\u00b7,/")
        for opens, closes in ("()", "[]"):
            if rest.startswith(opens) and rest.endswith(closes) and rest.count(opens) == 1:
                rest = rest[1:-1].strip()
        return rest or ""
    return note


def _track_label(stream: dict[str, Any]) -> str:
    """What a viewer reads for a track: its language and what the file's own
    note adds ("English", "English · SDH"), never the format's name."""
    language = str(stream.get("language") or "").strip()
    note = _note(stream, language)
    if language and note:
        return f"{language} · {note}"[:80]
    if language or note:
        return (language or note)[:80]
    # Plex's own line, without its bracketed format ("English (SRT External)").
    return re.sub(r"\s*\([^)]*\)\s*$", "", str(stream.get("displayTitle") or ""))[:80]


def _sound_label(stream: dict[str, Any]) -> str:
    """An audio track's line. One with no language is Plex's "Unknown": the
    file's own note if it has one ("Commentary"), else nothing, and the
    picker numbers it ("Track 2") beside its channels and format."""
    if str(stream.get("language") or "").strip().casefold() in _NO_LANGUAGE:
        stream = {**stream, "language": ""}
    label = _track_label(stream)
    return "" if label.casefold() in _NO_LANGUAGE else label


#: What Plex calls a track whose language the file does not say.
_NO_LANGUAGE = frozenset({"unknown", "undetermined", "und"})


def subtitle_tracks(part: dict[str, Any]) -> list[dict[str, Any]]:
    """The subtitle tracks of one of Plex's `Part` entries, for the picker.

    Each is `{id, kind, key, index, codec, label, lang, forced, on}`. `kind`
    is how it reaches the glass: `file` (a text file of its own: a `key`
    under `/library/streams/`), `inside` (a text track in the film's file:
    its stream `index`) or `picture` (burned in by Plex). `on` is Plex's own
    "selected" for the account. A format that is none of these (closed
    captions carried in the picture, say) is not listed."""
    found: list[dict[str, Any]] = []
    for stream in part.get("Stream") or []:
        if not isinstance(stream, dict) or str(stream.get("streamType")) != "3":
            continue
        key = str(stream.get("key") or "")
        codec = str(stream.get("codec") or "").lower()
        ident = str(stream.get("id") or "")
        index = stream.get("index")
        if not ident.isdigit() or any(track["id"] == ident for track in found):
            continue
        if codec in PICTURE_CODECS:
            kind = "picture"
        elif codec not in TEXT_CODECS:
            continue
        elif key:
            if not key.startswith("/library/streams/"):
                continue
            kind = "file"
        elif isinstance(index, int) and not isinstance(index, bool) and 0 <= index < 1000:
            kind = "inside"
        else:
            continue
        found.append({
            "id": ident,
            "kind": kind,
            "key": key if kind == "file" else "",
            "index": index if kind == "inside" else None,
            "codec": codec,
            "label": _track_label(stream),
            "lang": str(stream.get("languageTag") or stream.get("languageCode") or "")[:16],
            "forced": bool(stream.get("forced")),
            "on": bool(stream.get("selected")),
        })
        if len(found) >= SUBTITLE_LIMIT:
            break
    # Two tracks a viewer could not tell apart are numbered.
    seen: dict[str, int] = {}
    for track in found:
        label = track["label"]
        seen[label] = seen.get(label, 0) + 1
        if label and seen[label] > 1:
            track["label"] = f"{label} {seen[label]}"
    return found


def audio_tracks(part: dict[str, Any], *, container: str = "") -> list[dict[str, Any]]:
    """The audio tracks of one of Plex's `Part` entries, for the picker.

    Each is `{id, codec, format, channels, label, lang, default, on, direct}`.
    `default` is the file's own flag (on one track at most: the first, where
    a file flags several), `on` is the one Plex would play (its
    "selected" for the account, else the file's default, else the first):
    exactly one track is `on`. `direct` is the one a browser plays when it is
    given the file as it is: the first it can decode, and in an MP4 the first
    of those the file has switched on."""
    found: list[dict[str, Any]] = []
    for stream in part.get("Stream") or []:
        if not isinstance(stream, dict) or str(stream.get("streamType")) != "2":
            continue
        ident = str(stream.get("id") or "")
        if not ident.isdigit() or any(track["id"] == ident for track in found):
            continue
        codec = str(stream.get("codec") or "").lower()
        profile = str(stream.get("profile") or "").lower()
        if codec == "dca" and profile == "ma":
            codec = "dca-ma"
        channels = stream.get("channels")
        if not isinstance(channels, int) or isinstance(channels, bool) or not 0 < channels <= 64:
            channels = None
        found.append({
            "id": ident,
            "codec": codec,
            "format": _AUDIO_FORMATS.get(codec, codec.upper())[:24],
            "channels": channels,
            "label": _sound_label(stream),
            "lang": str(stream.get("languageTag") or stream.get("languageCode") or "")[:16],
            "default": bool(stream.get("default")),
            "on": bool(stream.get("selected")),
            "direct": False,
        })
        if len(found) >= AUDIO_LIMIT:
            break
    if not found:
        return found
    chosen = (
        next((track for track in found if track["on"]), None)
        or next((track for track in found if track["default"]), None)
        or found[0]
    )
    for track in found:
        track["on"] = track is chosen
    # A codec Plex does not name is taken to play: the file's own says more.
    plays = [track for track in found if not track["codec"] or track["codec"] in DIRECT_AUDIO]
    if container.lower() in _MP4_FAMILY:
        plays = [track for track in plays if track["default"]] or plays
    if plays:
        plays[0]["direct"] = True
    # A file that flags several tracks (some flag every one) says nothing by
    # it: the picker would read "Default" on each row. A player left to itself
    # takes the first flagged one, so that one alone keeps the word.
    flagged = [track for track in found if track["default"]]
    for track in flagged[1:]:
        track["default"] = False
    seen: dict[str, int] = {}
    for track in found:
        label = track["label"]
        seen[label] = seen.get(label, 0) + 1
        if label and seen[label] > 1:
            track["label"] = f"{label} {seen[label]}"
    return found


_SRT_TIME = re.compile(r"(\d{1,2}:\d{2}:\d{2}),(\d{3})")


def to_webvtt(text: str, codec: str) -> str:
    """A subtitle file as WebVTT, which is what a browser's `<track>` reads.
    SubRip differs in its header and in the comma before the milliseconds."""
    body = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if codec in ("vtt", "webvtt") or body.lstrip().startswith("WEBVTT"):
        return body
    lines = [_SRT_TIME.sub(r"\1.\2", line) if "-->" in line else line for line in body.split("\n")]
    return "WEBVTT\n\n" + "\n".join(lines).strip("\n") + "\n"


def player_id(panel_id: str) -> str:
    """The name a screen's conversions are asked of Plex under (its client
    identifier): the screen's own, and never the one files are read under.
    Plex gives a client one playback, so a film's file read under the same
    name as a running conversion ends it (#260)."""
    return "homeframe-screen-" + hashlib.sha256(panel_id.encode()).hexdigest()[:16]


#: After a stop: how long to wait before asking Plex whether the conversion is
#: still listed, and how many times to ask (each ask that finds it ends it).
REAP_GRACE_S = 8.0
REAP_CHECKS = 2


@dataclass
class Ticket:
    """One Plex playback on one screen."""

    token: str
    panel_id: str
    rating_key: str
    title: str
    part_key: str
    container: str
    direct: bool
    duration_ms: int
    thumb: str = ""
    made_at: float = field(default_factory=time.monotonic)
    #: The conversion's name at Plex (its transcoder session), so a stop can
    #: end it: a new one for every conversion started.
    session: str = field(default_factory=lambda: secrets.token_hex(8))
    #: The playback's name at Plex (its session identifier), the same from
    #: the first moment to the stop, whatever conversions come and go: what
    #: Plex lists as playing, and what its position is reported under.
    playback: str = field(default_factory=lambda: secrets.token_hex(8))
    #: The screen's name at Plex for its conversions (`player_id`).
    player: str = ""
    last_timeline: float = 0.0
    #: The film's subtitle tracks (`subtitle_tracks`).
    subtitles: list[dict[str, Any]] = field(default_factory=list)
    #: Plex's own number for the file, which a subtitle choice is saved under.
    part_id: str = ""
    #: The picture track Plex burns into its conversion, when one is chosen.
    burn: str | None = None
    #: The subtitle track the viewer has (Off is None): what the picker
    #: shows, and what Plex is told with every choice so the two agree.
    shown: str | None = None
    #: The film's audio tracks (`audio_tracks`), and the one heard now: the
    #: file's own (`direct`) while the file plays as it is.
    audio: list[dict[str, Any]] = field(default_factory=list)
    heard: str = ""
    #: Which of the title's versions this is, for Plex's converter.
    media_index: int = 0

    def sound(self, stream_id: str) -> dict[str, Any] | None:
        return next((track for track in self.audio if track["id"] == stream_id), None)

    def as_it_is(self) -> bool:
        """Whether the file itself is what plays: the browser plays it,
        nothing is burned into the picture, and the sound heard is the one
        track of it a browser plays."""
        if not self.direct or self.burn is not None:
            return False
        track = self.sound(self.heard)
        return track is None or bool(track["direct"])

    def subtitle(self, stream_id: str) -> dict[str, Any] | None:
        return next((track for track in self.subtitles if track["id"] == stream_id), None)

    def as_player(self) -> dict[str, str]:
        """The headers of everything asked of Plex's converter for this
        playback (its decision, its stream, its stop) and of the position
        reported: the screen's own client name."""
        return {"X-Plex-Client-Identifier": self.player} if self.player else {}

    def expired(self, now: float) -> bool:
        return now - self.made_at > TICKET_HOURS * 3600


class WallWatchService:
    """The tickets, what each screen is playing, and the commands to it."""

    def __init__(
        self,
        *,
        panels: Any,
        directives: Any,
        plex: Callable[[], Any],
        tier_of: Callable[[Any], str],
        clock: Callable[[], float] = time.monotonic,
        extract: Callable[..., Any] = subtitle_extract.from_film,
        shelf: SubtitleCache | None = None,
    ) -> None:
        self._panels = panels
        self._directives = directives
        self._plex = plex
        self._tier_of = tier_of
        self._clock = clock
        self._lock = threading.Lock()
        self._tickets: dict[str, Ticket] = {}
        self._sessions: dict[str, dict[str, Any]] = {}
        self._extract = extract
        #: Whether a screen's sound may be played in rooms (#265), bound by
        #: core/context.py: off until the household turns the feature on.
        self.sound_rooms: Callable[[Any], bool] = lambda panel: False
        #: The background looks at ended conversions (`_reap`), kept so none is dropped.
        self._reaping: set[asyncio.Task[None]] = set()
        #: Tracks read out of films, by (file, stream): the newest `EXTRACTS_KEPT`.
        self._extracts: OrderedDict[tuple[str, str], str] = OrderedDict()
        #: The read each ticket is waiting for: one at a time per screen.
        self._extracting: dict[str, tuple[tuple[str, str], asyncio.Task[str]]] = {}
        #: The same tracks on disk, which a restart does not lose.
        self._shelf = shelf or SubtitleCache(None)
        #: Whole reads that failed: not started again for every part asked for.
        self._unreadable: set[tuple[str, str]] = set()
        #: media/youtube.py's service (#265), set once it exists: told what is
        #: sent to a screen and what its player calls it.
        self.youtube: Any = None

    def clock(self) -> float:
        return self._clock()

    # --- may this screen ---------------------------------------------------

    def capable(self, panel: Any) -> bool:
        try:
            return bool(capabilities_for(self._tier_of(panel)).onscreen_video)
        except Exception:  # noqa: BLE001 - not knowing is "no"
            return False

    def served(self, panel: Any) -> dict[str, Any] | None:
        """The hello's `watch`: the screen's settings where it may watch, else None."""
        settings = getattr(panel, "wall_watch", None)
        if panel is None or settings is None or not settings.enabled or not self.capable(panel):
            return None
        return {"youtube": bool(settings.youtube), "volume": int(settings.volume),
                # The CC choice for YouTube, the screen's own (#240).
                "youtube_captions": bool(settings.youtube_captions),
                # The household has "a screen's sound in rooms" on (#265,
                # music/screen_sound.py): the player asks whether this screen
                # can. Absent everywhere else.
                **({"sound_rooms": True} if self._sound_rooms(panel) else {})}

    def set_youtube_captions(self, panel_id: str, on: bool) -> bool:
        """The screen's CC for YouTube, pressed on the player: kept on the
        screen's record (#240), so it holds after the page's storage is
        cleared or the screen is set up again. Only where it may watch
        YouTube; the stored record is written only when it changes, and the
        page is not told again (it is the one that said so)."""
        panel = self._require(panel_id, youtube=True)
        on = bool(on)
        if panel.wall_watch.youtube_captions != on:
            self._panels.update(
                panel_id, {"wall_watch": {**panel.wall_watch.model_dump(), "youtube_captions": on}}
            )
        return on

    def _sound_rooms(self, panel: Any) -> bool:
        try:
            return bool(self.sound_rooms(panel))
        except Exception:  # noqa: BLE001 - not knowing is "no"
            return False

    def _require(self, panel_id: str, *, youtube: bool = False) -> Any:
        panel = self._panel(panel_id)
        if panel is None:
            raise WatchRefused("unknown_screen", "No such screen")
        if not self.capable(panel):
            raise WatchRefused("not_capable", "This screen cannot play video itself")
        settings = getattr(panel, "wall_watch", None)
        if settings is None or not settings.enabled:
            raise WatchRefused("off", "Watch on this screen is off")
        if youtube and not settings.youtube:
            raise WatchRefused("youtube_off", "YouTube is off for this screen")
        return panel

    def _panel(self, panel_id: str) -> Any:
        try:
            return self._panels.get(panel_id)
        except Exception:  # noqa: BLE001 - a store that raises for unknown ids
            return None

    # --- Plex ----------------------------------------------------------------

    async def play_plex(
        self, panel_id: str, *, media_type: str, title: str, year: int | None
    ) -> dict[str, Any]:
        """Find the title and mint its ticket: what the page plays from."""
        self._require(panel_id)
        plex = self._plex()
        if plex is None or not plex.configured:
            raise WatchRefused("plex_not_configured", "Plex is not set up")
        item = await plex.find_playable(media_type, title, year)
        if item is None:
            raise WatchRefused("not_found", f"{title} is not in the Plex library")
        async with plex.client() as client:
            found = await plex.get(client, f"/library/metadata/{item['rating_key']}")
        node = next((n for n in found.get("Metadata") or [] if isinstance(n, dict)), None)
        medias = [m for m in (node or {}).get("Media") or [] if isinstance(m, dict)]
        if node is None or not medias:
            raise WatchRefused("not_found", f"{title} has no file to play")
        media = next((m for m in medias if direct_playable(m)), medias[0])
        part = (media.get("Part") or [{}])[0]
        direct = direct_playable(media)
        container = str(part.get("container") or media.get("container") or "").lower()
        sounds = audio_tracks(part, container=container)
        if not direct:
            # Plex converts it whole, with the track it has selected.
            for track in sounds:
                track["direct"] = False
        heard = next((t["id"] for t in sounds if (t["direct"] if direct else t["on"])), "")
        texts = subtitle_tracks(part)
        shown = str(node.get("title") or item["title"])
        if node.get("type") == "episode" and node.get("grandparentTitle"):
            shown = f"{node['grandparentTitle']}: {shown}"
        ticket = Ticket(
            token=secrets.token_urlsafe(24),
            panel_id=panel_id,
            rating_key=str(item["rating_key"]),
            title=shown,
            part_key=str(part.get("key") or ""),
            container=container,
            direct=direct,
            duration_ms=int(node.get("duration") or media.get("duration") or 0),
            thumb=str(node.get("thumb") or ""),
            made_at=self._clock(),
            subtitles=texts,
            part_id=str(part.get("id") or ""),
            audio=sounds,
            heard=heard,
            media_index=medias.index(media),
            player=player_id(panel_id),
            # The one Plex has selected shows from the start.
            shown=next((track["id"] for track in texts if track["on"]), None),
        )
        with self._lock:
            replaced = self._drop_for(panel_id)
            self._tickets[ticket.token] = ticket
        for old in replaced:
            # A playback the page never said the end of: its conversion, if
            # one ran, is not left running at Plex.
            await self._stop_conversion(old, old.session)
        log.info("wall_watch_plex", panel=panel_id, direct=ticket.direct, key=ticket.rating_key)
        base = f"/api/media/here/{ticket.token}"
        return {
            "kind": "plex",
            "ticket": ticket.token,
            "title": ticket.title,
            **self._addresses(ticket),
            "poster": f"{base}/poster" if ticket.thumb else None,
            "duration_ms": ticket.duration_ms,
            # Where it was left (Plex's own resume point), unless that is the
            # last moments of it.
            "resume_ms": _resume(int(node.get("viewOffset") or 0), ticket.duration_ms),
            # The film's subtitle tracks, for the picker. A text track has a
            # WebVTT address under the ticket; a picture track has none (it
            # is asked for with `choose_subtitle`, and Plex burns it in).
            # `on` is the one Plex has selected for the account.
            "subtitles": [
                {
                    "id": track["id"],
                    "kind": "picture" if track["kind"] == "picture" else "text",
                    "src": (
                        None if track["kind"] == "picture"
                        else f"{base}/subtitles/{track['id']}.vtt"
                    ),
                    "label": track["label"],
                    "lang": track["lang"],
                    "forced": track["forced"],
                    "on": track["on"],
                    # Still to be read out of the film: the page asks for the
                    # part around where the film is, then for the whole.
                    **({"slow": True} if self._slow(ticket, track) else {}),
                }
                for track in ticket.subtitles
            ],
            # The film's audio tracks, for the same picker. `on` is the one
            # Plex would play; `direct` is the one the file itself gives a
            # browser. Any other is asked for with `choose_audio`.
            # `plays`: a track of the file a browser can decode. A browser
            # that lists a file's tracks itself (`audioTracks`) lists those,
            # in this order: how a screen whose browser plays no converted
            # stream still gets a choice (the page's `ownTracks`).
            "audio": [
                {
                    **{key: track[key] for key in
                       ("id", "label", "lang", "format", "channels", "default", "on", "direct")},
                    "plays": direct and (not track["codec"] or track["codec"] in DIRECT_AUDIO),
                }
                for track in ticket.audio
            ],
        }

    @staticmethod
    def _addresses(ticket: Ticket) -> dict[str, Any]:
        """Where the page plays the film from, as things stand: the file
        itself where the browser plays it as it is, nothing is burned in and
        its own sound is the one chosen, else Plex's converted stream.
        `fallback`: the converted stream, for a file the browser refuses
        after all."""
        base = f"/api/media/here/{ticket.token}"
        direct = ticket.as_it_is()
        return {
            "src": f"{base}/file" if direct else f"{base}/hls/start.m3u8",
            "hls": not direct,
            "fallback": f"{base}/hls/start.m3u8" if direct else None,
        }

    # --- subtitles ---------------------------------------------------------------

    async def choose_subtitle(
        self, token: str, panel_id: str, stream_id: str | None
    ) -> dict[str, Any]:
        """The viewer chose a track, or Off (`None`).

        The choice is saved in Plex for the title, as a Plex app saves it. A
        picture track is then burned in by Plex's converter: so the
        conversion is started anew (`restart`), from addresses that may have
        changed (a file that was playing as it is now comes converted, or
        the other way round). A text track is drawn by the page from its
        own WebVTT: nothing about the picture or a running conversion
        changes, and saving it in Plex is only for the next play."""
        ticket = self.ticket(token, panel_id)
        track = None
        if stream_id is not None:
            track = ticket.subtitle(stream_id)
            if track is None:
                raise WatchRefused("no_subtitles", "No such subtitles")
        picture = track is not None and track["kind"] == "picture"
        saved = await self._save_choice(ticket, subtitleStreamID=track["id"] if track else "0")
        if picture and not saved:
            # Plex would burn in whatever it had saved before, or nothing.
            raise WatchRefused("subtitles_failed", "Plex could not switch the subtitles")
        ticket.shown = track["id"] if track else None
        before = ticket.burn
        ticket.burn = track["id"] if picture and track else None
        restart = before != ticket.burn
        if restart:
            # The conversion that ran (if one did) has the old picture.
            await self._new_conversion(ticket)
        return {**self._addresses(ticket), "restart": restart}

    async def choose_audio(self, token: str, panel_id: str, stream_id: str) -> dict[str, Any]:
        """The viewer chose an audio track.

        A browser cannot be told which of a file's tracks to play, so any
        track but the file's own (`direct`) comes from Plex's conversion,
        which plays the track saved in Plex for the title: the choice is
        saved there, as a Plex app saves it, and the conversion is started
        anew (`restart`). Choosing the file's own track again goes back to
        the file as it is.

        The subtitles the viewer has are saved with it, in the same request:
        Plex left to itself may pick subtitles for a new audio language (its
        own language rules), which the picker would not show."""
        ticket = self.ticket(token, panel_id)
        track = ticket.sound(stream_id)
        if track is None:
            raise WatchRefused("no_audio", "No such audio track")
        saved = await self._save_choice(
            ticket, audioStreamID=track["id"], subtitleStreamID=ticket.shown or "0"
        )
        before = ticket.heard
        was_file = ticket.as_it_is()
        ticket.heard = track["id"]
        if not saved and not ticket.as_it_is():
            # Plex's conversion would play whatever it had saved before.
            ticket.heard = before
            raise WatchRefused("audio_failed", "Plex could not switch the audio")
        restart = before != ticket.heard
        if restart:
            await self._new_conversion(ticket, stop=not was_file)
        return {**self._addresses(ticket), "restart": restart}

    async def _save_choice(self, ticket: Ticket, **what: str) -> bool:
        """Save the title's selected tracks in Plex (`audioStreamID`,
        `subtitleStreamID`; "0" is no subtitles), as a Plex app does."""
        plex = self._plex()
        if plex is None or not ticket.part_id.isdigit():
            return False
        try:
            async with plex.client() as client:
                answer = await client.put(
                    f"/library/parts/{ticket.part_id}",
                    params={**what, "allParts": 1},
                )
            return answer.status_code < 400
        except Exception as exc:  # noqa: BLE001 - Plex away: said by the caller where it matters
            log.info("wall_watch_choice_failed", what=",".join(what), error=type(exc).__name__)
            return False

    async def _new_conversion(self, ticket: Ticket, *, stop: bool = True) -> None:
        """The next conversion is another one: the one that ran is ended at
        Plex, and the next start has a session of its own. The playback
        (`Ticket.playback`) stays the same."""
        if stop:
            await self._stop_conversion(ticket, ticket.session)
        ticket.session = secrets.token_hex(8)

    async def _stop_conversion(self, ticket: Ticket, session: str) -> None:
        plex = self._plex()
        if plex is None:
            return
        try:
            async with plex.client() as client:
                await client.get(
                    "/video/:/transcode/universal/stop",
                    params={"session": session}, headers=ticket.as_player(),
                )
        except Exception as exc:  # noqa: BLE001 - it ends by itself when nobody reads it
            log.info("wall_watch_stop_failed", error=type(exc).__name__)
        self._reap_later(ticket, session)

    def _reap_later(self, ticket: Ticket, session: str) -> None:
        """Some films keep the ended conversion running at Plex for minutes
        after a correct stop: look again in the background, and end it there
        if it is still listed. Never delays the stop's answer."""
        try:
            task = asyncio.get_running_loop().create_task(self._reap(ticket, session))
        except RuntimeError:
            return  # no loop: nothing to run it on
        self._reaping.add(task)
        task.add_done_callback(self._reaping.discard)

    async def _reap(self, ticket: Ticket, session: str) -> None:
        """Only the conversion this service started (`session` is the name it
        gave Plex): another client's is never listed under it, never touched."""
        plex = self._plex()
        if plex is None:
            return
        try:
            for _ in range(REAP_CHECKS):
                await asyncio.sleep(REAP_GRACE_S)
                async with plex.client() as client:
                    found = await plex.get(client, "/transcode/sessions")
                    listed = [
                        str(item.get("key") or "")
                        for item in (found or {}).get("TranscodeSession") or []
                        if isinstance(item, dict)
                    ]
                    ours = next((k for k in listed if k.rsplit("/", 1)[-1] == session), None)
                    if ours is None:
                        return
                    await client.delete(
                        f"/transcode/sessions/{session}", headers=ticket.as_player())
                log.info("wall_watch_conversion_reaped", panel=ticket.panel_id)
        except Exception as exc:  # noqa: BLE001 - Plex ends it by itself in the end
            log.info("wall_watch_reap_failed", error=type(exc).__name__)

    async def prepare(self, ticket: Ticket) -> None:
        """Ask Plex for its decision on the conversion about to start.

        Plex works out what a conversion carries (which audio track, whether
        a picture track is burned in, what is copied) when it is asked for
        its decision, from the tracks saved for the title at that moment,
        and keeps the answer for the client and the title. A start with no
        decision before it reuses the kept one: on a real server (#260) a
        new audio track or a picture subtitle saved a moment earlier, or
        twenty seconds earlier, was not in the stream. So every start has
        its decision first, with the same parameters and the same client
        name. A decision that cannot be had is not the end: the start that
        follows says what is wrong."""
        plex = self._plex()
        if plex is None:
            return
        try:
            async with plex.client() as client:
                answer = await client.get(
                    "/video/:/transcode/universal/decision",
                    params=self.hls_params(ticket), headers=ticket.as_player(),
                )
            decided = _decided(answer)
        except Exception as exc:  # noqa: BLE001 - the start itself says what is wrong
            log.info("wall_watch_decision_failed", error=type(exc).__name__)
            return
        if decided is None:
            log.info("wall_watch_decision_failed", status=answer.status_code)
            return
        sound, burned = decided
        wanted = ticket.heard if ticket.sound(ticket.heard) else ""
        if (wanted and sound and sound != wanted) or burned != ticket.burn:
            # What plays is not what the picker says: worth a line in the log.
            log.warning(
                "wall_watch_decision_differs",
                audio=sound == wanted or not wanted, burn=burned == ticket.burn,
            )

    @staticmethod
    def _track_key(ticket: Ticket, track: dict[str, Any]) -> tuple[str, str]:
        return (ticket.part_key, track["id"])

    def _kept(self, key: tuple[str, str], codec: str) -> str | None:
        """The whole track, if it was read out before: from memory, else
        from disk (and then in memory too)."""
        with self._lock:
            kept = self._extracts.get(key)
            if kept is not None:
                self._extracts.move_to_end(key)
                return kept
        kept = self._shelf.get((*key, codec))
        if kept is not None:
            self._keep(key, kept)
        return kept

    def _keep(self, key: tuple[str, str], text: str) -> None:
        with self._lock:
            self._extracts[key] = text
            self._extracts.move_to_end(key)
            while len(self._extracts) > EXTRACTS_KEPT:
                self._extracts.popitem(last=False)

    def _slow(self, ticket: Ticket, track: dict[str, Any]) -> bool:
        """A track inside the file that has not been read out yet."""
        if track["kind"] != "inside":
            return False
        key = self._track_key(ticket, track)
        with self._lock:
            if key in self._extracts:
                return False
        return not self._shelf.has((*key, track["codec"]))

    def _reading(
        self, ticket: Ticket, track: dict[str, Any], key: tuple[str, str]
    ) -> asyncio.Task[str]:
        """The whole read of this track, started if it is not running. One
        read at a time per screen: asking for another track drops the read
        still running for the last one."""
        with self._lock:
            running = self._extracting.get(ticket.token)
            if running is not None and running[0] != key:
                running[1].cancel()
                running = None
            if running is None:
                task = asyncio.ensure_future(self._read_inside(ticket, track, key))
                # Nobody may be waiting for it (the page has a part of the
                # track meanwhile): its failure is logged, never unheard.
                task.add_done_callback(_heard)
                self._extracting[ticket.token] = running = (key, task)
        return running[1]

    async def subtitle_inside(self, ticket: Ticket, track: dict[str, Any]) -> str:
        """A text track inside the film's file, as WebVTT: read out once and
        kept. One read at a time per screen: asking for another track drops
        the read still running for the last one."""
        key = self._track_key(ticket, track)
        kept = self._kept(key, track["codec"])
        if kept is not None:
            return kept
        # Shielded: a page that asks twice (a reload) shares the one read.
        task = self._reading(ticket, track, key)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.cancelled():
                raise  # the asker went away; the read carries on for the next ask
            raise subtitle_extract.ExtractFailed("dropped") from None

    async def subtitle_window(
        self, ticket: Ticket, track: dict[str, Any], at: float
    ) -> tuple[str, bool]:
        """The track for a film that is at `at` seconds, at once: the whole
        of it where it was read out before (`True`), else the part around
        that moment (`False`) while the whole is read in the background for
        the next ask. The part is a read of that part of the file only.

        A part that cannot be had (a file with no index to go by, a read too
        slow) is not the end: the whole track is waited for, as it was
        before there were parts."""
        key = self._track_key(ticket, track)
        kept = self._kept(key, track["codec"])
        if kept is not None:
            return kept, True
        if key not in self._unreadable:
            self._reading(ticket, track, key)
        try:
            text = await self._extract(
                subtitle_extract.plex_fetch(self._plex(), ticket.part_key), track["index"],
                codec=track["codec"], start=max(0.0, at - WINDOW_LEAD_S), length=WINDOW_S,
                timeout=WINDOW_TIMEOUT_S,
            )
        except subtitle_extract.ExtractFailed as exc:
            log.info("wall_watch_subtitles_part_failed", code=exc.code)
            return await self.subtitle_inside(ticket, track), True
        return text, False

    def subtitle_state(self, ticket: Ticket, track: dict[str, Any]) -> dict[str, bool]:
        """Where the whole read of a track stands, for a page showing a part
        of it: `ready` (ask for the track again, it is whole now) or
        `reading`. Neither: the read failed or was dropped, and the page
        goes on with parts."""
        key = self._track_key(ticket, track)
        with self._lock:
            ready = key in self._extracts
            running = self._extracting.get(ticket.token)
            reading = running is not None and running[0] == key
        ready = ready or self._shelf.has((*key, track["codec"]))
        return {"ready": ready, "reading": reading and not ready}

    async def _read_inside(
        self, ticket: Ticket, track: dict[str, Any], key: tuple[str, str]
    ) -> str:
        started = self._clock()
        try:
            text = await self._extract(
                subtitle_extract.plex_fetch(self._plex(), ticket.part_key), track["index"],
                codec=track["codec"],
            )
        except subtitle_extract.ExtractFailed:
            self._unreadable.add(key)
            raise
        finally:
            with self._lock:
                current = self._extracting.get(ticket.token)
                if current is not None and current[0] == key:
                    self._extracting.pop(ticket.token, None)
        log.info("wall_watch_subtitles_read", seconds=round(self._clock() - started, 1))
        self._keep(key, text)
        self._unreadable.discard(key)
        # A small file, written off the loop: the next play, and the next
        # start of this server, find it.
        await asyncio.to_thread(self._shelf.put, (*key, track["codec"]), text)
        return text

    def ticket(self, token: str, panel_id: str) -> Ticket:
        """The ticket, for the screen it was made for and nobody else."""
        with self._lock:
            found = self._tickets.get(token)
            if found is not None and found.expired(self._clock()):
                self._tickets.pop(token, None)
                found = None
        if found is None or not secrets.compare_digest(found.panel_id, panel_id):
            raise WatchRefused("no_ticket", "That playback is over")
        return found

    def _drop_for(self, panel_id: str) -> list[Ticket]:
        gone = [t for t in self._tickets.values() if t.panel_id == panel_id]
        for ticket in gone:
            self._tickets.pop(ticket.token, None)
            self._stop_reading(ticket.token)
        now = self._clock()
        for token in [k for k, t in self._tickets.items() if t.expired(now)]:
            self._tickets.pop(token, None)
            self._stop_reading(token)
        return gone

    def _stop_reading(self, token: str) -> None:
        """The playback is over: nobody waits for its subtitles. Called with
        the lock held, from the loop or from a worker thread (an admin route)."""
        running = self._extracting.pop(token, None)
        if running is None:
            return
        task = running[1]
        try:
            task.get_loop().call_soon_threadsafe(task.cancel)
        except RuntimeError:
            pass  # the loop is gone, and the read with it

    def hls_params(self, ticket: Ticket) -> dict[str, Any]:
        """Plex's universal transcoder, asked for HLS a browser plays: H.264
        and AAC in MPEG-TS, at the file's own size up to 1080p. With a picture
        subtitle chosen, the picture is always re-encoded, with the track Plex
        has saved for the title drawn into it. The sound is the audio track
        Plex has saved for the title (`choose_audio`), copied where it is AAC
        already and converted to it otherwise. Plex takes both from its
        decision (`prepare`), asked with these same parameters; it has no
        parameter that names a track (`audioStreamID` here is ignored)."""
        burn = ticket.burn is not None
        return {
            "path": f"/library/metadata/{ticket.rating_key}",
            "protocol": "hls",
            "session": ticket.session,
            "X-Plex-Session-Identifier": ticket.playback,
            "mediaIndex": ticket.media_index,
            "partIndex": 0,
            "directPlay": 0,
            "directStream": 0 if burn else 1,
            "directStreamAudio": 1,
            "fastSeek": 1,
            "copyts": 1,
            "videoResolution": "1920x1080",
            "maxVideoBitrate": 20000,
            "subtitles": "burn" if burn else "none",
            "X-Plex-Platform": "Chrome",
            "X-Plex-Client-Profile-Extra": (
                "add-transcode-target(type=videoProfile&context=streaming&protocol=hls"
                "&container=mpegts&videoCodec=h264&audioCodec=aac)"
            ),
        }

    # --- YouTube -------------------------------------------------------------

    def play_youtube(
        self, panel_id: str, link: str, *, by: str, title: str = "", channel: str = "",
        live: bool = False, captions: bool | None = None,
    ) -> dict[str, Any]:
        """Hand a YouTube video to a screen: the page embeds the official player.
        `title`, `channel` and `live` are what a search said of it (#265), for
        the player's first moment and the "recently played" row; `captions`
        whether it has any, where YouTube said (#240, media/youtube.py
        `captions_of`), for the player's CC button."""
        from homeframe.media.youtube_links import parse

        self._require(panel_id, youtube=True)
        # A video, a playlist or a video in one, in any form a link comes in
        # (media/youtube_links.py); only the ids go to the screen.
        found = parse(link)
        if found is None:
            raise WatchRefused("not_youtube", "That is not a YouTube video link")
        item: dict[str, Any] = {"kind": "youtube", "start_s": found.start_s}
        if found.video_id:
            item["video_id"] = found.video_id
        if found.list_id:
            item["list_id"] = found.list_id
        if title:
            item["title"] = title[:200]
        if live:
            item["live"] = True
        if captions is not None:
            item["captions"] = bool(captions)
        delivered = self._directives.send(
            panel_id, {"type": "watch", "action": "play", "item": item}
        )
        log.info("wall_watch_youtube", panel=panel_id, by=by, delivered=delivered)
        if not delivered:
            raise WatchRefused("offline", "The screen is not connected")
        self._tell_youtube("played", panel_id, {**item, "channel": channel})
        return item

    def _tell_youtube(self, what: str, *args: Any) -> None:
        """The "recently played" row (media/youtube.py), where there is one."""
        keeper = self.youtube
        if keeper is None:
            return
        try:
            getattr(keeper, what)(*args)
        except Exception:  # noqa: BLE001 - the row never fails a playback
            log.warning("wall_watch_youtube_row_failed", what=what)

    # --- what is playing, and telling it what to do -------------------------------

    def report(
        self, panel_id: str, state: dict[str, Any], *, ticket: str | None = None
    ) -> dict[str, Any]:
        """A screen's own account of what it plays; `idle` forgets it.
        `ticket` is the Plex playback the account is of: the last word of a
        playback that is over already (it failed and said so, then closed)
        does not end the one the screen has started since."""
        now = self._clock()
        kind = state.get("kind") if state.get("kind") in ("plex", "youtube") else None
        playing = state.get("state") if state.get("state") in STATES else "idle"
        with self._lock:
            if playing == "idle" and ticket and ticket not in self._tickets and any(
                t.panel_id == panel_id for t in self._tickets.values()
            ):
                return {"state": "idle"}
            if playing == "idle" or kind is None:
                self._sessions.pop(panel_id, None)
                self._drop_for(panel_id)
                return {"state": "idle"}
            session = {
                "kind": kind,
                "state": playing,
                "title": str(state.get("title") or "")[:200],
                "position_s": _number(state.get("position_s"), 0, 172_800),
                "duration_s": _number(state.get("duration_s"), 0, 172_800),
                "volume": int(_number(state.get("volume"), 0, 100)),
                "muted": bool(state.get("muted")),
                "at": now,
            }
            self._sessions[panel_id] = session
        if kind == "youtube" and session["title"]:
            self._tell_youtube("titled", panel_id, session["title"])
        return dict(session)

    def session(self, panel_id: str) -> dict[str, Any] | None:
        """What a screen is playing now, or None (never said, stopped, or silent)."""
        with self._lock:
            found = self._sessions.get(panel_id)
            if found is None:
                return None
            if self._clock() - found["at"] > STALE_S:
                self._sessions.pop(panel_id, None)
                return None
            out = dict(found)
        # Where it is by now, for a reader that draws a moving position.
        age = self._clock() - out.pop("at")
        if out["state"] == "playing":
            out["position_s"] = min(out["position_s"] + age, out["duration_s"] or 172_800)
        return out

    def sessions(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            ids = list(self._sessions)
        return {pid: found for pid in ids if (found := self.session(pid)) is not None}

    def command(self, panel_id: str, action: str, value: float | bool | None = None) -> bool:
        """Pause, resume, stop, seek (seconds), volume (0-100) or mute, from
        anywhere. True when a page received it."""
        if action not in COMMANDS:
            raise WatchRefused("bad_command", f"Unknown command {action!r}")
        directive: dict[str, Any] = {"type": "watch", "action": action}
        if action == "seek":
            directive["value"] = _number(value, 0, 172_800)
        elif action == "volume":
            directive["value"] = int(_number(value, 0, 100))
        elif action == "mute":
            directive["value"] = bool(value)
        return self._directives.send(panel_id, directive) > 0

    def settings_changed(self, panel: Any) -> None:
        """The screen's "Watch on this screen" changed in the admin: the page
        hears it now, and a screen it was switched off for stops playing."""
        served = self.served(panel)
        self._directives.send(
            panel.id, {"type": "watch", "action": "settings", "settings": served}
        )
        if served is None:
            with self._lock:
                self._drop_for(panel.id)
                self._sessions.pop(panel.id, None)


def _heard(task: asyncio.Task[str]) -> None:
    """A background read's end, so its failure is not an exception nobody
    took: said in the log once, by what kind it was."""
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        log.info("wall_watch_subtitles_read_failed",
                 code=getattr(exc, "code", type(exc).__name__))


def _decided(answer: Any) -> tuple[str, str | None] | None:
    """What Plex's decision says the conversion carries: the audio track's
    id and the picture track burned in (None for none). None where Plex
    did not answer with a decision."""
    if answer.status_code >= 400:
        return None
    try:
        container = answer.json().get("MediaContainer") or {}
        streams = [
            stream
            for node in container.get("Metadata") or []
            for media in node.get("Media") or []
            for part in media.get("Part") or []
            for stream in part.get("Stream") or []
        ]
    except (AttributeError, TypeError, ValueError):
        return None
    sound = next((str(s.get("id") or "") for s in streams if str(s.get("streamType")) == "2"), "")
    burned = next(
        (str(s.get("id") or "") for s in streams
         if str(s.get("streamType")) == "3" and s.get("decision") == "burn"),
        None,
    )
    return sound, burned


def _resume(offset_ms: int, duration_ms: int) -> int:
    if offset_ms < 60_000:
        return 0
    if duration_ms and offset_ms > duration_ms * 0.95:
        return 0
    return offset_ms


def _number(value: Any, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return low
    if number != number:  # NaN
        return low
    return max(low, min(high, number))
