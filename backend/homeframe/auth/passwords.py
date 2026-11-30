"""Password hashing — FR-SEC-1 ("hashed (argon2/bcrypt)").

Argon2id via argon2-cffi. Parameters are the library defaults, which track the
OWASP recommendation; `needs_rehash` lets us raise them later and transparently
upgrade stored hashes on the next successful login.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher()

# Long enough to matter, short enough that we don't hand an attacker a cheap
# CPU-exhaustion vector by hashing a 10 MB "password" (resource
# exhaustion). Argon2 cost is fixed, but the pre-hash copy is not free.
MAX_PASSWORD_BYTES = 1024
#: The fewest characters a password may have: the one number every place that
#: sets a password checks (auth/router.py, adminctl.py) and says.
MIN_LENGTH = 12
MIN_PASSWORD_LENGTH = MIN_LENGTH


class PasswordError(ValueError):
    """Raised when a password fails policy checks."""


def validate_password(password: str) -> str:
    if not isinstance(password, str):
        raise PasswordError("Password must be a string")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
        )
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise PasswordError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
    return password


def hash_password(password: str) -> str:
    return _hasher.hash(validate_password(password))


def hash_secret(value: str) -> str:
    """Hash a short secret that is deliberately exempt from password policy.

    A PIN (FR-SEC-5) is 4-12 digits, which no sane password policy would allow.
    That is correct for what it is: not an account credential, but a second
    factor on an *already authenticated* session, guarding a physical action at
    a panel someone is standing in front of. Its threat model is a houseguest
    tapping "unlock", not an offline cracker — and the short length is exactly
    why it is stored hashed and verified server-side rather than compared in a
    browser.

    The upper byte bound still applies, so an oversized value cannot be used to
    burn CPU.
    """
    if not isinstance(value, str) or not value:
        raise PasswordError("Secret must be a non-empty string")
    if len(value.encode()) > MAX_PASSWORD_BYTES:
        raise PasswordError(f"Secret must be at most {MAX_PASSWORD_BYTES} bytes")
    return _hasher.hash(value)


def verify_password(password_hash: str, password: str) -> bool:
    """Constant-time-ish verify. Never raises on a bad password — returns False.

    An oversized password is rejected before hashing rather than after, so a
    flood of huge login bodies can't burn CPU.
    """
    if not isinstance(password, str) or len(password.encode()) > MAX_PASSWORD_BYTES:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True
