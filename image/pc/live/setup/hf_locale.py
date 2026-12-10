"""The language of the setup screens and the layout of a plugged-in keyboard.

The first setup screen offers both (image/brand/setup-ui). This file holds
the lists, the choice, and what the choice does:

- **Language**: one per catalog the screens carry (`ui/strings.<tag>.json`,
  named by its own `"_name"`). The screens switch at once. On the installed
  screen it becomes the kiosk's preferred language (hf-install.sh), which a
  house set to "each device's own" language follows; any other house speaks
  the language chosen in Homeframe.
- **Keyboard**: for a keyboard plugged into the PC (the one on the screen
  types the same in every layout). On the stick it is labwc's
  (`XKB_DEFAULT_LAYOUT` in its `environment` file, read again when labwc is
  told to reconfigure); hf-install.sh gives the installed screen's kiosk and
  console the same layout.

The names are each language's own, so they read the same whatever the
screens' language is.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess  # nosec B404 - fixed argv
from pathlib import Path

#: id, XKB layout, XKB variant, name. A short list of common layouts; `us`
#: first, the rest by name.
KEYBOARDS: tuple[tuple[str, str, str, str], ...] = (
    ("us", "us", "", "English (US)"),
    ("gb", "gb", "", "English (UK)"),
    ("us-intl", "us", "intl", "English (US, international)"),
    ("cz", "cz", "", "Čeština"),
    ("dk", "dk", "", "Dansk"),
    ("de", "de", "", "Deutsch"),
    ("ch", "ch", "", "Deutsch (Schweiz)"),
    ("es", "es", "", "Español"),
    ("latam", "latam", "", "Español (Latinoamérica)"),
    ("fr", "fr", "", "Français"),
    ("be", "be", "", "Français (Belgique)"),
    ("ca", "ca", "", "Français (Canada)"),
    ("ch-fr", "ch", "fr", "Français (Suisse)"),
    ("it", "it", "", "Italiano"),
    ("hu", "hu", "", "Magyar"),
    ("no", "no", "", "Norsk"),
    ("pl", "pl", "", "Polski"),
    ("pt", "pt", "", "Português"),
    ("br", "br", "", "Português (Brasil)"),
    ("fi", "fi", "", "Suomi"),
    ("se", "se", "", "Svenska"),
    ("tr", "tr", "", "Türkçe"),
)
_BY_ID = {k[0]: k for k in KEYBOARDS}

#: The layout a language starts with, until the person picks one. A language
#: that is not here (Arabic: a Wi-Fi password is typed in Latin letters)
#: starts with `us`.
LANGUAGE_KEYBOARD = {
    "en": "us", "en-US": "us", "en-GB": "gb", "cs": "cz", "da": "dk", "de": "de", "de-CH": "ch",
    "es": "es", "es-419": "latam", "fr": "fr", "fr-BE": "be", "fr-CA": "ca", "fr-CH": "ch-fr",
    "it": "it", "hu": "hu", "nb": "no", "no": "no", "pl": "pl", "pt": "pt", "pt-BR": "br",
    "fi": "fi", "sv": "se", "tr": "tr",
}

_TAG = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
_CATALOG = re.compile(r"strings\.(.+)\.json")


def languages(ui: Path) -> list[dict]:
    """The languages the screens carry: English first, then by tag. A catalog
    without a `"_name"` of its own is not offered."""
    found: dict[str, str] = {}
    try:
        files = sorted(ui.glob("strings.*.json"))
    except OSError:
        files = []
    for path in files:
        match = _CATALOG.fullmatch(path.name)
        if not match or not _TAG.fullmatch(match.group(1)):
            continue
        try:
            name = json.loads(path.read_text(encoding="utf-8")).get("_name")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(name, str) and name.strip() and len(name) <= 40:
            found[match.group(1)] = name.strip()
    found.setdefault("en", "English")
    return [{"id": "en", "name": found["en"]}] + [{"id": tag, "name": found[tag]} for tag in sorted(found) if tag != "en"]


def keyboard_for(language: str) -> str:
    """The layout a language starts with."""
    return LANGUAGE_KEYBOARD.get(language) or LANGUAGE_KEYBOARD.get(language.split("-")[0]) or "us"


class Locale:
    """The choice, kept for as long as the stick runs (`run/locale.json`)."""

    def __init__(self, ui: Path, run: Path, labwc_env: Path) -> None:
        self.ui, self.file, self.labwc_env = ui, run / "locale.json", labwc_env
        self.language = "en"
        self.keyboard = "us"
        #: The person picked a layout: a later change of language leaves it.
        self.keyboard_chosen = False
        try:
            kept = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        if isinstance(kept, dict):
            if kept.get("language") in self._language_ids():
                self.language = kept["language"]
            if kept.get("keyboard") in _BY_ID:
                self.keyboard = kept["keyboard"]
            self.keyboard_chosen = kept.get("keyboard_chosen") is True

    def _language_ids(self) -> list[str]:
        return [entry["id"] for entry in languages(self.ui)]

    def state(self) -> dict:
        """The `locale` part of the screens' state (image/brand/setup-ui/API.md)."""
        return {
            "language": self.language,
            "languages": languages(self.ui),
            "keyboard": self.keyboard,
            "keyboards": [{"id": k[0], "name": k[3]} for k in KEYBOARDS],
        }

    def choose(self, body: dict) -> tuple[int, dict]:
        """`POST /api/locale`: `{"language": "<id>"}`, `{"keyboard": "<id>"}` or both."""
        language, keyboard = body.get("language"), body.get("keyboard")
        if language is None and keyboard is None:
            return 400, {"error": "nothing_chosen"}
        if language is not None and (not isinstance(language, str) or language not in self._language_ids()):
            return 400, {"error": "not_a_language"}
        if keyboard is not None and (not isinstance(keyboard, str) or keyboard not in _BY_ID):
            return 400, {"error": "not_a_keyboard"}
        before = self.keyboard
        if language is not None:
            self.language = language
            if not self.keyboard_chosen:
                self.keyboard = keyboard_for(language)
        if keyboard is not None:
            self.keyboard, self.keyboard_chosen = keyboard, True
        self._keep()
        if self.keyboard != before:
            self.apply_keyboard(reconfigure=True)
        return 200, {"ok": True}

    def _keep(self) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({
                "language": self.language, "keyboard": self.keyboard, "keyboard_chosen": self.keyboard_chosen,
            }) + "\n", encoding="utf-8")
        except OSError:
            pass

    def xkb(self) -> tuple[str, str]:
        """(layout, variant) of the chosen keyboard."""
        chosen = _BY_ID[self.keyboard]
        return chosen[1], chosen[2]

    def apply_keyboard(self, reconfigure: bool) -> None:
        """The setup screen's own keyboard: labwc's environment file, and (once
        labwc runs) a reconfigure, which reads that file again and gives every
        keyboard the new layout. Called at start too, before the screen is up,
        so a restarted screen has the layout already."""
        layout, variant = self.xkb()
        try:
            self.labwc_env.write_text(f"XKB_DEFAULT_LAYOUT={layout}\nXKB_DEFAULT_VARIANT={variant}\n", encoding="utf-8")
            os.chmod(self.labwc_env, 0o644)
        except OSError:
            return
        if reconfigure:
            reconfigure_labwc()

    def env(self) -> dict[str, str]:
        """What hf-install.sh is told (it checks each value again)."""
        layout, variant = self.xkb()
        return {"HF_KEYBOARD_LAYOUT": layout, "HF_KEYBOARD_VARIANT": variant, "HF_LANGUAGE": self.language}


def reconfigure_labwc() -> None:
    """SIGHUP to every labwc (what `labwc --reconfigure` sends): there is one,
    the setup screen's."""
    try:
        found = subprocess.run(["/usr/bin/pgrep", "-x", "labwc"], capture_output=True, text=True,  # nosec B603
                               check=False, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return
    for pid in found:
        if pid.isdigit():
            try:
                os.kill(int(pid), signal.SIGHUP)
            except OSError:
                pass
