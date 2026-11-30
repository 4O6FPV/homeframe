"""The setup key (panels/setupkey.py): the same vector as the agent's
(agent/tests/test_setup.py), and what guessing it costs."""

from __future__ import annotations

import time

from homeframe.panels import pairing, setupkey

PEM = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MCowBQYDK2VwAyEAA6EHv/POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg=\n"
    "-----END PUBLIC KEY-----\n"
)
NONCE = "000102030405060708090a0b0c0d0e0f"
COMMIT = "9072c36f5e057911034e1373e25712d7bdc51daf61ee78cbfc0508ad3e44bc81"
URL = "http://192.0.2.7:8080"
SRC = "192.0.2.50"
SEALED = {
    "iv": "00" * 16,
    "ct": "da41fbb7a840ee36ce5664a5be1d",
    "mac": "51544e6bd15affe41840619ca416ebbf9438038a7ffe1f9fde4bde6f834b50f7",
}
TAG = "2ef807ab1dd0f1ce51009fe87a96c2fde38191927761bc30f23b6889b183df8b"


def test_the_shared_vector() -> None:
    derived = setupkey.derive("K7PQ4XM2", NONCE)
    assert setupkey.commitment(derived, URL, SRC) == COMMIT
    assert setupkey.seal(derived, b'{"token": "t"}', bytes(16)) == SEALED
    assert setupkey.pin_tag(derived, PEM, URL) == TAG
    assert setupkey.pin_tag(derived, PEM, "http://192.0.2.66:8080") != TAG


def test_typing_is_forgiving_but_strict_about_length() -> None:
    assert setupkey.normalise("k7pq-4xm2") == "K7PQ4XM2"
    assert setupkey.normalise(" ilo0 1234 ") == "11001234"
    assert setupkey.normalise("K7PQ4XM") is None
    assert setupkey.normalise("K7PQ4XM2Z") is None
    assert setupkey.normalise("K7PQ4XMU") is None  # U is not Crockford
    assert setupkey.check("K7PQ-4XM2", NONCE, COMMIT, URL, SRC) is not None
    assert setupkey.check("K7PQ-4XM3", NONCE, COMMIT, URL, SRC) is None
    assert setupkey.check("K7PQ-4XM2", NONCE, COMMIT, "http://192.0.2.66:8080", SRC) is None
    assert setupkey.check(None, NONCE, COMMIT, URL, SRC) is None


def test_guessing_the_setup_key_inside_a_codes_life_is_out_of_reach() -> None:
    """40 bits behind a 32 MiB scrypt. Even an attacker a hundred thousand times faster
    than this machine needs far longer than the code lives on average."""
    assert len(setupkey.CROCKFORD) ** setupkey.KEY_LENGTH >= 2**40
    assert 128 * setupkey.SCRYPT_R * setupkey.SCRYPT_N >= 32 * 1024 * 1024
    started = time.perf_counter()
    setupkey.derive("00000000", NONCE)
    one = time.perf_counter() - started
    assert one > 0.002, "scrypt is not being slow: check the parameters"
    attacker_rate = 1e5 / one  # guesses per second
    expected_s = 2**39 / attacker_rate
    assert expected_s > 10 * pairing.CODE_TTL_SECONDS
