"""Touch kept from the kiosk's window system, and why (#189).

A clone touch panel sent twenty touches a second with nobody near it and
labwc died within a second of every start: no page, so nothing the page or
this agent did about touch (#222's "Ignore touch") could help. The deciding
is root's, before each start of the kiosk (`hadash-helper kiosk-guard`, the
kiosk unit's drop-in `25-hadash-kiosk-guard.conf`): it listens to each
touchscreen for a second, counts the kiosk's restarts, and keeps a device
from the window system with a udev rule libinput honors under cage and labwc
alike. This module is the agent's side of it:

- **reads** what the guard decided (`/run/hadash-kiosk-guard/state.json`,
  root's) for the report: which device, and why (`stream`, `off_screen`,
  `crash_loop`, `asked`);
- **asks**: the admin's "Ignore touch" is left in the agent's own state
  directory (`touch-ask.json`), where the guard reads it at the kiosk's next
  start, so the switch holds below the page too. The browser is restarted
  once for it (`TouchGuard.wants_restart`);
- **asks for one more try**: touch that the guard took away by itself comes
  back at the kiosk's next start when the device is quiet then. So that a
  screen does not wait for somebody to restart it, the agent restarts the
  browser once per boot after its own watchers have seen `QUIET_SECONDS`
  without a fault (`give_back_due`), with a token the guard counts
  (`GUARD_RECHECKS` in the helper): after that one try, a touchscreen that
  is taken away again stays away until the computer restarts.

A touchscreen kept away for what it sent (`stream`, `off_screen`) is given
back by root itself: the guard sets a timer, listens again (after 10 s, 30 s,
2 min, then every 5 min) and, once the device is quiet, takes its rule away
and has udev announce the device to the running compositor (the helper's
`kiosk-guard-relisten`; one panel only chattered for its first seconds after
power, #189). labwc and cage both take the device from that announcement
and a finger reaches the page with nothing restarted (the Pi lab's `relisten`
stage), so the agent only reports: the notice follows the state.

A screen without the guard (installed before it and not yet updated, or a Pi
on its own desktop) has no state file: nothing is reported and nothing is
restarted.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent.logging import get_logger
from hadash_agent.restarts import boot_id

log = get_logger(__name__)

STATE = Path("/run/hadash-kiosk-guard/state.json")
ASK = "touch-ask.json"
#: Why touch is kept away, as the guard writes it and the server knows it.
STREAM, OFF_SCREEN, CRASH_LOOP, ASKED = "stream", "off_screen", "crash_loop", "asked"
REASONS = (STREAM, OFF_SCREEN, CRASH_LOOP, ASKED)
#: Without a fault for this long, a touchscreen the guard took away is given
#: one more try (the browser restarts, the guard listens again).
QUIET_SECONDS = 600.0
#: The helper's GUARD_RECHECKS: tries a boot.
RECHECKS = 1


class TouchGuard:
    def __init__(
        self,
        state_dir: Path,
        *,
        state: Path = STATE,
        boot: Callable[[], str | None] = boot_id,
    ) -> None:
        self._ask_path = Path(state_dir) / ASK
        self._state = state
        self._boot = boot
        self._seq = 0
        #: The "Ignore touch" value the browser was last restarted for.
        self._restarted_for: bool | None = None

    # --- what the guard decided ----------------------------------------------

    def read(self) -> dict[str, Any] | None:
        """The guard's word at the kiosk's last start, or None (no guard, or
        a file from before this boot)."""
        try:
            data = json.loads(self._state.read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("boot") != (self._boot() or ""):
            return None
        return data

    @staticmethod
    def reasons(state: dict[str, Any] | None) -> list[str]:
        found = (state or {}).get("reasons")
        if not isinstance(found, list):
            return []
        return [reason for reason in REASONS if reason in found]

    def report_fields(self, state: dict[str, Any] | None) -> dict[str, Any]:
        """`touch_blocked` (why, empty when touch is let through) and the
        first device kept away for what it did itself."""
        if state is None:
            return {}
        fields: dict[str, Any] = {"touch_blocked": self.reasons(state)}
        blocked = state.get("blocked")
        for device in blocked if isinstance(blocked, list) else []:
            if not isinstance(device, dict) or not isinstance(device.get("name"), str):
                continue
            if device.get("why") in (STREAM, OFF_SCREEN) or "touch_blocked_device" not in fields:
                fields["touch_blocked_device"] = device["name"][:80]
                if device.get("why") in (STREAM, OFF_SCREEN):
                    break
        return fields

    # --- what the agent asks ---------------------------------------------------

    def _asked(self) -> dict[str, Any]:
        try:
            data = json.loads(self._ask_path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, ask: dict[str, Any]) -> bool:
        try:
            self._ask_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._ask_path.with_name(f".{ASK}.tmp")
            tmp.write_text(json.dumps(ask) + "\n")
            os.replace(tmp, self._ask_path)
            return True
        except OSError as exc:
            log.warning("touch_ask_not_written", error=str(exc))
            return False

    def ask(self, ignore: bool) -> None:
        """Leave "Ignore touch" where the guard reads it."""
        was = self._asked()
        if was.get("ignore") is ignore or (not ignore and not was):
            # Said already, or never asked for anything: no file for "no".
            return
        self._write({**was, "ignore": ignore})

    def wants_restart(self, ignore: bool, state: dict[str, Any] | None) -> bool:
        """Whether the browser should restart now so the guard applies (or
        takes back) "Ignore touch". Once per value: a guard that never
        agrees is not restarted for again."""
        if state is None or bool(state.get("asked")) is ignore:
            self._restarted_for = None
            return False
        if self._restarted_for is ignore:
            return False
        self._restarted_for = ignore
        return True

    def give_back_due(self, state: dict[str, Any] | None, quiet_seconds: float | None) -> bool:
        """Whether touch the guard took away by itself gets its one more try:
        the watchers have seen no fault for `QUIET_SECONDS`."""
        if state is None or quiet_seconds is None or quiet_seconds < QUIET_SECONDS:
            return False
        reasons = self.reasons(state)
        if not reasons or ASKED in reasons or not state.get("blocked"):
            return False
        rechecks = state.get("rechecks")
        return isinstance(rechecks, int) and rechecks < RECHECKS

    def request_recheck(self) -> bool:
        """A new token for the guard: this boot's, so one left by an earlier
        boot asks for nothing."""
        boot = self._boot()
        if not boot:
            return False
        self._seq += 1
        return self._write({**self._asked(), "recheck": f"{boot}:{os.getpid()}-{self._seq}"})
