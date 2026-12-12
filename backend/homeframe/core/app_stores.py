"""The app stores a TV or tablet app can come from (Google Play, the Amazon
Appstore; #91). A store signs or serves its own build and keeps it up to
date, so the server never installs over one: Play's policy forbids it, and
the Amazon Appstore signs what it hands out with its own key, which no build
of ours could update. The app says which it is in `distribution` (`play`,
`amazon`; `direct` is the server's ADB install or a release file)."""

from __future__ import annotations

from typing import Any

#: `distribution` word -> the store's name as a sentence says it.
STORES: dict[str, str] = {"play": "Google Play", "amazon": "the Amazon Appstore"}


def store(distribution: Any) -> str | None:
    """The store's word when this install came from one, else `None`."""
    return distribution if isinstance(distribution, str) and distribution in STORES else None


def name(distribution: Any) -> str | None:
    """The store's name ("Google Play", "the Amazon Appstore"), or `None`."""
    key = store(distribution)
    return STORES[key] if key else None


def kept_by(what: str, distribution: Any) -> str:
    """What an install or update says instead, for `what` ("TV", "tablet")."""
    return f"Homeframe on this {what} came from {name(distribution)}, which keeps it up to date."
