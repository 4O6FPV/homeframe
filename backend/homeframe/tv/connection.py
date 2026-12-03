"""What a TV is told when it is set up: where this server is, and how to reach Home Assistant.

Configured in the admin like every other connection. It replaces the HUB_LAN_URL,
HA_URL and HA_TV_TOKEN_FILE environment the TV hub used: Home Assistant's
address is the house's one HA connection, this server's address on the TVs'
network is ordinary config, and the token a TV keeps for its direct fallback
(used only when this server is down for a minute) lives in the encrypted secret
store and never crosses the API. An existing install's variables are copied in
once (`adopt_environment`) and can then be dropped.

Two more lived in hand-made files in the TVs' data folder: the token Home
Assistant's bridge calls carry (`/api/bridge/*`) and the webhook a TV reports
what it is doing to. They are set here too, kept as secrets, and an existing
file is copied in once (`adopt_files`).
"""

from __future__ import annotations

import os
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.ha.config import HAConfigStore
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

RECORD_ID = "tv"
HA_TOKEN = "tv.ha_token"  # noqa: S105 - key name, not a credential
BRIDGE_TOKEN = "tv.bridge_token"  # noqa: S105 - key name, not a credential
ACTIVITY_WEBHOOK = "tv.activity_webhook"


class TvConnectionStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore, ha_config: HAConfigStore,
                 tv_port: int) -> None:
        self._col = collection
        self._secrets = secrets
        self._ha = ha_config
        self._tv_port = tv_port

    def lan_url(self) -> str:
        try:
            return str(self._col.get(RECORD_ID).get("lan_url") or "")
        except RecordNotFound:
            return ""

    def hub_url(self) -> str:
        """`lan_url` as the TVs are told it: on the port the TV listener
        opened when the one saved in it was busy (homeframe/listen.py)."""
        from homeframe.listen import follow_tv_move

        return follow_tv_move(self.lan_url())

    def ha_url(self) -> str:
        connection = self._ha.get()
        return connection.base_url if connection else ""

    def ha_token(self) -> str:
        return self._secrets.get(HA_TOKEN) or ""

    def bridge_token(self) -> str:
        return self._secrets.get(BRIDGE_TOKEN) or ""

    def activity_webhook(self) -> str:
        return self._secrets.get(ACTIVITY_WEBHOOK) or ""

    def suggested_lan_url(self, host: str | None) -> str:
        """The address the admin was opened on, at the TVs' port: right on a one-machine install."""
        if not (host and self._tv_port):
            return ""
        return f"http://{host}:{self._tv_port}"

    def save(
        self,
        lan_url: str,
        *,
        ha_token: str | None = None,
        bridge_token: str | None = None,
        activity_webhook: str | None = None,
    ) -> None:
        """For each secret, None keeps the stored one and "" removes it."""
        for key, value in (
            (HA_TOKEN, ha_token),
            (BRIDGE_TOKEN, bridge_token),
            (ACTIVITY_WEBHOOK, activity_webhook),
        ):
            if value == "":
                self._secrets.delete(key)
            elif value:
                self._secrets.set(key, value.strip())
        self._col.put(RECORD_ID, {"id": RECORD_ID, "lan_url": lan_url.rstrip("/")})

    def to_public(self, host: str | None = None) -> dict[str, Any]:
        return {
            "lan_url": self.lan_url(),
            "suggested_lan_url": self.suggested_lan_url(host),
            "ha_url": self.ha_url(),
            "has_ha_token": bool(self.ha_token()),
            "has_bridge_token": bool(self.bridge_token()),
            "has_activity_webhook": bool(self.activity_webhook()),
        }

    def adopt_files(self, bridge_token_file: str, activity_webhook_file: str) -> list[str]:
        """Copy the hand-made files into the secret store once each; what was copied."""
        adopted = []
        for key, path in ((BRIDGE_TOKEN, bridge_token_file),
                          (ACTIVITY_WEBHOOK, activity_webhook_file)):
            if self._secrets.get(key):
                continue
            try:
                with open(path) as fh:
                    value = fh.read().strip()
            except OSError:
                continue
            if value:
                self._secrets.set(key, value)
                adopted.append(key)
        if adopted:
            log.info("tv_files_adopted", keys=adopted)
        return adopted

    def adopt_environment(self, token_file_default: str) -> bool:
        """Copy HUB_LAN_URL and the TV token file into the store once, if nothing is set up yet."""
        if self.lan_url():
            return False
        url = os.environ.get("HUB_LAN_URL", "")
        try:
            with open(os.environ.get("HA_TV_TOKEN_FILE") or token_file_default) as fh:
                token = fh.read().strip()
        except OSError:
            token = ""
        if not url:
            return False
        self.save(url, ha_token=token or None)
        log.info("tv_connection_adopted_from_environment", token=bool(token))
        return True
