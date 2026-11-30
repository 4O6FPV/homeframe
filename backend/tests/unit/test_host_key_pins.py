"""Provisioning SSH: trusted on first use, then pinned and checked before auth."""

import asyncio

import asyncssh
import pytest

from homeframe.provision.hostkeys import HostKeyPins
from homeframe.provision.probe import ProbeError, probe_host
from tests.unit.test_probe import FakeConnection

KEY_A = asyncssh.generate_private_key("ssh-ed25519")
KEY_B = asyncssh.generate_private_key("ssh-ed25519")


class KeyedConnection(FakeConnection):
    def __init__(self, key) -> None:
        super().__init__({"/proc/device-tree/model": "Raspberry Pi 5 Model B Rev 1.0"})
        self._key = key

    def get_server_host_key(self):
        return self._key


def host(key):
    """A machine at pi.lan presenting `key`: refuses a pinned key that differs,
    exactly where asyncssh would — before authentication."""
    seen: list[dict] = []

    async def connect(_host, **options):
        seen.append(options)
        pinned = options.get("known_hosts")
        if pinned:
            trusted = pinned[0]
            if key.export_public_key() not in [k.export_public_key() for k in trusted]:
                raise asyncssh.HostKeyNotVerifiable("Host key is not trusted")
        return KeyedConnection(key.convert_to_public())

    return connect, seen


def test_first_use_pins_then_the_same_key_is_required(tmp_path):
    pins = HostKeyPins(tmp_path / "keys.json")
    connect, seen = host(KEY_A)
    asyncio.run(probe_host("pi.lan", "pi", password="pw", connect=connect, pins=pins))
    assert seen[0]["known_hosts"] is None, "nothing to check against the first time"
    assert pins.get("pi.lan", 22)

    asyncio.run(probe_host("pi.lan", "pi", password="pw", connect=connect, pins=pins))
    assert seen[1]["known_hosts"] is not None, "checked from then on"


def test_a_different_key_is_refused_until_an_admin_trusts_it(tmp_path):
    pins = HostKeyPins(tmp_path / "keys.json")
    first, _ = host(KEY_A)
    asyncio.run(probe_host("pi.lan", "pi", password="pw", connect=first, pins=pins))

    impostor, _ = host(KEY_B)
    with pytest.raises(ProbeError) as raised:
        asyncio.run(probe_host("pi.lan", "pi", password="pw", connect=impostor, pins=pins))
    assert raised.value.code == "host_key_changed"

    assert pins.forget("pi.lan", 22) is True
    asyncio.run(probe_host("pi.lan", "pi", password="pw", connect=impostor, pins=pins))
    assert pins.get("pi.lan", 22) == KEY_B.export_public_key().decode().strip()
