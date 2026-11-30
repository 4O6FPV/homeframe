"""The setup key: how a screen from a Homeframe image knows it was adopted by
the server its owner chose, not by another one answering on the network.

A screen from an image carries no server and no key. Before this, anything on
the house network that answered `_homeframe._tcp` could start a pairing, adopt
the screen itself, and have its own update key pinned (root on the screen, by
over-the-air update). So the screen proves the adopter can see it:

- per pairing, the screen draws a **setup key** of 8 characters (40 bits,
  Crockford base32) and shows it under the code, never sending it anywhere;
- it sends only a nonce, the address it dialled and a commitment,
  `HMAC(d, "commit" || address)`, where `d` is a slow hash (scrypt, 32 MiB) of
  the setup key salted with the nonce;
- the admin types the code **and** the setup key in Adopt. This server checks
  the commitment (a typo is caught before anything is bound) and hands the
  screen its update key with a tag, `HMAC(d, "pin" || raw key || address)`;
- the screen pins that key and address only when the tag checks out. The
  device token and discovery secret come sealed under `d` (`seal`), so no one
  in the middle of plain HTTP can read them. The screen also commits to its
  own address on the route; a start that reaches this server from another
  address went through another machine (a relay), and Adopt says so and asks.

A server that never saw the screen cannot make the tag. One that relays the
real server's pairing sees a tag for the real key only; to forge one for its
own key it must find the setup key from the commitment or the tag: 2^40 scrypt
evaluations inside ten minutes: the screen gives each setup key up after ten
minutes whatever the server says, and draws a new one for every code. The
agent has the same code (agent/hadash_agent/setup.py), held
to the same test vector.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
KEY_LENGTH = 8
NONCE_BYTES = 16
SALT_PREFIX = b"homeframe-setup-v1\x00"
#: 32 MiB and about 0.1 s on a PC, 1 s on a Pi 3: once per pairing for the
#: screen and per Adopt for the server; 2^40 of them for anyone guessing.
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 * 1024 * 1024

_HEX = re.compile(r"^[0-9a-f]+$")
_FOLD = str.maketrans({"I": "1", "L": "1", "O": "0"})


def normalise(typed: str | None) -> str | None:
    """What the admin typed, as a setup key: case, spaces and dashes do not
    matter, and I/L/O read as 1/1/0 (Crockford). None when it is not one."""
    text = re.sub(r"[^A-Z0-9]", "", (typed or "").upper()).translate(_FOLD)
    if len(text) != KEY_LENGTH or any(ch not in CROCKFORD for ch in text):
        return None
    return text


_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~/\-]*)?$")


def valid_offer(nonce: str, commit: str, url: str, src: str) -> bool:
    if src:
        try:
            ipaddress.IPv4Address(src)
        except ValueError:
            return False
    return (
        len(url) <= 200
        and bool(_URL.match(url))
        and len(nonce) == 2 * NONCE_BYTES
        and len(commit) == 64
        and bool(_HEX.match(nonce))
        and bool(_HEX.match(commit))
    )


def derive(key: str, nonce_hex: str) -> bytes:
    return hashlib.scrypt(
        key.encode("ascii"),
        salt=SALT_PREFIX + bytes.fromhex(nonce_hex),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=32,
    )


def commitment(derived: bytes, url: str, src: str) -> str:
    """Binds the address the screen dialled and its own address on that route
    (`src`): a relay can change neither unseen, and the server sees a start
    that came from elsewhere than `src` (lookup's `relayed`)."""
    message = b"commit\x00" + url.encode("ascii") + b"\x00" + src.encode("ascii")
    return hmac.new(derived, message, hashlib.sha256).hexdigest()


def raw_public_key(pem: str) -> bytes:
    """The 32 raw bytes of an ed25519 public key in PEM (SPKI)."""
    body = "".join(line for line in pem.strip().splitlines() if "-----" not in line)
    der = base64.b64decode(body, validate=True)
    if len(der) != 44 or not der.startswith(bytes.fromhex("302a300506032b6570032100")):
        raise ValueError("not an ed25519 public key")
    return der[12:]


def pin_tag(derived: bytes, update_key_pem: str, url: str) -> str:
    """The key and the address the screen will pin, proven by `d`."""
    return hmac.new(
        derived,
        b"pin\x00" + raw_public_key(update_key_pem) + url.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def _stream(key: bytes, iv: bytes, length: int) -> bytes:
    out = b""
    counter = 0
    while len(out) < length:
        out += hmac.new(key, iv + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        counter += 1
    return out[:length]


def seal(derived: bytes, secrets_json: bytes, iv: bytes) -> dict[str, str]:
    """The device token and discovery secret, readable only by the screen
    that drew the setup key: HMAC-SHA256 in counter mode, then a MAC over
    the IV and ciphertext (encrypt-then-MAC). Anyone in the middle of plain
    HTTP sees neither."""
    enc = hmac.new(derived, b"deliver-enc", hashlib.sha256).digest()
    mac = hmac.new(derived, b"deliver-mac", hashlib.sha256).digest()
    stream = _stream(enc, iv, len(secrets_json))
    ct = bytes(a ^ b for a, b in zip(secrets_json, stream, strict=True))
    tag = hmac.new(mac, iv + ct, hashlib.sha256).hexdigest()
    return {"iv": iv.hex(), "ct": ct.hex(), "mac": tag}


def check(
    typed: str | None, nonce_hex: str, commit_hex: str, url: str, src: str
) -> bytes | None:
    """`d` when the typed key matches the screen's commitment, else None."""
    key = normalise(typed)
    if key is None:
        return None
    derived = derive(key, nonce_hex)
    if not hmac.compare_digest(commitment(derived, url, src), commit_hex):
        return None
    return derived
