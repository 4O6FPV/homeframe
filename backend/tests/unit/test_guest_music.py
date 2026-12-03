"""Guest music, "queue only" (#67): the level, pure (permissions/policy.py),
and the guests' songs counted per room's queue (music/guest.py).

Against a fake Music Assistant queue: nothing here plays anything.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

import pytest
from pydantic import ValidationError

from homeframe.music.guest import GuestQueue, GuestRefused, check_enqueue, is_track, ordinal
from homeframe.permissions.model import Assignment, Options, PermissionsConfig, default_music
from homeframe.permissions.policy import (
    Fact,
    check_call,
    check_category,
    may_play_next,
    music_level,
    policy_for,
)

NOON = datetime(2026, 12, 2, 12, 0)


def facts(entity_id: str) -> Fact | None:
    return {"media_player.kitchen": Fact("media_player", "kitchen", "speaker", "Kitchen"),
            "light.kitchen": Fact("light", "kitchen", None, "Kitchen")}.get(entity_id)


# --- the level -----------------------------------------------------------------


def test_guest_is_queue_only_by_default_and_the_rest_as_before() -> None:
    assert policy_for("guest").music == "queue"
    assert policy_for("kid").music == "full"
    assert policy_for("simple").music == "full"
    assert policy_for("adult") is None and policy_for("admin") is None
    assert default_music("guest") == "queue"
    assert default_music("kid", ["lights"]) == "none"
    assert default_music("guest", ["media"]) == "full"


def test_a_profile_option_and_an_assignment_set_the_level() -> None:
    assert policy_for("kid", Options(music="queue")).music == "queue"
    assert policy_for("guest", Options(music="none")).music == "none"
    # The screen's (or person's) own choice wins over the profile's.
    assert policy_for("guest", Options(music="none"), music="queue").music == "queue"
    # An Adult screen at a party: only the music is held.
    party = policy_for("adult", music="queue", play_next=True)
    assert party is not None and party.music == "queue" and party.play_next
    assert party.sensitive and party.domains is None and party.settings
    assert policy_for("adult", music="full") is None


def test_queue_only_may_add_and_nothing_else() -> None:
    guest = policy_for("guest")
    assert check_category([guest], "music_add", now=NOON) is None
    refusal = check_category([guest], "music", now=NOON)
    assert refusal is not None and refusal.reason == "guest_music"
    assert refusal.words == "Guests can add songs to the queue"
    none = policy_for("guest", Options(music="none"))
    assert check_category([none], "music_add", now=NOON).why == "music"
    assert check_category([policy_for("kid")], "music", now=NOON) is None


def test_queue_only_has_no_speaker_controls_through_home_assistant() -> None:
    party = policy_for("adult", music="queue")
    for service in ("volume_set", "media_next_track", "media_pause", "join", "select_source"):
        refusal = check_call([party], "media_player", service, {"media_player.kitchen"},
                             facts=facts, now=NOON)
        assert refusal is not None and refusal.why == "guest_music", service
    assert check_call([party], "music_assistant", "play_media", {"media_player.kitchen"},
                      facts=facts, now=NOON) is not None
    # The rest of an Adult screen is untouched.
    assert check_call([party], "light", "turn_on", {"light.kitchen"}, facts=facts, now=NOON) is None


def test_the_least_music_of_screen_and_person_holds() -> None:
    assert music_level([]) == "full"
    assert music_level([policy_for("kid"), policy_for("guest")]) == "queue"
    assert music_level([policy_for("guest"), policy_for("guest", Options(music="none"))]) == "none"
    assert music_level([policy_for("guest", ended=True)]) == "none"
    assert not may_play_next([policy_for("guest")])
    assert may_play_next([policy_for("guest", play_next=True), policy_for("kid")])
    assert not may_play_next([policy_for("guest", play_next=True), policy_for("guest")])


def test_the_record_keeps_a_party_screen_and_checks_the_limit() -> None:
    config = PermissionsConfig.model_validate({
        "screens": {"panel:living": {"profile": "adult", "music": "queue"},
                    "panel:hall": {"profile": "adult", "music": "full"}},
    })
    assert set(config.screens) == {"panel:living"}
    assert config.restricts_anything
    assert config.guest_queue_limit == 3 and config.guest_badges is False
    with pytest.raises(ValidationError):
        PermissionsConfig.model_validate({"guest_queue_limit": 0})
    with pytest.raises(ValidationError):
        Assignment.model_validate({"profile": "guest", "music": "loud"})


# --- what a guest may add --------------------------------------------------------


def test_only_the_end_and_next_where_allowed() -> None:
    check_enqueue("add", play_next=False)
    check_enqueue("next", play_next=True)
    for enqueue in ("play", "replace", "replace_next"):
        with pytest.raises(GuestRefused) as refused:
            check_enqueue(enqueue, play_next=True)
        assert refused.value.code == "not_permitted"
    with pytest.raises(GuestRefused):
        check_enqueue("next", play_next=False)


def test_a_song_not_an_album() -> None:
    assert is_track("library://track/12")
    assert is_track("spotify--abc://track/7xYz")
    assert not is_track("library://album/3")
    assert not is_track("library://playlist/9")
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 103)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "103rd"]


class FakeQueue:
    """One Music Assistant queue: its items and the current index."""

    def __init__(self, tracks: int = 3, current: int = 0) -> None:
        self._next = 0
        self.items = [self._item(f"library://track/host{n}") for n in range(tracks)]
        self.current = current

    def _item(self, uri: str) -> dict:
        self._next += 1
        return {"queue_item_id": f"q{self._next}", "media_item": {"uri": uri}}

    async def command(self, cmd, args=None):
        args = args or {}
        if cmd == "player_queues/get":
            return {"queue_id": args["queue_id"], "current_index": self.current,
                    "items": len(self.items)}
        if cmd == "player_queues/items":
            offset = args.get("offset", 0)
            return self.items[offset:offset + args.get("limit", 200)]
        raise AssertionError(cmd)

    async def play(self, uri: str, enqueue: str) -> dict:
        item = self._item(uri)
        if enqueue == "next":
            self.items.insert(self.current + 1, item)
        else:
            self.items.append(item)
        return {"ok": True}


def run(coro):
    return asyncio.run(coro)


def test_an_add_says_where_it_is_in_line() -> None:
    queue, guests = FakeQueue(tracks=3, current=0), GuestQueue()
    added = run(guests.add(queue, "p1", "library://track/a", "add", "Kitchen", 3,
                           lambda: queue.play("library://track/a", "add")))
    assert added["position"] == 3 and added["in_line"] == "3rd in line"
    nxt = run(guests.add(queue, "p1", "library://track/b", "next", "Kitchen", 3,
                         lambda: queue.play("library://track/b", "next")))
    assert nxt["in_line"] == "1st in line"
    assert guests.who_added(queue.items[1]["queue_item_id"]) == "Kitchen"


def test_at_most_n_guest_songs_wait_in_a_room() -> None:
    queue, guests = FakeQueue(tracks=2, current=0), GuestQueue()

    def add(uri: str, room: str = "p1"):
        return run(guests.add(queue, room, uri, "add", "Phone", 2,
                              lambda: queue.play(uri, "add")))

    add("library://track/a")
    add("library://track/b")
    with pytest.raises(GuestRefused) as full:
        add("library://track/c")
    assert full.value.code == "guest_limit" and full.value.status == 429
    assert "2 songs from guests" in str(full.value)
    assert len(queue.items) == 4  # the third never reached the queue
    # One of them plays (the queue moves past it): room for one more.
    queue.current = 2
    add("library://track/c")
    # Another room's queue counts on its own.
    other = FakeQueue(tracks=1)
    run(guests.add(other, "p2", "library://track/d", "add", "Phone", 2,
                   lambda: other.play("library://track/d", "add")))


def test_a_song_the_host_removed_no_longer_counts() -> None:
    queue, guests = FakeQueue(tracks=1, current=0), GuestQueue()
    run(guests.add(queue, "p1", "library://track/a", "add", "Phone", 1,
                   lambda: queue.play("library://track/a", "add")))
    queue.items.pop()
    assert run(guests.waiting(queue, "p1")) == []


def test_albums_are_refused_before_anything_is_sent() -> None:
    queue, guests = FakeQueue(), GuestQueue()

    async def never():
        raise AssertionError("sent")

    with pytest.raises(GuestRefused) as refused:
        run(guests.add(queue, "p1", "library://album/3", "add", "Phone", 3, never))
    assert refused.value.code == "guest_tracks_only"
