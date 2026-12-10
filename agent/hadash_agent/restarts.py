"""Restart totals — every way a screen put itself back, counted and kept (#134).

A screen that heals itself is a screen that works, and that is exactly why
nobody notices it is sick. Before this, every restart this Pi made on its own
went to the journal and nowhere else: the watchdog's browser restarts
(`kiosk_restart`), its reboots (`kiosk_reboot_requested`), systemd starting a
crashed Chromium again (`Restart=always`, counted by nothing), systemd killing
a wedged agent (`WatchdogSec`), and the Wi-Fi keeper resetting the radio
(`logger -t hadash-wifi`). A kitchen that reboots itself twice a week looks
fine on every morning it is looked at.

So each of them is a running total since install, on disk beside the safe-mode
ledger (it has to outlive the reboots it counts), and the last one is kept
with its reason. The report carries both (`restarts`, `last_restart`); the
server warns when a total grows and puts it in the screen's Activity.

The kinds are the server's fixed vocabulary, shared with the tablet app:

  - `kiosk`  the watchdog restarted the browser (a hung or dark page);
  - `reboot` the watchdog asked for a reboot (the top of the ladder);
  - `agent`  this agent started again after a run that did not end cleanly
             in the same boot (a crash, or systemd's watchdog killing it);
  - `wifi`   the Wi-Fi keeper reset the radio after minutes offline;
  - `app`    systemd started a Chromium that had exited on its own (the
             kiosk unit's `NRestarts`, read now and then).

The tablet app's `renderer`, `hang` and `frozen` are never sent from a Pi.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: The server's vocabulary (backend api/agent.py `RESTART_KINDS`).
KINDS = ("app", "renderer", "hang", "frozen", "kiosk", "reboot", "agent", "wifi")
#: Kept short on the wire; the server cuts longer ones anyway.
REASON_MAX = 200
#: Where hadash-wifi-keeper.sh (root) counts its radio resets: root's own
#: StateDirectory, readable by everybody, written by nobody else. The agent
#: only reads it — a root script writing into the agent's directory could be
#: pointed elsewhere by a symlink planted there.
WIFI_RESETS = Path("/var/lib/hadash-wifi/resets")
#: How often the kiosk unit's restart count is asked for. A subprocess per
#: report is cheap, but not free on a Pi 3, and a crash seen five minutes late
#: is still seen.
NRESTARTS_EVERY_SECONDS = 300.0
#: How long a restart the agent asked for is expected to show up in the
#: kiosk unit's count: the count is read every five minutes.
EXPECTED_WINDOW_SECONDS = 900.0


def boot_id() -> str | None:
    """This boot's id: tells "the agent died" from "the machine went down"."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip() or None
    except OSError:
        return None


class RestartLedger:
    """The running totals and the last restart, on disk."""

    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        wifi_counter: Path | None = WIFI_RESETS,
        boot: Callable[[], str | None] = boot_id,
        unit_restarts: Callable[[], int | None] | None = None,
        unit_exit: Callable[[], str | None] | None = None,
    ) -> None:
        # How the kiosk unit's main program last ended ("killed by SIGSEGV"),
        # when the caller can ask: the reason kept with an `app` restart.
        self._unit_exit = unit_exit
        self.path = Path(path)
        self._clock = clock
        self._monotonic = monotonic
        self._wifi_counter = wifi_counter
        self._boot = boot
        # The kiosk unit's NRestarts, when the caller knows how to ask
        # (service.py, from the kiosk's topology). None: not counted here.
        self._unit_restarts = unit_restarts
        self._unit_checked_at = float("-inf")
        # When the agent itself stopped the browser because it was asked to
        # (new flags, a touch-guard restart, an admin's Restart): the unit's
        # next restart is that, not the browser failing (`expect_restart`).
        self._expected: list[tuple[float, str]] = []
        self.counts: dict[str, int] = {}
        self.last: dict[str, Any] | None = None
        # What the root counter and the kiosk unit said last time, so only
        # growth is added: the Wi-Fi file is itself a total, and NRestarts is
        # a total since this boot that starts again from zero at the next.
        self._wifi_seen: int | None = None
        self._unit_seen: int = 0
        self._unit_boot: str | None = None
        self._load()

    # --- disk -------------------------------------------------------------

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        counts = data.get("counts")
        if isinstance(counts, dict):
            self.counts = {
                k: int(v)
                for k, v in counts.items()
                if k in KINDS and isinstance(v, int) and not isinstance(v, bool) and v >= 0
            }
        last = data.get("last")
        if isinstance(last, dict) and last.get("kind") in KINDS:
            self.last = {
                "kind": str(last["kind"]),
                "reason": str(last.get("reason") or "")[:REASON_MAX],
                "at": int(last.get("at") or 0),
            }
        wifi = data.get("wifi_seen")
        self._wifi_seen = wifi if isinstance(wifi, int) and not isinstance(wifi, bool) else None
        unit = data.get("unit_seen")
        self._unit_seen = unit if isinstance(unit, int) and not isinstance(unit, bool) else 0
        boot = data.get("unit_boot")
        self._unit_boot = boot if isinstance(boot, str) else None

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "counts": self.counts,
                        "last": self.last,
                        "wifi_seen": self._wifi_seen,
                        "unit_seen": self._unit_seen,
                        "unit_boot": self._unit_boot,
                    }
                )
            )
            os.replace(tmp, self.path)
        except OSError as exc:
            # A total that cannot be written is a total that restarts from
            # what was last saved; said, never fatal.
            log.error("restart_ledger_write_failed", path=str(self.path), error=str(exc))

    # --- counting -----------------------------------------------------------

    def note(self, kind: str, reason: str, *, count: int = 1, at: float | None = None) -> None:
        """One more restart of `kind` (or `count` more), and why."""
        if kind not in KINDS or count <= 0:
            return
        self.counts[kind] = self.counts.get(kind, 0) + int(count)
        self.last = {
            "kind": kind,
            "reason": (reason or "")[:REASON_MAX],
            "at": int(self._clock() if at is None else at),
        }
        self._save()

    def agent_started(self, marker: Path) -> bool:
        """The agent is starting: was the previous run's end a clean one?

        The marker holds the boot id of a run in progress and is removed on a
        clean stop (`agent_stopped`). Found at start with *this* boot's id,
        the previous run died under us — a crash, or systemd's watchdog
        killing a wedged agent — and that is one `agent` restart. Found with
        another boot's id, the machine went down with it (a power cut, a
        reboot the ladder already counted): not the agent's restart.
        Returns True when one was counted.
        """
        current = self._boot()
        counted = False
        try:
            previous = marker.read_text().strip()
        except OSError:
            previous = None
        if previous is not None and current is not None and previous == current:
            self.note("agent", "the agent stopped without exiting cleanly and was started again")
            log.warning("agent_restarted_after_unclean_exit")
            counted = True
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(current or "unknown")
        except OSError as exc:
            log.warning("agent_marker_write_failed", path=str(marker), error=str(exc))
        return counted

    @staticmethod
    def agent_stopped(marker: Path) -> None:
        """A clean stop: the next start is not a restart."""
        try:
            marker.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("agent_marker_remove_failed", path=str(marker), error=str(exc))

    def expect_restart(self, why: str) -> None:
        """The agent just stopped the browser on purpose, so systemd starting
        it again is a restart that was asked for. The next count of the
        kiosk unit says so in its reason ("after asked: ...", which the
        server forgives, core/asked_restarts.py) and not as the browser
        failing (#217)."""
        self._expected.append((self._monotonic(), why))
        del self._expected[:-10]

    def _take_expected(self, count: int) -> list[str]:
        """The reasons of up to `count` expected restarts still inside
        `EXPECTED_WINDOW_SECONDS`; they are used up."""
        now = self._monotonic()
        self._expected = [
            (at, why) for at, why in self._expected if 0 <= now - at <= EXPECTED_WINDOW_SECONDS
        ]
        taken, self._expected = self._expected[:count], self._expected[count:]
        return [why for _, why in taken]

    def refresh(self) -> None:
        """Pick up the restarts counted outside this process: the Wi-Fi
        keeper's radio resets and systemd's restarts of a crashed browser."""
        self._refresh_wifi()
        if self._unit_restarts is not None:
            now = self._monotonic()
            if now - self._unit_checked_at >= NRESTARTS_EVERY_SECONDS:
                self._unit_checked_at = now
                self._refresh_unit(self._unit_restarts)

    def _refresh_wifi(self) -> None:
        if self._wifi_counter is None:
            return
        try:
            raw = self._wifi_counter.read_text().strip()
            stamp = self._wifi_counter.stat().st_mtime
        except OSError:
            return
        try:
            total = int(raw)
        except ValueError:
            return
        if total < 0:
            return
        seen = self._wifi_seen
        if seen is None:
            # First sight of the keeper's file (a new agent on a Pi that has
            # been resetting its radio for a while): every reset it counted
            # is one this screen made, so all of them go in once.
            grown = total
        elif total < seen:
            # The keeper's file was reset (a reinstall wiped root's state):
            # start again from it rather than never counting again.
            grown = total
        else:
            grown = total - seen
        self._wifi_seen = total
        if grown > 0:
            self.note(
                "wifi",
                "Wi-Fi stayed down for 5 minutes; the radio was reset",
                count=grown,
                at=stamp,
            )
        elif seen != total:
            self._save()

    def _refresh_unit(self, ask: Callable[[], int | None]) -> None:
        try:
            restarts = ask()
        except Exception as exc:  # noqa: BLE001 - never lose a report over it
            log.debug("kiosk_nrestarts_failed", error=str(exc))
            return
        if restarts is None or restarts < 0:
            return
        boot = self._boot()
        if boot != self._unit_boot:
            # NRestarts counts from zero again every boot (and every daemon
            # start), so a new boot's baseline is zero, not last boot's value.
            self._unit_boot = boot
            self._unit_seen = 0
        grown = restarts - self._unit_seen if restarts >= self._unit_seen else restarts
        self._unit_seen = restarts
        if grown > 0:
            # The ones the agent asked for first, so that when the browser
            # also failed on its own the last reason kept is the failure.
            asked = self._take_expected(grown)
            if asked:
                self.note("app", f"after asked: {asked[-1]}"[:REASON_MAX], count=len(asked))
                grown -= len(asked)
        if grown > 0:
            how = None
            if self._unit_exit is not None:
                try:
                    how = self._unit_exit()
                except Exception as exc:  # noqa: BLE001 - never lose a report over it
                    log.debug("kiosk_exit_failed", error=str(exc))
            self.note(
                "app",
                # With how it ended when systemd says (#189: a compositor
                # killed by SIGSEGV at every start read as "exited on its own").
                f"the kiosk was {how} and systemd started it again"
                if how
                else "the browser exited on its own and systemd started it again",
                count=grown,
            )
        else:
            self._save()

    # --- the report ---------------------------------------------------------

    def report(self) -> dict[str, Any]:
        """`restarts` and `last_restart`, as the report carries them."""
        return {
            "restarts": dict(self.counts),
            "last_restart": dict(self.last) if self.last else None,
        }


def unit_last_exit(
    service: str,
    *,
    user_service: bool,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> str | None:
    """How the kiosk unit's main program last ended, when it did not end
    well: "killed by SIGSEGV", "exited with status 1". None when it ended
    cleanly, has not ended, or systemd cannot be asked. The main program is
    the compositor (labwc or cage), so this is the compositor's own end."""
    argv = ["systemctl"]
    if user_service:
        argv.append("--user")
    argv += ["show", "-p", "Result", "-p", "ExecMainStatus", service]
    try:
        result = runner(argv, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if getattr(result, "returncode", 1) != 0:
        return None
    shown = dict(
        line.split("=", 1) for line in str(result.stdout).splitlines() if "=" in line
    )
    try:
        status = int(shown.get("ExecMainStatus", "").strip())
    except ValueError:
        return None
    how = shown.get("Result", "").strip()
    if how in ("signal", "core-dump"):
        try:
            name = signal.Signals(status).name
        except ValueError:
            name = f"signal {status}"
        return f"killed by {name}"
    if how == "exit-code":
        return f"exited with status {status}"
    return None


def unit_nrestarts(
    service: str,
    *,
    user_service: bool,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> int | None:
    """How many times systemd has restarted the kiosk unit this boot.

    `systemctl show` is read-only, so it works from the sandboxed agent for a
    system unit too. A manual `systemctl restart` (the watchdog's) is not in
    it: NRestarts counts only the restarts `Restart=` made, which is exactly
    "the browser died and systemd put it back".
    """
    argv = ["systemctl"]
    if user_service:
        argv.append("--user")
    argv += ["show", "-p", "NRestarts", "--value", service]
    try:
        result = runner(argv, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if getattr(result, "returncode", 1) != 0:
        return None
    try:
        return int(str(result.stdout).strip())
    except ValueError:
        return None
