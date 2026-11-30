"""Music Assistant — search the library, play it somewhere.

Music Assistant runs as its own service here, not as a Home Assistant add-on:
`/info` on the live server reports `homeassistant_addon: false`, version
2.9.0b9, listening on `192.0.2.10:8095`. Home Assistant *also* has the
Music Assistant integration installed, which bridges some of it into services —
but that bridge is a lossy view of the real thing. It cannot browse the
library, cannot read a queue, and its search has to be addressed by a config
entry id rather than by asking the server.

So this talks to the server directly, over its own WebSocket API. That does
cost a second endpoint and a second credential, which is a real cost — it is
another thing to configure, another thing that can be unreachable, and another
thing to notice when a hostname changes. It buys the whole API instead of the
part Home Assistant chose to expose, and for a music screen that is the
difference between "play this track" and "browse what we own".

**Authentication.** Version 2.9 requires it: an unauthenticated socket answers
every command with `error_code 20, Authentication required`. The handshake is a
single `auth` command carrying a `token`, generated in the Music Assistant UI.
It is stored in the same secret store as the Home Assistant and Frigate
credentials rather than in the config record, so it is never returned by an API
that lists configuration.

**One connection, not one per request.** A search opens no socket of its own:
the client keeps a single authenticated connection and multiplexes commands
over it by `message_id`, reconnecting when it drops. A wall panel searching
while music is playing would otherwise open and authenticate a socket per
keystroke.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)

# What a search can come back with, ordered as a person scans them rather than
# as the server returns them: you are usually looking for a song, occasionally
# an artist, and almost never an audiobook.
#
# The live server also returns `genres`, deliberately left out. A genre is a
# filter rather than a thing you play off a search box, and on a panel it would
# push the track you were actually looking for below the fold.
RESULT_KINDS = ("tracks", "artists", "albums", "playlists", "radio", "podcasts", "audiobooks")

# Long enough for a cold search across several providers — the live server
# takes upward of thirty seconds when Spotify is slow — and short enough that a
# panel does not sit on a spinner forever.
COMMAND_TIMEOUT = 60.0
CONNECT_TIMEOUT = 10.0

# Error codes the server sends. Only the ones we act on differently.
ERROR_AUTH_REQUIRED = 20
ERROR_INVALID_TOKEN = 23

# Our own codes that mean "there is no server to ask": nothing configured, the
# socket refused or dropped, a token the server will not take, or a command
# that never came back. A shelf lost to one of these is not an empty shelf,
# and the shelves after it cannot do any better — see `library`.
NO_SERVER_CODES = frozenset({
    "not_configured", "bad_config", "not_connected", "invalid_token", "auth_required",
    "timeout",
})


#: What the admin is told, by MusicError code, when a save could not prove the
#: connection. The error's own message can carry Music Assistant's or the socket
#: library's text, which a person is not shown.
SAID = {
    "not_configured": "Music Assistant is not configured",
    "bad_config": "The Music Assistant address must start with http:// or https://",
    "not_connected": "Could not reach Music Assistant",
    "timeout": "Music Assistant took too long to answer",
    "invalid_token": "Music Assistant rejected the token",
    "auth_required": "Music Assistant needs a token",
    "provider_auth": "A music service needs signing in again in Music Assistant",
    "rejected": "Music Assistant refused the request",
}


def said(code: str) -> tuple[str, str]:
    """(code, sentence) for a MusicError's code: a known code and its SAID
    sentence, or a general one. Both come from the table, never the error."""
    for known, sentence in SAID.items():
        if known == code:
            return known, sentence
    return "music_error", "Music Assistant did not answer"


class MusicError(Exception):
    """Music Assistant could not answer. Carries something a panel can show."""

    def __init__(self, message: str, *, code: str = "music_error") -> None:
        self.code = code
        super().__init__(message)


def _artists(item: dict) -> list[str]:
    return [a.get("name", "") for a in item.get("artists") or [] if a.get("name")]


def _image(item: dict) -> str | None:
    """The picture, wherever this server put it.

    On the live server (2.9.0b9) a search result's top-level `image` is null and
    the artwork is in `metadata.images[]` as a list of `{type, path, provider}`.
    Older shapes put a plain string or an object at `image`. All three are read
    here rather than at three call sites, because a missing picture is a grey
    placeholder on a wall that nobody would think to report.
    """
    direct = item.get("image")
    if isinstance(direct, str) and direct:
        return direct
    if isinstance(direct, dict) and direct.get("path"):
        return str(direct["path"])
    images = (item.get("metadata") or {}).get("images") or []
    for image in images:
        if isinstance(image, dict) and image.get("path"):
            return str(image["path"])
    return None


def normalise(item: dict, kind: str) -> dict:
    """One result, as the panel wants it.

    Deliberately narrow. The server returns provider mappings, favourites,
    fanart, versions and sort names; a panel needs a name, who made it, a
    picture and the uri to play. Passing the whole object through would put the
    server's schema in our wire format, and it would change under us.
    """
    album = item.get("album") or {}
    return {
        "uri": item.get("uri", ""),
        "name": item.get("name", ""),
        "kind": item.get("media_type") or kind.rstrip("s"),
        "artist": ", ".join(_artists(item)) or (album.get("name") or ""),
        "album": album.get("name") or "",
        "image": _image(item),
        "explicit": bool(item.get("explicit")),
    }


class MusicAssistant:
    """A single authenticated connection to the Music Assistant server."""

    def __init__(self, credentials, *, connect=None) -> None:
        """
        `credentials` is a callable returning `(base_url, token)` rather than
        two strings, because the server can be reconfigured while the process
        is running. Capturing them at construction would leave this talking to
        the old host until a restart.
        """
        self._credentials = credentials
        self._connect = connect or self._default_connect
        self._socket = None
        self._pending: dict[str, asyncio.Future] = {}
        self._reader: asyncio.Task | None = None
        self._next_id = 0
        self._lock = asyncio.Lock()
        self._info: dict = {}
        # Music Assistant pushes its own events (player_updated, queue_updated,
        # queue_time_updated, ...) on the same socket once it is authenticated:
        # the server subscribes every authenticated connection itself
        # (webserver/websocket_client.py `_subscribe_to_events`, MA 2.11), so
        # there is no subscribe command to send, only frames to stop dropping.
        # Music mode (music/mode.py) listens here.
        self._listeners: list = []
        self._on_connect: list = []
        self._on_disconnect: list = []

    @property
    def configured(self) -> bool:
        base_url, token = self._credentials()
        return bool(base_url and token)

    @property
    def server_info(self) -> dict:
        """What the server we are connected to *right now* said about itself.

        Empty when there is no connection, which is a real answer rather than a
        gap: the only thing that can vouch for a version is a live socket to the
        server that gave it. See `_ensure` for the upgrade that paid for that.
        """
        return dict(self._info)

    @property
    def connected(self) -> bool:
        return self._socket is not None

    def listen(self, callback) -> None:
        """Hear every event frame (`{"event", "object_id", "data"}`). Called on the
        read loop: it must not block. An exception in one listener is logged and
        does not stop the others or the loop."""
        self._listeners.append(callback)

    def on_connect(self, callback) -> None:
        """Called after each successful (re)authentication: a listener that keeps
        a picture of the server must re-read it, since events sent while we were
        away are gone for good."""
        self._on_connect.append(callback)

    def on_disconnect(self, callback) -> None:
        self._on_disconnect.append(callback)

    def _emit(self, callbacks: list, *args) -> None:
        for callback in list(callbacks):
            try:
                callback(*args)
            except Exception:  # noqa: BLE001 - one bad listener must not stop the socket
                log.exception("music_listener_failed")

    # --- connection --------------------------------------------------------

    @staticmethod
    async def _default_connect(url: str):
        # The token is the first command: a handshake redirected to another
        # host would hand it over, so redirects are followed on the same host only.
        from homeframe.core.redirects import same_host_connect

        return await same_host_connect(url, open_timeout=CONNECT_TIMEOUT)

    def _socket_url(self, base_url: str) -> str:
        url = base_url.rstrip("/")
        if url.startswith("https://"):
            return "wss://" + url[len("https://"):] + "/ws"
        if url.startswith("http://"):
            return "ws://" + url[len("http://"):] + "/ws"
        # No scheme is a configuration mistake worth naming, not something to
        # guess at — guessing wrong produces a connection error that blames the
        # network for a typo.
        raise MusicError("Music Assistant URL must start with http:// or https://",
                         code="bad_config")

    async def _ensure(self):
        if self._socket is not None:
            return self._socket
        async with self._lock:
            if self._socket is not None:
                return self._socket
            base_url, token = self._credentials()
            if not base_url or not token:
                raise MusicError("Music Assistant is not configured", code="not_configured")

            try:
                socket = await self._connect(self._socket_url(base_url))
            except MusicError:
                raise
            except Exception as exc:  # noqa: BLE001 — any transport failure is the same here
                raise MusicError(f"Could not reach Music Assistant: {exc}",
                                 code="not_connected") from exc

            # The server introduces itself before anything is asked of it, and
            # that introduction describes *this* connection — never the one
            # before it. Music Assistant on 192.0.2.10:8095 was upgraded in
            # place from 2.9.0b9 to 2.10.0b10 (schema_version 30 to 41) and its
            # container recreated, so our socket dropped. Commands recovered:
            # `/api/music/players` and `/api/music/library` both came back with
            # fresh data from the new server. `/api/music/status` did not — it
            # opens no socket of its own, so it went on answering
            # `{"available":true,"server":"2.9.0b9"}`, naming a build that no
            # longer existed anywhere, and nothing it does would ever have
            # corrected that.
            #
            # Two rules came out of it. This is the first: a handshake replaces
            # what we know about the server, and the old value is dropped
            # *before* the new one is asked for rather than merely overwritten
            # once it arrives — a reconnect that fails halfway, the recreated
            # container accepting a socket a moment before it can speak on it,
            # must leave us saying nothing rather than repeating something that
            # was true of a server that is gone. The second rule is in
            # `_read_loop`: what we know dies with the connection that earned it.
            self._info = {}
            try:
                hello = json.loads(await asyncio.wait_for(socket.recv(), CONNECT_TIMEOUT))
                self._info = hello if isinstance(hello, dict) else {}
            except Exception as exc:  # noqa: BLE001
                await self._close(socket)
                raise MusicError("Music Assistant did not introduce itself",
                                 code="not_connected") from exc

            self._socket = socket
            self._reader = asyncio.create_task(self._read_loop(socket))
            try:
                await self._command("auth", {"token": token})
            except MusicError as exc:
                await self.close()
                if exc.code in ("invalid_token", "auth_required"):
                    raise
                raise MusicError("Music Assistant rejected the token", code="invalid_token") \
                    from exc
            self._emit(self._on_connect)
            return self._socket

    async def _read_loop(self, socket) -> None:
        try:
            async for raw in socket:
                try:
                    message = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(message, dict):
                    continue
                if "event" in message and "message_id" not in message:
                    self._emit(self._listeners, message)
                    continue
                future = self._pending.pop(str(message.get("message_id")), None)
                if future is not None and not future.done():
                    future.set_result(message)
        except Exception as exc:  # noqa: BLE001 — a closed socket ends the loop, normally
            # Recorded, not swallowed. A clean close and a protocol error end
            # this loop identically, and the difference is the whole diagnosis
            # when Music Assistant "just stops working": one is the server
            # restarting, the other is us sending it something it rejected.
            # Debug rather than warning because the normal case is normal.
            log.debug("music_socket_closed", error=str(exc), kind=type(exc).__name__)
        finally:
            # Only if this is still the socket we think we are on: a reader for
            # a connection that has already been replaced must not take the
            # replacement down with it, or claim its version is unknown.
            if self._socket is socket:
                self._socket = None
                self._emit(self._on_disconnect)
                # The introduction goes with the connection that gave it.
                # Nothing else will correct it: `/api/music/status` never opens
                # a socket — a panel polls it to decide whether to draw a search
                # box at all — so a version left standing here is one that can
                # sit on a wall for days. That is how status kept reporting
                # 2.9.0b9 after the server had become 2.10.0b10. Saying nothing
                # is the honest answer while disconnected, and it costs the
                # panel nothing: `available` comes from configuration, not from
                # this, so the search box stays.
                self._info = {}
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(
                        MusicError("Music Assistant disconnected", code="not_connected")
                    )
            self._pending.clear()

    async def _close(self, socket) -> None:
        try:
            await socket.close()
        except Exception as exc:  # noqa: BLE001 — closing a dead socket is not an error
            log.debug("music_socket_close_failed", error=str(exc))

    async def close(self) -> None:
        socket, self._socket = self._socket, None
        # Cleared here as well as in the read loop, because closing deliberately
        # — a reconfigured URL, a replaced token — gets there first and leaves
        # the loop's own cleanup looking at a socket that is no longer ours.
        self._info = {}
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None
        if socket is not None:
            await self._close(socket)

    # --- commands ----------------------------------------------------------

    async def _command(self, command: str, args: dict | None = None) -> Any:
        socket = self._socket
        if socket is None:
            raise MusicError("Music Assistant is not connected", code="not_connected")

        self._next_id += 1
        message_id = str(self._next_id)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[message_id] = future

        try:
            await socket.send(json.dumps(
                {"command": command, "message_id": message_id, "args": args or {}}
            ))
            message = await asyncio.wait_for(future, COMMAND_TIMEOUT)
        except TimeoutError as exc:
            self._pending.pop(message_id, None)
            raise MusicError("Music Assistant took too long to answer", code="timeout") from exc
        except MusicError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._pending.pop(message_id, None)
            raise MusicError(str(exc), code="not_connected") from exc

        if "error_code" in message:
            code = message.get("error_code")
            detail = str(message.get("details") or "Music Assistant refused the request")
            if code == ERROR_INVALID_TOKEN:
                raise MusicError("Music Assistant rejected the token", code="invalid_token")
            if code == ERROR_AUTH_REQUIRED:
                raise MusicError("Music Assistant needs a token", code="auth_required")

            # A provider that has lost its own login, told as something a person
            # can act on.
            #
            # Music Assistant answers a search by asking every music provider,
            # and a provider whose stored credentials have expired raises inside
            # MA rather than returning an error — so what arrives here is the
            # text of a Python KeyError, `'refresh_token'`. Passed through, a
            # wall panel reads "'refresh_token'" under a search box, which tells
            # nobody anything. The fix is not ours to make — the provider has to
            # be signed in again in Music Assistant's own settings — so the most
            # useful thing this can do is say so.
            if "refresh_token" in detail or "access_token" in detail:
                raise MusicError(
                    "A music service needs signing in again. Open Music "
                    "Assistant and re-authenticate its music providers.",
                    code="provider_auth",
                )
            raise MusicError(detail, code="rejected")
        return message.get("result")

    async def command(self, command: str, args: dict | None = None) -> Any:
        """Run a command, connecting and authenticating first if needed.

        Retried exactly once across a dropped connection. A wall panel's socket
        is idle for hours between searches and the server restarts for updates;
        making the first search after that fail — and then work when tapped
        again — is the kind of flakiness nobody ever reports precisely enough
        to fix.
        """
        await self._ensure()
        try:
            return await self._command(command, args)
        except MusicError as exc:
            if exc.code != "not_connected":
                raise
            await self.close()
            await self._ensure()
            return await self._command(command, args)

    # --- what the panel actually asks for ----------------------------------

    async def search(self, query: str, *, limit: int = 8, kinds: list[str] | None = None) -> dict:
        text = (query or "").strip()
        if not text:
            return {"results": {}, "query": ""}

        args: dict[str, Any] = {"search_query": text, "limit": limit}
        if kinds:
            # The server names them in the singular.
            args["media_types"] = [kind.rstrip("s") for kind in kinds]
        raw = await self.command("music/search", args) or {}

        results = {}
        for kind in kinds or RESULT_KINDS:
            items = raw.get(kind) or []
            if not isinstance(items, list):
                continue
            trimmed = [normalise(item, kind) for item in items[:limit] if isinstance(item, dict)]
            # Empty categories are dropped rather than sent as empty lists: a
            # heading with nothing under it exists to say nothing.
            if trimmed:
                results[kind] = trimmed
        return {"results": results, "query": text}

    async def library(self, *, limit: int = 24) -> dict:
        """What is already here, for a screen nobody has typed into yet.

        The music tab opened on an empty search box and a "no results" line —
        a surface that asked a question instead of offering an answer. The user
        put it plainly: "I'd prefer to even just have suggestions loaded have it
        ready to play etc just like music assistant ... a list of playlists or
        songs already etc make it easy."

        Three shelves, in the order somebody reaches for them: what they were
        listening to, the playlists they made, and the albums they own.

        Each shelf is fetched independently and a shelf that fails is simply
        absent. That is deliberate rather than lazy — `recently_played_items`
        returns nothing on a server with no history yet, and one empty or
        unsupported shelf must not take the other two down with it. What it
        must never do is fail silently *and* look successful, so a failure is
        logged with the command that produced it.

        With one exception: a shelf that failed because there is NO SERVER —
        nothing configured, nothing answering, a token it refuses, a command
        that timed out — is not a shelf with nothing on it, and the other two
        cannot succeed either. Swallowing that answered ``{"shelves": {}}`` to
        the panel, which read as an empty library and said nothing, and the
        black-holed case cost three timeouts in a row before it did. Raised
        instead, so the panel can tell "no music here" from "no music server".
        """
        shelves: dict[str, list[dict]] = {}
        for key, command, kind in (
            ("recent", "music/recently_played_items", "tracks"),
            ("playlists", "music/playlists/library_items", "playlists"),
            ("albums", "music/albums/library_items", "albums"),
        ):
            try:
                raw = await self.command(command, {"limit": limit})
            except MusicError as error:
                if error.code in NO_SERVER_CODES:
                    raise
                log.info("music_library_shelf_failed", command=command, error=str(error))
                continue
            items = raw.get("items") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                continue
            trimmed = [
                normalise(item, kind) for item in items[:limit] if isinstance(item, dict)
            ]
            # An empty shelf is dropped rather than sent: a heading with nothing
            # under it exists to say nothing, which is the same rule `search`
            # already follows.
            if trimmed:
                shelves[key] = trimmed
        return shelves

    async def players(self) -> list[dict]:
        """The speakers the server knows about, as somewhere to play."""
        raw = await self.command("players/all") or []
        return [
            {
                "id": player.get("player_id", ""),
                "name": player.get("display_name") or player.get("name") or "",
                "available": bool(player.get("available", True)),
                "playing": player.get("state") == "playing",
            }
            for player in raw
            if isinstance(player, dict)
        ]

    async def play(self, uri: str, player_id: str, *, enqueue: str = "replace",
                   radio_mode: bool = False) -> None:
        if not uri:
            raise MusicError("Nothing to play", code="bad_request")
        if not player_id:
            raise MusicError("No speaker to play it on", code="bad_request")
        await self.command("player_queues/play_media", {
            "queue_id": player_id,
            "media": uri,
            "option": enqueue,
            "radio_mode": radio_mode,
        })
        log.info("music_played", uri=uri[:80], player=player_id, enqueue=enqueue)

    async def play_group(self, uri: str, player_ids: list[str], *, enqueue: str = "replace",
                         radio_mode: bool = False) -> None:
        """Play one thing across several speakers, as a synced group.

        Music Assistant has a real primitive for this — `players/cmd/group_many`
        syncs child players to a target — so this is group-then-play, not "play
        to each": starting the same track on four independent queues gives four
        players drifting apart within a minute, which is worse than one room.

        The first player is the leader. Grouped *before* playback starts so the
        track begins in sync everywhere rather than joining rooms mid-song; a
        grouping failure is raised rather than degraded to solo playback,
        because "playing in 3 rooms" that is actually one room is a lie the
        person only discovers from the hallway.
        """
        targets = [player_id for player_id in player_ids if player_id]
        if not targets:
            raise MusicError("No speaker to play it on", code="bad_request")
        leader, members = targets[0], targets[1:]
        if members:
            await self.command("players/cmd/group_many", {
                "target_player": leader,
                "child_player_ids": members,
            })
            log.info("music_grouped", leader=leader, members=members)
        await self.play(uri, leader, enqueue=enqueue, radio_mode=radio_mode)

    # --- playlists (music mode: browse, create, add, remove) -----------------

    @staticmethod
    def _playlist(item: dict) -> dict:
        # The library id is what every playlist edit names (`db_playlist_id`).
        return {**normalise(item, "playlists"), "id": str(item.get("item_id") or ""),
                "editable": bool(item.get("is_editable", True))}

    async def playlists(self, *, limit: int = 200) -> list[dict]:
        raw = await self.command("music/playlists/library_items", {"limit": limit})
        items = raw.get("items") if isinstance(raw, dict) else raw
        return [self._playlist(i) for i in items or [] if isinstance(i, dict)]

    async def playlist_tracks(self, playlist_id: str, *, limit: int = 500) -> list[dict]:
        raw = await self.command("music/playlists/playlist_tracks", {
            "item_id": playlist_id, "provider_instance_id_or_domain": "library",
            "limit": limit,
        })
        items = raw.get("items") if isinstance(raw, dict) else raw
        out = []
        for index, item in enumerate(items or []):
            if isinstance(item, dict):
                # The provider's position: what a removal names.
                position = item.get("position")
                out.append({**normalise(item, "tracks"),
                            "position": int(position) if position is not None else index})
        return out

    async def create_playlist(self, name: str) -> dict:
        text = (name or "").strip()
        if not text:
            raise MusicError("A playlist needs a name", code="bad_request")
        raw = await self.command("music/playlists/create_playlist", {"name": text})
        return self._playlist(raw) if isinstance(raw, dict) else {"id": "", "name": text}

    async def add_playlist_tracks(self, playlist_id: str, uris: list[str]) -> None:
        if not uris:
            raise MusicError("Nothing to add", code="bad_request")
        await self.command("music/playlists/add_playlist_tracks",
                           {"db_playlist_id": playlist_id, "uris": list(uris)})

    async def remove_playlist_tracks(self, playlist_id: str, positions: list[int]) -> None:
        if not positions:
            raise MusicError("Nothing to remove", code="bad_request")
        await self.command("music/playlists/remove_playlist_tracks",
                           {"db_playlist_id": playlist_id,
                            "positions_to_remove": [int(p) for p in positions]})
