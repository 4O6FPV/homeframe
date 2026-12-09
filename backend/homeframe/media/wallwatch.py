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
- **Subtitles, the simple case only.** A subtitle Plex keeps as a text file
  of its own beside the film (SubRip or WebVTT: a stream with a `key`) is
  offered to the page as WebVTT under the ticket, for the player's one
  on/off button. Subtitles inside the film's file, and picture subtitles
  (PGS, VobSub), are not offered: they would need Plex to burn them into a
  converted picture, which changes the choice saved in the Plex account.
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

import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from homeframe.core.logging import get_logger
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

#: Subtitle formats passed on: text files, served to the page as WebVTT.
SUBTITLE_CODECS = frozenset({"srt", "subrip", "vtt", "webvtt"})
#: No film has more subtitle files than this worth listing; a subtitle file
#: larger than `SUBTITLE_BYTES` is not one.
SUBTITLE_LIMIT = 12
SUBTITLE_BYTES = 2_000_000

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
    """Whether one of Plex's `Media` entries plays in the browser as it is."""
    part = (media.get("Part") or [{}])[0]
    container = str(part.get("container") or media.get("container") or "").lower()
    video = str(media.get("videoCodec") or "").lower()
    audio = str(media.get("audioCodec") or "").lower()
    return (
        container in DIRECT_CONTAINERS
        and video in DIRECT_VIDEO
        and (not audio or audio in DIRECT_AUDIO)
        and bool(part.get("key"))
    )


def subtitle_tracks(part: dict[str, Any]) -> list[dict[str, Any]]:
    """The subtitles of one of Plex's `Part` entries that can be passed on:
    text files of their own (a `key` under `/library/streams/`), SubRip or
    WebVTT. Each is `{id, key, codec, label, lang, on}`; `on` is Plex's own
    "selected" for the account."""
    found: list[dict[str, Any]] = []
    for stream in part.get("Stream") or []:
        if not isinstance(stream, dict) or str(stream.get("streamType")) != "3":
            continue
        key = str(stream.get("key") or "")
        codec = str(stream.get("codec") or "").lower()
        ident = str(stream.get("id") or "")
        if not key.startswith("/library/streams/") or codec not in SUBTITLE_CODECS:
            continue
        if not ident.isdigit() or any(track["id"] == ident for track in found):
            continue
        label = stream.get("displayTitle") or stream.get("title") or stream.get("language") or ""
        found.append({
            "id": ident,
            "key": key,
            "codec": codec,
            "label": str(label)[:80],
            "lang": str(stream.get("languageTag") or stream.get("languageCode") or "")[:16],
            "on": bool(stream.get("selected")),
        })
        if len(found) >= SUBTITLE_LIMIT:
            break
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
    #: The transcoder session's name at Plex, so a stop can end it.
    session: str = field(default_factory=lambda: secrets.token_hex(8))
    last_timeline: float = 0.0
    #: The subtitle files that can be passed on (`subtitle_tracks`).
    subtitles: list[dict[str, Any]] = field(default_factory=list)

    def subtitle(self, stream_id: str) -> dict[str, Any] | None:
        return next((track for track in self.subtitles if track["id"] == stream_id), None)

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
    ) -> None:
        self._panels = panels
        self._directives = directives
        self._plex = plex
        self._tier_of = tier_of
        self._clock = clock
        self._lock = threading.Lock()
        self._tickets: dict[str, Ticket] = {}
        self._sessions: dict[str, dict[str, Any]] = {}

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
        return {"youtube": bool(settings.youtube), "volume": int(settings.volume)}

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
        shown = str(node.get("title") or item["title"])
        if node.get("type") == "episode" and node.get("grandparentTitle"):
            shown = f"{node['grandparentTitle']}: {shown}"
        ticket = Ticket(
            token=secrets.token_urlsafe(24),
            panel_id=panel_id,
            rating_key=str(item["rating_key"]),
            title=shown,
            part_key=str(part.get("key") or ""),
            container=str(part.get("container") or media.get("container") or "").lower(),
            direct=direct_playable(media),
            duration_ms=int(node.get("duration") or media.get("duration") or 0),
            thumb=str(node.get("thumb") or ""),
            made_at=self._clock(),
            subtitles=subtitle_tracks(part),
        )
        with self._lock:
            self._drop_for(panel_id)
            self._tickets[ticket.token] = ticket
        log.info("wall_watch_plex", panel=panel_id, direct=ticket.direct, key=ticket.rating_key)
        base = f"/api/media/here/{ticket.token}"
        return {
            "kind": "plex",
            "ticket": ticket.token,
            "title": ticket.title,
            # The file itself where the browser plays it as it is, else Plex's
            # converted stream. `fallback`: the converted stream, for a file
            # the browser refuses after all.
            "src": f"{base}/file" if ticket.direct else f"{base}/hls/start.m3u8",
            "hls": not ticket.direct,
            "fallback": f"{base}/hls/start.m3u8" if ticket.direct else None,
            "poster": f"{base}/poster" if ticket.thumb else None,
            "duration_ms": ticket.duration_ms,
            # Where it was left (Plex's own resume point), unless that is the
            # last moments of it.
            "resume_ms": _resume(int(node.get("viewOffset") or 0), ticket.duration_ms),
            # Subtitle files Plex keeps beside the film, as WebVTT under the
            # ticket; `on` is the one Plex has selected for the account.
            "subtitles": [
                {
                    "id": track["id"],
                    "src": f"{base}/subtitles/{track['id']}.vtt",
                    "label": track["label"],
                    "lang": track["lang"],
                    "on": track["on"],
                }
                for track in ticket.subtitles
            ],
        }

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
        now = self._clock()
        for token in [k for k, t in self._tickets.items() if t.expired(now)]:
            self._tickets.pop(token, None)
        return gone

    def hls_params(self, ticket: Ticket) -> dict[str, Any]:
        """Plex's universal transcoder, asked for HLS a browser plays: H.264
        and AAC in MPEG-TS, at the file's own size up to 1080p."""
        return {
            "path": f"/library/metadata/{ticket.rating_key}",
            "protocol": "hls",
            "session": ticket.session,
            "mediaIndex": 0,
            "partIndex": 0,
            "directPlay": 0,
            "directStream": 1,
            "directStreamAudio": 1,
            "fastSeek": 1,
            "copyts": 1,
            "videoResolution": "1920x1080",
            "maxVideoBitrate": 20000,
            "subtitles": "none",
            "X-Plex-Platform": "Chrome",
            "X-Plex-Client-Profile-Extra": (
                "add-transcode-target(type=videoProfile&context=streaming&protocol=hls"
                "&container=mpegts&videoCodec=h264&audioCodec=aac)"
            ),
        }

    # --- YouTube -------------------------------------------------------------

    def play_youtube(self, panel_id: str, link: str, *, by: str) -> dict[str, Any]:
        """Hand a YouTube video to a screen: the page embeds the official player."""
        self._require(panel_id, youtube=True)
        video = youtube_id(link)
        if video is None:
            raise WatchRefused("not_youtube", "That is not a YouTube video link")
        item = {"kind": "youtube", "video_id": video, "start_s": youtube_start(link)}
        delivered = self._directives.send(
            panel_id, {"type": "watch", "action": "play", "item": item}
        )
        log.info("wall_watch_youtube", panel=panel_id, by=by, delivered=delivered)
        if not delivered:
            raise WatchRefused("offline", "The screen is not connected")
        return item

    # --- what is playing, and telling it what to do -------------------------------

    def report(self, panel_id: str, state: dict[str, Any]) -> dict[str, Any]:
        """A screen's own account of what it plays; `idle` forgets it."""
        now = self._clock()
        kind = state.get("kind") if state.get("kind") in ("plex", "youtube") else None
        playing = state.get("state") if state.get("state") in STATES else "idle"
        with self._lock:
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
