"""Home Assistant announces the Homeframe server on its own network, for new
screens that cannot hear the server (custom_components/homeframe/relay.py):
through Home Assistant's shared Zeroconf instance, only while Homeframe wants
it, withdrawn on unload; and a relayed announcement heard by the config flow
is the server at its `url`, never the announcer."""

from __future__ import annotations

from ipaddress import ip_address
import socket
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import SOURCE_ZEROCONF
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.homeframe import relay as relay_mod
from custom_components.homeframe.const import CONF_TOKEN, DOMAIN
from custom_components.homeframe.relay import announcement, relayed_url
from .harness import AiohttpClientMocker, MockConfigEntry

from .conftest import API, INFO, SCREENS, SERVER_ID, TOKEN

SERVER = "http://192.0.2.20:8080"


class FakeZeroconf:
    """Home Assistant's shared instance, as far as the relay uses it."""

    def __init__(self) -> None:
        self.registered: list[Any] = []
        self.unregistered: list[Any] = []

    async def async_register_service(self, info: Any, **_kwargs: Any) -> None:
        self.registered.append(info)

    async def async_unregister_service(self, info: Any) -> None:
        self.unregistered.append(info)


@pytest.fixture
def shared(hass: HomeAssistant):
    """Home Assistant with its zeroconf integration loaded (a fake instance)."""
    fake = FakeZeroconf()
    hass.config.components.add("zeroconf")
    with patch(
        "homeassistant.components.zeroconf.async_get_async_instance", AsyncMock(return_value=fake)
    ):
        yield fake


def _entry(hass: HomeAssistant, url: str = SERVER) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Homeframe", minor_version=2, unique_id=SERVER_ID,
        data={CONF_URL: url, CONF_TOKEN: TOKEN},
    )
    entry.add_to_hass(hass)
    return entry


def _api(mock: AiohttpClientMocker, url: str = SERVER, **screens: Any) -> None:
    mock.get(f"{url}/api/integration/v1/info", json=INFO)
    mock.get(f"{url}/api/integration/v1/screens", json={**SCREENS, **screens})
    mock.post(f"{url}/api/integration/v1/voice/report", json={"screens": []})


def _txt(info: Any) -> dict[str, str]:
    return {k.decode(): (v or b"").decode() for k, v in info.properties.items()}


async def test_the_server_is_announced_through_home_assistants_own_zeroconf(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, shared: FakeZeroconf
) -> None:
    _api(aioclient_mock)
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert len(shared.registered) == 1
    info = shared.registered[0]
    assert info.type == "_homeframe._tcp.local."
    assert info.name.endswith("._homeframe._tcp.local.") and "Home Assistant" in info.name
    assert _txt(info) == {"relay": "1", "url": SERVER, "name": "Homeframe", "path": "/healthz"}
    # The service's own address and port are the server's, for a screen or
    # app that does not read `url`.
    assert info.port == 8080
    assert info.addresses == [socket.inet_aton("192.0.2.20")]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert shared.unregistered == [info]


async def test_nothing_is_announced_when_homeframe_says_not_to_and_it_follows_the_switch(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, shared: FakeZeroconf
) -> None:
    _api(aioclient_mock, relay=False)
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert shared.registered == []

    # Switched on in Homeframe: the next poll announces it. Off again: withdrawn.
    aioclient_mock.clear_requests()
    _api(aioclient_mock, relay=True)
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(shared.registered) == 1
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(shared.registered) == 1, "the same answer again registers nothing"

    aioclient_mock.clear_requests()
    _api(aioclient_mock, relay=False)
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert shared.unregistered == shared.registered


async def test_without_home_assistants_zeroconf_the_entry_loads_and_announces_nothing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    _api(aioclient_mock)
    entry = _entry(hass)
    with patch(
        "homeassistant.components.zeroconf.async_get_async_instance",
        AsyncMock(side_effect=AssertionError("zeroconf is not loaded")),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.relay.announcing is False


async def test_a_zeroconf_that_fails_does_not_fail_the_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    _api(aioclient_mock)
    entry = _entry(hass)
    hass.config.components.add("zeroconf")
    with patch(
        "homeassistant.components.zeroconf.async_get_async_instance",
        AsyncMock(side_effect=RuntimeError("no network")),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.relay.announcing is False


@pytest.mark.parametrize(
    ("url", "resolves", "announced"),
    [
        ("http://192.0.2.20:8080", None, ("http://192.0.2.20:8080", "192.0.2.20", 8080)),
        # mDNS and container names mean nothing on another network: the address.
        ("http://homeframe.local:8080", "192.0.2.20", ("http://192.0.2.20:8080", "192.0.2.20", 8080)),
        ("http://homeframe:8080", "192.0.2.20", ("http://192.0.2.20:8080", "192.0.2.20", 8080)),
        # A DNS name stays a name (https needs it).
        ("https://home.example.net", "192.0.2.20", ("https://home.example.net", "192.0.2.20", 443)),
        # Addresses only Home Assistant can use: this machine, the Supervisor's network.
        ("http://127.0.0.1:8099", None, None),
        ("http://localhost:8099", "127.0.0.1", None),
        ("http://abc123-homeframe:8080", "172.30.33.4", None),
        ("http://gone.example.net:8080", None, None),
    ],
)
async def test_what_is_announced_for_each_kind_of_address(
    hass: HomeAssistant, url: str, resolves: str | None, announced: tuple | None
) -> None:
    async def resolve(_hass: HomeAssistant, host: str) -> str | None:
        try:
            return str(ip_address(host))
        except ValueError:
            return resolves

    with patch.object(relay_mod, "_resolve", resolve):
        assert await announcement(hass, url) == announced


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd", "javascript:alert(1)", "192.0.2.20:8080", "http://user:pw@192.0.2.20",
        "http://192.0.2.20:8080/?a=b", "http://192.0.2.20/#x", "http://127.0.0.1:8123",
        "http://localhost:8123", "http://2130706433:8123", "http://0x7f.1", "http://169.254.1.1",
        "http://172.30.32.1:8123", "http://[::1]:8123", "http://host name", "http://192.0.2.20:0",
        "http://192.0.2.20:99999", "http://" + "a" * 250, "", None, 7,
    ],
)
def test_a_hostile_relayed_url_is_not_an_address(url: object) -> None:
    assert relayed_url(url) is None


def _relayed(url: str | None, *, mark: str | None = "1") -> ZeroconfServiceInfo:
    properties: dict[str, Any] = {"path": "/healthz", "name": "Homeframe"}
    if url is not None:
        properties["url"] = url
    if mark is not None:
        properties["relay"] = mark
    return ZeroconfServiceInfo(
        ip_address=ip_address("198.51.100.7"),
        ip_addresses=[ip_address("198.51.100.7")],
        hostname="kitchen.local.",
        name="Homeframe via kitchen._homeframe._tcp.local.",
        port=8080,
        type="_homeframe._tcp.local.",
        properties=properties,
    )


async def test_a_relayed_announcement_offers_the_server_at_its_url_and_still_asks_for_the_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{SERVER}/api/integration/v1/info", json=INFO)
    aioclient_mock.get(f"{SERVER}/api/integration/v1/screens", json=SCREENS)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_relayed(SERVER)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    # The relaying screen's own address (198.51.100.7) is never the server.
    assert result["description_placeholders"] == {"url": SERVER}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: SERVER, CONF_TOKEN: TOKEN}


@pytest.mark.parametrize(
    ("url", "mark"),
    [(None, "1"), ("file:///etc/passwd", "1"), ("http://127.0.0.1:8123", "1"), (SERVER, None),
     (SERVER, "yes")],
)
async def test_a_relayed_announcement_without_a_usable_url_offers_nothing(
    hass: HomeAssistant, url: str | None, mark: str | None
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_relayed(url, mark=mark)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_home_assistants_own_announcement_does_not_offer_the_server_again(
    hass: HomeAssistant,
) -> None:
    """Connected by name, announced by address: still the server already set up."""
    _entry(hass, "http://homeframe.local:8080")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_relayed(SERVER)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


def test_the_manifest_waits_for_zeroconf_without_requiring_it() -> None:
    import json
    from pathlib import Path

    manifest = json.loads(
        (Path(relay_mod.__file__).with_name("manifest.json")).read_text()
    )
    assert "zeroconf" in manifest["after_dependencies"]
    assert "zeroconf" not in manifest["dependencies"]
    assert API.endswith("/api/integration/v1")
