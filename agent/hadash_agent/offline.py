"""The offline page — what the wall shows while its server cannot be reached (#134).

Before this, a screen that booted with the server down showed Chromium's own
error page ("This site can't be reached") until somebody fixed the server: the
installer boots the kiosk to a blank page, the agent sends it to the server,
and the server is not there. The board's service-worker shell cannot help: it
only installs in a secure context, and a house server on plain http over the
LAN is not one. And an alarm due in that window simply did not ring.

So the agent keeps a small local page of its own, in its state directory
(`<state>/offline/index.html`, from `offline.html` in this package, so an
over-the-air update carries it) and puts the browser on it whenever "home" is
somewhere the browser cannot get to (kiosk.py `ensure_kiosk_home`). The page
shows a large clock, "Reconnecting to Homeframe…" and the next alarm; it RINGS
that alarm itself when its time comes (a synthesized tone, rising, with a big
Dismiss, for at most 30 minutes); and it probes the server's `/healthz` with
backoff, going back to the board the moment the server answers.

What it knows comes from `offline-data.js` beside it, which sets
`window.__hfOffline`: the server's address, the board's URL, this panel's id,
and the last `alarms` block the server sent (api/agent.py `_alarms`: the next
48 hours of this panel's rings, epoch ms). Written atomically, and only when
it changes, so a steady report costs no write. The directory is the agent's
own (0700), and the kiosk runs as the same user, so the board URL's token is
no more exposed here than in the kiosk's own command line.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

_PAGE_SOURCE = Path(__file__).with_name("offline.html")
DATA_PREFIX = "window.__hfOffline = "
#: The fields of an alarm entry the page reads; anything else the server adds
#: later is left out rather than carried blind into a script.
_ENTRY_KEYS = ("id", "at", "label", "rise_seconds", "volume", "snooze_minutes")
#: The page is small and the block covers 48 hours; a runaway block is cut.
MAX_UPCOMING = 50


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def clean_alarms(block: Any) -> dict[str, Any]:
    """The server's alarms block, kept to the shape the page reads."""
    if not isinstance(block, dict):
        return {"revision": 0, "upcoming": [], "ringing": []}
    upcoming = []
    for entry in block.get("upcoming") or []:
        if not isinstance(entry, dict):
            continue
        at = entry.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            continue
        kept = {k: entry.get(k) for k in _ENTRY_KEYS if entry.get(k) is not None}
        kept["at"] = int(at)
        kept["id"] = str(entry.get("id") or "")
        if isinstance(kept.get("label"), str):
            kept["label"] = kept["label"][:80]
        else:
            kept.pop("label", None)
        upcoming.append(kept)
    upcoming.sort(key=lambda e: (e["at"], e["id"]))
    ringing = [str(r) for r in block.get("ringing") or [] if isinstance(r, (str, int))]
    revision = block.get("revision")
    return {
        "revision": revision if isinstance(revision, int) else 0,
        "upcoming": upcoming[:MAX_UPCOMING],
        "ringing": ringing[:MAX_UPCOMING],
    }


class OfflinePage:
    """The page on disk, and the data file it reads."""

    def __init__(
        self,
        state_dir: Path,
        *,
        source: Path = _PAGE_SOURCE,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._clock = clock
        self.dir = Path(state_dir) / "offline"
        self.page = self.dir / "index.html"
        self.data = self.dir / "offline-data.js"
        self._source = source
        self._written: str | None = None
        self.state: dict[str, Any] = self._load()

    @property
    def url(self) -> str:
        """The page's file:// URL, for the kiosk."""
        return self.page.absolute().as_uri()

    def install(self) -> bool:
        """Put the shipped page in place (rewritten only when it differs).
        False when it cannot be: the agent then simply never shows it."""
        try:
            text = self._source.read_text(encoding="utf-8")
        except OSError as exc:
            log.warning("offline_page_missing", source=str(self._source), error=str(exc))
            return False
        try:
            current = self.page.read_text(encoding="utf-8") if self.page.exists() else None
            if current != text:
                _write_atomic(self.page, text)
            if not self.data.exists():
                # The page must load even before the first server reply.
                self._write({"alarms": clean_alarms(None), "hour12": None, **self.state})
        except OSError as exc:
            log.warning("offline_page_write_failed", path=str(self.page), error=str(exc))
            return False
        return True

    def _load(self) -> dict[str, Any]:
        """What the last run wrote: the page keeps working across a restart
        of the agent, and the service learns the board's path from it."""
        try:
            raw = self.data.read_text(encoding="utf-8")
        except OSError:
            return {}
        if not raw.startswith(DATA_PREFIX):
            return {}
        try:
            data = json.loads(raw[len(DATA_PREFIX):].strip().rstrip(";"))
        except ValueError:
            return {}
        if not isinstance(data, dict):
            return {}
        self._written = raw
        return data

    def update(
        self,
        *,
        server_url: str | None,
        kiosk_path: str | None,
        token: str | None,
        panel_id: str | None,
        alarms: Any = None,
    ) -> bool:
        """Record what the page needs; True when the file was rewritten.

        `alarms` None means "this reply did not carry the block": the last
        one stays (an old server, or a config reply without it).
        """
        state = dict(self.state)
        if server_url:
            state["serverUrl"] = server_url.rstrip("/")
        if kiosk_path:
            state["kioskPath"] = kiosk_path
        if server_url and kiosk_path and token:
            state["boardUrl"] = f"{server_url.rstrip('/')}{kiosk_path}?token={token}"
        if panel_id:
            state["panelId"] = panel_id
        if alarms is not None:
            cleaned = clean_alarms(alarms)
            before = (state.get("alarms") or {}).get("ringing") or []
            if not cleaned["ringing"]:
                state.pop("ringingSince", None)
            elif cleaned["ringing"] != before or "ringingSince" not in state:
                # When the server's ring started, as near as the agent knows:
                # the page rings what was ringing for what is left of its
                # half hour, and not a moment past it after a long outage.
                state["ringingSince"] = int(self._clock() * 1000)
            state["alarms"] = cleaned
        state.setdefault("alarms", clean_alarms(None))
        # The page's 12/24-hour choice: not served yet, so the browser's
        # locale decides (null). Kept as a field so a later server can say.
        state.setdefault("hour12", None)
        return self._write(state)

    def _write(self, state: dict[str, Any]) -> bool:
        # ensure_ascii (the default) escapes U+2028/2029 and every non-ASCII
        # character, so a label can never end the statement early.
        text = DATA_PREFIX + json.dumps(state, sort_keys=True) + ";\n"
        self.state = state
        if text == self._written:
            return False
        try:
            _write_atomic(self.data, text)
        except OSError as exc:
            log.warning("offline_data_write_failed", path=str(self.data), error=str(exc))
            return False
        self._written = text
        return True
