"""The agent's half of updates (§16.3). The agent runs unprivileged and cannot
install anything itself; it nudges the root helper (systemd/hadash-helper)
through files, and root checks everything it reads from them:

- `/run/hadash/update-request` (JSON: request id, version): the server asked
  for an update. `hadash-update.path` starts the helper, which fetches the
  bundle from the server pinned at install time (/etc/hadash-agent, root's),
  checks the server's signature, installs it in the other slot (A/B), restarts
  the agent and waits for the health beacon. No beacon in 3 minutes: it
  switches back. The request id comes back in the result, so the server
  matches a result to the request it made.
- `/run/hadash/locate-request` (JSON: the server address this agent reaches):
  `hadash-locate.path` starts the helper, which makes sure the address root
  pinned is still the server holding the pinned key, and follows the server
  to a new address only when it proves that key. Sent once per address per
  run: at the first good report, and after discovery found the server again.
- `/run/hadash/healthy` (the running version): written once this version has
  reported to its server with the browser answering and the page painting.
- `/run/hadash/safe-to-restart`: touched while the screen is resting or off,
  nobody touched it for 10 minutes, and the server says no alarm is ringing or
  due. Only its age counts. The OS update waits for a fresh one to restart.
- `<state>/os-policy.json`: the house's OS-update schedule, for the timer.
- `/var/lib/hadash-update/update-result.json` and `os-updates.json`: root's
  directory, written by the helper, read and reported here.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

RUN_DIR = Path("/run/hadash")
ROOT_DIR = Path("/var/lib/hadash-update")
HELPER = Path("/usr/lib/hadash-agent/hadash-helper")
UPDATE_KEY = Path("/etc/hadash-agent/update-key.pem")
#: Root's marker, written by install.sh --image (the Pi and mini PC images).
IMAGE_MARKER = Path("/etc/hadash-agent/image")
IDLE_BEFORE_RESTART_S = 600
_REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")
_VERSION = re.compile(r"^[0-9A-Za-z.+-]{1,32}$")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _write(path: Path, text: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(text)
        os.replace(tmp, path)
        return True
    except OSError as exc:
        log.warning("software_write_failed", path=str(path), error=str(exc))
        return False


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Software:
    def __init__(
        self,
        state_dir: Path,
        *,
        run_dir: Path = RUN_DIR,
        root_dir: Path = ROOT_DIR,
        helper: Path = HELPER,
        key: Path = UPDATE_KEY,
        image_marker: Path = IMAGE_MARKER,
        clock=time.time,
    ) -> None:
        self.state_dir = state_dir
        self.run_dir = run_dir
        self.root_dir = root_dir
        self._helper = helper
        self._key = key
        self._image = image_marker
        self._clock = clock
        self._requested: str | None = None
        self._reported_result: str | None = None
        self._located: str | None = None

    # --- what the agent reports -----------------------------------------------------

    def report_fields(self) -> dict[str, Any]:
        # Installed before 0.4 (no helper) or without the server's key: the
        # admin says "Reinstall from the admin to turn on updates".
        fields: dict[str, Any] = {"ota": self._helper.exists() and self._key.exists()}
        if self._image.exists():
            # Set up from a Homeframe image: system updates are on for it
            # until the admin chooses (backend api/agent.py).
            fields["image"] = True
        waiting = _read_json(self.root_dir / "os-updates.json")
        if waiting and isinstance(waiting.get("count"), int):
            fields["os_updates"] = max(0, waiting["count"])
        result = _read_json(self.root_dir / "update-result.json")
        if result and isinstance(result.get("ok"), bool):
            fields["update_result"] = {
                k: result[k]
                for k in ("request", "version", "ok", "kept", "reason", "at")
                if k in result
            }
        return fields

    # --- what the server says ---------------------------------------------------------

    def apply(self, reply: dict[str, Any], *, running: str, server: str | None = None) -> None:
        """A report's reply. `server` is the address that reply came from: a
        hint root proves before it uses it."""
        if server:
            self._request_locate(server)
        update = reply.get("update")
        if isinstance(update, dict):
            self._request_update(update, running, server)
        policy = reply.get("os_updates_policy")
        if isinstance(policy, dict) and _HHMM.match(str(policy.get("at", ""))):
            _write(
                self.state_dir / "os-policy.json",
                json.dumps(
                    {"enabled": bool(policy.get("enabled")), "at": policy["at"]}
                ),
            )

    def _request_update(self, update: dict[str, Any], running: str, server: str | None) -> None:
        version, request = str(update.get("version", "")), str(update.get("request", ""))
        if not (_VERSION.match(version) and _REQUEST_ID.match(request)) or version == running:
            return
        if self._requested == request:
            return
        body: dict[str, Any] = {"version": version, "request": request}
        if update.get("channel") == "test":
            # A test build from the admin's Device tab: root fetches it from
            # /agent/test/ and installs it only with a valid test stamp.
            body["channel"] = "test"
        if server:
            body["server"] = server
        if _write(self.run_dir / "update-request", json.dumps(body)):
            self._requested = request
            log.info("update_requested", version=version, running=running,
                     channel=body.get("channel", "stable"))

    def _request_locate(self, server: str) -> None:
        if self._located == server or not self._helper.exists() or not self._key.exists():
            return
        if _write(self.run_dir / "locate-request", json.dumps({"server": server})):
            self._located = server

    # --- beacons for the root helpers ----------------------------------------------------

    def beacons(
        self,
        *,
        running: str,
        healthy: bool,
        resting: bool,
        idle_s: float,
        restart_ok: bool,
    ) -> None:
        if healthy:
            _write(self.run_dir / "healthy", running)
        safe = resting and idle_s >= IDLE_BEFORE_RESTART_S and restart_ok
        path = self.run_dir / "safe-to-restart"
        if safe:
            # Its age is what root reads; the time inside is for a person.
            _write(path, str(int(self._clock())))
        else:
            with contextlib.suppress(OSError):
                path.unlink()
