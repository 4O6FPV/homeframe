"""The one interface every adopted kiosk app is driven through.

Five verbs and a status. `set_url` points the app at a page (a Homeframe
screen's kiosk URL, which pairs it with no code to type, or a board on the
same screen when a directive moves it); `durable` asks for the page to
survive the app restarting, where the app has a way to say that. Everything
else is what the admin and the screen scheduler already ask of a Pi.

An adapter never guesses: a verb its app cannot do raises `KioskUnsupported`
with the catalog's sentence (kiosk/apps.py), and a device that does not
answer raises `KioskError` with words for the admin. Neither ever carries a
URL, because the URL carries the screen's token.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from homeframe.kiosk.apps import KioskApp


class KioskError(Exception):
    """The app could not be reached, or refused. Said to the admin as is."""


class KioskUnsupported(KioskError):
    """The app has no way to do this (kiosk/apps.py `missing`)."""


@dataclass(frozen=True)
class KioskStatus:
    """What the app said about its screen. `None` is "it did not say"."""

    online: bool
    app_version: str | None = None
    battery_level: int | None = None
    charging: bool | None = None
    screen_on: bool | None = None
    #: Percent, 0..100.
    brightness: int | None = None
    #: The page it reports showing. Carries the token: compared, never kept.
    current_url: str | None = None
    #: Why it is not online, for the admin.
    reason: str | None = None
    #: A name the app gives the screen, for the found list.
    device_name: str | None = None
    #: The voice satellite and speaker the app runs itself, as Home Assistant
    #: names them (Kiosk Satellite): shown as handled by the app.
    voice_entity: str | None = None
    speaker_entity: str | None = None
    #: Whether Homeframe can send the app a page right now (Kiosk Satellite:
    #: only with its remote admin's token). `None`: the app's catalog says.
    sets_page: bool | None = None


class KioskAdapter:
    """Base: every verb unsupported until an app's adapter says otherwise."""

    app: KioskApp

    def __init__(self, app: KioskApp) -> None:
        self.app = app

    def _unsupported(self, capability: str) -> KioskUnsupported:
        return KioskUnsupported(
            self.app.missing.get(capability) or f"{self.app.name} cannot do that."
        )

    def can(self, capability: str) -> bool:
        return capability in self.app.can

    async def status(self) -> KioskStatus:
        raise NotImplementedError

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        raise self._unsupported("set_url")

    async def screen(self, on: bool) -> None:
        raise self._unsupported("screen_on" if on else "screen_off")

    async def brightness(self, percent: int) -> None:
        raise self._unsupported("brightness")

    async def reload(self) -> None:
        raise self._unsupported("reload")


def clamp_percent(value: object) -> int | None:
    try:
        number = round(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return max(0, min(100, number))


def same_origin(a: str | None, b: str | None) -> bool:
    """Same scheme and host:port. Paths and queries are ignored: our runtime
    moves between `/panel?token=…` and `/dashboards/<id>` on its own."""
    if not a or not b:
        return False
    left, right = urlsplit(a.strip()), urlsplit(b.strip())
    return bool(left.netloc) and (left.scheme, left.netloc) == (right.scheme, right.netloc)
