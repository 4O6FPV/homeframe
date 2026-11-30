"""URL normalisation — the single place a typed address becomes a connection.

Shared by the Home Assistant and Frigate setup paths, so a hole here is a hole
in both.
"""

from __future__ import annotations

import pytest

from homeframe.ha.errors import HAInvalidURL
from homeframe.ha.urls import normalize_base_url, websocket_url

# --- the happy path ---------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://ha.test", "http://ha.test"),
        ("https://ha.test/", "https://ha.test"),
        ("ha.test:8123", "http://ha.test:8123"),
        ("HTTPS://HA.TEST", "https://HA.TEST"),
        ("  https://ha.test  ", "https://ha.test"),
        ("http://ha.test/some/path", "http://ha.test"),
    ],
)
def test_normalises_to_a_bare_base_url(raw: str, expected: str) -> None:
    assert normalize_base_url(raw) == expected


def test_websocket_url_is_derived_from_the_same_place(_=None) -> None:
    """The wizard's "test connection" and the long-lived client must never
    disagree about what they are connecting to."""
    assert websocket_url("ha.test:8123") == "ws://ha.test:8123/api/websocket"
    assert websocket_url("https://ha.test") == "wss://ha.test/api/websocket"


# --- refusals ---------------------------------------------------------------


@pytest.mark.parametrize("raw", ["", "   ", None, 42])
def test_empty_input_is_refused(raw) -> None:
    with pytest.raises(HAInvalidURL):
        normalize_base_url(raw)


@pytest.mark.parametrize("raw", ["ftp://ha.test", "file:///etc/passwd"])
def test_an_unsupported_scheme_is_refused(raw: str) -> None:
    """A file:// URL reaching a connection attempt would be a fault."""
    with pytest.raises(HAInvalidURL):
        normalize_base_url(raw)


def test_credentials_in_the_url_are_refused() -> None:
    """They would end up in logs and in the stored config record."""
    with pytest.raises(HAInvalidURL):
        normalize_base_url("http://user:pass@ha.test")




# --- hostname validation ----------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    ["not a url", "a b.com", "ha local:8123", "http://has space/", "!!!", "http://@"],
)
def test_a_string_that_is_not_a_hostname_is_refused(raw: str) -> None:
    """Without this, "not a url" becomes "http://not a url" and is stored
    happily — the scheme prefix makes it look parsed, and the operator only
    finds out when every request fails with an error that never mentions the
    address they typed."""
    with pytest.raises(HAInvalidURL):
        normalize_base_url(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("hass.example.com", "http://hass.example.com"),
        ("192.0.2.10:8123", "http://192.0.2.10:8123"),
        ("[::1]:8123", "http://[::1]:8123"),
        ("homeassistant.local", "http://homeassistant.local"),
        # Underscores are not legal in DNS but are common on LANs and resolve
        # fine; refusing them would break real installs to enforce a spec
        # nobody's resolver applies.
        ("ha_local:8123", "http://ha_local:8123"),
    ],
)
def test_real_lan_addresses_still_work(raw: str, expected: str) -> None:
    assert normalize_base_url(raw) == expected
