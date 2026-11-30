"""The server announces itself on the LAN at whatever address the host has now."""

from __future__ import annotations

import socket
from types import SimpleNamespace

from homeframe import announce


def _adapter(name, *ips):
    return SimpleNamespace(nice_name=name, ips=[SimpleNamespace(ip=ip) for ip in ips])


def test_only_real_private_ipv4_addresses_are_announced(monkeypatch) -> None:
    monkeypatch.setattr(announce.ifaddr, "get_adapters", lambda: [
        _adapter("eth0", "192.0.2.10", ("fe80::1", 0, 2)),
        _adapter("docker0", "172.17.0.1"),
        _adapter("br-1234", "172.21.0.1"),
        _adapter("hassio", "172.30.32.1"),  # Home Assistant OS, as the add-on sees it
        _adapter("lo", "127.0.0.1"),
        _adapter("wlan0", "10.0.0.5", "169.254.3.3"),
        _adapter("eth1", "8.8.8.8"),
    ])

    assert announce.lan_addresses() == ["10.0.0.5", "192.0.2.10"]


def test_the_service_names_both_ports_and_no_fixed_address() -> None:
    info = announce.service_info(["192.0.2.10"], 8080, 8520)

    assert info.type == "_homeframe._tcp.local."
    assert info.port == 8080
    assert info.properties[b"tv_port"] == b"8520"
    assert info.addresses == [socket.inet_aton("192.0.2.10")]


def test_the_old_name_is_announced_too_for_screens_installed_before_the_rename() -> None:
    """Pi agents and TVs from before the rename browse `_hadash._tcp`."""
    assert announce.SERVICES == ("_homeframe._tcp.local.", "_hadash._tcp.local.")

    legacy = announce.service_info(["192.0.2.10"], 8080, 8520, announce.LEGACY_SERVICE)

    assert legacy.type == "_hadash._tcp.local."
    assert legacy.port == 8080
    assert legacy.properties[b"tv_port"] == b"8520"


def test_run_registers_both_names_and_unregisters_both(monkeypatch) -> None:
    registered: list[str] = []
    unregistered: list[str] = []

    class FakeZeroconf:
        def __init__(self, **_kwargs) -> None:
            pass

        def register_service(self, info, allow_name_change=False) -> None:
            registered.append(info.type)

        def unregister_service(self, info) -> None:
            unregistered.append(info.type)

        def close(self) -> None:
            pass

    stop = announce.threading.Event()
    monkeypatch.setattr(announce, "Zeroconf", FakeZeroconf)
    monkeypatch.setattr(announce, "lan_addresses", lambda: ["192.0.2.10"])
    monkeypatch.setattr(stop, "wait", lambda _seconds: stop.set())

    announce.run(stop)

    assert registered == ["_homeframe._tcp.local.", "_hadash._tcp.local."]
    assert unregistered == registered


def test_the_host_networks_carry_their_prefix(monkeypatch) -> None:
    def adapter(name, ip, prefix):
        return SimpleNamespace(nice_name=name, ips=[SimpleNamespace(ip=ip, network_prefix=prefix)])

    monkeypatch.setattr(announce.ifaddr, "get_adapters", lambda: [
        adapter("eth0", "10.4.4.2", 24),
        adapter("docker0", "172.17.0.1", 16),
        adapter("eth1", "8.8.8.8", 24),
    ])

    assert announce.lan_networks() == ["10.4.4.2/24"]
    assert announce.lan_addresses() == ["10.4.4.2"]
