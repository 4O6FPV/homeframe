"""The Music Assistant client.

Music Assistant runs as its own service here rather than as a Home Assistant
add-on, so this is a real second endpoint with a real second credential. What
these protect is the handshake and the failure modes, because both are things a
wall panel hits at three in the morning with nobody watching:

  - the socket must authenticate before anything else, or every command comes
    back `Authentication required` and the screen just says "no music"
  - a token the server rejects has to be distinguishable from a server that is
    down, because one is a settings mistake and the other is a network fault
  - a connection idle for hours must survive the server restarting for an
    update, rather than failing the first search and working on the second
  - what we report about the server has to describe the connection we are
    holding, because an update replaces the server underneath us and the
    version we were told is then true of nothing
"""

from __future__ import annotations

import asyncio
import json

import pytest

from homeframe.music.client import MusicAssistant, MusicError, normalise

HELLO = {"server_id": "abc", "server_version": "2.9.0b9", "onboard_done": True}


class FakeSocket:
    """A Music Assistant socket that answers from a script."""

    def __init__(self, replies: dict | None = None, *, hello: dict | None = HELLO) -> None:
        self.sent: list[dict] = []
        self.replies = replies or {}
        self.closed = False
        self._inbox: asyncio.Queue = asyncio.Queue()
        if hello is not None:
            self._inbox.put_nowait(json.dumps(hello))

    async def recv(self):
        return await self._inbox.get()

    async def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        reply = self.replies.get(message["command"], {})
        if callable(reply):
            reply = reply(message)
        if reply is None:
            return  # deliberately silent, for the timeout case
        await self._inbox.put(json.dumps({"message_id": message["message_id"], **reply}))

    async def close(self):
        self.closed = True

    async def drop(self):
        """The server going away underneath us, as the read loop sees it.

        Closing alone is not enough here: a reader already waiting on the next
        frame would wait forever. Live, the socket errors out and the iteration
        ends, so the queue is woken and the next step ends it.
        """
        self.closed = True
        self._inbox.put_nowait(json.dumps({"event": "server_going_away"}))

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.closed:
            raise StopAsyncIteration
        return await self._inbox.get()


def client(socket, *, base_url="http://ma.lan:8095", token="tok"):
    return MusicAssistant(lambda: (base_url, token), connect=lambda _url: _ready(socket))


async def _ready(socket):
    return socket


# --- the handshake ---------------------------------------------------------


@pytest.mark.asyncio
async def test_it_authenticates_before_anything_else() -> None:
    # An unauthenticated socket answers every command with "Authentication
    # required", so a client that searched first would look broken rather than
    # unconfigured.
    socket = FakeSocket({"auth": {"result": None}, "music/search": {"result": {}}})
    music = client(socket)

    await music.search("jazz")

    assert [message["command"] for message in socket.sent] == ["auth", "music/search"]
    assert socket.sent[0]["args"] == {"token": "tok"}


@pytest.mark.asyncio
async def test_it_authenticates_once_not_per_command() -> None:
    # A panel searching while music plays would otherwise open and authenticate
    # a socket per keystroke.
    socket = FakeSocket({"auth": {"result": None}, "music/search": {"result": {}}})
    music = client(socket)

    await music.search("one")
    await music.search("two")

    assert [m["command"] for m in socket.sent].count("auth") == 1


@pytest.mark.asyncio
async def test_a_rejected_token_says_so_rather_than_blaming_the_network() -> None:
    # One is a settings mistake and the other is a fault; a panel that reports
    # "could not reach Music Assistant" for a bad token sends somebody to check
    # their network cable.
    socket = FakeSocket({"auth": {"error_code": 23, "details": "Invalid or expired token"}})
    music = client(socket)

    with pytest.raises(MusicError) as caught:
        await music.search("jazz")
    assert caught.value.code == "invalid_token"


@pytest.mark.asyncio
async def test_an_unconfigured_server_is_not_an_error_about_tokens() -> None:
    music = MusicAssistant(lambda: ("", ""), connect=lambda _url: _ready(FakeSocket()))
    with pytest.raises(MusicError) as caught:
        await music.search("jazz")
    assert caught.value.code == "not_configured"


@pytest.mark.asyncio
async def test_a_url_without_a_scheme_is_named_as_a_typo() -> None:
    # Guessing the scheme produces a connection error that blames the network
    # for a configuration mistake.
    music = MusicAssistant(lambda: ("ma.lan:8095", "tok"),
                           connect=lambda _url: _ready(FakeSocket()))
    with pytest.raises(MusicError) as caught:
        await music.search("jazz")
    assert caught.value.code == "bad_config"


@pytest.mark.asyncio
async def test_https_becomes_wss_not_ws() -> None:
    # A panel served over TLS cannot open an insecure socket, and getting this
    # backwards fails only in the deployment that matters.
    seen = {}

    async def connect(url):
        seen["url"] = url
        return FakeSocket({"auth": {"result": None}, "music/search": {"result": {}}})

    music = MusicAssistant(lambda: ("https://music.example.com", "tok"), connect=connect)
    await music.search("jazz")
    assert seen["url"] == "wss://music.example.com/ws"


# --- surviving a restart ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_dropped_connection_is_retried_once() -> None:
    """A wall panel's socket is idle for hours and the server restarts for
    updates. Failing the first search and working on the second is the kind of
    flakiness nobody ever reports precisely enough to fix."""
    sockets = [
        FakeSocket({"auth": {"result": None}, "music/search": {"result": {}}}),
        FakeSocket({"auth": {"result": None},
                    "music/search": {"result": {"tracks": [{"uri": "u", "name": "Birdland"}]}}}),
    ]
    opened = []

    async def connect(_url):
        socket = sockets[len(opened)]
        opened.append(socket)
        return socket

    music = MusicAssistant(lambda: ("http://ma.lan:8095", "tok"), connect=connect)
    await music.search("warm up")

    # The server goes away between searches.
    await sockets[0].close()
    music._socket = None  # what the read loop does when the socket ends

    found = await music.search("birdland")
    assert found["results"]["tracks"][0]["name"] == "Birdland"
    assert len(opened) == 2


@pytest.mark.asyncio
async def test_a_reconnect_reports_the_server_it_is_actually_talking_to() -> None:
    """The version has to describe the connection we are holding now.

    Music Assistant on 192.0.2.10:8095 was upgraded in place from 2.9.0b9 to
    2.10.0b10 — schema_version 30 to 41 — and its container was recreated, so
    our socket dropped and the next command reconnected to the new server.
    `/api/music/players` and `/api/music/library` both came back with fresh data
    from it, while `/api/music/status` went on answering
    `{"available":true,"server":"2.9.0b9"}`: a build that no longer existed
    anywhere, reported as though it were what we were talking to.
    """
    old = FakeSocket({"auth": {"result": None}, "players/all": {"result": []}},
                     hello={"server_id": "abc", "server_version": "2.9.0b9",
                            "schema_version": 30})
    new = FakeSocket({"auth": {"result": None}, "players/all": {"result": []}},
                     hello={"server_id": "abc", "server_version": "2.10.0b10",
                            "schema_version": 41})
    sockets = [old, new]

    async def connect(_url):
        return sockets.pop(0)

    music = MusicAssistant(lambda: ("http://ma.lan:8095", "tok"), connect=connect)
    await music.players()
    assert music.server_info["server_version"] == "2.9.0b9"

    # Upgraded in place: the container is recreated and the socket goes with it.
    await old.drop()
    await music._reader

    await music.players()
    assert music.server_info["server_version"] == "2.10.0b10"
    assert music.server_info["schema_version"] == 41


@pytest.mark.asyncio
async def test_a_dropped_connection_stops_naming_the_server_it_used_to_have() -> None:
    """Nothing else will correct it.

    `/api/music/status` opens no socket of its own — a panel polls it to decide
    whether to draw a search box — so a version left standing after the socket
    dies is one that can sit on a wall for days, naming a server that has been
    replaced. Saying nothing is the honest answer while disconnected.
    """
    socket = FakeSocket({"auth": {"result": None}, "players/all": {"result": []}})
    music = client(socket)
    await music.players()
    assert music.server_info["server_version"] == "2.9.0b9"

    await socket.drop()
    await music._reader

    assert music.server_info == {}


@pytest.mark.asyncio
async def test_closing_forgets_the_server_it_was_connected_to() -> None:
    # Saving a new URL closes the socket. Reporting the old server's version
    # afterwards would attribute it to whatever was just configured.
    socket = FakeSocket({"auth": {"result": None}, "players/all": {"result": []}})
    music = client(socket)
    await music.players()

    await music.close()

    assert music.server_info == {}


@pytest.mark.asyncio
async def test_a_reconnect_that_never_gets_a_hello_keeps_no_old_version() -> None:
    # A recreated container accepts a socket a moment before it can speak on it.
    # The old introduction has to be dropped when the new one is asked for, not
    # merely overwritten when it arrives — otherwise a handshake that fails
    # halfway leaves the previous server's version standing as current.
    class MuteSocket:
        def __init__(self) -> None:
            self.closed = False

        async def recv(self):
            raise ConnectionError("connection reset by peer")

        async def close(self):
            self.closed = True

    sockets = [FakeSocket({"auth": {"result": None}, "players/all": {"result": []}})]

    async def connect(_url):
        return sockets.pop(0) if sockets else MuteSocket()

    music = MusicAssistant(lambda: ("http://ma.lan:8095", "tok"), connect=connect)
    await music.players()
    assert music.server_info["server_version"] == "2.9.0b9"

    music._socket = None  # what the read loop does when the socket ends

    with pytest.raises(MusicError) as caught:
        await music.players()
    assert caught.value.code == "not_connected"
    assert music.server_info == {}


# --- shaping what comes back -----------------------------------------------


def test_a_result_is_narrowed_to_what_a_panel_draws() -> None:
    # The server returns provider mappings, favourites, fanart and sort names.
    # Passing them through would put its schema in our wire format, and it
    # would change under us.
    item = {
        "media_type": "track", "uri": "spotify://track/1", "name": "Birdland",
        "artists": [{"name": "Weather Report"}], "album": {"name": "Heavy Weather"},
        "image": "https://img/1.jpg", "explicit": False,
        "provider_mappings": [{"provider": "spotify"}], "sort_name": "birdland",
        "external_ids": [["isrc", "JPPO09730250"]], "is_playable": True,
    }
    assert normalise(item, "tracks") == {
        "uri": "spotify://track/1",
        "name": "Birdland",
        "kind": "track",
        "artist": "Weather Report",
        "album": "Heavy Weather",
        "image": "https://img/1.jpg",
        "explicit": False,
    }


def test_a_picture_is_found_where_the_live_server_actually_puts_it() -> None:
    # The shape that matters: on 2.9.0b9 a search result's top-level `image` is
    # null and the artwork is in `metadata.images[]`. Reading only `image` —
    # which is what the field name invites — gives every result a grey
    # placeholder, on a screen whose whole appeal is album art.
    live = {
        "image": None,
        "metadata": {"images": [
            {"type": "thumb", "path": "https://i.scdn.co/image/ab1", "provider": "spotify"},
        ]},
    }
    assert normalise(live, "tracks")["image"] == "https://i.scdn.co/image/ab1"

    # Older shapes, kept because they cost one branch each.
    assert normalise({"image": "https://img/1.jpg"}, "albums")["image"] == "https://img/1.jpg"
    assert normalise({"image": {"path": "https://img/2.jpg"}}, "albums")["image"] \
        == "https://img/2.jpg"
    assert normalise({}, "albums")["image"] is None


def test_an_album_without_an_artist_falls_back_to_its_own_name() -> None:
    # A row reading "Heavy Weather" over an empty line looks like a bug.
    assert normalise({"album": {"name": "Heavy Weather"}}, "albums")["artist"] == "Heavy Weather"


@pytest.mark.asyncio
async def test_empty_categories_are_dropped() -> None:
    # A "Radio" heading with nothing under it exists to say nothing.
    socket = FakeSocket({
        "auth": {"result": None},
        "music/search": {"result": {"tracks": [{"name": "a", "uri": "u"}], "radio": []}},
    })
    found = await client(socket).search("jazz")
    assert set(found["results"]) == {"tracks"}


@pytest.mark.asyncio
async def test_an_empty_query_asks_the_server_nothing() -> None:
    socket = FakeSocket({"auth": {"result": None}})
    found = await client(socket).search("   ")
    assert found == {"results": {}, "query": ""}
    assert socket.sent == []


# --- playing ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_playing_targets_a_queue_and_says_how() -> None:
    socket = FakeSocket({"auth": {"result": None}, "player_queues/play_media": {"result": None}})
    music = client(socket)

    await music.play("spotify://track/1", "kitchen", enqueue="replace")

    call = socket.sent[-1]
    assert call["command"] == "player_queues/play_media"
    assert call["args"]["queue_id"] == "kitchen"
    assert call["args"]["media"] == "spotify://track/1"


@pytest.mark.asyncio
async def test_playing_nothing_or_nowhere_is_refused_before_the_socket() -> None:
    socket = FakeSocket({"auth": {"result": None}})
    music = client(socket)

    for uri, player in (("", "kitchen"), ("spotify://track/1", "")):
        with pytest.raises(MusicError) as caught:
            await music.play(uri, player)
        assert caught.value.code == "bad_request"
    assert socket.sent == []


@pytest.mark.asyncio
async def test_group_play_syncs_the_rooms_before_the_music_starts() -> None:
    # Group first, then play: the track begins in sync everywhere rather than
    # rooms joining mid-song. The first player leads.
    socket = FakeSocket({
        "auth": {"result": None},
        "players/cmd/group_many": {"result": None},
        "player_queues/play_media": {"result": None},
    })
    music = client(socket)

    await music.play_group("spotify://album/1", ["kitchen", "living", "office"])

    commands = [message["command"] for message in socket.sent]
    assert commands == ["auth", "players/cmd/group_many", "player_queues/play_media"]
    group = socket.sent[1]["args"]
    assert group == {"target_player": "kitchen", "child_player_ids": ["living", "office"]}
    assert socket.sent[2]["args"]["queue_id"] == "kitchen"


@pytest.mark.asyncio
async def test_group_play_with_one_room_sends_no_group_command() -> None:
    socket = FakeSocket({"auth": {"result": None},
                         "player_queues/play_media": {"result": None}})
    music = client(socket)

    await music.play_group("spotify://track/1", ["kitchen"])

    commands = [message["command"] for message in socket.sent]
    assert "players/cmd/group_many" not in commands
    assert socket.sent[-1]["args"]["queue_id"] == "kitchen"


@pytest.mark.asyncio
async def test_a_failed_grouping_never_degrades_to_solo_playback() -> None:
    # "Playing in 3 rooms" that is actually one room is a lie the person only
    # discovers from the hallway — the failure is raised, nothing plays.
    socket = FakeSocket({
        "auth": {"result": None},
        "players/cmd/group_many": {"error_code": 99, "details": "cannot sync"},
        "player_queues/play_media": {"result": None},
    })
    music = client(socket)

    with pytest.raises(MusicError):
        await music.play_group("spotify://album/1", ["kitchen", "living"])
    assert "player_queues/play_media" not in [m["command"] for m in socket.sent]


@pytest.mark.asyncio
async def test_group_play_with_no_rooms_is_refused_before_the_socket() -> None:
    socket = FakeSocket({"auth": {"result": None}})
    music = client(socket)

    with pytest.raises(MusicError) as caught:
        await music.play_group("spotify://track/1", ["", ""])
    assert caught.value.code == "bad_request"
    assert socket.sent == []



@pytest.mark.asyncio
async def test_a_provider_that_lost_its_login_says_so_in_words() -> None:
    """Music Assistant answers a search by asking every music provider, and one
    whose stored credentials have expired raises *inside* MA rather than
    returning a structured error. What arrives is the text of a Python KeyError:
    `'refresh_token'`.

    Every search on this house failed with exactly that, and passing it through
    put "'refresh_token'" under a search box on a wall panel — which tells nobody
    anything and reads as our bug rather than a service needing re-authentication.
    """
    socket = FakeSocket(
        {
            "auth": {"result": None},
            "music/search": {"error_code": 999, "details": "'refresh_token'"},
        }
    )
    music = client(socket)

    with pytest.raises(MusicError) as caught:
        await music.search("radiohead")

    assert caught.value.code == "provider_auth"
    message = str(caught.value)
    # Says what to do, and does not leak the traceback text at the user.
    assert "Music Assistant" in message
    assert "refresh_token" not in message


@pytest.mark.asyncio
async def test_an_ordinary_refusal_is_still_reported_verbatim() -> None:
    """The provider-auth translation must not swallow every other error: an
    unrecognised failure is more useful passed through than reworded into a guess.
    """
    socket = FakeSocket(
        {
            "auth": {"result": None},
            "music/search": {"error_code": 5, "details": "No such media type"},
        }
    )
    music = client(socket)

    with pytest.raises(MusicError) as caught:
        await music.search("radiohead")

    assert caught.value.code == "rejected"
    assert "No such media type" in str(caught.value)


# --- events (music mode) ------------------------------------------------------


@pytest.mark.asyncio
async def test_events_reach_listeners_instead_of_being_dropped() -> None:
    # Music Assistant subscribes every authenticated socket to its events; music
    # mode's picture of what is playing is built from them.
    socket = FakeSocket({"auth": {"result": None}, "players/all": {"result": []}})
    music = client(socket)
    heard, connects = [], []
    music.listen(heard.append)
    music.on_connect(lambda: connects.append(1))

    await music.command("players/all")
    event = {"event": "queue_updated", "object_id": "p1", "data": {"state": "playing"}}
    await socket._inbox.put(json.dumps(event))
    for _ in range(5):
        await asyncio.sleep(0)

    assert heard == [event]
    assert connects == [1]
    assert music.connected is True


@pytest.mark.asyncio
async def test_a_failing_listener_does_not_stop_the_socket() -> None:
    socket = FakeSocket({"auth": {"result": None}, "players/all": {"result": []}})
    music = client(socket)

    def boom(_message):
        raise RuntimeError("listener bug")

    music.listen(boom)
    await music.command("players/all")
    await socket._inbox.put(json.dumps({"event": "player_updated", "data": {}}))
    await asyncio.sleep(0)
    assert await music.command("players/all") == []


@pytest.mark.asyncio
async def test_playlist_commands_name_the_library_playlist() -> None:
    socket = FakeSocket({
        "auth": {"result": None},
        "music/playlists/library_items": {"result": [
            {"item_id": "7", "uri": "library://playlist/7", "name": "Dinner"}]},
        "music/playlists/playlist_tracks": {"result": [
            {"uri": "spotify://track/1", "name": "One", "position": 3}]},
        "music/playlists/add_playlist_tracks": {"result": None},
        "music/playlists/remove_playlist_tracks": {"result": None},
        "music/playlists/create_playlist": {"result": {"item_id": "8", "name": "New"}},
    })
    music = client(socket)

    assert (await music.playlists())[0]["id"] == "7"
    assert (await music.playlist_tracks("7"))[0]["position"] == 3
    assert (await music.create_playlist("New"))["id"] == "8"
    await music.add_playlist_tracks("7", ["spotify://track/1"])
    await music.remove_playlist_tracks("7", [3])

    sent = {m["command"]: m["args"] for m in socket.sent}
    assert sent["music/playlists/playlist_tracks"]["provider_instance_id_or_domain"] == "library"
    assert sent["music/playlists/add_playlist_tracks"] == {
        "db_playlist_id": "7", "uris": ["spotify://track/1"]}
    assert sent["music/playlists/remove_playlist_tracks"] == {
        "db_playlist_id": "7", "positions_to_remove": [3]}
