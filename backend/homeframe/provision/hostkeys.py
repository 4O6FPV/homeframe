"""SSH host keys for provisioning: trusted on first use, then pinned.

The installer used to connect with host-key checking off, on the reasoning
that Pis get reinstalled and a changed key is normal at home. True — but it
also meant the password and root were handed to whatever answered at that
address. Pinning keeps the reinstall path one deliberate click away instead:

  - the first connection to a host records its key;
  - every later connection must present the same key, checked by asyncssh
    *before* authentication, so a password is never sent to a stranger;
  - a changed key is refused with `host_key_changed`, and the admin's
    "Trust the new key" (`forget`) is the only way past it.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from homeframe.core.logging import get_logger

log = get_logger(__name__)


class HostKeyPins:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    @staticmethod
    def _key(host: str, port: int) -> str:
        return f"{host.strip().lower()}:{int(port)}"

    def _load(self) -> dict[str, str]:
        try:
            data = json.loads(self._path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        tmp.replace(self._path)

    def get(self, host: str, port: int = 22) -> str | None:
        with self._lock:
            return self._load().get(self._key(host, port))

    def pin(self, host: str, port: int, public_key: str) -> None:
        with self._lock:
            data = self._load()
            data[self._key(host, port)] = public_key.strip()
            self._save(data)
        log.info("ssh_host_key_pinned", host=host, port=port)

    def forget(self, host: str, port: int = 22) -> bool:
        with self._lock:
            data = self._load()
            removed = data.pop(self._key(host, port), None) is not None
            if removed:
                self._save(data)
        if removed:
            log.warning("ssh_host_key_forgotten", host=host, port=port)
        return removed

    # --- asyncssh ----------------------------------------------------------

    def connect_options(self, host: str, port: int) -> dict[str, Any]:
        """`known_hosts` for asyncssh: the pinned key, or none yet (first use)."""
        pinned = self.get(host, port)
        if not pinned:
            return {"known_hosts": None}
        import asyncssh

        return {"known_hosts": ([asyncssh.import_public_key(pinned)], [], [])}

    def remember(self, connection: Any, host: str, port: int) -> None:
        """After a first-use connection: pin the key the host presented."""
        if self.get(host, port):
            return
        try:
            key = connection.get_server_host_key()
        except Exception:  # noqa: BLE001 - a fake connection in tests, say
            return
        if key is not None:
            self.pin(host, port, key.export_public_key().decode())


HOST_KEY_CHANGED_MESSAGE = (
    "{host}'s SSH host key is not the one recorded the first time it was "
    "provisioned. If it was reinstalled, choose 'Trust the new key' and try "
    "again; if not, something else is answering at that address."
)


def is_host_key_mismatch(exc: Exception) -> bool:
    try:
        import asyncssh
    except ImportError:  # pragma: no cover
        return False
    return isinstance(exc, asyncssh.HostKeyNotVerifiable)
