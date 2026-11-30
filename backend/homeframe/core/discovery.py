"""The shared secret behind mDNS server adoption — security-3's cure.

An agent whose server has stopped answering browses `_homeframe._tcp` (or the
legacy `_hadash._tcp`) and, until now, adopted any host that answered
`/healthz` with `{"status": "ok"}`. That is one static avahi file away from
handing a rogue LAN host every panel's device token and full kiosk control for
the length of a backend outage. The
token cannot be the proof — the server stores only a hash of it — so the
proof is a per-install secret that the server mints and `install.sh` writes
into `/etc/hadash-agent.toml`:

- the agent sends a fresh nonce to `GET /api/agent/identity?nonce=…`;
- the server answers HMAC-SHA256(secret, nonce + "\\n" + its own Host header);
- the agent recomputes the HMAC over the *candidate's* netloc and adopts
  only on a match.

Binding the proof to the Host header is what defeats a relaying rogue: a
candidate at 192.0.2.50:8080 that forwards the nonce to the real server
gets a proof over "192.0.2.71:8080", which the agent — signing over the
address it is actually talking to — rejects.

The secret lives in the encrypted secret store beside the session signing
key and is minted lazily on first use, so `adminctl discovery-secret` on a
fresh install prints a value rather than an error.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from homeframe.core.logging import get_logger
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

DISCOVERY_SECRET_KEY = "discovery_secret"  # noqa: S105 - key name, not a credential


def discovery_secret(store: SecretStore) -> str:
    """The install's discovery secret, minted on first use.

    Same lazy-creation shape as the session signing key (auth/sessions.py):
    the first caller — the identity endpoint, the provisioner, or the
    operator's `adminctl discovery-secret` — creates it, and every later
    caller reads the same value.
    """
    value = store.get(DISCOVERY_SECRET_KEY)
    if not value:
        value = secrets.token_urlsafe(32)
        store.set(DISCOVERY_SECRET_KEY, value)
        log.info("discovery_secret_created")
    return value


def proof(secret: str, nonce: str, host: str) -> str:
    """HMAC-SHA256 over the nonce and the address the answer is given from.

    The agent computes the same thing over the candidate's netloc
    (agent/hadash_agent/discovery.py `_prove`); the two must stay in
    lockstep, and the newline between the parts is what stops a nonce from
    running into a host.
    """
    return hmac.new(
        secret.encode(), f"{nonce}\n{host}".encode(), hashlib.sha256
    ).hexdigest()
