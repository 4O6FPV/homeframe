"""Encrypted secret store — FR-HA-1, FR-SEC-3.

The HA long-lived token, Frigate credentials, and MQTT credentials live here and
nowhere else. Specifically they are never: in a dashboard JSON record, in an API
response body, in a log line (see core.logging redaction), or in the process
environment.

Crypto: Fernet (AES-128-CBC + HMAC-SHA256, authenticated) from `cryptography`.
The key is generated on first run into `data/secret.key` with mode 0600. That
means the store is encrypted *at rest* — it protects the backup tarball, the
mounted volume, and a stray `cat` of the data dir. It does not protect against
an attacker who already has read access as the server user, which is the
correct threat model for a single-tenant LAN appliance: there is no second
principal on the box to hide the key from.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from homeframe.core.logging import get_logger

log = get_logger(__name__)


class SecretStoreError(RuntimeError):
    """Raised when the secret store cannot be read or decrypted."""


class SecretStore:
    """A small encrypted key/value store persisted as one Fernet blob.

    Values are plain strings. The whole map is encrypted as a unit rather than
    per-key so an attacker cannot learn *which* secrets are configured from the
    ciphertext layout.
    """

    def __init__(self, path: Path, key_path: Path) -> None:
        self._path = path
        self._key_path = key_path
        self._lock = threading.Lock()
        self._fernet = Fernet(self._load_or_create_key())
        self._cache: dict[str, str] | None = None

    # --- key management ----------------------------------------------------

    def _load_or_create_key(self) -> bytes:
        if self._key_path.exists():
            key = self._key_path.read_bytes().strip()
            if not key:
                raise SecretStoreError(f"Secret key file {self._key_path} is empty")
            return key

        self._key_path.parent.mkdir(parents=True, exist_ok=True)
        key = Fernet.generate_key()
        # Create with 0600 from the outset — never briefly world-readable.
        fd = os.open(self._key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, key)
        finally:
            os.close(fd)
        log.info("secret_key_created", path=str(self._key_path))
        return key

    # --- persistence -------------------------------------------------------

    def _read(self) -> dict[str, str]:
        if self._cache is not None:
            return self._cache
        if not self._path.exists():
            self._cache = {}
            return self._cache
        blob = self._path.read_bytes()
        if not blob:
            self._cache = {}
            return self._cache
        try:
            plaintext = self._fernet.decrypt(blob)
        except InvalidToken as exc:
            # Wrong key or tampered file. Fail loudly — silently starting with
            # an empty store would look like "HA not configured yet" and
            # cheerfully overwrite the real secrets on the next write.
            raise SecretStoreError(
                f"Cannot decrypt {self._path}: wrong key or corrupted file"
            ) from exc
        self._cache = json.loads(plaintext)
        return self._cache

    def _write(self, data: dict[str, str]) -> None:
        blob = self._fernet.encrypt(json.dumps(data).encode())
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, blob)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, self._path)  # atomic
        self._cache = data

    # --- public API --------------------------------------------------------

    def get(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            return self._read().get(key, default)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            data = dict(self._read())
            data[key] = value
            self._write(data)
        log.info("secret_set", key=key)

    def delete(self, key: str) -> None:
        with self._lock:
            data = dict(self._read())
            if data.pop(key, None) is None:
                return
            self._write(data)
        log.info("secret_deleted", key=key)

    def has(self, key: str) -> bool:
        with self._lock:
            return key in self._read()

    def keys(self) -> list[str]:
        """Key *names* only — safe to expose to the admin UI ("HA: configured")."""
        with self._lock:
            return sorted(self._read())


# Well-known keys.
HA_TOKEN = "ha.token"  # noqa: S105 - key name, not a credential
FRIGATE_PASSWORD = "frigate.password"  # noqa: S105 - key name, not a credential
MQTT_PASSWORD = "mqtt.password"  # noqa: S105 - key name, not a credential
