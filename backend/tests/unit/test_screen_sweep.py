"""Knocking on screens' ports across networks (provision/sweep.py), and the merged,
cached list (provision/found.py). Every listener is local (127.0.0.x); no network."""

from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time

import pytest

from homeframe.provision import found as found_module
from homeframe.provision import scan as scan_module
from homeframe.provision import sweep
from homeframe.provision.found import Found, FoundOnNetwork, TooSoon, merge, note
from homeframe.provision.scan import (
    ADB_CLASSIC,
    ADB_CONNECT,
    CAST,
    ESPHOME,
    FULLY,
    KIOSK_SATELLITE,
    SSH,
    TV_REMOTE,
    Device,
)
from homeframe.provision.sweep import NetworkError, parse_extra

net = ipaddress.ip_network


# --- where it knocks ---------------------------------------------------------


def test_the_admins_networks_must_be_private_small_and_few() -> None:
    assert parse_extra("10.20.30.0/24, 172.20.4.0/22") == [
        net("10.20.30.0/24"),
        net("172.20.4.0/22"),
    ]
    assert parse_extra("") == []
    for bad, words in [
        ("8.8.8.0/24", "not a private network"),
        ("100.64.0.0/24", "not a private network"),
        ("10.0.0.0/16", "too large"),
        ("10.0.0.0/24x", "not a network"),
        ("fd00::/64", "not a private network"),
        ("10.0.1.0/24 10.0.2.0/24 10.0.3.0/24 10.0.4.0/24 10.0.5.0/24", "At most 4"),
    ]:
        with pytest.raises(NetworkError, match=words):
            parse_extra(bad)


def test_a_saved_value_that_no_longer_passes_is_skipped_not_an_error() -> None:
    assert sweep.extra_networks("8.8.8.0/24, 10.9.8.0/24, nonsense") == [net("10.9.8.0/24")]


def test_it_knocks_on_our_networks_the_screens_networks_and_the_admins_each_once() -> None:
    own = sweep.own_networks(["10.1.0.5/16", "10.2.2.9/24", "203.0.113.4/24", "nonsense"])
    assert own == [net("10.1.0.0/24"), net("10.2.2.0/24")]  # a /16 is narrowed to our /24

    planned = sweep.plan(
        own,
        ["10.2.2.40", "10.3.3.7", "tv.lan", "198.51.100.9", "10.5.1.9"],
        [net("10.5.0.0/22")],
    )
    # Our /24 once, the TV's network, never a name or a public address, and the
    # admin's /22 in place of the /24 inside it.
    assert planned == [
        net("10.1.0.0/24"),
        net("10.2.2.0/24"),
        net("10.3.3.0/24"),
        net("10.5.0.0/22"),
    ]


def test_every_address_once_never_ours_and_never_more_than_the_limit() -> None:
    addresses = sweep.hosts([net("10.0.0.0/30"), net("10.0.0.0/29")], skip=["10.0.0.2"])
    assert addresses == ["10.0.0.1", "10.0.0.3", "10.0.0.4", "10.0.0.5", "10.0.0.6"]
    assert len(sweep.hosts([net("10.0.0.0/22")], limit=300)) == 300
    assert sweep.budget_for(254) == 8.0 and sweep.budget_for(1000) == 24.0


# --- knocking, against local listeners ------------------------------------------


class Listeners:
    """Plain TCP listeners on 127.0.0.x, each answering one fixed reply (or nothing)."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.sockets: list[socket.socket] = []
        self.threads: list[threading.Thread] = []

    def add(self, host: str, port: int, reply: bytes | None = None, *, hold: bool = False) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, port))
        server.listen(16)
        server.settimeout(0.1)
        self.sockets.append(server)

        def serve() -> None:
            while not self.stop.is_set():
                try:
                    conn, _ = server.accept()
                except (TimeoutError, OSError):
                    continue
                threading.Thread(target=self._answer, args=(conn, reply, hold), daemon=True).start()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.threads.append(thread)

    def _answer(self, conn: socket.socket, reply: bytes | None, hold: bool) -> None:
        with conn:
            if reply is None:
                return
            conn.settimeout(2)
            try:
                conn.recv(4096)
                conn.sendall(reply)
                if hold:  # like Cast, or an event stream: the connection stays open
                    self.stop.wait(5)
            except OSError:
                pass

    def close(self) -> None:
        self.stop.set()
        for server in self.sockets:
            server.close()
        for thread in self.threads:
            thread.join(timeout=1)


class Ports:
    """Ports no test, worker or role shares (#119). Each is found by binding
    127.0.0.1 and kept bound (never listening) until the test is over, so the
    kernel cannot hand the same number out twice: not to two roles of one test
    (asked one at a time and let go, about 1 fixture in 350 got "ssh" and
    "esphome" on one port, and a computer answered as an e-ink display), and
    not to a test in another worker that listens on the same 127.0.0.x. The
    listeners bind other loopback addresses, which the hold leaves free."""

    def __init__(self) -> None:
        self.held: list[socket.socket] = []

    def take(self) -> int:
        hold = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        hold.bind(("127.0.0.1", 0))
        self.held.append(hold)
        return hold.getsockname()[1]

    def close(self) -> None:
        for hold in self.held:
            hold.close()


def _http(body: bytes, *, length: bool = True, content_type: str = "text/html") -> bytes:
    head = f"HTTP/1.1 200 OK\r\nContent-Type: {content_type}\r\n"
    if length:
        head += f"Content-Length: {len(body)}\r\n"
    return head.encode() + b"\r\n" + body


@pytest.fixture
def lan():
    taken = Ports()
    listeners = Listeners()
    try:
        ports = {role: taken.take() for role in sweep.PORTS}
        http_port = taken.take()
        yield ports, http_port, listeners
    finally:
        listeners.close()
        taken.close()


def test_the_ports_of_a_test_are_its_own() -> None:
    """Every role its own port, and none of them one a second set is given
    while the first is in use (two workers, or two tests, at once)."""
    first, second = Ports(), Ports()
    try:
        mine = [first.take() for _ in range(40)]
        theirs = [second.take() for _ in range(40)]
        assert len(set(mine + theirs)) == 80
        # A listener on another loopback address still gets the port.
        beside = Listeners()
        try:
            beside.add("127.0.0.15", mine[0])
        finally:
            beside.close()
    finally:
        first.close()
        second.close()


NAMES = {
    "127.0.0.4": "kitchen-screen.lan",
    "127.0.0.5": "nas.lan",
    "127.0.0.6": "",
    "127.0.0.7": "",
}


def test_each_kind_of_screen_is_told_from_the_ports_that_answer(lan) -> None:
    ports, http_port, on = lan
    eureka = json.dumps(
        {
            "name": "Den TV",
            "device_info": {
                "model_name": "Chromecast",
                "capabilities": {"display_supported": True},
            },
        }
    ).encode()
    speaker = json.dumps(
        {"name": "Kitchen speaker", "device_info": {"capabilities": {"display_supported": False}}}
    ).encode()
    # A Google TV: Cast (which keeps the connection open after answering) and its remote.
    on.add("127.0.0.2", ports["cast"], _http(eureka, content_type="application/json"), hold=True)
    on.add("127.0.0.2", ports["cast_tls"])
    on.add("127.0.0.2", ports["remote"])
    # A Cast speaker: no picture, not a screen.
    on.add("127.0.0.3", ports["cast"], _http(speaker))
    # SSH, named like a screen; SSH named like a server.
    on.add("127.0.0.4", ports["ssh"])
    on.add("127.0.0.5", ports["ssh"])
    # ESPHome nodes: an e-ink display (old page, with a title) and one whose newer
    # page has no title and names itself in its event stream.
    on.add("127.0.0.6", ports["esphome"])
    on.add(
        "127.0.0.6",
        http_port,
        _http(b"<html><head><title>Hall E-ink Display</title></head>ESPHome</html>"),
    )
    on.add("127.0.0.7", ports["esphome"])
    on.add(
        "127.0.0.7",
        http_port,
        _http(b"<!DOCTYPE html><html><body><esp-app></esp-app></body></html>"),
    )
    # ADB on 5555; Fully Kiosk.
    on.add("127.0.0.8", ports["adb"])
    on.add("127.0.0.9", ports["fully"])

    addresses = [f"127.0.0.{n}" for n in range(2, 11)]
    devices = sweep.sweep(
        addresses, ports=ports, http_port=http_port, budget=10, resolve=lambda a: NAMES.get(a, "")
    )
    rows = {d.address: d for d in devices}

    tv = rows["127.0.0.2"]
    assert (tv.kind, tv.flow, tv.name, tv.model) == ("tv", "tv", "Den TV", "Chromecast")
    assert set(tv.services) == {CAST, TV_REMOTE} and tv.found_by == ["probe"]
    assert "127.0.0.3" not in rows
    assert (rows["127.0.0.4"].kind, rows["127.0.0.4"].flow, rows["127.0.0.4"].name) == (
        "computer",
        "pi",
        "kitchen-screen",
    )
    assert rows["127.0.0.4"].services == [SSH]
    assert "127.0.0.5" not in rows
    assert (rows["127.0.0.6"].kind, rows["127.0.0.6"].name, rows["127.0.0.6"].services) == (
        "eink",
        "Hall E-ink Display",
        [ESPHOME],
    )
    assert "127.0.0.7" not in rows  # an ESPHome node that does not say it is a display
    assert (rows["127.0.0.8"].kind, rows["127.0.0.8"].flow, rows["127.0.0.8"].adb) == (
        "tablet",
        "tablet",
        f"127.0.0.8:{ports['adb']}",
    )
    assert rows["127.0.0.8"].services == [ADB_CLASSIC]
    assert (rows["127.0.0.9"].kind, rows["127.0.0.9"].services) == ("tablet", [FULLY])
    assert "127.0.0.10" not in rows
    assert devices[0].kind == "tv"


def test_kiosk_satellite_is_known_by_its_health_answer(lan) -> None:
    """Port 2324 is Kiosk Satellite's remote admin; its unauthenticated
    `/api/health` says so, and names the kiosk (#84)."""
    ports, http_port, on = lan
    health = json.dumps({"name": "Kitchen Tablet", "model": "SM-X200", "appVersion": "1.42.0"})
    on.add(
        "127.0.0.11",
        ports["kiosk_satellite"],
        _http(health.encode(), content_type="application/json"),
    )
    # Something else on 2324 that is not it.
    on.add("127.0.0.12", ports["kiosk_satellite"], _http(b"<html>hello</html>"))
    devices = sweep.sweep(
        ["127.0.0.11", "127.0.0.12"], ports=ports, http_port=http_port, budget=10,
        resolve=lambda a: "",
    )
    rows = {d.address: d for d in devices}
    tablet = rows["127.0.0.11"]
    assert (tablet.kind, tablet.flow, tablet.name) == ("tablet", "kiosk", "Kitchen Tablet")
    assert tablet.services == [KIOSK_SATELLITE]
    assert "127.0.0.12" not in rows


def test_an_esphome_page_without_a_title_is_named_by_its_first_event(lan) -> None:
    ports, http_port, on = lan
    page = _http(b"<!DOCTYPE html><html><body><esp-app></esp-app></body></html>")
    stream = (
        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\nretry: 30000\r\n"
        b'event: ping\r\ndata: {"title":"Hall e-paper","ota":true}\r\n\r\n'
    )

    class Dispatch(Listeners):
        def _answer(self, conn, reply, hold):
            with conn:
                conn.settimeout(2)
                request = conn.recv(4096)
                if request.startswith(b"GET /events"):
                    conn.sendall(stream)
                    self.stop.wait(5)  # an event stream never ends
                else:
                    conn.sendall(page)

    web = Dispatch()
    on.add("127.0.0.12", ports["esphome"])
    web.add("127.0.0.12", http_port, b"")
    try:
        started = time.monotonic()
        devices = sweep.sweep(
            ["127.0.0.12"], ports=ports, http_port=http_port, budget=10, resolve=lambda a: ""
        )
    finally:
        web.close()
    assert [(d.kind, d.name) for d in devices] == [("eink", "Hall e-paper")]
    assert time.monotonic() - started < sweep.HTTP_SECONDS  # it stopped reading at the event


def test_a_known_address_is_kept_whatever_its_name(lan) -> None:
    ports, http_port, on = lan
    on.add("127.0.0.13", ports["ssh"])
    found = sweep.sweep(
        ["127.0.0.13"], ports=ports, http_port=http_port, keep=["127.0.0.13"], resolve=lambda a: ""
    )
    assert [(d.address, d.kind) for d in found] == [("127.0.0.13", "computer")]


def test_the_sweep_stops_at_its_budget(lan) -> None:
    ports, http_port, on = lan
    on.add("127.0.0.14", ports["ssh"])

    def slow(_address: str) -> str:
        time.sleep(2)
        return "kitchen-screen"

    started = time.monotonic()
    assert (
        sweep.sweep(["127.0.0.14"], ports=ports, http_port=http_port, budget=0.3, resolve=slow)
        == []
    )
    assert time.monotonic() - started < 1.5


def test_nothing_to_knock_on_is_an_empty_list() -> None:
    assert sweep.sweep([]) == []


# --- merged with what announced itself ------------------------------------------


def test_a_device_found_both_ways_is_one_row() -> None:
    heard = [
        Device(
            address="10.0.0.40",
            name="Lounge TV",
            kind="tv",
            flow="tv",
            services=[TV_REMOTE, ADB_CONNECT],
            adb="10.0.0.40:37000",
        )
    ]
    knocked = [
        Device(
            address="10.0.0.40",
            name="",
            kind="tv",
            flow="tv",
            services=[CAST, ADB_CLASSIC],
            adb="10.0.0.40:5555",
            model="Google TV",
            found_by=["probe"],
        ),
        Device(
            address="10.0.1.9",
            name="Den TV",
            kind="tv",
            flow="tv",
            services=[CAST],
            found_by=["probe"],
        ),
    ]
    rows = {d.address: d for d in merge(heard, knocked)}
    lounge = rows["10.0.0.40"]
    assert lounge.found_by == ["mdns", "probe"]
    assert (lounge.name, lounge.model, lounge.adb) == ("Lounge TV", "Google TV", "10.0.0.40:37000")
    assert set(lounge.services) == {TV_REMOTE, ADB_CONNECT, CAST, ADB_CLASSIC}
    assert rows["10.0.1.9"].to_public()["found_by"] == ["probe"]


# --- one look at a time, kept for a minute ------------------------------------


class Fakes:
    def __init__(
        self, *, mode: str = "host", own: list[str] | None = None, delay: float = 0
    ) -> None:
        self.knocks: list[list[str]] = []
        self.now = 1000.0
        self.delay = delay
        self.finder = FoundOnNetwork(
            clock=self.tick,
            listen=lambda: [
                Device(
                    address="10.4.4.4",
                    name="Hall tablet",
                    kind="tablet",
                    flow="tablet",
                    services=[ADB_CONNECT],
                )
            ],
            knock=self.knock,
            host_networks=lambda: own if own is not None else ["10.4.4.2/24"],
            shared_socket=lambda: None,
            network_mode=lambda: mode,
        )

    def tick(self) -> float:
        self.now += 0.001
        return self.now

    def knock(self, addresses, **kw):
        self.knocks.append(addresses)
        if self.delay:
            time.sleep(self.delay)
        return [
            Device(
                address="10.7.7.20",
                name="Garage TV",
                kind="tv",
                flow="tv",
                services=[CAST],
                found_by=["probe"],
            )
        ]


def test_it_listens_and_knocks_and_keeps_the_answer_for_a_minute() -> None:
    fakes = Fakes()
    first = fakes.finder.look(known=["10.7.7.20"], extra=[net("10.9.0.0/24")])
    assert first.subnets == ["10.4.4.0/24", "10.7.7.0/24", "10.9.0.0/24"]
    assert "10.4.4.2" not in fakes.knocks[0] and len(fakes.knocks[0]) == 253 + 254 + 254
    assert [(d.address, d.found_by) for d in first.devices] == [
        ("10.7.7.20", ["probe"]),
        ("10.4.4.4", ["mdns"]),
    ]

    fakes.now += 30
    assert fakes.finder.look(known=["10.7.7.20"]) is first and len(fakes.knocks) == 1
    fakes.now += 31
    fakes.finder.look(known=["10.7.7.20"])
    assert len(fakes.knocks) == 2
    fakes.finder.look(known=[], fresh=True)
    assert len(fakes.knocks) == 3


def test_scan_again_is_limited_to_a_few_a_minute() -> None:
    fakes = Fakes()
    for _ in range(found_module.FRESH_PER_MINUTE):
        fakes.finder.look(known=[], fresh=True)
    with pytest.raises(TooSoon):
        fakes.finder.look(known=[], fresh=True)


def test_two_askers_at_once_share_one_look() -> None:
    fakes = Fakes(delay=0.3)
    answers = []
    threads = [
        threading.Thread(target=lambda: answers.append(fakes.finder.look(known=[], fresh=True)))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(fakes.knocks) == 1 and answers[0] is answers[1]


def test_a_bridged_server_knocks_on_the_screens_networks_not_dockers() -> None:
    fakes = Fakes(mode="bridge", own=["172.17.0.2/16"])
    result = fakes.finder.look(known=["10.7.7.20"])
    assert result.subnets == ["10.7.7.0/24"]
    assert "looked for them directly on 10.7.7.0/24" in note(result)


def test_with_the_shared_socket_the_hosts_networks_come_from_the_announce_service(
    monkeypatch,
) -> None:
    monkeypatch.setattr(found_module.listening, "ask_scanner", lambda path: ([], ["10.4.4.2/24"]))
    fakes = Fakes(mode="bridge", own=["172.17.0.2/16"])
    fakes.finder._shared = lambda: "/run/scan.sock"
    result = fakes.finder.look(known=["10.7.7.20"])
    assert result.network_mode == "host" and result.subnets == ["10.4.4.0/24", "10.7.7.0/24"]


def test_the_note_says_where_it_looked() -> None:
    def found(mode, subnets, own=()):
        return Found(devices=[], subnets=subnets, network_mode=mode, at=0, own=list(own))

    assert "Announcements don't cross networks" in note(
        found("host", ["10.4.4.0/24", "10.7.7.0/24"], ["10.4.4.0/24"])
    )
    assert "10.4.4.0/24 and 10.7.7.0/24" in note(
        found("host", ["10.4.4.0/24", "10.7.7.0/24"], ["10.4.4.0/24"])
    )
    assert "Settings → Network & sign-in" in note(found("bridge", []))
    assert note(found("host", ["10.4.4.0/24"], ["10.4.4.0/24"])).startswith(
        "Looked directly on 10.4.4.0/24"
    )
    assert note(found("host", [])) == ""


def test_the_scan_socket_also_says_which_networks_the_host_is_on(tmp_path) -> None:
    path = str(tmp_path / "scan.sock")
    stop = threading.Event()
    server = threading.Thread(
        target=scan_module.serve_scans,
        args=(path, stop),
        kwargs={"scanner": lambda: [], "networks": lambda: ["10.4.4.2/24"]},
        daemon=True,
    )
    server.start()
    try:
        # The socket file appears a moment before the server answers on it: under
        # a loaded CI box the first ask was refused (CI ec40d74, 2026-11-04).
        answer = ([], [])
        for _ in range(200):
            if (tmp_path / "scan.sock").exists():
                answer = scan_module.ask_scanner(path, timeout=5)
                if answer != ([], []):
                    break
            time.sleep(0.01)
        assert answer == ([], ["10.4.4.2/24"])
    finally:
        stop.set()
        server.join(timeout=3)
