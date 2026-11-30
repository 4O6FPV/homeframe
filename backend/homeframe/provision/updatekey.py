"""The key this server signs the screen agent's bundle with (§16.3).

**The trust model, in one place.**

- The server holds one ed25519 private key, minted on first use and kept in the
  encrypted secret store (storage/secrets.py), beside its SSH key.
- Its public key travels inside the agent bundle (`agent/update-key.pem`), and
  a Pi pins it at install time, as root, in `/etc/hadash-agent/update-key.pem`
  (agent/lib/updates.sh). The install is trusted because of how it arrives:
  - **the one line** the admin shows carries the bootstrap's SHA-256, and the
    bootstrap carries the bundle's, so the key a Pi pins is the one the admin's
    own page vouched for, even over plain HTTP on the house network;
  - **adopt over SSH** sends the bundle over the SSH session the admin signed
    in to with the Pi's password (and the host key pinned on first use).
- Every **over-the-air update** is fetched by root on the Pi
  (agent/systemd/hadash-helper) and its signature checked against the pinned
  key before anything is unpacked. A swapped bundle on the network fails;
  an older signed bundle is refused too (a replay is still signed), and the
  version installed is the one inside the signed bundle.
- An update never changes the pinned key. A new key (the server's data was
  lost, or the key was rotated) means reinstalling each Pi from the admin;
  until then its updates say they were not signed.
- The key, not the address, is the server's identity. The address is where
  it was last seen: a screen whose server stops proving the key there (a new
  DHCP lease) looks for it (the agent's address, mDNS) and follows it only to
  an address that signs the screen's own challenge with the pinned key
  (`/agent/identity-proof`, api/screen_updates.py; hadash-helper `reach`).

What is out of scope: the admin's own page is the root of trust. If somebody
can change the page the admin reads the one line from, they can change the
line; serve the admin over HTTPS where the house network is not trusted.
"""

from __future__ import annotations

import threading

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from homeframe.core.logging import get_logger
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

#: The secret store's name for it (a key name, not a credential).
UPDATE_KEY = "provision.update_key"
_lock = threading.Lock()


def update_key(store: SecretStore) -> Ed25519PrivateKey:
    """The private key, minted and stored the first time it is asked for."""
    with _lock:
        text = store.get(UPDATE_KEY)
        if text:
            key = serialization.load_pem_private_key(text.encode(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                # Never replaced quietly: every Pi pinned the old one, and a new
                # key would stop their updates without a word.
                raise RuntimeError("The stored screen update key is not an ed25519 key.")
            return key
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        store.set(UPDATE_KEY, pem.decode())
        log.info("update_key_created")
        return key


def public_pem(store: SecretStore) -> bytes:
    """What a Pi pins: the SubjectPublicKeyInfo PEM, three lines."""
    return (
        update_key(store)
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )


def sign(store: SecretStore, data: bytes) -> bytes:
    """A raw 64-byte ed25519 signature (what `openssl pkeyutl -verify -rawin` checks)."""
    return update_key(store).sign(data)
