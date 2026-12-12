"""What a TV is: an Android TV (the default: every TV before the Apple TV app
was one) or an Apple TV running the tvOS app (#93, docs/APPLE-TV.md).

The app says it when it asks for a pairing code and in every hello; it is kept
in the TV's state. It matters because much of what the server does for a TV
goes over ADB (installing the app, reading whether the screen is on, turning
it off, bringing a popup up when the app could not), and an Apple TV has none
of that: its app is installed and updated by the App Store, and it is only
connected while it is open on the screen.
"""

from __future__ import annotations

import json
from typing import Any

ANDROID = "android"
TVOS = "tvos"
PLATFORMS: tuple[str, ...] = (ANDROID, TVOS)

#: Said wherever something that needs ADB is asked of an Apple TV.
NO_ADB = (
    "This is an Apple TV: it can't be reached that way. Its app does this only while it is open."
)
#: Said where the server would install or update the app.
FROM_APP_STORE = "Homeframe on an Apple TV is installed and updated on the Apple TV itself."


def clean(value: Any) -> str:
    """A platform as an app said it: one this server knows, else Android."""
    text = str(value or "").strip().lower()
    return text if text in PLATFORMS else ANDROID


def of(tv: dict[str, Any] | None) -> str:
    """A TV row's platform (its `state` parsed or still JSON text)."""
    state = (tv or {}).get("state")
    if isinstance(state, str):
        try:
            state = json.loads(state or "{}")
        except ValueError:
            state = {}
    return clean((state or {}).get("platform")) if isinstance(state, dict) else ANDROID


def is_apple(tv: dict[str, Any] | None) -> bool:
    return of(tv) == TVOS


def note(tv_id: str, platform: str) -> None:
    """Keep a TV's platform before its first hello (pairing knows it already),
    so nothing tries ADB on an Apple TV in between."""
    from homeframe.tv import store as db

    rows = db.q("select state from tvs where id = ?", tv_id)
    if not rows:
        return
    try:
        state = json.loads(rows[0]["state"] or "{}")
    except ValueError:
        state = {}
    if not isinstance(state, dict):
        state = {}
    state["platform"] = clean(platform)
    db.x("update tvs set state = ? where id = ?", json.dumps(state), tv_id)
