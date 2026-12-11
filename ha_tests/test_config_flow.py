"""The setup dialog: address and token, found on the network, and a new token."""

from __future__ import annotations

from ipaddress import ip_address

import pytest

from homeassistant.config_entries import SOURCE_HASSIO, SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.homeframe.const import CONF_TOKEN, DOMAIN
from .harness import AiohttpClientMocker, MockConfigEntry

from .conftest import API, INFO, SCREENS, SERVER_ID, TOKEN, URL


def _discovery(host: str = "192.0.2.20", port: int = 8080) -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        hostname="homeframe.local.",
        name="Homeframe on homeframe._homeframe._tcp.local.",
        port=port,
        type="_homeframe._tcp.local.",
        properties={"path": "/healthz", "tv_port": "8520"},
    )


async def test_user_step_validates_the_token_and_makes_the_entry(
    hass: HomeAssistant, mock_api: AiohttpClientMocker
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: "homeframe.local:8080/admin", CONF_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Homeframe"
    # The address is tidied: a scheme added, /admin taken off.
    assert result["data"] == {CONF_URL: URL, CONF_TOKEN: TOKEN}
    assert result["result"].unique_id == SERVER_ID
    # The token went as a bearer token.
    headers = mock_api.mock_calls[0][3]
    assert headers["Authorization"] == f"Bearer {TOKEN}"


async def test_a_refused_token_says_so(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/info", status=401, json={"detail": "no"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_TOKEN: "hfm_wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_an_unreachable_server_says_so(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/info", exc=TimeoutError())
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_TOKEN: TOKEN}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_the_same_server_at_a_new_address_updates_the_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    new_url = "http://192.0.2.30:8080"
    aioclient_mock.get(f"{new_url}/api/integration/v1/info", json=INFO)
    aioclient_mock.get(f"{new_url}/api/integration/v1/screens", json=SCREENS)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: new_url, CONF_TOKEN: TOKEN}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_URL] == new_url


async def test_zeroconf_fills_in_the_address_and_asks_only_for_the_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    found = "http://192.0.2.20:8080"
    aioclient_mock.get(f"{found}/api/integration/v1/info", json=INFO)
    aioclient_mock.get(f"{found}/api/integration/v1/screens", json=SCREENS)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"] == {"url": found}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_TOKEN: TOKEN})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: found, CONF_TOKEN: TOKEN}


async def test_zeroconf_for_a_server_already_set_up_is_dropped(hass: HomeAssistant) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=SERVER_ID,
        data={CONF_URL: "http://192.0.2.20:8080", CONF_TOKEN: TOKEN},
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# Home Assistant 2026.12 schedules a delayed write of its own config entry
# store after the reauth updates the entry; the timer can still be pending at
# teardown (seen on beta and dev, not every run). It is Home Assistant's, not
# the integration's: a warning, not a failure.
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_a_revoked_token_asks_for_a_new_one(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    aioclient_mock.get(f"{API}/info", status=401, json={"detail": "revoked"})
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["step_id"] for flow in flows] == ["reauth_confirm"]

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/info", json=INFO)
    aioclient_mock.get(f"{API}/screens", json=SCREENS)
    aioclient_mock.post(f"{API}/voice/report", json={"screens": []})
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_TOKEN: "hfm_new-token"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_TOKEN] == "hfm_new-token"
    # The entry sets up again with the new token: let it finish. With the
    # media player platform (#234) its set-up was still running at teardown.
    await hass.async_block_till_done()


def _addon(token: str = TOKEN) -> HassioServiceInfo:
    return HassioServiceInfo(
        config={"host": "192.0.2.20", "port": 8095, "token": token},
        name="Homeframe", slug="homeframe", uuid="1234",
    )


async def test_the_add_on_offers_itself_and_one_press_connects_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    found = "http://192.0.2.20:8095"
    aioclient_mock.get(f"{found}/api/integration/v1/info", json=INFO)
    aioclient_mock.get(f"{found}/api/integration/v1/screens", json=SCREENS)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_HASSIO}, data=_addon()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "hassio_confirm"
    assert result["description_placeholders"] == {"url": found}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: found, CONF_TOKEN: TOKEN}
    assert result["result"].unique_id == SERVER_ID


async def test_a_new_add_on_token_updates_the_entry_it_already_has(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    found = "http://192.0.2.20:8095"
    aioclient_mock.get(f"{found}/api/integration/v1/info", json=INFO)
    aioclient_mock.get(f"{found}/api/integration/v1/screens", json=SCREENS)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_HASSIO}, data=_addon("hfm_replaced")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data == {CONF_URL: found, CONF_TOKEN: "hfm_replaced"}


async def test_an_add_on_offer_with_a_refused_token_is_dropped(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get("http://192.0.2.20:8095/api/integration/v1/info", status=401, json={})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_HASSIO}, data=_addon("hfm_wrong")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "invalid_auth"


async def test_the_add_on_s_offer_replaces_the_network_card_asking_for_a_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    found = "http://192.0.2.20:8095"
    aioclient_mock.get(f"{found}/api/integration/v1/info", json=INFO)
    zeroconf = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(port=8095)
    )
    assert zeroconf["step_id"] == "zeroconf_confirm"
    await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_HASSIO}, data=_addon())
    steps = [f["step_id"] for f in hass.config_entries.flow.async_progress_by_handler(DOMAIN)]
    assert steps == ["hassio_confirm"]
    # And a later network announcement does not bring the token card back.
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_discovery(host="192.0.2.21", port=8095)
    )
    assert again["type"] is FlowResultType.ABORT


async def test_the_token_is_typed_into_a_password_field(hass: HomeAssistant) -> None:
    """The user step, the discovered-server step and the new-token step all ask
    for the token in a password field."""
    from custom_components.homeframe import config_flow
    from homeassistant.helpers.selector import TextSelector, TextSelectorType

    field = config_flow.TOKEN_FIELD
    assert isinstance(field, TextSelector)
    assert field.config["type"] == TextSelectorType.PASSWORD
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["data_schema"].schema[CONF_TOKEN] is field
