"""The Immich connection, set up in Connections like every other service.

The address is ordinary config; the API key lives only in the encrypted secret
store and never crosses the API (`to_public` says whether one is stored). It
replaces the IMMICH_URL / IMMICH_KEY_FILE environment the TV hub used: those
are copied in once (`adopt_environment`) so an existing install keeps working
and the variables can then be dropped.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

RECORD_ID = "immich"
API_KEY = "immich.api_key"  # noqa: S105 - key name, not a credential


class ImmichConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def url(self) -> str:
        try:
            return str(self._col.get(RECORD_ID).get("base_url") or "")
        except RecordNotFound:
            return ""

    def api_key(self) -> str:
        return self._secrets.get(API_KEY) or ""

    def save(self, base_url: str, *, api_key: str | None = None, verified: bool = False) -> None:
        """`api_key=None` keeps the stored key (the form shows "key stored", not the key)."""
        if api_key:
            self._secrets.set(API_KEY, api_key)
        self._col.put(RECORD_ID, {"base_url": base_url.rstrip("/"), "verified": verified})

    def clear(self) -> None:
        self._secrets.delete(API_KEY)
        try:
            self._col.delete(RECORD_ID)
        except RecordNotFound:
            pass

    def to_public(self) -> dict[str, Any]:
        try:
            verified = bool(self._col.get(RECORD_ID).get("verified"))
        except RecordNotFound:
            verified = False
        return {"configured": bool(self.url() and self.api_key()), "base_url": self.url(),
                "verified": verified, "has_api_key": bool(self.api_key())}

    def adopt_environment(self, key_file_default: str) -> bool:
        """Copy IMMICH_URL and the key file into the store once, if nothing is set up yet."""
        if self.url():
            return False
        url = os.environ.get("IMMICH_URL", "")
        try:
            with open(os.environ.get("IMMICH_KEY_FILE") or key_file_default) as fh:
                key = fh.read().strip()
        except OSError:
            key = ""
        if not (url and key):
            return False
        self.save(url, api_key=key, verified=False)
        log.info("immich_adopted_from_environment")
        return True

    async def test(self) -> dict[str, Any]:
        url, key = self.url(), self.api_key()
        if not (url and key):
            return {"ok": False, "error": "Immich address and API key are both needed"}
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.get(f"{url}/api/albums", headers={"x-api-key": key})
        except httpx.HTTPError as exc:
            return {"ok": False, "error": f"Could not reach Immich ({exc.__class__.__name__})"}
        if response.status_code in (401, 403):
            return {"ok": False, "error": "Immich refused the API key"}
        if response.status_code != 200:
            return {"ok": False, "error": f"Immich answered {response.status_code}"}
        return {"ok": True, "albums": len(response.json())}
