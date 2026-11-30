"""What screens are on the network (provision/scan.py)."""

from __future__ import annotations

import socket
import struct

from homeframe.provision import scan
from homeframe.provision.scan import (
    ADB_CONNECT,
    ADB_PAIRING,
    CAST,
    ESPHOME,
    SSH,
    TV_REMOTE,
    encode_questions,
    group,
    mark_known,
    parse_packet,
)


def _name(text: str) -> bytes:
    return (
        b"".join(struct.pack("B", len(p)) + p.encode() for p in text.rstrip(".").split("."))
        + b"\x00"
    )


def _rr(name: str, rtype: int, payload: bytes) -> bytes:
    return _name(name) + struct.pack(">HHIH", rtype, 1, 120, len(payload)) + payload


def _ptr(service: str, instance: str) -> bytes:
    return _rr(service, 12, _name(instance))


def _srv(instance: str, host: str, port: int) -> bytes:
    return _rr(instance, 33, struct.pack(">HHH", 0, 0, port) + _name(host))


def _txt(instance: str, **props: str) -> bytes:
    payload = b"".join(
        struct.pack("B", len(chunk)) + chunk
        for chunk in (f"{k}={v}".encode() for k, v in props.items())
    )
    return _rr(instance, 16, payload)


def _a(host: str, address: str) -> bytes:
    return _rr(host, 1, socket.inet_aton(address))


def _packet(*records: bytes) -> bytes:
    return struct.pack(">HHHHHH", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def _records(*packets: tuple[bytes, str]) -> list:
    found: dict = {}
    hosts: dict = {}
    for data, sender in packets:
        records, addresses = parse_packet(data, sender)
        hosts.update(addresses)
        for key, record in records.items():
            have = found.setdefault(key, record)
            if have is not record:
                have.host = have.host or record.host
                have.port = have.port or record.port
                have.properties.update(record.properties)
                have.addresses = have.addresses or record.addresses
    for record in found.values():
        if record.host and record.host.lower() in hosts:
            record.addresses = hosts[record.host.lower()]
    return list(found.values())


def test_one_question_asks_for_every_kind_of_screen() -> None:
    packet = encode_questions()
    assert struct.unpack(">H", packet[4:6])[0] == len(scan.SERVICES)
    for service in (TV_REMOTE, CAST, ADB_CONNECT, ADB_PAIRING, SSH, ESPHOME):
        assert _name(service)[:-1] in packet


def test_a_google_tv_is_one_row_with_its_wireless_debugging_port() -> None:
    cast = f"Google-TV-abc.{CAST}"
    remote = f"Living Room TV.{TV_REMOTE}"
    adb = f"adb-XYZ.{ADB_CONNECT}"
    devices = group(
        _records(
            (
                _packet(
                    _ptr(CAST, cast),
                    _srv(cast, "gtv.local", 8009),
                    _txt(cast, fn="Living Room TV", md="Chromecast", ca="4101"),
                    _a("gtv.local", "192.0.2.50"),
                ),
                "192.0.2.50",
            ),
            (_packet(_ptr(TV_REMOTE, remote), _srv(remote, "gtv.local", 6466)), "192.0.2.50"),
            (_packet(_ptr(ADB_CONNECT, adb), _srv(adb, "gtv.local", 37123)), "192.0.2.50"),
        )
    )
    assert len(devices) == 1
    tv = devices[0].to_public()
    assert tv["name"] == "Living Room TV" and tv["kind"] == "tv" and tv["flow"] == "tv"
    assert tv["model"] == "Chromecast"
    assert tv["adb"] == "192.0.2.50:37123"
    assert set(tv["services"]) == {CAST, TV_REMOTE, ADB_CONNECT}


def test_a_speaker_is_not_a_screen() -> None:
    nest = f"Nest-Audio.{CAST}"
    devices = group(
        _records(
            (_packet(_ptr(CAST, nest), _txt(nest, fn="Kitchen speaker", ca="2052")), "192.0.2.60")
        )
    )
    assert devices == []


def test_a_tablet_with_wireless_debugging_goes_to_the_tablet_guide() -> None:
    adb = f"adb-R52.{ADB_PAIRING}"
    devices = group(
        _records((_packet(_ptr(ADB_PAIRING, adb), _srv(adb, "android.local", 41000)), "192.0.2.70"))
    )
    assert [(d.kind, d.flow, d.pairing_open, d.address) for d in devices] == [
        ("tablet", "tablet", True, "192.0.2.70")
    ]


def test_only_displays_among_esphome_nodes_and_only_screen_like_computers() -> None:
    sensor = f"porch-sensor.{ESPHOME}"
    eink = f"hall-eink.{ESPHOME}"
    nas = f"nas.{SSH}"
    pi = f"kitchen-screen.{SSH}"
    devices = group(
        _records(
            (_packet(_ptr(ESPHOME, sensor), _txt(sensor, board="esp32dev")), "192.0.2.80"),
            (_packet(_ptr(ESPHOME, eink), _txt(eink, friendly_name="Hall e-ink")), "192.0.2.81"),
            (_packet(_ptr(SSH, nas), _srv(nas, "nas.local", 22)), "192.0.2.82"),
            (_packet(_ptr(SSH, pi), _srv(pi, "kitchen-screen.local", 22)), "192.0.2.83"),
        )
    )
    by_address = {d.address: d for d in devices}
    assert set(by_address) == {"192.0.2.81", "192.0.2.83"}
    assert by_address["192.0.2.81"].kind == "eink" and by_address["192.0.2.81"].flow is None
    assert by_address["192.0.2.83"].kind == "computer" and by_address["192.0.2.83"].flow == "pi"
    assert by_address["192.0.2.83"].name == "kitchen-screen"


def test_a_device_is_remembered_by_what_outlives_its_address() -> None:
    cast = f"Google-TV-abc.{CAST}"
    eink = f"hall-eink.{ESPHOME}"
    pi = f"kitchen-screen.{SSH}"
    devices = group(
        _records(
            (
                _packet(_ptr(CAST, cast), _txt(cast, id="0A1B2C3D", fn="TV", ca="4101")),
                "192.0.2.50",
            ),
            (
                _packet(
                    _ptr(ESPHOME, eink), _txt(eink, friendly_name="e-ink", mac="A0:B1:C2:D3:E4:F5")
                ),
                "192.0.2.81",
            ),
            (_packet(_ptr(SSH, pi), _srv(pi, "kitchen-screen.local", 22)), "192.0.2.83"),
        )
    )
    keys = {d.address: d.to_public()["key"] for d in devices}
    assert keys == {
        "192.0.2.50": "cast:0a1b2c3d",
        "192.0.2.81": "mac:a0b1c2d3e4f5",
        "192.0.2.83": "computer@192.0.2.83",
    }


def test_known_devices_are_marked() -> None:
    remote = f"Den TV.{TV_REMOTE}"
    devices = group(_records((_packet(_ptr(TV_REMOTE, remote)), "192.0.2.90")))
    mark_known(devices, {"192.0.2.90": {"type": "tv", "id": "den", "name": "Den TV"}})
    assert devices[0].to_public()["known"] == {"type": "tv", "id": "den", "name": "Den TV"}


def test_garbage_is_not_an_error() -> None:
    assert parse_packet(b"\x00" * 5) == ({}, {})
    assert parse_packet(b"\xff" * 40)[0] == {}


class FakeSocket:
    def __init__(self, answers: list[tuple[bytes, tuple[str, int]]]) -> None:
        self.answers = answers
        self.sent: list[bytes] = []

    def sendto(self, data: bytes, _where) -> None:
        self.sent.append(data)

    def recvfrom(self, _size: int):
        if self.answers:
            return self.answers.pop(0)
        raise TimeoutError


def test_scan_asks_once_and_groups_what_comes_back() -> None:
    remote = f"Bedroom TV.{TV_REMOTE}"
    fake = FakeSocket(
        [
            (
                _packet(
                    _ptr(TV_REMOTE, remote),
                    _srv(remote, "bed.local", 6466),
                    _a("bed.local", "192.0.2.99"),
                ),
                ("192.0.2.99", 5353),
            )
        ]
    )
    ticks = iter(range(100))
    devices = scan.scan(timeout=3, sock=fake, clock=lambda: next(ticks))
    assert len(fake.sent) == 1
    assert [(d.name, d.address) for d in devices] == [("Bedroom TV", "192.0.2.99")]


# --- the scan from the host's network, over the shared socket ----------------


def test_a_bridged_server_gets_the_host_networks_scan_over_the_socket(
    tmp_path, monkeypatch
) -> None:
    """A client that finds the socket's file finds a scanner that answers.

    `bind()` makes the file and `listen()` comes after it, so the server, which
    asks as soon as the file is there, was refused in between (ECONNREFUSED)
    and its scan came back empty. The scanner now binds a temporary name,
    listens, and only then moves the file into place: waiting for the file,
    exactly as a client does, is enough. `listen()` is also checked to come
    before the file appears, so the order is proved rather than timed.
    """
    import os
    import socket as real_socket
    import threading
    import time
    import types

    from homeframe.provision import scan as scan_module
    from homeframe.provision.scan import Device, scan_via, serve_scans

    listening = threading.Event()
    order: list[str] = []
    path = str(tmp_path / "scan.sock")

    class Socket(real_socket.socket):
        def bind(self, address) -> None:
            order.append("bind-final" if address == path else "bind-temp")
            super().bind(address)

        def listen(self, *args) -> None:
            super().listen(*args)
            order.append("listen")
            listening.set()

    real_replace = os.replace

    def replace(src, dst) -> None:
        order.append("in-place" if dst == path else "replace-other")
        real_replace(src, dst)

    # Only this module's sockets, for this test: the rest of the process keeps the real one.
    monkeypatch.setattr(scan_module, "socket", types.SimpleNamespace(
        **{**vars(real_socket), "socket": Socket}))
    monkeypatch.setattr(scan_module.os, "replace", replace)

    stop = threading.Event()
    seen = [Device(address="10.0.0.40", name="Lounge TV", kind="tv", flow="tv",
                   services=["_androidtvremote2._tcp"], adb="10.0.0.40:37000")]
    server = threading.Thread(target=serve_scans, args=(path, stop),
                              kwargs={"scanner": lambda: seen, "networks": lambda: []},
                              daemon=True)
    server.start()
    try:
        # As a client does: wait for the file, then ask at once.
        deadline = time.monotonic() + 10
        while not os.path.exists(path) and time.monotonic() < deadline:
            time.sleep(0.005)
        assert listening.is_set(), "the file appeared before the scanner listened"
        got = scan_via(path, timeout=10)
        assert order[:3] == ["bind-temp", "listen", "in-place"]
        assert [d.to_public() for d in got] == [seen[0].to_public()]
    finally:
        stop.set()
        # accept() wakes every second to look at `stop`.
        server.join(timeout=10)
    assert not server.is_alive()
    assert not (tmp_path / "scan.sock").exists()
    assert list(tmp_path.iterdir()) == []  # no temporary name left behind


def test_no_scanner_on_the_socket_is_an_empty_list_not_an_error(tmp_path) -> None:
    from homeframe.provision.scan import scan_via

    assert scan_via(str(tmp_path / "nobody.sock"), timeout=1) == []
