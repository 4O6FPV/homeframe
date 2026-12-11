"""Connect Home Assistant to a Homeframe server: its address and an API token.

The token is made in Homeframe's admin (Settings → Connections → Home Assistant
integration) and shown there once. Homeframe announces itself on the network
(`_homeframe._tcp`), so Home Assistant usually finds it and fills the address
in; only the token is typed.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_HASSIO,
    SOURCE_ZEROCONF,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import (
    HomeframeAuthError,
    HomeframeClient,
    HomeframeConnectionError,
    HomeframeError,
    normalize_url,
)
from .const import CONF_TOKEN, DOMAIN
from .relay import relayed_url

# The token is a credential: typed into a password field, never shown in clear text.
TOKEN_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

_LOGGER = logging.getLogger(__name__)


class HomeframeConfigFlow(ConfigFlow, domain=DOMAIN):
    """The setup dialog."""

    VERSION = 1
    # 2: a TV's screen id is "tv:<id>" (a wall and a TV can share an id).
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._url: str | None = None
        self._token: str | None = None
        self._info: dict[str, Any] | None = None

    async def _validate(self, url: str, token: str) -> tuple[dict[str, Any] | None, dict[str, str]]:
        client = HomeframeClient(async_get_clientsession(self.hass), url, token)
        try:
            return await client.info(), {}
        except HomeframeAuthError:
            return None, {"base": "invalid_auth"}
        except HomeframeConnectionError:
            return None, {"base": "cannot_connect"}
        except HomeframeError:
            _LOGGER.exception("Unexpected answer from Homeframe")
            return None, {"base": "unknown"}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            info, errors = await self._validate(url, user_input[CONF_TOKEN])
            if info is not None:
                await self.async_set_unique_id(str(info["unique_id"]))
                # The same server at a new address: keep the entry, take the address.
                self._abort_if_unique_id_configured(updates={CONF_URL: url})
                return self.async_create_entry(
                    title=str(info.get("name") or "Homeframe"),
                    data={CONF_URL: url, CONF_TOKEN: user_input[CONF_TOKEN]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_URL): str, vol.Required(CONF_TOKEN): TOKEN_FIELD}),
                user_input or {CONF_URL: self._url or ""},
            ),
            errors=errors,
            # hassfest: a URL in the strings must come in as a placeholder.
            description_placeholders={"example_url": "http://homeframe.local:8080"},
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Homeframe announced itself: offer it, with the address filled in."""
        properties = discovery_info.properties or {}
        if "relay" in properties or "url" in properties:
            # Announced by a screen (or a Home Assistant) on the server's
            # behalf: the server is at the announcement's `url`, never at the
            # announcer's own address. Only a place to ask: the token decides.
            relayed = relayed_url(properties.get("url"))
            if relayed is None or properties.get("relay") != "1":
                return self.async_abort(reason="cannot_connect")
            if self._async_current_entries():
                # A relay speaks for a server that is set up; when one is
                # connected here, it is that one (this Home Assistant's own
                # announcement comes back this way too).
                return self.async_abort(reason="already_configured")
            url = relayed
        else:
            url = f"http://{_host(discovery_info.host)}:{discovery_info.port or 8080}"
        # Already set up at this address (its unique id is only known once a
        # token has been given, so the address is what can be matched here).
        self._async_abort_entries_match({CONF_URL: url})
        for flow in self._async_in_progress(include_uninitialized=True):
            if flow["context"].get("homeframe_url") == url:
                return self.async_abort(reason="already_in_progress")
            # The add-on offered itself already, token included: that card is
            # the one to press, not a second one asking for a token.
            if flow["context"].get("source") == SOURCE_HASSIO:
                return self.async_abort(reason="already_in_progress")
        self.context["homeframe_url"] = url  # type: ignore[typeddict-unknown-key]
        self.context["title_placeholders"] = {"url": url}
        self._url = url
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        assert self._url is not None
        if user_input is not None:
            info, errors = await self._validate(self._url, user_input[CONF_TOKEN])
            if info is not None:
                await self.async_set_unique_id(str(info["unique_id"]))
                self._abort_if_unique_id_configured(updates={CONF_URL: self._url})
                return self.async_create_entry(
                    title=str(info.get("name") or "Homeframe"),
                    data={CONF_URL: self._url, CONF_TOKEN: user_input[CONF_TOKEN]},
                )
        return self.async_show_form(
            step_id="zeroconf_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): TOKEN_FIELD}),
            description_placeholders={"url": self._url},
            errors=errors,
        )

    async def async_step_hassio(self, discovery_info: HassioServiceInfo) -> ConfigFlowResult:
        """The Homeframe add-on offered itself, token included: one press."""
        config = discovery_info.config
        url = f"http://{_host(str(config['host']))}:{int(config['port'])}"
        info, errors = await self._validate(url, str(config["token"]))
        if info is None:
            return self.async_abort(reason=errors.get("base", "unknown"))
        await self.async_set_unique_id(str(info["unique_id"]))
        # Already set up (by hand or by an earlier offer): take the add-on's
        # address and token, so a replaced token heals by itself.
        self._abort_if_unique_id_configured(
            updates={CONF_URL: url, CONF_TOKEN: str(config["token"])}
        )
        self._url, self._token, self._info = url, str(config["token"]), info
        # A card for the same server found on the network (asking for a token)
        # is now redundant.
        for flow in self._async_in_progress(include_uninitialized=True):
            if flow["context"].get("source") == SOURCE_ZEROCONF:
                self.hass.config_entries.flow.async_abort(flow["flow_id"])
        self.context["title_placeholders"] = {"url": url}
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._url is not None and self._token is not None and self._info is not None
        if user_input is not None:
            return self.async_create_entry(
                title=str(self._info.get("name") or "Homeframe"),
                data={CONF_URL: self._url, CONF_TOKEN: self._token},
            )
        return self.async_show_form(
            step_id="hassio_confirm", description_placeholders={"url": self._url}
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The token was revoked or replaced: ask for a new one."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            info, errors = await self._validate(entry.data[CONF_URL], user_input[CONF_TOKEN])
            if info is not None:
                await self.async_set_unique_id(str(info["unique_id"]))
                self._abort_if_unique_id_mismatch(reason="wrong_server")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: user_input[CONF_TOKEN]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): TOKEN_FIELD}),
            description_placeholders={"url": entry.data[CONF_URL]},
            errors=errors,
        )


def _host(host: str) -> str:
    return f"[{host}]" if ":" in host else host
