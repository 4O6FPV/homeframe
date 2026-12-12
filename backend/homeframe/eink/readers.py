"""Kindle and Kobo e-readers as e-ink displays, through TRMNL-compatible clients (#148).

An e-reader that runs one of these clients asks `GET /api/display` like a
TRMNL does (eink/trmnl.py) and shows the picture. Homeframe has none of this
hardware: everything here is from the clients' own source, read on 2026-12-12,
and no reader has run it yet (docs/E-INK.md says so, and what to check).

  kindle    usetrmnl/trmnl-kindle (zip_example/TRMNL.sh, commit 3a5653b): a
            jailbroken Kindle with KUAL. curl, headers `access-token`,
            `percent-charged`, `png-width`, `png-height`, `rssi`, `ID`. Reads
            `image_url`, `filename` and `refresh_rate` with sed, which needs
            `"image_url":"` written without a space; sleeps at least 300
            seconds. Draws with `eips -f -g <file>` at 0,0: no scaling and no
            turning, so the PNG has to be the panel's own pixels.
  kobo      usetrmnl/trmnl-kobo v1.1.0 (src/TRMNL/trmnlloop.sh): NickelMenu
            and NiLuJe's Kobostuff. curl, headers `ID`, `Access-Token`,
            `Percent-Charged`, `Battery-Voltage`, `Battery-Charging`, `RSSI`,
            `FW-Version`. Reads `image_url` and `refresh_rate`; draws with
            FBInk, the panel held upright for a PNG. Can post its log to
            `/api/log`.
  koreader  usetrmnl/trmnl-koreader (trmnl.koplugin/main.lua, commit 07ddc6a):
            any device KOReader runs on. Headers `access-token`,
            `percent-charged`, `png-width`, `png-height` (KOReader's screen as
            it is turned), `battery-charging`, `rssi`, `ID`. Skips the download
            when `filename` has not changed; scales the picture to its screen.

None of them calls `/api/setup` or says a `Model`: the key is pasted into the
client's config, so the admin adds the reader first (eink/admin.py
`add_reader`) and Homeframe knows it by its key at its first wake, then by
the address (`ID`) it gave.

The sizes are the panels' own pixels, upright, from TRMNL's model table
(usetrmnl.com/api/models, the same day) turned to portrait. That a Kindle and
a Kobo want portrait pixels is read from the two scripts, not seen on a
device: `EinkDisplay.rotation` turns the picture for a reader on its side.
Models whose table entry does not match the panel (Kindle 2024, Paperwhite
6th generation, Kobo Glo and Aura H2O) and the Kindle Scribe (1860x2480
upright, within the renderer's 2560 a side) are left to "Other", with the size
typed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

Client = str  # "kindle" | "kobo" | "koreader"

CLIENTS: dict[str, dict[str, str]] = {
    "kindle": {
        "name": "TRMNL for Kindle",
        "url": "https://github.com/usetrmnl/trmnl-kindle",
        "needs": "A jailbroken Kindle with KUAL.",
    },
    "kobo": {
        "name": "TRMNL for Kobo",
        "url": "https://github.com/usetrmnl/trmnl-kobo",
        "needs": "NickelMenu and NiLuJe's Kobostuff on the Kobo.",
    },
    "koreader": {
        "name": "TRMNL for KOReader",
        "url": "https://github.com/usetrmnl/trmnl-koreader",
        "needs": "KOReader on the reader (a Kindle needs a jailbreak for it).",
    },
}


@dataclass(frozen=True)
class Reader:
    id: str
    name: str
    client: Client
    width: int
    height: int
    note: str = ""


_UNTESTED = "Built from the client's source; not yet run on a real reader."

READERS: tuple[Reader, ...] = (
    Reader("kindle_300", "Kindle Paperwhite (7th to 10th generation) or Voyage", "kindle",
           1072, 1448),
    Reader("kindle_basic", "Kindle (7th, 8th or 10th generation)", "kindle", 600, 800),
    Reader("kindle_oasis", "Kindle Oasis (2nd or 3rd generation)", "kindle", 1264, 1680),
    Reader("kindle_pw11", "Kindle Paperwhite (11th generation)", "kindle", 1236, 1648),
    Reader("kindle_other", "Another Kindle", "kindle", 600, 800,
           note="Set its size in Settings: the panel's own pixels, upright."),
    Reader("kobo_clara", "Kobo Clara HD or Clara 2E", "kobo", 1072, 1448),
    Reader("kobo_libra", "Kobo Libra 2 or Libra Colour", "kobo", 1264, 1680,
           note="A Libra Colour is drawn in grays."),
    Reader("kobo_aura_one", "Kobo Aura ONE", "kobo", 1404, 1872),
    Reader("kobo_sage", "Kobo Sage or Forma", "kobo", 1440, 1920),
    Reader("kobo_touch", "Kobo Touch or Mini", "kobo", 600, 800),
    Reader("kobo_other", "Another Kobo", "kobo", 1072, 1448,
           note="Set its size in Settings: the panel's own pixels, upright."),
    Reader("koreader", "Any reader running KOReader", "koreader", 1072, 1448,
           note="Drawn at the size KOReader reports; KOReader scales it to the screen."),
)

#: Models drawn at whatever size the client says (`png-width`, `png-height`).
REPORTS_SIZE = frozenset({"koreader"})


def note_for(reader: Reader) -> str:
    return f"{reader.note} {_UNTESTED}".strip()


def setup_for(reader: Reader, *, server: str, key: str, mac: str) -> list[dict[str, str]]:
    """What goes on the reader, as the files and settings its client reads.

    `server` is this server's address as the reader reaches it. The key is in
    here: this is shown once, when the reader is added or given a new key.
    """
    server = server.rstrip("/")
    if reader.client == "kindle":
        return [
            {"file": "apikey.txt", "text": key},
            {"file": "TRMNL_config.sh", "text": f'BASE_URL="{server}"'},
        ]
    if reader.client == "kobo":
        config = {
            "TrmnlId": mac,
            "TrmnlToken": key,
            "TrmnlApiUrl": server,
            "ImageFormat": "png",
        }
        return [{"file": "config.json", "text": json.dumps(config, indent=2)}]
    return [
        {"file": "apikey.txt", "text": key},
        {"file": "Base URL (the plugin's settings)", "text": server},
    ]
