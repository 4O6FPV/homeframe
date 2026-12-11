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
