"""YouTube on wall screens (#265): the ways in, and nothing of the playing.

Playback is YouTube's own embedded player in the screen's page
(frontend pages/wall-watch/player.js, media/wallwatch.py `play_youtube`); the
server never fetches, relays or keeps a video. This module is what sits
around that:

- **The switch.** "YouTube on wall screens" in the feature registry, off
  until a person turns it on. While it is off the Watch page has no YouTube
  part, nothing here answers, and nothing is kept. (Sending a link from a
  screen's admin page or from Home Assistant is #234's and is ruled by that
  screen's own "Allow YouTube videos", as before.)
- **Which screens.** Those that may play video themselves and allow YouTube
  (`screens`): what the phone's and another screen's "play on" lists.
- **Search, with the household's own key.** Optional: a YouTube Data API key
  entered in the admin, kept with the server's other secrets and never sent
  to a page. One search costs 100 of the key's daily units (10,000 by
  default), so an answer is kept for `SEARCH_KEPT_S`, the day's searches are
  counted and stop at `DAILY_SEARCHES`, and a key YouTube says is used up is
  left alone until the quota's own midnight (Pacific time). Only videos that
  may be embedded are asked for; playlists are a search of their own, asked
  only when somebody picks "Playlists". A result carries the address of YouTube's
  own small picture of the video (`thumbnail`), only ever on YouTube's
  picture host (`picture_url`).
- **Search pictures through this server (#240).** The page does not load a
  result's picture from YouTube itself: it asks this server
  (`GET /api/media/youtube/picture?url=`), which fetches it from YouTube's
  picture host and nowhere else (`picture_url`: https, `i.ytimg.com` or a
  numbered `iN.ytimg.com`, a video's picture path, no port, no sign-in, no
  query), never follows a redirect, takes at most `PICTURE_MOST_BYTES` of an
  image, and keeps the last `PICTURES_KEPT` in memory for `PICTURE_KEPT_S`.
  It is no open proxy: any other address is refused before anything is
  asked. So the screens and phones send YouTube nothing until a video plays.
- **Whether a video has captions (#240).** With the household's key, a
  video sent to a screen is looked up first (`captions_of`): `videos.list`
  (1 unit) says whether it has captions its uploader added; where it says
  none, `captions.list` (50 units, at most `DAILY_CAPTION_LISTS` a day) says
  whether YouTube made its own. The play's item then carries `captions`
  (true or false) and the player's CC button is hidden for a video without
  any. Without a key, past the day's lookups, or when YouTube does not
  answer in `CAPTIONS_WAIT_S`, nothing is said and the button is as before.
  An answer is kept in memory for the next play of the same video.
- **Recently played.** The last `RECENT_KEPT` videos sent to any screen, for
  the Watch page's row: the id, and the title once a search or the player
  has said it. An entry older than `RECENT_DAYS` is dropped (YouTube's
  developer policies allow its data to be kept for 30 days at most), and the
  row is cleared from the Watch page or the admin.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from homeframe.core.logging import get_logger
from homeframe.media.wallwatch import WatchRefused, youtube_id
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

FEATURE_ID = "youtube_wall"
RECORD_ID = "youtube_recent"
API_KEY = "youtube.api_key"  # noqa: S105 - key name, not a credential
API_BASE = "https://www.googleapis.com/youtube/v3"

RECENT_KEPT = 12
RECENT_DAYS = 30
SEARCH_RESULTS = 12
SEARCH_KEPT_S = 600
SEARCHES_KEPT = 40
#: 100 units each of the default 10,000 a day: a little is left for the key's check.
DAILY_SEARCHES = 90
#: Captions lookups (`captions_of`): `videos.list` at 1 unit each, `captions.list`
#: at 50; with the day's searches they stay under the default 10,000 units.
DAILY_CAPTION_LOOKUPS = 200
DAILY_CAPTION_LISTS = 15
CAPTIONS_KEPT = 300
CAPTIONS_WAIT_S = 3.0
#: Search pictures through this server (`picture`).
PICTURE_MOST_BYTES = 256 * 1024
PICTURES_KEPT = 120
PICTURE_KEPT_S = 24 * 3600
_PICTURE_TYPES = ("image/jpeg", "image/webp")
_QUOTA_ZONE = "America/Los_Angeles"
_TIMEOUT_S = 8.0


class YouTubeError(Exception):
    """A search that could not be had. `code` is what the page words."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _quota_day(now: datetime) -> str:
    """The day YouTube counts a key's units in: it starts at midnight Pacific."""
    try:
        zone: Any = ZoneInfo(_QUOTA_ZONE)
    except Exception:  # noqa: BLE001 - no zone data: UTC-8 is near enough to count by
        zone = timezone(timedelta(hours=-8))
    return now.astimezone(zone).date().isoformat()


#: The sizes `search.list` offers, the one a wall's row wants first: 320x180
#: is sharp at the row's size on a 1080p wall and a tenth of the largest.
_THUMBNAILS = ("medium", "high", "default")
#: YouTube's picture host: `i.ytimg.com` and its numbered twins, nothing else.
_PICTURE_HOST = re.compile(r"i[0-9]?\.ytimg\.com")
#: A video's picture: `/vi/<id>/mqdefault.jpg`, `/vi_webp/<id>/hqdefault_live.webp`.
_PICTURE_PATH = re.compile(r"/vi(_webp)?/[A-Za-z0-9_-]{11}/[A-Za-z0-9_]{1,40}\.(jpg|webp)")


def picture_url(url: Any) -> str | None:
    """`url` when it is one of YouTube's pictures of a video, else None:
    https, on YouTube's picture host, a video picture's path, and no port,
    sign-in, query or fragment, whatever it came from."""
    if not isinstance(url, str) or len(url) > 300:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        plain = parts.username is None and parts.password is None and parts.port is None
    except ValueError:
        return None
    if (
        parts.scheme == "https" and plain and _PICTURE_HOST.fullmatch(host)
        and parts.netloc == host and _PICTURE_PATH.fullmatch(parts.path)
        and not parts.query and not parts.fragment
    ):
        return url
    return None


def thumbnail_url(snippet: dict[str, Any]) -> str | None:
    """The address of YouTube's picture of a video, or None: only ever one
    `picture_url` takes, whatever the answer says."""
    offered = snippet.get("thumbnails")
    if not isinstance(offered, dict):
        return None
    for size in _THUMBNAILS:
        url = (offered.get(size) or {}).get("url") if isinstance(offered.get(size), dict) else None
        if picture_url(url):
            return url
    return None


_LIST_ID = re.compile(r"[A-Za-z0-9_-]{12,64}")


def _result(item: Any) -> dict[str, Any] | None:
    """One of `search.list`'s items as the page lists it, YouTube's words
    unchanged: a video (`video_id`) or a playlist (`list_id`)."""
    if not isinstance(item, dict):
        return None
    ident = item.get("id") if isinstance(item.get("id"), dict) else {}
    video = ident.get("videoId")
    listed = ident.get("playlistId")
    snippet = item.get("snippet") if isinstance(item.get("snippet"), dict) else {}
    if isinstance(listed, str) and _LIST_ID.fullmatch(listed) and not video:
        return {
            "list_id": listed,
            "title": str(snippet.get("title") or "")[:200],
            "channel": str(snippet.get("channelTitle") or "")[:120],
            "live": False,
            "thumbnail": thumbnail_url(snippet),
        }
    if not isinstance(video, str) or youtube_id(video) != video:
        return None
    return {
        "video_id": video,
        "title": str(snippet.get("title") or "")[:200],
        "channel": str(snippet.get("channelTitle") or "")[:120],
        "live": snippet.get("liveBroadcastContent") == "live",
        "thumbnail": thumbnail_url(snippet),
    }


def _ids(row: dict[str, Any]) -> dict[str, str]:
    """A recent row's video and list ids, whichever it has."""
    return {name: str(row[name]) for name in ("video_id", "list_id") if row.get(name)}


def _key(row: dict[str, Any]) -> str:
    """What makes a recent row the same play: its video, else its list."""
    ids = _ids(row)
    return ids.get("video_id") or (f"list:{ids['list_id']}" if ids.get("list_id") else "")


class YouTubeService:
    def __init__(
        self,
        *,
        collection: JsonCollection,
        secrets: SecretStore,
        wall_watch: Any,
        panels: Any,
        enabled: Callable[[], bool],
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._col = collection
        self._secrets = secrets
        self._watch = wall_watch
        self._panels = panels
        self._enabled = enabled
        self._transport = transport
        self._clock = clock
        self._lock = threading.Lock()
        self._answers: OrderedDict[str, tuple[float, list[dict[str, Any]]]] = OrderedDict()
        self._day = ""
        self._asked = 0
        self._used_up = False
        #: The video each screen was last sent: whose title its player then says.
        self._sent: dict[str, str] = {}
        #: Whether a video has captions, as YouTube said (`captions_of`).
        self._captions: OrderedDict[str, bool] = OrderedDict()
        self._looked = 0
        self._listed = 0
        #: Search pictures fetched (`picture`): url -> (when, bytes, type).
        self._pictures: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()

    # --- the switch, the key ---------------------------------------------------

    def enabled(self) -> bool:
        try:
            return bool(self._enabled())
        except Exception:  # noqa: BLE001 - not knowing is "off"
            return False

    def has_key(self) -> bool:
        return bool(self._secrets.get(API_KEY))

    def set_key(self, key: str) -> None:
        self._secrets.set(API_KEY, key.strip())
        with self._lock:
            self._answers.clear()
            self._used_up = False

    def clear_key(self) -> None:
        self._secrets.delete(API_KEY)
        with self._lock:
            self._answers.clear()

    async def check_key(self, key: str) -> None:
        """Ask YouTube one cheap thing (1 unit) with a key before it is kept."""
        await self._get("videos", {"part": "id", "chart": "mostPopular", "maxResults": 1}, key)

    # --- which screens -----------------------------------------------------------

    def screens(self) -> list[dict[str, str]]:
        """The screens a video can be sent to: capable, watching on, YouTube allowed."""
        found = []
        for panel in self._panels.list():
            served = self._watch.served(panel)
            if served and served.get("youtube"):
                name = str(getattr(panel, "name", "") or panel.id)
                found.append({"id": str(panel.id), "name": name})
        return sorted(found, key=lambda screen: screen["name"].casefold())

    def status(self) -> dict[str, Any]:
        if not self.enabled():
            return {"on": False, "search": False, "screens": [], "recent": []}
        return {"on": True, "search": self.has_key(), "screens": self.screens(),
                "recent": self.recent()}

    # --- play ----------------------------------------------------------------------

    def play(self, panel_id: str, link: str, *, by: str, title: str = "", channel: str = "",
             live: bool = False, captions: bool | None = None) -> dict[str, Any]:
        if not self.enabled():
            raise WatchRefused("youtube_feature_off", "YouTube on wall screens is off")
        said: dict[str, Any] = {"title": title, "channel": channel, "live": live}
        if captions is not None:
            said["captions"] = captions
        return self._watch.play_youtube(panel_id, link, by=by, **said)

    # --- recently played -------------------------------------------------------------

    def _stored(self) -> list[dict[str, Any]]:
        try:
            rows = self._col.get(RECORD_ID).get("recent") or []
        except RecordNotFound:
            return []
        return [row for row in rows if isinstance(row, dict) and _key(row)]

    def _keep(self, rows: list[dict[str, Any]]) -> None:
        self._col.put(RECORD_ID, {"id": RECORD_ID, "recent": rows[:RECENT_KEPT]})

    def recent(self) -> list[dict[str, Any]]:
        oldest = self._clock() - RECENT_DAYS * 86_400
        return [
            {**_ids(row), "title": str(row.get("title") or ""),
             "channel": str(row.get("channel") or ""), "live": bool(row.get("live"))}
            for row in self._stored() if float(row.get("at") or 0) >= oldest
        ]

    def played(self, panel_id: str, item: dict[str, Any]) -> None:
        """A video was sent to a screen (media/wallwatch.py), by any way in."""
        video = _key(item)
        if not video or not self.enabled():
            return
        with self._lock:
            # A list's row keeps the list's name: the player says each video's.
            if video.startswith("list:"):
                self._sent.pop(panel_id, None)
            else:
                self._sent[panel_id] = video
            oldest = self._clock() - RECENT_DAYS * 86_400
            rows = [row for row in self._stored() if float(row.get("at") or 0) >= oldest]
            before = next((row for row in rows if _key(row) == video), {})
            entry = {
                **_ids(item),
                "title": str(item.get("title") or before.get("title") or "")[:200],
                "channel": str(item.get("channel") or before.get("channel") or "")[:120],
                "live": bool(item.get("live") or before.get("live")),
                "at": self._clock(),
            }
            self._keep([entry, *(row for row in rows if _key(row) != video)])

    def titled(self, panel_id: str, title: str) -> None:
        """The screen's player said what it plays: the row gets its title."""
        title = (title or "").strip()[:200]
        with self._lock:
            video = self._sent.get(panel_id)
            if not video or not title or not self.enabled():
                return
            rows = self._stored()
            for row in rows:
                if _key(row) == video and row.get("title") != title:
                    row["title"] = title
                    self._keep(rows)
                    break

    def clear_recent(self) -> None:
        with self._lock:
            self._sent.clear()
            self._keep([])

    # --- search ----------------------------------------------------------------------

    def _count(self) -> None:
        day = _quota_day(datetime.fromtimestamp(self._clock(), tz=UTC))
        if day != self._day:
            self._day, self._asked, self._used_up = day, 0, False
            self._looked = self._listed = 0

    async def search(self, query: str, kind: str = "video") -> list[dict[str, Any]]:
        """Videos that may be embedded, or (`kind="playlist"`) playlists: one
        search each, asked only when somebody picks it (100 units either way)."""
        if not self.enabled():
            raise YouTubeError("off", "YouTube on wall screens is off")
        key = self._secrets.get(API_KEY)
        if not key:
            raise YouTubeError("no_key", "No YouTube API key is set")
        words = " ".join((query or "").split())[:100]
        if len(words) < 2:
            return []
        kind = "playlist" if kind == "playlist" else "video"
        asked = f"{kind}:{words.casefold()}"
        now = self._clock()
        with self._lock:
            self._count()
            kept = self._answers.get(asked)
            if kept and now - kept[0] < SEARCH_KEPT_S:
                self._answers.move_to_end(asked)
                return [dict(row) for row in kept[1]]
            if self._used_up or self._asked >= DAILY_SEARCHES:
                raise YouTubeError("quota", "Today's YouTube searches are used up")
            self._asked += 1
        params: dict[str, Any] = {
            "part": "snippet", "type": kind, "safeSearch": "moderate",
            "maxResults": SEARCH_RESULTS, "q": words,
        }
        if kind == "video":
            # Only asked of videos: YouTube refuses it with any other type.
            params["videoEmbeddable"] = "true"
        body = await self._get("search", params, key)
        found = [row for row in map(_result, body.get("items") or []) if row]
        with self._lock:
            self._answers[asked] = (now, found)
            while len(self._answers) > SEARCHES_KEPT:
                self._answers.popitem(last=False)
        return [dict(row) for row in found]

    # --- whether a video has captions ------------------------------------------------

    async def captions_of(self, video: str) -> bool | None:
        """Whether `video` has captions, any kind, as YouTube says; None when
        that cannot be known now (off, no key, the day's lookups used, no
        answer in time). Never raises: a play never waits on it for long."""
        if not self.enabled() or youtube_id(video) != video:
            return None
        key = self._secrets.get(API_KEY)
        if not key:
            return None
        with self._lock:
            if video in self._captions:
                self._captions.move_to_end(video)
                return self._captions[video]
            self._count()
            if self._used_up or self._looked >= DAILY_CAPTION_LOOKUPS:
                return None
            self._looked += 1
        try:
            async with asyncio.timeout(CAPTIONS_WAIT_S):
                found = await self._captions_asked(video, key)
        except (YouTubeError, TimeoutError):
            return None
        if found is not None:
            with self._lock:
                self._captions[video] = found
                while len(self._captions) > CAPTIONS_KEPT:
                    self._captions.popitem(last=False)
        return found

    async def _captions_asked(self, video: str, key: str) -> bool | None:
        body = await self._get("videos", {"part": "contentDetails", "id": video}, key)
        said = next((
            (item.get("contentDetails") or {}).get("caption")
            for item in body.get("items") or []
            if isinstance(item, dict) and item.get("id") == video
            and isinstance(item.get("contentDetails"), dict)
        ), None)
        if said == "true":
            return True
        if said != "false":
            return None
        # None its uploader added: YouTube may have made its own (50 units).
        with self._lock:
            if self._listed >= DAILY_CAPTION_LISTS:
                return None
            self._listed += 1
        tracks = await self._get("captions", {"part": "snippet", "videoId": video}, key)
        items = tracks.get("items")
        return bool(items) if isinstance(items, list) else None

    # --- search pictures, through this server ----------------------------------------

    async def picture(self, url: str) -> tuple[bytes, str]:
        """One of YouTube's pictures of a video, as (bytes, type): fetched from
        YouTube's picture host only, kept a while, capped in size. Raises
        YouTubeError: `off`, `not_a_picture` (any other address: nothing is
        asked), `unreachable`."""
        if not self.enabled():
            raise YouTubeError("off", "YouTube on wall screens is off")
        if picture_url(url) is None:
            raise YouTubeError("not_a_picture", "Not one of YouTube's pictures")
        now = self._clock()
        with self._lock:
            kept = self._pictures.get(url)
            if kept and now - kept[0] < PICTURE_KEPT_S:
                self._pictures.move_to_end(url)
                return kept[1], kept[2]
        body, kind = await self._fetch_picture(url)
        with self._lock:
            self._pictures[url] = (now, body, kind)
            while len(self._pictures) > PICTURES_KEPT:
                self._pictures.popitem(last=False)
        return body, kind

    async def _fetch_picture(self, url: str) -> tuple[bytes, str]:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=_TIMEOUT_S, follow_redirects=False
            ) as client, client.stream("GET", url) as answer:
                kind = answer.headers.get("content-type", "").split(";")[0].strip().lower()
                if answer.status_code != 200 or kind not in _PICTURE_TYPES:
                    raise YouTubeError("unreachable", "YouTube did not give the picture")
                said = answer.headers.get("content-length", "")
                if said.isdigit() and int(said) > PICTURE_MOST_BYTES:
                    raise YouTubeError("unreachable", "The picture is too large")
                body = bytearray()
                async for chunk in answer.aiter_bytes():
                    body += chunk
                    if len(body) > PICTURE_MOST_BYTES:
                        raise YouTubeError("unreachable", "The picture is too large")
        except httpx.HTTPError as exc:
            log.info("youtube_picture_unreachable", kind=type(exc).__name__)
            raise YouTubeError("unreachable", "YouTube did not give the picture") from None
        return bytes(body), kind

    async def _get(self, what: str, params: dict[str, Any], key: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=_TIMEOUT_S) as client:
                answer = await client.get(f"{API_BASE}/{what}", params={**params, "key": key})
        except httpx.HTTPError as exc:
            # The exception's own text carries the address, and the key in it.
            log.warning("youtube_unreachable", kind=type(exc).__name__)
            raise YouTubeError("unreachable", "YouTube did not answer") from None
        if answer.status_code == 200:
            try:
                body = answer.json()
            except ValueError:
                body = None
            if isinstance(body, dict):
                return body
            raise YouTubeError("unreachable", "YouTube's answer could not be read")
        reason = ""
        try:
            errors = answer.json().get("error", {}).get("errors") or [{}]
            reason = str(errors[0].get("reason") or "")
        except (ValueError, AttributeError, IndexError, TypeError):
            reason = ""
        log.warning("youtube_refused", status=answer.status_code, reason=reason[:40])
        if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
            with self._lock:
                self._count()
                self._used_up = True
            raise YouTubeError("quota", "Today's YouTube searches are used up")
        if answer.status_code in (400, 401, 403):
            raise YouTubeError("bad_key", "YouTube did not accept the API key")
        raise YouTubeError("unreachable", "YouTube did not answer")
