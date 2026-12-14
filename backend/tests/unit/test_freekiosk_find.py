"""Looking for FreeKiosk on the house's network (#271, kiosk/freekiosk_find.py).

Where it looks is held first: only private IPv4 networks the server is on,
narrowed, capped, never its own address, never anything else. Then what it
keeps: FreeKiosk's own answers (named, or keyed), nothing else that happens to
answer on 8080. One real exchange against a listener on 127.0.0.1; no network.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import threading

import pytest

from homeframe.kiosk import freekiosk_find as find
from homeframe.provision import sweep

INFO = {
    "success": True,
    "data": {
        "ip": "10.0.0.50", "hostname": "hallway-tab", "version": "2.1.1", "manufacturer": "samsung",
        "model": "SM-T510", "androidId": "a1b2c3d4", "isDeviceOwner": True,
    },
    "timestamp": 1704672000,
}
KEYED = {"success": False, "error": "Invalid or missing API key", "timestamp": 1704672000}
KEYED_HEADERS = {"www-authenticate": 'Basic realm="FreeKiosk"'}


@pytest.fixture(autouse=True)
def _no_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(find, "_looks", find.RateLimiter(1000, 60))


# --- where it looks ---------------------------------------------------------------


def test_only_the_servers_own_private_networks_narrowed_and_never_its_own_address() -> None:
    nets, addresses = find.plan([
        "192.168.77.20/24",  # the house's LAN
        "10.7.0.3/16",  # too large: the /24 around the server
        "203.0.113.4/24",  # public: never
        "100.64.1.2/24",  # carrier-grade NAT: not private
        "fd00::5/64",  # IPv6: never swept
        "127.0.0.1/8",  # loopback is not a LAN
        "nonsense",
    ])
    assert nets == [ipaddress.ip_network("192.168.77.0/24"), ipaddress.ip_network("10.7.0.0/24")]
    assert "192.168.77.20" not in addresses and "10.7.0.3" not in addresses
    assert len(addresses) == 253 + 253
    for address in addresses:
        ip = ipaddress.ip_address(address)
        assert any(ip in net for net in nets)
        assert any(ip in private for private in sweep.PRIVATE)


def test_a_network_inside_another_is_looked_on_once_and_the_total_is_capped() -> None:
    nets, addresses = find.plan(["10.1.0.9/22", "10.1.1.4/24"])
    assert nets == [ipaddress.ip_network("10.1.0.0/22")]
    assert len(addresses) == len(set(addresses)) == 1022 - 2
    _, many = find.plan([f"10.{n}.0.1/22" for n in range(1, 6)])
    assert len(many) == find.MAX_HOSTS


def test_nothing_to_look_on_without_a_private_network() -> None:
    assert find.plan(["203.0.113.4/24", "8.8.8.8/32"]) == ([], [])
    assert find.plan([]) == ([], [])


def test_the_look_asks_only_the_planned_addresses_and_says_where_it_looked() -> None:
    asked: list[str] = []

    async def probe(address: str, port: int):
        asked.append(address)
        if address == "192.168.5.40":
            return 200, {}, json.dumps(INFO).encode()
        if address == "192.168.5.41":
            return 401, KEYED_HEADERS, json.dumps(KEYED).encode()
        return None

    result = find.look(
        networks=lambda: (["192.168.5.2/24", "198.51.100.7/24"], "host"), probe=probe
    )
    assert sorted(asked, key=ipaddress.ip_address)[0] == "192.168.5.1"
    assert all(ipaddress.ip_address(a) in ipaddress.ip_network("192.168.5.0/24") for a in asked)
    assert "192.168.5.2" not in asked and len(asked) == 253
    assert result["subnets"] == ["192.168.5.0/24"]
    assert result["found"] == [
        {
            "address": "192.168.5.40", "port": 8080, "name": "hallway-tab", "version": "2.1.1",
            "needs_key": False,
        },
        {"address": "192.168.5.41", "port": 8080, "name": "", "version": "", "needs_key": True},
    ]
    assert result["bridge"] is False


def test_on_dockers_own_network_it_looks_nowhere_and_says_so() -> None:
    def probe(address: str, port: int):  # pragma: no cover - must not be called
        raise AssertionError(address)

    result = find.look(networks=lambda: ([], "bridge"), probe=probe)
    assert result == {"found": [], "subnets": [], "port": 8080, "bridge": True}


def test_looks_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(find, "_looks", find.RateLimiter(find.LOOKS_PER_MINUTE, 60))
    for _ in range(find.LOOKS_PER_MINUTE):
        find.look(networks=lambda: ([], "host"))
    with pytest.raises(find.TooSoon):
        find.look(networks=lambda: ([], "host"))


def test_at_most_the_cap_at_once() -> None:
    running = 0
    most = 0

    async def probe(address: str, port: int):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return None

    asyncio.run(find.look_on([f"10.0.0.{n}" for n in range(1, 200)], probe=probe, concurrency=8))
    assert most == 8


# --- what it keeps ----------------------------------------------------------------


def test_freekiosk_without_a_key_is_listed_by_the_name_it_reports() -> None:
    answer = find.read("10.0.0.50", 8080, 200, {}, json.dumps(INFO).encode())
    assert answer == find.Answer(
        address="10.0.0.50", port=8080, name="hallway-tab", version="2.1.1"
    )
    plain = {**INFO, "data": {**INFO["data"], "hostname": "localhost"}}
    named = find.read("10.0.0.50", 8080, 200, {}, json.dumps(plain).encode())
    assert named is not None and named.name == "Samsung SM-T510"


def test_freekiosk_with_a_key_is_listed_as_needing_it() -> None:
    answer = find.read("10.0.0.51", 8080, 401, KEYED_HEADERS, json.dumps(KEYED).encode())
    assert answer == find.Answer(address="10.0.0.51", port=8080, needs_key=True)


@pytest.mark.parametrize(
    ("status", "headers", "body"),
    [
        (401, {"www-authenticate": 'Basic realm="Router"'}, json.dumps(KEYED)),  # another login
        (401, {}, json.dumps(KEYED)),
        (200, {}, "<html>router</html>"),
        # not /api/info's fields
        (200, {}, json.dumps({"success": True, "data": {"status": "ok"}})),
        (200, {}, json.dumps({"ok": True, "hostname": "nas"})),
        (404, {}, json.dumps({"success": False, "error": "Not found"})),
        (200, {}, ""),
    ],
)
def test_anything_else_on_the_port_is_left_out(status: int, headers: dict, body: str) -> None:
    assert find.read("10.0.0.9", 8080, status, headers, body.encode()) is None


def test_one_real_exchange_sends_one_get_and_no_key() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    seen: list[bytes] = []

    def answer() -> None:
        conn, _ = server.accept()
        with conn:
            seen.append(conn.recv(4096))
            body = json.dumps(KEYED).encode()
            conn.sendall(
                b"HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json\r\n"
                b'WWW-Authenticate: Basic realm="FreeKiosk"\r\n'
                + f"Content-Length: {len(body)}\r\n\r\n".encode()
                + body
            )

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    try:
        found = asyncio.run(find.look_on(["127.0.0.1"], port=port))
    finally:
        thread.join(5)
        server.close()
    assert found == [find.Answer(address="127.0.0.1", port=port, needs_key=True)]
    request = seen[0].decode()
    assert request.startswith("GET /api/info HTTP/1.1\r\n")
    assert "x-api-key" not in request.lower() and "authorization" not in request.lower()
