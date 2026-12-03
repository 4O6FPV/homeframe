"""Kiosk Satellite: its ESPHome entities in Home Assistant, and its remote admin (#84).

Kiosk Satellite (github.com/jxlarrea/kiosk-satellite) talks to Home Assistant
as a native ESPHome device, which Home Assistant discovers. Its entities are
listed in its documentation (kiosksatellite.com/docs/esphome), and those are
what this adapter drives, through Home Assistant's own services:

- `light.<node>_screen`: off turns the screen off, on wakes it, its
  brightness is the panel's (0..255);
- `button.<node>_reload_page`: reloads the page;
- `sensor.<node>_current_page`, `_app_version`, `_battery`, `_remote_admin`,
  `_ipv4_address` and `binary_sensor.<node>_charging`: what it reports;
- the device's `assist_satellite` and `media_player`: its own voice satellite
  and speaker, which stay Kiosk Satellite's (the screen's page says so).

Entities are found by device and by the end of their entity id (Home
Assistant builds it from the English entity names above) or unique id
(ESPHome's object ids), so an entity renamed by hand is still found.

The one thing its entities cannot do is show a page that is not a Home
Assistant dashboard. Its Remote API can (kiosksatellite.com/docs/remote-api):
`POST /api/login {password, ttl_days}` returns a long-lived token and
`POST /api/commands/loadUrl {url}` opens a page. So with the remote admin's
password, given once in the admin and never kept, Homeframe keeps the token
in the encrypted store (`kiosk.<id>.remote`) and sends the screen its page.
Without it, the admin is shown the steps to set the page by hand (a custom
page picked as the default dashboard), and the screen is still driven.

Nothing here copies Kiosk Satellite's code (CC BY-NC-ND 4.0): only its
documented entity names, endpoints and port. Neither the token nor a page
address is ever logged or put in an error: the page carries the screen's token.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from homeframe.kiosk.adapter import (
    KioskAdapter,
    KioskError,
    KioskStatus,
    KioskUnsupported,
    clamp_percent,
)
from homeframe.kiosk.apps import APPS
from homeframe.kiosk.panel_assistant import HomeAssistantKiosks

PLATFORM = "esphome"
#: Its remote admin's default port (Settings → Device → Remote Administration).
REMOTE_PORT = 2324
#: The longest token its login gives (ten years): Homeframe logs in once.
TOKEN_DAYS = 3650
TIMEOUT_SECONDS = 6.0

#: Tests put a fake kiosk here (httpx.MockTransport). Never set in production.
transport: httpx.AsyncBaseTransport | None = None

NOT_CONNECTED = "Homeframe is not connected to Home Assistant, which Kiosk Satellite needs."
NO_SCREEN = (
    "Home Assistant has no Kiosk Satellite screen for this device. In Kiosk Satellite, "
    "turn on Settings → ESPHome → Enable ESPHome and Expose kiosk entities, and add the "
    "kiosk in Home Assistant under Settings → Devices & services."
)
NO_REMOTE = (
    "Homeframe does not have Kiosk Satellite's remote admin password for this screen, so "
    "it cannot send it a page. Give the password on the screen's page, or add the screen's "
    "address in Kiosk Satellite as a custom page and pick it as the default dashboard."
)

#: role -> (domain, endings of the entity id or unique id that name it)
ROLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "screen": ("light", ("_screen", "-screen")),
    "reload": ("button", ("_reload_page", "-reload")),
    "page": ("sensor", ("_current_page", "-url")),
    "version": ("sensor", ("_app_version", "-app_version")),
    "battery": ("sensor", ("_battery", "-battery")),
    "charging": ("binary_sensor", ("_charging", "-charging")),
    "admin": ("sensor", ("_remote_admin", "-admin_url")),
    "ipv4": ("sensor", ("_ipv4_address", "-ipv4_address")),
}
#: The device's own voice satellite and speaker: any entity of these domains.
HANDLED = {"voice": "assist_satellite", "speaker": "media_player"}
_GONE = (None, "", "unavailable", "unknown")


@dataclass(frozen=True)
class SatelliteEntities:
    device_id: str
    name: str | None
    screen: str | None = None
    reload: str | None = None
    page: str | None = None
    version: str | None = None
    battery: str | None = None
    charging: str | None = None
    admin: str | None = None
    ipv4: str | None = None
    voice: str | None = None
    speaker: str | None = None

    def ids(self) -> list[str]:
        """The entities whose states are read."""
        return [
            e for e in (self.screen, self.page, self.version, self.battery, self.charging,
                        self.admin, self.ipv4)
            if e
        ]


def _role(entity: Any) -> str | None:
    entity_id = str(getattr(entity, "entity_id", ""))
    unique = str(getattr(entity, "unique_id", "") or "")
    domain = entity_id.split(".", 1)[0]
    for role, (want_domain, endings) in ROLES.items():
        if domain != want_domain:
            continue
        if any(entity_id.endswith(end) or unique.endswith(end) for end in endings):
            return role
    for role, want_domain in HANDLED.items():
        if domain == want_domain:
            return role
    return None


def _is_kiosk_satellite(device: Any, roles: dict[str, Any]) -> bool:
    """Home Assistant names its maker after the ESPHome project it reports
    (`kiosk_satellite`); failing that, a Screen light beside a Current page
    sensor is Kiosk Satellite's documented pair, which no ESPHome display has."""
    maker = str(getattr(device, "manufacturer", "") or "").lower().replace(" ", "_")
    if maker.startswith("kiosk_satellite"):
        return True
    return "screen" in roles and "page" in roles


def satellites(ha: HomeAssistantKiosks) -> dict[str, SatelliteEntities]:
    """Every Kiosk Satellite device Home Assistant knows, with its entities."""
    snapshot = ha.snapshot()
    found: dict[str, dict[str, Any]] = {}
    for entity in snapshot.entities.values():
        if getattr(entity, "platform", "") != PLATFORM or not entity.device_id:
            continue
        if getattr(entity, "disabled", False):
            continue
        slot = found.setdefault(
            entity.device_id, {"device_id": entity.device_id, "name": entity.device_name}
        )
        role = _role(entity)
        if role and role not in slot:
            slot[role] = entity.entity_id
    devices = getattr(snapshot, "devices", {}) or {}
    return {
        device_id: SatelliteEntities(**slot)
        for device_id, slot in found.items()
        if _is_kiosk_satellite(devices.get(device_id), slot)
    }


def _said(ha: HomeAssistantKiosks, entity_id: str | None) -> str | None:
    state = (ha.state(entity_id) or {}).get("state")
    return None if state in _GONE else str(state)


# --- the remote admin ----------------------------------------------------------


def admin_base(text: str | None) -> str | None:
    """`scheme://host[:port]` of a remote admin, from what the admin typed or
    the Remote admin sensor says (a full URL, or "disabled" when it is off).
    A bare host or address gets its default port, 2324; a full URL keeps its
    own (an Admin URL behind a reverse proxy). None when it is not one."""
    text = (text or "").strip()
    if not text or text.lower() == "disabled" or any(c.isspace() for c in text):
        return None
    bare = "://" not in text
    if bare:
        text = f"http://{text}"
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        return None
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    if port is None and bare:
        port = REMOTE_PORT
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def remote_base(ha: HomeAssistantKiosks, entities: SatelliteEntities) -> str | None:
    """Where its remote admin is, as Home Assistant last heard it."""
    said = admin_base(_said(ha, entities.admin))
    if said:
        return said
    address = _said(ha, entities.ipv4)
    return admin_base(address) if address else None


def _client() -> httpx.AsyncClient:
    # Kiosk Satellite serves plain HTTP on the LAN by default; with Use HTTPS
    # on it serves a certificate it made itself, which nothing can verify.
    # Checking it would refuse only the kiosks that chose to encrypt, so the
    # token goes to the same kiosk either way, encrypted where it can be.
    return httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        verify=False,  # noqa: S501 - its own self-signed certificate (see above)
        transport=transport,
    )


def _unreached(base: str) -> KioskError:
    return KioskError(
        f"Kiosk Satellite's remote admin did not answer at {base}. Turn on Settings → "
        "Device → Remote Administration in Kiosk Satellite, with an admin password."
    )


async def login(base: str, password: str) -> str:
    """A long-lived token for this remote admin. The password is not kept."""
    try:
        async with _client() as client:
            response = await client.post(
                f"{base}/api/login", json={"password": password, "ttl_days": TOKEN_DAYS}
            )
    except httpx.HTTPError:
        raise _unreached(base) from None
    if response.status_code == 401:
        raise KioskError("Kiosk Satellite's remote admin refused that password.")
    if response.status_code == 429:
        raise KioskError(
            "Kiosk Satellite is holding off logins after wrong passwords. "
            "Wait a minute and try again."
        )
    try:
        token = response.json().get("token") if response.status_code == 200 else None
    except (ValueError, AttributeError):
        token = None
    if not isinstance(token, str) or not token:
        raise KioskError(
            f"That is not Kiosk Satellite's remote admin at {base} "
            f"(it answered {response.status_code})."
        )
    return token


async def command(base: str, token: str, name: str, params: dict[str, Any]) -> None:
    """Run one of its documented commands (`POST /api/commands/<name>`)."""
    try:
        async with _client() as client:
            response = await client.post(
                f"{base}/api/commands/{name}",
                json=params,
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError:
        raise _unreached(base) from None
    if response.status_code == 401:
        raise KioskError(
            "Kiosk Satellite's remote admin no longer takes Homeframe's token. "
            "Give the admin password again on the screen's page."
        )
    if not 200 <= response.status_code < 300:
        raise KioskError(f"Kiosk Satellite refused it (it answered {response.status_code}).")


def remote_record(base: str, token: str, *, typed: bool = False) -> str:
    """What the encrypted store keeps for a screen: where, the token, and
    whether the admin typed the address (then it is used as typed, not
    replaced by what Home Assistant reports)."""
    return json.dumps({"url": base, "token": token, "typed": typed})


def read_remote(raw: str | None) -> dict[str, Any] | None:
    try:
        data = json.loads(raw or "")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    url, token = data.get("url"), data.get("token")
    if not isinstance(url, str) or not isinstance(token, str) or not token:
        return None
    return {"url": url, "token": token, "typed": data.get("typed") is True}


# --- the adapter ---------------------------------------------------------------


class KioskSatelliteAdapter(KioskAdapter):
    def __init__(
        self, ha: HomeAssistantKiosks, device_id: str, remote: dict[str, Any] | None = None
    ) -> None:
        super().__init__(APPS["kiosk_satellite"])
        self._ha = ha
        self.device_id = device_id
        self._remote = remote

    def can(self, capability: str) -> bool:
        if capability == "set_url":
            return self._remote is not None
        return super().can(capability)

    def _entities(self) -> SatelliteEntities:
        if not self._ha.connected:
            raise KioskError(NOT_CONNECTED)
        entities = satellites(self._ha).get(self.device_id)
        if entities is None or entities.screen is None:
            raise KioskError(NO_SCREEN)
        return entities

    async def status(self) -> KioskStatus:
        try:
            entities = self._entities()
        except KioskError as exc:
            return KioskStatus(online=False, reason=str(exc), sets_page=self._remote is not None)
        await self._ha.watch(entities.ids())
        screen = self._ha.state(entities.screen) or {}
        said = screen.get("state")
        common = {
            "device_name": entities.name,
            "voice_entity": entities.voice,
            "speaker_entity": entities.speaker,
            "sets_page": self._remote is not None,
        }
        if said in (None, "unavailable", "unknown"):
            return KioskStatus(
                online=False,
                reason=(
                    "Home Assistant says the kiosk is unavailable. It may be off, off the "
                    "network, or Kiosk Satellite may not be running."
                ),
                **common,
            )
        raw = (screen.get("attributes") or {}).get("brightness")
        version = _said(self._ha, entities.version)
        battery = clamp_percent(_said(self._ha, entities.battery))
        charging = _said(self._ha, entities.charging)
        page = _said(self._ha, entities.page)
        return KioskStatus(
            online=True,
            app_version=version[:64] if version else None,
            battery_level=battery,
            charging=None if charging is None else charging == "on",
            screen_on=said == "on",
            brightness=(
                None
                if said != "on" or clamp_percent(raw) is None
                else max(0, min(100, round(float(raw) * 100 / 255)))
            ),
            current_url=page if page and "://" in page else None,
            **common,
        )

    def _caller(self) -> str:
        return f"kiosk:{self.device_id[:24]}"

    async def screen(self, on: bool) -> None:
        entities = self._entities()
        await self._ha.call(
            "light", "turn_on" if on else "turn_off", entities.screen or "", caller=self._caller()
        )

    async def brightness(self, percent: int) -> None:
        entities = self._entities()
        await self._ha.call(
            "light", "turn_on", entities.screen or "",
            {"brightness_pct": max(1, min(100, int(percent)))}, caller=self._caller(),
        )

    async def reload(self) -> None:
        entities = self._entities()
        if entities.reload is None:
            raise KioskError("Home Assistant has no Reload page button for this kiosk.")
        await self._ha.call("button", "press", entities.reload, caller=self._caller())

    def _base(self) -> str:
        assert self._remote is not None
        # Home Assistant's latest word on where it is wins over the address
        # stored at adoption (a new DHCP lease moves it), unless the admin
        # typed that address because Home Assistant's was no use.
        live = None
        if self._ha.connected and not self._remote.get("typed"):
            entities = satellites(self._ha).get(self.device_id)
            live = remote_base(self._ha, entities) if entities else None
        return live or self._remote["url"]

    async def set_url(self, url: str, *, durable: bool = True) -> None:
        if self._remote is None:
            raise KioskUnsupported(NO_REMOTE)
        # `loadUrl` lasts until the app restarts (durable_url is False in the
        # catalog); the bridge sends it again when it comes back elsewhere.
        await command(self._base(), self._remote["token"], "loadUrl", {"url": url})
