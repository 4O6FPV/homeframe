"""A screen's own media player is said to be one in its state, whatever the
Home Assistant integration's version (ha/states.py, #242): the phone's mini
player finds wall video by `homeframe_screen`."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from homeframe.ha.states import StateStore, screen_players


def _entity(entity_id: str, platform: str, unique_id: str) -> SimpleNamespace:
    return SimpleNamespace(entity_id=entity_id, domain=entity_id.split(".", 1)[0],
                           platform=platform, unique_id=unique_id)


def test_the_integrations_screen_players_are_found_by_their_unique_id() -> None:
    assert screen_players([
        _entity("media_player.kitchen", "homeframe", "abc123:kitchen:player"),
        # A server id with a colon in it still names the screen.
        _entity("media_player.hall_screen", "homeframe", "x:y:hall:player"),
        # The screen's other entities, a TV and another integration's player are not.
        _entity("switch.kitchen_watch", "homeframe", "abc123:kitchen:watch"),
        _entity("media_player.living_room_tv", "androidtv", "abc123:living:player"),
        _entity("media_player.broken", "homeframe", "player"),
    ]) == {"media_player.kitchen": "kitchen", "media_player.hall_screen": "hall"}


def test_an_old_integrations_screen_player_carries_the_attribute() -> None:
    states = StateStore(SimpleNamespace())
    seen: list[dict[str, Any]] = []
    states.listen(seen.append)
    states._on_entities_event({"a": {  # noqa: SLF001 - as Home Assistant sends them
        "media_player.kitchen": {"s": "playing", "a": {"media_title": "A film"}},
        "media_player.hall": {"s": "paused", "a": {"homeframe_screen": "hall"}},
        "media_player.living_room_tv": {"s": "playing", "a": {}},
    }})
    assert "homeframe_screen" not in states.get("media_player.kitchen")["attributes"]

    states.set_screen_players({"media_player.kitchen": "kitchen", "media_player.hall": "hall"})
    # Said at once to whoever listens, and on every read after.
    assert seen[-1]["media_player.kitchen"]["attributes"] == {
        "media_title": "A film", "homeframe_screen": "kitchen"}
    assert states.get("media_player.kitchen")["attributes"]["homeframe_screen"] == "kitchen"
    assert states.get("media_player.hall")["attributes"] == {"homeframe_screen": "hall"}
    assert "homeframe_screen" not in states.get("media_player.living_room_tv")["attributes"]
    # A change from Home Assistant keeps it; the same players again say nothing.
    states._on_entities_event({"c": {"media_player.kitchen": {"+": {"s": "paused"}}}})  # noqa: SLF001
    assert seen[-1]["media_player.kitchen"]["state"] == "paused"
    assert seen[-1]["media_player.kitchen"]["attributes"]["homeframe_screen"] == "kitchen"
    said = len(seen)
    states.set_screen_players({"media_player.kitchen": "kitchen", "media_player.hall": "hall"})
    assert len(seen) == said
