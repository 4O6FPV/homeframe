"""Finding Home Assistant on the LAN — FR-HA-8.

The packet parser is the part worth testing hard: it reads bytes off a socket
that anything on the network can send, and a DNS name is a format with pointers
in it, which means loops, out-of-range jumps and truncation are all one hostile
packet away. Every one of those has to end in "no instances found" rather than
in an exception on the setup wizard's request.

Packets here are built with the same encoder the tests exercise where possible,
and by hand where the point is that the input is *malformed*.
"""

from __future__ import annotations

import socket
import struct

import pytest

from homeframe.ha.discovery import (
    SERVICE,
    TYPE_A,
    TYPE_PTR,
    TYPE_SRV,
    TYPE_TXT,
    DiscoveredInstance,
    discover,
    encode_question,
    parse_response,
)

INSTANCE = f"Home._{SERVICE.split('._')[1]}"


def _name(value: str) -> bytes:
    return (
        b"".join(
            struct.pack("B", len(label)) + label.encode()
            for label in value.rstrip(".").split(".")
        )
        + b"\x00"
    )


def _record(name: str, rtype: int, payload: bytes) -> bytes:
    return _name(name) + struct.pack(">HHIH", rtype, 1, 120, len(payload)) + payload


def _txt(**properties: str) -> bytes:
    return b"".join(
        struct.pack("B", len(pair)) + pair
        for pair in (f"{k}={v}".encode() for k, v in properties.items())
    )


def response(*records: bytes, answers: int | None = None) -> bytes:
    count = len(records) if answers is None else answers
    return struct.pack(">HHHHHH", 0, 0x8400, 0, count, 0, 0) + b"".join(records)


def full_advert(
    *,
    instance: str = "Home._home-assistant._tcp.local",
    host: str = "homeassistant.local",
    port: int = 8123,
    address: str = "192.0.2.110",
    **properties: str,
) -> bytes:
    return response(
        _record(SERVICE, TYPE_PTR, _name(instance)),
        _record(instance, TYPE_SRV, struct.pack(">HHH", 0, 0, port) + _name(host)),
        _record(instance, TYPE_TXT, _txt(**properties)),
        _record(host, TYPE_A, socket.inet_aton(address)),
    )


# --- the query -------------------------------------------------------------


def test_the_question_asks_for_the_home_assistant_service() -> None:
    packet = encode_question(SERVICE)
    # One question, no answers.
    assert struct.unpack(">HHHHHH", packet[:12]) == (0, 0, 1, 0, 0, 0)
    assert b"_home-assistant" in packet
    assert b"_tcp" in packet
    assert packet.endswith(struct.pack(">HH", TYPE_PTR, 1))


def test_the_transaction_id_is_zero() -> None:
    # mDNS matches answers to questions, not to ids: the protocol multicasts
    # every response to everyone, so an id would be noise.
    assert encode_question(SERVICE)[:2] == b"\x00\x00"


# --- parsing a real advert -------------------------------------------------


def test_it_reads_host_port_address_and_properties() -> None:
    found = parse_response(full_advert(version="2026.7.4", base_url="http://ha.lan:8123"))

    assert len(found) == 1
    instance = next(iter(found.values()))
    assert instance.host == "homeassistant.local"
    assert instance.port == 8123
    assert instance.addresses == ["192.0.2.110"]
    assert instance.properties["version"] == "2026.7.4"


def test_records_may_arrive_in_the_additional_section() -> None:
    # A responder is free to put the SRV and A records in "additional" rather
    # than "answers", and several do. Counting only the answer section finds a
    # name and nothing to connect to.
    packet = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 3) + b"".join(
        [
            _record(SERVICE, TYPE_PTR, _name(INSTANCE)),
            _record(INSTANCE, TYPE_SRV, struct.pack(">HHH", 0, 0, 8123) + _name("ha.local")),
            _record(INSTANCE, TYPE_TXT, _txt(version="2026.7.4")),
            _record("ha.local", TYPE_A, socket.inet_aton("10.0.0.5")),
        ]
    )
    instance = next(iter(parse_response(packet).values()))
    assert instance.port == 8123
    assert instance.addresses == ["10.0.0.5"]


def test_an_unrelated_service_is_ignored() -> None:
    packet = response(_record("_printer._tcp.local", TYPE_PTR, _name("Ink._printer._tcp.local")))
    assert parse_response(packet) == {}


# --- the URL it hands the wizard -------------------------------------------


def test_home_assistants_own_url_wins_over_the_address_we_found_it_at() -> None:
    """An instance behind a proxy answers at one address and expects to be
    called at another. Only it knows which, so when it says, we listen —
    guessing produces a URL that connects and then fails every request."""
    instance = next(iter(parse_response(
        full_advert(internal_url="https://ha.example.com")
    ).values()))
    assert instance.base_url == "https://ha.example.com"


def test_it_prefers_the_internal_url_over_the_external_one() -> None:
    # A panel on the LAN should not be routed out through the internet and back.
    instance = next(iter(parse_response(full_advert(
        internal_url="http://ha.lan:8123",
        external_url="https://ha.duckdns.org",
    )).values()))
    assert instance.base_url == "http://ha.lan:8123"


def test_it_falls_back_to_the_address_and_port() -> None:
    instance = next(iter(parse_response(full_advert()).values()))
    assert instance.base_url == "http://192.0.2.110:8123"


def test_a_default_port_is_left_off_the_url() -> None:
    assert DiscoveredInstance(
        name="x", addresses=["10.0.0.5"], port=443
    ).base_url == "https://10.0.0.5"
    assert DiscoveredInstance(
        name="x", addresses=["10.0.0.5"], port=80
    ).base_url == "http://10.0.0.5"


def test_a_trailing_slash_is_trimmed() -> None:
    # Otherwise it reaches `normalize_base_url` as `http://ha.lan:8123/` and
    # every path built from it doubles the separator.
    instance = DiscoveredInstance(name="x", properties={"internal_url": "http://ha.lan:8123/"})
    assert instance.base_url == "http://ha.lan:8123"


def test_a_nonsense_url_property_is_not_trusted() -> None:
    # TXT is attacker-controllable by anything on the network segment.
    instance = DiscoveredInstance(
        name="x",
        addresses=["10.0.0.5"],
        port=8123,
        properties={"internal_url": "javascript:alert(1)"},
    )
    assert instance.base_url == "http://10.0.0.5:8123"


def test_an_instance_with_nothing_to_connect_to_has_no_url() -> None:
    assert DiscoveredInstance(name="Home").base_url is None


# --- malformed and hostile input -------------------------------------------


@pytest.mark.adversarial
def test_a_truncated_packet_is_not_an_exception() -> None:
    packet = full_advert()
    for length in range(0, len(packet), 7):
        assert isinstance(parse_response(packet[:length]), dict)


@pytest.mark.adversarial
def test_a_name_pointer_loop_terminates() -> None:
    """A name that points at itself would spin forever.

    This is the classic mDNS parser hang, and it is two bytes for anyone on the
    network segment to send.
    """
    # 0xC00C points back at the start of the name it is inside.
    body = b"\xc0\x0c" + struct.pack(">HHIH", TYPE_PTR, 1, 120, 2) + b"\xc0\x0c"
    packet = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + body
    assert isinstance(parse_response(packet), dict)


@pytest.mark.adversarial
def test_a_pointer_past_the_end_of_the_packet_is_ignored() -> None:
    body = _name("x.local") + struct.pack(">HHIH", TYPE_PTR, 1, 120, 2) + b"\xcf\xff"
    packet = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + body
    assert isinstance(parse_response(packet), dict)


@pytest.mark.adversarial
def test_a_record_claiming_more_data_than_it_has_is_survived() -> None:
    body = _name(SERVICE) + struct.pack(">HHIH", TYPE_TXT, 1, 120, 9999) + b"short"
    packet = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + body
    assert isinstance(parse_response(packet), dict)


@pytest.mark.adversarial
def test_a_record_count_larger_than_the_records_present_is_survived() -> None:
    assert isinstance(parse_response(full_advert()[:40] + b"", ), dict)
    packet = response(_record(SERVICE, TYPE_PTR, _name(INSTANCE)), answers=50)
    assert isinstance(parse_response(packet), dict)


@pytest.mark.adversarial
def test_non_utf8_labels_do_not_raise() -> None:
    name = b"\x04\xff\xfe\xfd\xfc\x05local\x00"
    body = name + struct.pack(">HHIH", TYPE_TXT, 1, 120, 0)
    packet = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + body
    assert isinstance(parse_response(packet), dict)


@pytest.mark.adversarial
def test_a_txt_record_without_an_equals_sign_is_skipped() -> None:
    packet = response(
        _record(INSTANCE, TYPE_TXT, struct.pack("B", 4) + b"bare"),
    )
    instance = next(iter(parse_response(packet).values()))
    assert instance.properties == {"bare": ""}


# --- the socket layer ------------------------------------------------------


class FakeSocket:
    """A socket that replays scripted packets and then times out."""

    def __init__(self, packets: list[bytes], *, send_error: Exception | None = None) -> None:
        self._packets = list(packets)
        self._send_error = send_error
        self.sent: list[tuple[bytes, tuple[str, int]]] = []
        self.closed = False

    def sendto(self, data: bytes, address: tuple[str, int]) -> None:
        if self._send_error:
            raise self._send_error
        self.sent.append((data, address))

    def recvfrom(self, _size: int):
        if not self._packets:
            raise TimeoutError
        return self._packets.pop(0), ("192.0.2.110", 5353)

    def close(self) -> None:
        self.closed = True


def ticking_clock(step: float = 0.5):
    now = [0.0]

    def clock() -> float:
        now[0] += step
        return now[0]

    return clock


def test_discovery_returns_what_it_heard() -> None:
    sock = FakeSocket([full_advert(version="2026.7.4")])
    found = discover(sock=sock, timeout=3.0, clock=ticking_clock())

    assert len(found) == 1
    assert found[0].base_url == "http://192.0.2.110:8123"
    assert sock.sent[0][1] == ("224.0.0.251", 5353)


def test_records_split_across_packets_are_merged() -> None:
    """One instance routinely arrives as several packets, and a responder may
    send the PTR long before the A record. Replacing rather than merging finds
    an instance with no address and reports nothing."""
    sock = FakeSocket([
        response(_record(SERVICE, TYPE_PTR, _name(INSTANCE))),
        response(
            _record(INSTANCE, TYPE_SRV, struct.pack(">HHH", 0, 0, 8123) + _name("ha.local")),
            _record("ha.local", TYPE_A, socket.inet_aton("10.0.0.9")),
        ),
        response(_record(INSTANCE, TYPE_TXT, _txt(version="2026.7.4"))),
    ])
    found = discover(sock=sock, timeout=5.0, clock=ticking_clock())

    assert len(found) == 1
    assert found[0].base_url == "http://10.0.0.9:8123"
    assert found[0].properties["version"] == "2026.7.4"


def test_an_instance_with_no_usable_url_is_not_offered() -> None:
    # A name and nothing else is not something the wizard can put in a field.
    sock = FakeSocket([response(_record(SERVICE, TYPE_PTR, _name(INSTANCE)))])
    assert discover(sock=sock, timeout=2.0, clock=ticking_clock()) == []


def test_hearing_nothing_is_an_empty_list_not_an_error() -> None:
    # The everyday case: a container on a bridge network, or a switch that does
    # not forward multicast. The wizard falls through to its address field.
    assert discover(sock=FakeSocket([]), timeout=1.0, clock=ticking_clock()) == []


@pytest.mark.adversarial
def test_a_network_that_refuses_multicast_does_not_break_setup() -> None:
    sock = FakeSocket([], send_error=OSError("Network is unreachable"))
    assert discover(sock=sock, timeout=1.0, clock=ticking_clock()) == []


@pytest.mark.adversarial
def test_a_flood_of_junk_packets_ends_with_the_timeout() -> None:
    sock = FakeSocket([b"\x00" * 40] * 200)
    assert discover(sock=sock, timeout=2.0, clock=ticking_clock()) == []


def test_a_caller_supplied_socket_is_left_open() -> None:
    # It belongs to the caller; closing someone else's socket is how a test
    # helper becomes a bug.
    sock = FakeSocket([])
    discover(sock=sock, timeout=1.0, clock=ticking_clock())
    assert sock.closed is False
