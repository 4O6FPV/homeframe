"""The test suite hashes passwords with the cheapest Argon2id parameters
(tests/conftest.py). Production must not: this holds the hasher the code
builds to the library's defaults, which auth/passwords.py promises."""

from __future__ import annotations

from argon2 import PasswordHasher

from homeframe.auth import passwords

PRODUCTION = passwords._tests_production_hasher  # type: ignore[attr-defined]
PASSWORD = "a-sufficiently-long-password"


def _strength(hasher: PasswordHasher) -> tuple[object, ...]:
    return (hasher.type, hasher.time_cost, hasher.memory_cost, hasher.parallelism,
            hasher.hash_len, hasher.salt_len)


def test_production_hashes_at_the_librarys_defaults() -> None:
    assert _strength(PRODUCTION) == _strength(PasswordHasher())
    assert PRODUCTION.memory_cost >= 19 * 1024  # OWASP's floor for Argon2id
    hashed = PRODUCTION.hash(PASSWORD)
    assert PRODUCTION.verify(hashed, PASSWORD)
    assert not PRODUCTION.check_needs_rehash(hashed)


def test_a_hash_as_weak_as_the_tests_would_be_upgraded_in_production() -> None:
    weak = passwords.hash_password(PASSWORD)
    assert passwords.verify_password(weak, PASSWORD)
    assert not passwords.verify_password(weak, PASSWORD + "x")
    assert PRODUCTION.check_needs_rehash(weak)
