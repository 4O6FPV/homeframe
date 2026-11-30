"""Pairing a screen by code — the book behind it (panels/pairing.py)."""

from __future__ import annotations

import asyncio

import pytest

from homeframe.panels import pairing
from homeframe.panels.pairing import ALPHABET, PairingBook, PairingError, normalise, shown


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_codes_are_six_unambiguous_characters() -> None:
    for _ in range(200):
        code = pairing.new_code()
        assert len(code) == 6
        assert set(code) <= set(ALPHABET)
    assert not set("0OQ1IL2Z5S8B") & set(ALPHABET), "no look-alikes"
    assert shown("ACD3FG") == "ACD-3FG"
    assert normalise(" acd-3fg ") == "ACD3FG"


def test_a_claimed_code_hands_the_key_over_once() -> None:
    book = PairingBook()
    pending, secret = book.start("tablet", "SM-T220", "192.0.2.40")
    found = book.begin_claim(shown(pending.code).lower(), "admin:192.0.2.9")
    assert found is pending
    book.complete(
        pending, delivery={"kind": "tablet", "panel_id": "hall", "token": "k"}, bound={"id": "hall"}
    )

    first = asyncio.run(book.wait(pending.id, secret, timeout=0.1))
    assert first == {"status": "paired", "kind": "tablet", "panel_id": "hall", "token": "k"}
    again = asyncio.run(book.wait(pending.id, secret, timeout=0.1))
    assert again == {"status": "expired"}, "single use: the key is not handed out twice"
    with pytest.raises(PairingError) as caught:
        book.find(pending.code, "admin:192.0.2.9")
    assert caught.value.status == 404, "and the code is gone"


def test_waiting_needs_the_secret_not_the_code() -> None:
    book = PairingBook()
    pending, _secret = book.start("browser", None, "192.0.2.40")
    book.complete(pending, delivery={"token": "k"}, bound={"id": "x"})
    assert asyncio.run(book.wait(pending.id, "not-the-secret", timeout=0.1)) == {
        "status": "expired"
    }
    assert asyncio.run(book.wait(pending.code, "", timeout=0.1)) == {"status": "expired"}


def test_a_wait_returns_as_soon_as_the_code_is_claimed() -> None:
    book = PairingBook()
    pending, secret = book.start("browser", None, "192.0.2.40")

    async def scenario() -> dict:
        waiter = asyncio.create_task(book.wait(pending.id, secret, timeout=5))
        await asyncio.sleep(0.05)
        book.complete(pending, delivery={"token": "k"}, bound={"id": "x"})
        return await asyncio.wait_for(waiter, 1)

    assert asyncio.run(scenario())["status"] == "paired"


def test_an_unclaimed_wait_says_waiting_then_the_code_expires() -> None:
    clock = Clock()
    book = PairingBook(clock=clock)
    pending, secret = book.start("browser", None, "192.0.2.40")
    assert asyncio.run(book.wait(pending.id, secret, timeout=0.01))["status"] == "waiting"
    clock.now += pairing.CODE_TTL_SECONDS + 1
    assert asyncio.run(book.wait(pending.id, secret, timeout=0.01)) == {"status": "expired"}
    with pytest.raises(PairingError):
        book.find(pending.code, "admin:x")


def test_starts_are_limited_per_address_and_in_number() -> None:
    book = PairingBook()
    for _ in range(pairing.STARTS_PER_WINDOW):
        book.start("browser", None, "192.0.2.40")
    with pytest.raises(PairingError) as caught:
        book.start("browser", None, "192.0.2.40")
    assert caught.value.status == 429 and caught.value.retry_after > 0
    book.start("browser", None, "192.0.2.41")  # another screen is not held up

    full = PairingBook()
    for index in range(pairing.MAX_PENDING):
        full.start("browser", None, f"10.0.{index // 200}.{index % 200}")
    with pytest.raises(PairingError) as caught:
        full.start("browser", None, "10.9.9.9")
    assert caught.value.status == 503


def test_wrong_codes_are_limited() -> None:
    book = PairingBook()
    pending, _ = book.start("browser", None, "192.0.2.40")
    for _ in range(pairing.CLAIM_FAILURES_PER_WINDOW):
        with pytest.raises(PairingError) as caught:
            book.find("AAAAAA", "admin:192.0.2.9")
        assert caught.value.status == 404
    with pytest.raises(PairingError) as caught:
        book.find(pending.code, "admin:192.0.2.9")
    assert caught.value.status == 429, "even the right code waits once the guesses ran out"


def test_wrong_codes_are_limited_for_the_whole_server_too() -> None:
    book = PairingBook()
    statuses = []
    for index in range(pairing.CLAIM_FAILURES_TOTAL + 2):
        try:
            book.find("AAAAAA", f"admin:192.0.2.{index}")
        except PairingError as exc:
            statuses.append(exc.status)
    assert statuses[: pairing.CLAIM_FAILURES_TOTAL] == [404] * pairing.CLAIM_FAILURES_TOTAL
    assert statuses[-1] == 429, "a new admin address does not buy more guesses"


def test_a_code_being_claimed_cannot_be_claimed_twice_and_an_abandoned_claim_frees_it() -> None:
    book = PairingBook()
    pending, _ = book.start("browser", None, "192.0.2.40")
    book.begin_claim(pending.code, "a")
    with pytest.raises(PairingError):
        book.begin_claim(pending.code, "b")
    book.abandon_claim(pending)
    assert book.begin_claim(pending.code, "b") is pending


def test_the_devices_label_is_kept_short_and_printable() -> None:
    book = PairingBook()
    pending, _ = book.start("browser", "x\x00y\n" + "z" * 200, "192.0.2.40")
    assert pending.label.startswith("xy") and len(pending.label) == 64
    with pytest.raises(PairingError):
        book.start("toaster", None, "192.0.2.40")
    public = pending.public(book.now())
    assert "code" not in public and "secret_hash" not in public


def test_a_start_from_the_screens_own_address_is_not_relayed() -> None:
    book = pairing.PairingBook(clock=lambda: 0.0)
    offer = ("00" * 16, "00" * 32, "http://192.0.2.7:8080")
    direct, _ = book.start("agent", "pc", "192.0.2.50", setup=(*offer, "192.0.2.50"))
    relayed, _ = book.start("agent", "pc", "192.0.2.66", setup=(*offer, "192.0.2.50"))
    assert direct.public(0)["relayed"] is False
    assert relayed.public(0)["relayed"] is True


def test_one_address_holds_a_few_codes_at_most() -> None:
    book = pairing.PairingBook(clock=lambda: 0.0)
    book.start_limiter = pairing.RateLimiter(100, 600)
    first, _ = book.start("browser", None, "192.0.2.9")
    for _ in range(pairing.PENDING_PER_ADDRESS):
        book.start("browser", None, "192.0.2.9")
    assert book.pending_count() == pairing.PENDING_PER_ADDRESS
    assert first.id not in book._by_id  # noqa: SLF001 - the oldest went
