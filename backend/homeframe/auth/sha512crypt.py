"""SHA-512 crypt (`$6$`), the hash `/etc/shadow` holds on every Linux a screen
runs (Ulrich Drepper's "Unix crypt using SHA-256 and SHA-512", the algorithm
in glibc and libxcrypt), with the default 5000 rounds.

Only for one thing: a screen's one-time remote-access password
(panels/support.py). The server makes the password, shows it once, and sends
the screen this hash; it keeps neither. Python's own `crypt` module left the
standard library in 3.13, and this is the whole algorithm, so it is here
rather than a dependency. Not for the server's own accounts: those are
Argon2id (auth/passwords.py).
"""

from __future__ import annotations

import hashlib
import secrets

_ALPHABET = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_ROUNDS = 5000
#: The order the digest's bytes are taken in, three at a time.
_ORDER = (
    (0, 21, 42), (22, 43, 1), (44, 2, 23), (3, 24, 45), (25, 46, 4), (47, 5, 26), (6, 27, 48),
    (28, 49, 7), (50, 8, 29), (9, 30, 51), (31, 52, 10), (53, 11, 32), (12, 33, 54),
    (34, 55, 13), (56, 14, 35), (15, 36, 57), (37, 58, 16), (59, 17, 38), (18, 39, 60),
    (40, 61, 19), (62, 20, 41),
)


def _b64(value: int, count: int) -> str:
    out = []
    for _ in range(count):
        out.append(_ALPHABET[value & 0x3F])
        value >>= 6
    return "".join(out)


def make_salt() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(16))


def sha512_crypt(password: str, salt: str | None = None) -> str:
    """`$6$<salt>$<86 characters>` for `password`; a new 16-character salt
    unless one is given (the tests give the reference vectors' salts)."""
    salt = make_salt() if salt is None else salt[:16]
    if not salt or any(ch not in _ALPHABET for ch in salt):
        raise ValueError("a salt is 1 to 16 characters of [./0-9A-Za-z]")
    key, salt_bytes = password.encode("utf-8"), salt.encode("ascii")
    sha = hashlib.sha512
    size = 64

    alternate = sha(key + salt_bytes + key).digest()
    first = sha(key + salt_bytes)
    first.update((alternate * (len(key) // size + 1))[: len(key)])
    length = len(key)
    while length:
        first.update(alternate if length & 1 else key)
        length >>= 1
    digest = first.digest()

    p_bytes = (sha(key * len(key)).digest() * (len(key) // size + 1))[: len(key)]
    s_bytes = sha(salt_bytes * (16 + digest[0])).digest()[: len(salt_bytes)]

    for round_number in range(_ROUNDS):
        step = sha()
        step.update(p_bytes if round_number & 1 else digest)
        if round_number % 3:
            step.update(s_bytes)
        if round_number % 7:
            step.update(p_bytes)
        step.update(digest if round_number & 1 else p_bytes)
        digest = step.digest()

    out = "".join(
        _b64((digest[a] << 16) | (digest[b] << 8) | digest[c], 4) for a, b, c in _ORDER
    )
    out += _b64(digest[63], 2)
    return f"$6${salt}${out}"
