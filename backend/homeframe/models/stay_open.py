"""What stays open through a quiet spell (runtime/home-return.js, issue #56).

A screen goes back to its home board after a quiet spell, closing what was
left open. Some things are left open on purpose: a recipe being cooked from,
music mode playing in the kitchen. These are the features a household can
mark "stay open": while one of them is in front, the quiet spell does not
close it; once somebody leaves it, the spell runs again.

Each is something a screen opens as a page or a sheet (pages/window-menu.js):

- ``kitchen``: the Recipes and Meals pages, the recipe being cooked included
- ``music-mode``: the music mode screen
- ``music``: Find music and Watch
- ``cameras``: the Cameras page
- ``calendar``: the calendar and an event opened from it
- ``lists``: the shopping list and chores
- ``timers``: the timers sheet (a running timer holds it off anyway)

The house has a default (models/appearance.py) and a screen can pick its own
(models/panel.py); recipes and music mode stay open unless the house says
otherwise.
"""

from __future__ import annotations

from typing import Literal

StayOpen = Literal["kitchen", "music-mode", "music", "cameras", "calendar", "lists", "timers"]

STAY_OPEN_DEFAULT: tuple[StayOpen, ...] = ("kitchen", "music-mode")


def unique(values: list[str] | None) -> list[str] | None:
    """The list once each, in the order given (a repeated tick is one)."""
    if values is None:
        return None
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen
