"""What a panel socket may see and command beyond its own board.

The chrome's entity set and the verbs a scoped caller may aim at them
(security-1/2). `homeframe.api.panel_ws` re-exports every name here.
"""

from __future__ import annotations

from homeframe.core.context import AppContext

# Domains the panel's *chrome* needs, whatever any dashboard happens to
# reference. Each is a small, bounded set — on the live instance, 53 speakers,
# 2 people, a handful of weather and calendar entities against 2,821 total.
#
# The dock needs every speaker or it only notices ones somebody already put a
# tile on. The resting screen needs the people, the weather and the calendar,
# and it is the screen the room spends its life looking at. Scoping those to the
# dashboard means a panel whose author did not think to add a person tile has a
# resting screen that cannot say who is home. `sun` is one entity and decides
# whether it is night, which drives both the palette and the background — a
# fixed 21:00 is wrong by two hours twice a year.
CHROME_DOMAINS = ("media_player", "person", "weather", "calendar", "sun")


def _chrome_ids(ctx: AppContext) -> set[str]:
    """Entities the panel's own furniture needs, beyond its dashboard's."""
    return {
        entity_id
        for entity_id, info in ctx.registry.snapshot.entities.items()
        if info.domain in CHROME_DOMAINS and not info.disabled
    }


# What the chrome may *do* to a speaker it did not get from the board: the
# dock, the media detail screen, the music page and the media center between
# them send exactly these verbs (nowplaying.js, detail/media.js, tier1.js,
# music.js, media-center.js). A speaker reached only through the chrome is
# playback furniture, not a board control — so `media_player.*` and nothing
# else, and no `homeassistant.*` shortcut onto it either.
MEDIA_VERBS = frozenset({
    "media_play", "media_pause", "media_play_pause", "media_stop",
    "media_next_track", "media_previous_track", "media_seek",
    "volume_set", "volume_mute", "volume_up", "volume_down",
    "join", "unjoin", "select_source", "play_media",
    "shuffle_set", "repeat_set", "turn_on", "turn_off",
})

# The generic verbs the runtime aims at any domain (`toggleEntity` falls back
# to `homeassistant.toggle` for a domain without its own).
HOMEASSISTANT_VERBS = frozenset({"toggle", "turn_on", "turn_off"})
# Music Assistant's queue verbs, allowed on a board's own media players.
MUSIC_ASSISTANT_VERBS = frozenset({"transfer_queue", "play_media"})
