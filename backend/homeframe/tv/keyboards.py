"""A TV's keyboard: whether its default input method draws one on the screen.

Google TV's remote service installs a phone-keyboard bridge as an input method
(`com.google.android.tv.remote.service/.ImeBridgeService`). Typing from the
Google TV app on a phone can leave it as the TV's *default* input method, and
it draws nothing: every text field then only says "Use the keyboard on your
mobile device" (the living room Shield, 2026-12-03). The TV app reports its
default input method with each heartbeat (`keyboard`); the admin's TV page
then offers "Use the on-screen keyboard", which sets Gboard (or the Leanback
keyboard) back as the default over ADB. Never on its own: some people type on
their phone on purpose. The TV app's own fallback is its D-pad keyboard
(tv-app Keyboard.kt), which keeps the same list as `NOT_ON_SCREEN`.
"""

from __future__ import annotations

from typing import Any

#: Input methods that draw no keyboard on the TV: phone bridges and voice-only ones.
NOT_ON_SCREEN: tuple[str, ...] = (
    "com.google.android.tv.remote.service/",
    "com.nvidia.shield.remote.server/",
    "com.amazon.tv.ime.remote",
    "voiceinputmethodservice",
    "voiceime",
    "voicesearch.ime",
)

#: The on-screen keyboards to set back, in order of preference.
ON_SCREEN: tuple[str, ...] = (
    "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME",
    "com.google.android.leanback.ime/com.google.leanback.ime.LeanbackImeService",
)


def draws_on_screen(ime: str | None) -> bool:
    text = (ime or "").strip().lower()
    return bool(text) and not any(part in text for part in NOT_ON_SCREEN)


def describe(state: dict[str, Any]) -> dict[str, Any] | None:
    """The admin's view of a TV's keyboard, or None when its app doesn't report one."""
    ime = state.get("keyboard")
    if not isinstance(ime, str) or not ime:
        return None
    return {"default": ime, "on_screen": draws_on_screen(ime)}


def pick(installed: list[str]) -> str | None:
    """The on-screen keyboard to make the default, of those installed."""
    have = {line.strip() for line in installed if line.strip()}
    return next((ime for ime in ON_SCREEN if ime in have), None)
