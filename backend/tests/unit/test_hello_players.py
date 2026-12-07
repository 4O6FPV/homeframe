"""What a screen's hello says its own speakers are, for Now Playing on walls
and tablets (#128). Made-up screens and speakers throughout."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.api.panel_ws.hello import HelloMixin
from homeframe.models.panel import Panel


class _Hello(HelloMixin):
    def __init__(self, ctx, panel_id=None) -> None:
        self._ctx = ctx
        self._panel_id = panel_id


def _entity(
    entity_id: str,
    area_id: str | None = None,
    *,
    disabled: bool = False,
    name: str = "",
    platform: str = "",
):
    return SimpleNamespace(
        entity_id=entity_id,
        domain=entity_id.split(".")[0],
        area_id=area_id,
        disabled=disabled,
        name=name,
        device_name=None,
        platform=platform,
    )


def _ctx(panels: list[Panel], entities: list) -> SimpleNamespace:
    by_id = {panel.id: panel for panel in panels}
    snapshot = SimpleNamespace(entities={e.entity_id: e for e in entities})
    return SimpleNamespace(
        panels=SimpleNamespace(get=by_id.get), registry=SimpleNamespace(snapshot=snapshot)
    )


def test_a_screen_follows_the_media_players_in_its_room() -> None:
    ctx = _ctx(
        [Panel(id="hall", name="Hallway", room_id="hallway")],
        [
            _entity("media_player.hallway_speaker", "hallway"),
            _entity("media_player.hallway_old", "hallway", disabled=True),
            _entity("media_player.den_speaker", "den"),
            _entity("light.hallway", "hallway"),
        ],
    )
    assert _Hello(ctx, "hall")._players() == {
        "own": [],
        "room": ["media_player.hallway_speaker"],
    }


def test_a_tablet_that_is_a_speaker_follows_itself() -> None:
    tablet = Panel(
        id="den_tablet", name="Den tablet", room_id="den", tablet_speaker={"enabled": True}
    )
    ctx = _ctx(
        [tablet],
        [
            # The ESPHome device's media player, and Music Assistant's player,
            # which carries the screen's name.
            _entity("media_player.homeframe_den_tablet_media_player", "den"),
            _entity("media_player.den_tablet", name="Den Tablet", platform="music_assistant"),
            # Another Music Assistant player, and another integration's
            # entity that happens to share the name: neither is this tablet.
            _entity("media_player.den_speaker", "den", name="Den", platform="music_assistant"),
            _entity("media_player.den_tablet_cast", name="Den tablet", platform="cast"),
        ],
    )
    assert _Hello(ctx, "den_tablet")._players() == {
        "own": [
            "media_player.homeframe_den_tablet_media_player",
            "media_player.den_tablet",
        ],
        # Its own player is not listed twice.
        "room": ["media_player.den_speaker"],
    }


def test_a_tablet_with_the_speaker_off_has_no_player_of_its_own() -> None:
    ctx = _ctx(
        [Panel(id="den_tablet", name="Den tablet")],
        [_entity("media_player.homeframe_den_tablet_media_player")],
    )
    assert _Hello(ctx, "den_tablet")._players() == {"own": [], "room": []}


def test_a_house_without_speakers_and_a_browser_say_none() -> None:
    # No Music Assistant, no media players: nothing to follow, and no error.
    tablet = Panel(
        id="den_tablet", name="Den tablet", room_id="den", tablet_speaker={"enabled": True}
    )
    assert _Hello(_ctx([tablet], []), "den_tablet")._players() == {"own": [], "room": []}
    # A signed-in phone or browser is not a panel.
    assert _Hello(_ctx([], []))._players() == {"own": [], "room": []}
