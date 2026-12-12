"""FreeKiosk through its REST API (#72), against a fake tablet.

The fake answers as FreeKiosk's docs/rest-api.md documents: `X-Api-Key`,
`{"success": bool, "data": ...}`, 401 for a wrong key, 403 for control
commands switched off. No live device.
"""

from __future__ import annotations

import json

import httpx
import pytest

from homeframe.kiosk import apps
from homeframe.kiosk import freekiosk_rest as fk
from homeframe.kiosk.adapter import KioskError

STATUS = {
    "battery": {"level": 85, "charging": True},
    "screen": {"on": True, "brightness": 75, "screensaverActive": False},
    "webview": {"currentUrl": "http://example.com/panel?token=abc"},
    "device": {"version": "2.1.0", "deviceName": "gta3xl"},
}
KEY = "test-key-123"


class FakeTablet:
    def __init__(self, key: str = KEY, *, control: bool = True) -> None:
        self.key, self.control = key, control
        self.requests: list[tuple[str, str, dict | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, request.url.path, body))
        if self.key and request.headers.get("x-api-key") != self.key:
            return httpx.Response(401, json={"success": False, "error": "Unauthorized"})
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"success": True, "data": STATUS})
        if request.method == "POST" and not self.control:
            return httpx.Response(403, json={"success": False, "error": "disabled"})
        return httpx.Response(200, json={"success": True})


@pytest.fixture
def tablet(monkeypatch) -> FakeTablet:
    fake = FakeTablet()
    monkeypatch.setattr(fk, "transport", httpx.MockTransport(fake))
    return fake


def adapter(key: str = KEY) -> fk.FreeKioskRestAdapter:
    return fk.FreeKioskRestAdapter({"url": "http://192.0.2.40:8080", "key": key})


def test_the_catalog_says_freekiosk_has_a_rest_way_in() -> None:
    listed = {entry["id"]: entry for entry in apps.catalog()}
    assert listed["freekiosk"]["rest"] is True
    assert listed["touchkio"]["rest"] is False


def test_addresses_are_parsed_with_the_default_port() -> None:
    assert fk.parse_address("192.0.2.40") == ("http://192.0.2.40:8080", "rest:192.0.2.40:8080")
    assert fk.parse_address(" http://tablet.local:9000/ ") == (
        "http://tablet.local:9000", "rest:tablet.local:9000",
    )
    for bad in ("", "ftp://192.0.2.40", "a b", "http://", "host:99999", "x" * 300):
        assert fk.parse_address(bad) is None


def test_ipv6_addresses_are_taken_bare_or_bracketed_and_kept_short() -> None:
    """#263: one tablet typed two ways is one reference."""
    want = ("http://[2001:db8::1]:8080", "rest:[2001:db8::1]:8080")
    for typed in ("2001:db8::1", "[2001:db8::1]", "[2001:DB8:0:0:0:0:0:1]:8080",
                  "http://[2001:db8::1]/"):
        assert fk.parse_address(typed) == want
    assert fk.parse_address("https://[2001:db8::1]:9000") == (
        "https://[2001:db8::1]:9000", "rest:[2001:db8::1]:9000",
    )
    # A zone cannot be used by the HTTP client; junk in brackets is junk.
    for bad in ("fe80::1%wlan0", "[fe80::1%25wlan0]:8080", "[::1", "[2001:db8::zz]"):
        assert fk.parse_address(bad) is None


def test_host_names_with_unusual_but_valid_characters() -> None:
    def host(typed: str) -> str | None:
        parsed = fk.parse_address(typed)
        return parsed and parsed[1]

    assert host("my_tablet.lan") == "rest:my_tablet.lan:8080"
    assert host("Tablet-2.Home.Arpa.") == "rest:tablet-2.home.arpa:8080"
    assert host("k\u00fcche.local:9000") == "rest:xn--kche-0ra.local:9000"
    assert host("xn--kche-0ra.local") == "rest:xn--kche-0ra.local:8080"
    long_name = ".".join(["a" * 60] * 3) + ".lan"
    assert host(long_name) == f"rest:{long_name}:8080"
    for bad in ("a..b", "-tablet.lan", "tablet-.lan", "a" * 64 + ".lan", "tab let",
                "tablet!.lan", "."):
        assert host(bad) is None, bad


def test_every_reference_parse_address_gives_is_one_a_screen_can_keep() -> None:
    from homeframe.models.panel import Panel

    for typed in ("192.0.2.40", "2001:db8::1", "::ffff:192.0.2.40", "my_tablet.lan",
                  ".".join(["a" * 60] * 3) + ".lan:65535"):
        _base, ref = fk.parse_address(typed)
        kept = Panel(id="p", name="P", kind="kiosk", kiosk_app="freekiosk", kiosk_ref=ref)
        assert kept.kiosk_ref == ref
    for bad in ("rest:[2001:db8::1]:8080/x", "rest:[x y]:1", "freekiosk/[lobby]"):
        with pytest.raises(ValueError):
            Panel(id="p", name="P", kind="kiosk", kiosk_app="freekiosk", kiosk_ref=bad)


async def test_an_ipv6_tablet_is_asked_at_its_bracketed_address(monkeypatch) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"success": True, "data": STATUS})

    monkeypatch.setattr(fk, "transport", httpx.MockTransport(handler))
    base, _ref = fk.parse_address("2001:db8::1")
    status = await fk.FreeKioskRestAdapter({"url": base, "key": ""}).status()
    assert status.online is True
    assert seen == ["http://[2001:db8::1]:8080/api/status"]


def test_the_stored_record_round_trips_and_rejects_junk() -> None:
    record = fk.remote_record("http://h:8080", "k")
    assert fk.read_remote(record) == {"url": "http://h:8080", "key": "k"}
    assert fk.read_remote("nope") is None
    assert fk.read_remote('{"key": "k"}') is None


async def test_status_is_read_from_one_call(tablet) -> None:
    status = await adapter().status()
    assert status.online
    assert (status.app_version, status.battery_level, status.charging) == ("2.1.0", 85, True)
    assert (status.screen_on, status.brightness) == (True, 75)
    assert status.current_url == "http://example.com/panel?token=abc"
    assert tablet.requests == [("GET", "/api/status", None)]


async def test_each_command_is_the_documented_call(tablet) -> None:
    a = adapter()
    await a.set_url("http://example.com/panel?token=abc")
    await a.set_url("http://example.com/x", durable=False)
    await a.screen(True)
    await a.screen(False)
    await a.brightness(40)
    await a.brightness(500)
    await a.reload()
    assert tablet.requests == [
        ("POST", "/api/mode", {"mode": "webview", "url": "http://example.com/panel?token=abc"}),
        ("POST", "/api/url", {"url": "http://example.com/x"}),
        ("POST", "/api/screen/on", None),
        ("POST", "/api/screen/off", None),
        ("POST", "/api/brightness", {"value": 40}),
        ("POST", "/api/brightness", {"value": 100}),
        ("POST", "/api/reload", None),
    ]


async def test_a_wrong_key_is_said_and_never_echoed(tablet) -> None:
    status = await adapter("wrong-key-999").status()
    assert not status.online
    assert "API key" in status.reason
    assert "wrong-key-999" not in status.reason
    with pytest.raises(KioskError, match="API key") as err:
        await adapter("wrong-key-999").reload()
    assert "wrong-key-999" not in str(err.value)


async def test_a_key_that_was_not_typed_is_not_called_a_wrong_one(tablet) -> None:
    """#148: the tablet has a key and the admin typed none. FreeKiosk answers
    401 either way (KioskHttpServer.kt); the admin is told which it is."""
    status = await adapter("").status()
    assert not status.online
    assert "asks for an API key" in status.reason
    assert "refused" not in status.reason
    assert "refused the API key" in (await adapter("wrong-key-999").status()).reason


async def test_a_tablet_with_no_key_set_takes_none(monkeypatch) -> None:
    fake = FakeTablet(key="")
    monkeypatch.setattr(fk, "transport", httpx.MockTransport(fake))
    assert (await adapter("").status()).online


async def test_control_commands_switched_off_are_said(monkeypatch) -> None:
    monkeypatch.setattr(fk, "transport", httpx.MockTransport(FakeTablet(control=False)))
    assert (await adapter().status()).online
    with pytest.raises(KioskError, match="control commands"):
        await adapter().screen(False)


async def test_an_unreachable_tablet_says_where_to_turn_the_api_on(monkeypatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(fk, "transport", httpx.MockTransport(refuse))
    status = await adapter().status()
    assert not status.online
    assert "Enable REST API" in status.reason
    with pytest.raises(KioskError, match="Enable REST API"):
        await adapter().reload()


async def test_a_timeout_is_its_own_message(monkeypatch) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(fk, "transport", httpx.MockTransport(slow))
    status = await adapter().status()
    assert not status.online
    assert "in time" in status.reason


async def test_something_that_is_not_freekiosk_is_not_taken_for_it(monkeypatch) -> None:
    monkeypatch.setattr(
        fk, "transport", httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))
    )
    status = await adapter().status()
    assert not status.online
    assert "not FreeKiosk" in status.reason
