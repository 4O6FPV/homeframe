"""Secret store — FR-HA-1 (encrypted at rest), FR-SEC-3 (never leaks)."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from homeframe.storage.secrets import HA_TOKEN, SecretStore, SecretStoreError

TOKEN = "eyJhbGciOiJIUzI1NiJ9.super-secret-long-lived-token.signature"


def make_store(tmp_path: Path) -> SecretStore:
    return SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")


def test_roundtrip(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.set(HA_TOKEN, TOKEN)
    assert store.get(HA_TOKEN) == TOKEN
    assert store.has(HA_TOKEN)
    assert store.keys() == [HA_TOKEN]


def test_persists_across_instances(tmp_path: Path) -> None:
    make_store(tmp_path).set(HA_TOKEN, TOKEN)
    # A fresh instance reuses the key file rather than generating a new one.
    assert make_store(tmp_path).get(HA_TOKEN) == TOKEN


def test_ciphertext_does_not_contain_the_secret(tmp_path: Path) -> None:
    """FR-SEC-3: the token must not be readable from the data volume."""
    store = make_store(tmp_path)
    store.set(HA_TOKEN, TOKEN)
    blob = (tmp_path / "secrets.enc").read_bytes()
    assert TOKEN.encode() not in blob
    assert b"ha.token" not in blob  # key names are encrypted too
    with pytest.raises(json.JSONDecodeError):
        json.loads(blob)


def test_key_file_is_owner_only(tmp_path: Path) -> None:
    make_store(tmp_path).set(HA_TOKEN, TOKEN)
    mode = (tmp_path / "secret.key").stat().st_mode
    assert stat.S_IMODE(mode) == 0o600
    assert stat.S_IMODE((tmp_path / "secrets.enc").stat().st_mode) == 0o600


def test_delete_and_missing_key(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.set(HA_TOKEN, TOKEN)
    store.delete(HA_TOKEN)
    assert store.get(HA_TOKEN) is None
    assert not store.has(HA_TOKEN)
    store.delete(HA_TOKEN)  # idempotent, must not raise


def test_keys_exposes_names_not_values(tmp_path: Path) -> None:
    """The admin UI needs 'is HA configured?' without ever seeing the token."""
    store = make_store(tmp_path)
    store.set(HA_TOKEN, TOKEN)
    store.set("mqtt.password", "hunter2")
    assert store.keys() == ["ha.token", "mqtt.password"]
    assert TOKEN not in str(store.keys())


@pytest.mark.adversarial
def test_wrong_key_fails_loudly(tmp_path: Path) -> None:
    """A wrong/rotated key must not read as 'no secrets configured'.

    Silently returning {} would look like a fresh install and the next write
    would overwrite the real secrets — data loss disguised as a clean start.
    """
    make_store(tmp_path).set(HA_TOKEN, TOKEN)
    (tmp_path / "secret.key").write_bytes(Fernet.generate_key())
    with pytest.raises(SecretStoreError, match="Cannot decrypt"):
        make_store(tmp_path).get(HA_TOKEN)


@pytest.mark.adversarial
def test_tampered_ciphertext_is_rejected(tmp_path: Path) -> None:
    """Fernet is authenticated: flipping a byte must fail, not silently decrypt."""
    make_store(tmp_path).set(HA_TOKEN, TOKEN)
    path = tmp_path / "secrets.enc"
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 0xFF
    path.write_bytes(bytes(blob))
    with pytest.raises(SecretStoreError):
        make_store(tmp_path).get(HA_TOKEN)


@pytest.mark.adversarial
def test_empty_key_file_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "secret.key").write_bytes(b"")
    with pytest.raises(SecretStoreError, match="empty"):
        make_store(tmp_path)
