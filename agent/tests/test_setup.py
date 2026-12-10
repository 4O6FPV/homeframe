"""A screen from a Homeframe image finds its server and is adopted (setup.py):
the only one found is used, several or none ask on the screen, the page needs
its token, and the server's key is pinned only when the server proves it was
told the setup key shown on the screen (the backend's vector, panels/setupkey)."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from hadash_agent import setup
from hadash_agent.config import AgentConfig

PEM = (
    "-----BEGIN PUBLIC KEY-----\n"
    + base64.b64encode(bytes.fromhex("302a300506032b6570032100") + bytes(range(32))).decode()
    + "\n-----END PUBLIC KEY-----\n"
)

AVAHI = (
    "+;eth0;IPv4;Homeframe on hub;_homeframe._tcp;local\n"
    "=;eth0;IPv4;Homeframe\\032on\\032hub;_homeframe._tcp;local;hub.local;192.0.2.7;8080;\"path=/healthz\"\n"
    "=;eth0;IPv6;Homeframe on hub;_homeframe._tcp;local;hub.local;fe80::1;8080;\"\"\n"
    "=;wlan0;IPv4;Homeframe on hub;_homeframe._tcp;local;hub.local;192.0.2.7;8080;\"\"\n"
)


VECTOR_PEM = (
    "-----BEGIN PUBLIC KEY-----\n"
    "MCowBQYDK2VwAyEAA6EHv/POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg=\n"
    "-----END PUBLIC KEY-----\n"
)
NONCE = "000102030405060708090a0b0c0d0e0f"


def test_the_setup_key_matches_the_backends_vector() -> None:
    derived = setup.derive("K7PQ4XM2", NONCE)
    assert setup.commitment(derived, "http://192.0.2.7:8080", "192.0.2.50") == "9072c36f5e057911034e1373e25712d7bdc51daf61ee78cbfc0508ad3e44bc81"
    assert setup.pin_tag(derived, VECTOR_PEM, "http://192.0.2.7:8080") == "2ef807ab1dd0f1ce51009fe87a96c2fde38191927761bc30f23b6889b183df8b"


def test_the_sealed_delivery_matches_the_backends_vector() -> None:
    derived = setup.derive("K7PQ4XM2", NONCE)
    sealed = {"iv": "00" * 16, "ct": "da41fbb7a840ee36ce5664a5be1d", "mac": "51544e6bd15affe41840619ca416ebbf9438038a7ffe1f9fde4bde6f834b50f7"}
    assert setup.unseal(derived, sealed) == {"token": "t"}
    assert setup.unseal(derived, {**sealed, "ct": "db" + sealed["ct"][2:]}) is None
    assert setup.unseal(setup.derive("00000000", NONCE), sealed) is None
    assert setup.unseal(derived, None) is None and setup.unseal(derived, {"iv": "zz"}) is None


def test_a_key_in_any_line_ending_is_pinned_in_roots_shape() -> None:
    assert setup.canonical_pem(PEM.replace("\n", "\r\n")) == PEM
    assert setup.canonical_pem("nope") is None


def test_a_setup_key_is_shown_but_never_offered() -> None:
    key = setup.SetupKey.new("http://192.0.2.7:8080", src="192.0.2.50")
    assert len(key.key) == 8 and set(key.key) <= set(setup.CROCKFORD)
    assert key.shown == f"{key.key[:4]}-{key.key[4:]}"
    offer = json.dumps(key.offer())
    assert key.key not in offer and key.nonce in offer and "192.0.2.50" in offer
    good = setup.pin_tag(key.derived, PEM, key.url)
    assert key.proves(PEM, good)
    assert not key.proves(VECTOR_PEM, good)  # the tag binds the key it came with
    assert not key.proves(PEM, "00" * 32)
    assert not key.proves(None, good) and not key.proves(PEM, None)
    assert not key.proves("not a key", good)
    # The tag binds the address too: one made for another address fails.
    assert not key.proves(PEM, setup.pin_tag(key.derived, PEM, "http://192.0.2.66:8080"))


def test_servers_are_read_with_their_names_once_each() -> None:
    assert setup.parse_servers(AVAHI) == [{"name": "Homeframe on hub", "url": "http://192.0.2.7:8080"}]


def test_loopback_and_link_local_adverts_are_ignored() -> None:
    adverts = "".join(
        f"=;eth0;IPv4;x;_homeframe._tcp;local;x.local;{ip};8080;\"\"\n"
        for ip in ("127.0.0.1", "169.254.3.4", "0.0.0.0", "224.0.0.1", "not-an-ip")
    )
    assert setup.parse_servers(adverts) == []


@pytest.mark.parametrize(
    ("typed", "url"),
    [
        ("homeframe.local", "http://homeframe.local"),
        ("192.0.2.20:8080", "http://192.0.2.20:8080"),
        ("https://hf.example.lan/", "https://hf.example.lan"),
        ("file:///etc/passwd", None),
        ("http://user:pw@host", None),
        ("javascript:alert(1)", None),
        ("host name", None),
        ("", None),
        ("host:99999", None),
    ],
)
def test_what_a_person_types_becomes_a_server_url(typed: str, url: str | None) -> None:
    assert setup.normalise(typed) == url


def _find(state, *, browses, healthy=lambda url: True, clock=None):
    shown = []
    found = iter(browses)
    times = iter(clock or [0] * 100)
    return setup.find_server(
        state,
        show=lambda url: shown.append(url) or True,
        notify=lambda _m: None,
        stop=lambda: False,
        browse=lambda: next(found),
        healthy=healthy,
        sleep=lambda _s: None,
        clock=lambda: next(times),
    ), shown


def test_the_only_server_found_is_used() -> None:
    state = setup.SetupState()
    server, shown = _find(state, browses=[[], [{"name": "hub", "url": "http://192.0.2.7:8080"}]])
    assert server == "http://192.0.2.7:8080"
    assert shown and shown[0].startswith("http://127.0.0.1:") and shown[0].endswith(state.token)
    assert setup.normalise("http://192.0.2.5/a b") is None
    assert state.snapshot()["server_name"] == "hub"


def test_the_page_goes_up_as_soon_as_the_browser_takes_it() -> None:
    """A browser that is not up yet (a Pi 3) is asked again every second
    between searches, not once a search."""
    state = setup.SetupState()
    tries: list[str] = []
    found = iter([[], [{"name": "hub", "url": "http://192.0.2.7:8080"}]])

    def show(url: str) -> bool:
        tries.append(url)
        return len(tries) >= 4

    server = setup.find_server(
        state, show=show, notify=lambda _m: None, stop=lambda: False, browse=lambda: next(found),
        healthy=lambda _u: True, sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.7:8080"
    assert len(tries) == 4, "three refusals within the first search's wait, then shown and left alone"


def test_a_kiosk_whose_labwc_dies_at_every_start_gets_cage_before_adoption(tmp_path, monkeypatch) -> None:
    """Not adopted yet, nothing else is watching: without a compositor there
    is no setup page, so the search itself switches the kiosk to cage (#189)."""
    from hadash_agent import compositor

    dropin = tmp_path / "20-hadash-kiosk-labwc.conf"
    dropin.write_text("ExecStart=... display/compositor-fallback ...")
    monkeypatch.setattr(compositor, "LABWC_DROPIN", dropin)
    real = compositor.Fallback
    monkeypatch.setattr(
        compositor, "Fallback",
        lambda state_dir: real(state_dir, dropin=dropin, labwc=tmp_path / "labwc", boot=lambda: "boot-1"),
    )

    class Kiosk:
        alive = False

        def is_alive(self) -> bool:
            return self.alive

        def crash_loop(self) -> str | None:
            return "kiosk-crashing:SIGSEGV"

    kiosk = Kiosk()
    watch = setup.kiosk_watch(kiosk, tmp_path)
    marker = tmp_path / "display" / "compositor-fallback"
    for _ in range(compositor.LOOKS - 1):
        watch()
    assert not marker.exists()
    watch()
    assert json.loads(marker.read_text())["compositor"] == "cage"

    # Called once a search, and never in the way of one.
    state = setup.SetupState()
    looks: list[int] = []
    found = iter([[], [], [{"name": "hub", "url": "http://192.0.2.7:8080"}]])
    server = setup.find_server(
        state, show=lambda _u: True, notify=lambda _m: None, stop=lambda: False, browse=lambda: next(found),
        healthy=lambda _u: True, sleep=lambda _s: None, clock=lambda: 0, watch=lambda: looks.append(1),
    )
    assert server == "http://192.0.2.7:8080" and len(looks) == 3

    def broken() -> None:
        raise RuntimeError("no systemd here")

    kiosk.crash_loop = broken  # type: ignore[method-assign]
    watch()  # said in the log, never raised


def test_several_servers_wait_for_the_person() -> None:
    state = setup.SetupState()
    two = [{"name": "a", "url": "http://192.0.2.1:8080"}, {"name": "b", "url": "http://192.0.2.2:8080"}]

    def browse_then_choose():
        if state.snapshot().get("stage") == "choose":
            state.choose("http://192.0.2.2:8080")
        return two

    shown = []
    server = setup.find_server(
        state, show=lambda u: shown.append(u) or True, notify=lambda _m: None,
        stop=lambda: False, browse=browse_then_choose, healthy=lambda u: True,
        sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.2:8080"


def test_a_server_found_alone_after_the_search_is_not_taken_without_asking() -> None:
    state = setup.SetupState()
    one = [{"name": "late", "url": "http://192.0.2.9:8080"}]
    calls = {"n": 0}

    def browse():
        calls["n"] += 1
        if calls["n"] == 3:
            state.choose("http://192.0.2.9:8080")
        return [] if calls["n"] == 1 else one

    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False,
        browse=browse, healthy=lambda u: True, sleep=lambda _s: None,
        clock=iter([0, 61, 62, 63, 64, 65]).__next__,
    )
    assert server == "http://192.0.2.9:8080"
    assert calls["n"] == 3  # the late single sighting waited for the choice


def test_a_server_that_does_not_answer_is_not_used() -> None:
    state = setup.SetupState()
    state.choose("http://192.0.2.5")

    def browse():
        assert "did not answer" in state.snapshot()["error"]
        state.choose("http://192.0.2.6:8080")
        return []

    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False,
        browse=browse, healthy=lambda url: url.endswith(":8080"),
        sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.6:8080"


def _call(port: int, path: str, body: dict | None = None, **headers: str) -> int:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=None if body is None else json.dumps(body).encode(),
        method="GET" if body is None else "POST",
        headers=headers,
    )
    try:
        return urllib.request.urlopen(request).status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_the_page_needs_its_token_and_a_loopback_host() -> None:
    state = setup.SetupState()
    state.update(stage="code", code="ACD-3FG", setup_key="K7PQ-4XM2")
    server = setup.serve(state)
    port = state.port
    assert port and setup.page_url(state) == f"http://127.0.0.1:{port}/#{state.token}"
    token = {"X-Setup-Token": state.token}
    try:
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        assert "Looking for Homeframe" in page and "Not this Homeframe" in page
        # The code and the setup key are not for any local process to read.
        assert _call(port, "/state") == 403
        reply = urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{port}/state", headers=token)).read()
        assert json.loads(reply)["setup_key"] == "K7PQ-4XM2"
        # DNS rebinding: a page elsewhere reaching us under its own name.
        assert _call(port, "/state", Host="evil.example:80", **token) == 403
        assert _call(port, "/", Host=f"evil.example:{port}") == 403
        assert _call(port, "/choose", {"url": "homeframe.local"}) == 403
        assert state.take_choice() is None
        assert _call(port, "/choose", {"url": "homeframe.local"}, **token) == 200
        assert state.take_choice() == "http://homeframe.local"
        assert _call(port, "/forget", {}) == 403 and not state.wants_forget()
        assert _call(port, "/forget", {}, **token) == 200 and state.take_forget()
        assert _call(port, "/wifi", {"ssid": "Home", "psk": "short"}, **token) == 400
        assert _call(port, "/wifi", {"ssid": "Home", "psk": "password1"}) == 403
        assert _call(port, "/wifi", {"ssid": "Home", "psk": "password1"}, **token) == 200
        assert state.take_wifi() == ("Home", "password1")
    finally:
        server.shutdown()


def test_the_page_listens_on_loopback_only() -> None:
    state = setup.SetupState()
    server = setup.serve(state)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.shutdown()


def test_the_chosen_server_and_the_pin_request_are_kept(tmp_path) -> None:
    setup.save_server(tmp_path, "http://192.0.2.7:8080")
    assert setup.load_server(tmp_path) == "http://192.0.2.7:8080"
    pin = tmp_path / "run" / "pin-request"
    assert setup.request_pin("http://192.0.2.7:8080", PEM, path=pin)
    assert json.loads(pin.read_text()) == {"server": "http://192.0.2.7:8080", "update_key": PEM}


def test_an_image_config_has_no_url(tmp_path) -> None:
    path = tmp_path / "agent.toml"
    path.write_text('panel_id = ""\n[server]\nurl = ""\ndevice_token = "CHANGE-ME"\npair = true\n')
    config = AgentConfig.load(path)
    assert config.server_url == "" and config.pairing


def test_a_config_without_a_url_must_pair(tmp_path) -> None:
    from hadash_agent.config import ConfigError

    path = tmp_path / "agent.toml"
    path.write_text('[server]\nurl = ""\ndevice_token = "t"\n')
    with pytest.raises(ConfigError):
        AgentConfig.load(path)


# --- adoption: only a server that saw the setup key is kept --------------------------


def _seal(derived: bytes, data: dict) -> dict:
    """What the backend's setupkey.seal does (its own test holds the vector)."""
    import hashlib
    import hmac
    import os

    iv = os.urandom(16)
    plain = json.dumps(data).encode()
    enc = hmac.new(derived, b"deliver-enc", hashlib.sha256).digest()
    mac = hmac.new(derived, b"deliver-mac", hashlib.sha256).digest()
    ct = bytes(a ^ b for a, b in zip(plain, setup._stream(enc, iv, len(plain)), strict=True))
    return {"iv": iv.hex(), "ct": ct.hex(), "mac": hmac.new(mac, iv + ct, hashlib.sha256).hexdigest()}


class FakeServer:
    """A Homeframe server, honest or not, behind adopt.Adoption's `post`."""

    def __init__(self, pem: str, *, knows_key: bool, tag_for: str | None = None,
                 no_tag: bool = False) -> None:
        self.pem = pem
        self.no_tag = no_tag
        self.knows_key = knows_key  # the admin typed the setup key into it
        self.tag_for = tag_for  # a relay: a tag made for another server's key
        self.offers: list[dict] = []
        self.cancelled = 0
        self.shown_keys: list[str] = []

    def post(self, url: str, body: dict, _timeout: float) -> dict | None:
        if url.endswith("/api/pair/start"):
            self.offers.append(body.get("setup") or {})
            return {"pair_id": "p", "secret": "s", "code": "ACD-3FG", "expires_in": 600,
                    "server_name": "hub"}
        if url.endswith("/api/pair/cancel"):
            self.cancelled += 1
            return {"ok": True}
        # /api/pair/wait: adopted at once (by the admin, or by itself).
        answer = {"status": "paired", "token": "device-token", "panel_id": "wall",
                  "update_key": self.pem, "discovery_secret": "d"}
        if self.knows_key:
            typed = self.shown_keys[-1].replace("-", "")
            offer = self.offers[-1]
            derived = setup.derive(typed, offer["nonce"])
            assert setup.commitment(derived, offer["url"], offer["src"]) == offer["commit"]
            answer["pin_tag"] = setup.pin_tag(derived, self.tag_for or self.pem, offer["url"])
            answer["sealed"] = _seal(derived, {"token": answer.pop("token"),
                                               "discovery_secret": answer.pop("discovery_secret")})
        elif self.no_tag:
            pass
        else:
            # It never saw the screen: the best it can do is a guess.
            answer["pin_tag"] = "ab" * 32
        return answer


@pytest.fixture(autouse=True)
def _route_stays_here(monkeypatch):
    """The screen's own address on the route: no probe off this machine in tests."""
    monkeypatch.setattr(setup, "route_source", lambda _url: "192.0.2.50")


def _adopt(tmp_path, server: FakeServer, *, finds: list[str | None], forget: bool = False,
           hint=None):
    from hadash_agent.adopt import Adoption

    state = setup.SetupState()
    found = iter(finds)
    pins: list[tuple[str, str]] = []
    rejected_seen: list[set] = []

    def find(state, *, rejected, **_kw):
        rejected_seen.append(set(rejected))
        return next(found)

    def adoption(url, **kw):
        page = kw["code_page"]

        def code_page(started):
            out = page(started)
            server.shown_keys.append(state.snapshot()["setup_key"])
            if forget:
                state.forget()
            return out

        kw["code_page"] = code_page
        return Adoption(url, post=server.post, advertiser=_NoAdvert(), sleep=lambda _s: None,
                        name="test", **kw)

    delivered = setup.adopt_from_image(
        tmp_path, show=lambda _u: True, notify=lambda _m: None, stop=lambda: False,
        adoption=adoption, state=state, find=find, pin=lambda s, k: pins.append((s, k)) or True,
        hint_file=hint, healthy_check=lambda _u: True,
    )
    return delivered, pins, state, rejected_seen


class _NoAdvert:
    def start(self, *_a) -> None: ...
    def stop(self) -> None: ...


def test_the_server_told_the_setup_key_is_pinned(tmp_path) -> None:
    server = FakeServer(PEM, knows_key=True)
    delivered, pins, _, _ = _adopt(tmp_path, server, finds=["http://192.0.2.7:8080"])
    assert delivered and delivered["device_token"] == "device-token"
    assert delivered["discovery_secret"] == "d"
    assert "pin_tag" not in delivered and "update_key" not in delivered and "sealed" not in delivered
    assert pins == [("http://192.0.2.7:8080", PEM)]
    assert delivered["pinned_key"] == PEM  # kept, to ask root again if the request is lost
    # The key was shown on the screen and never sent.
    shown = server.shown_keys[-1].replace("-", "")
    assert shown not in json.dumps(server.offers)


def test_a_rogue_server_answering_mdns_cannot_get_pinned(tmp_path) -> None:
    """A rogue that adopts the screen itself never saw the setup key: the screen
    keeps none of it (no token, no pin), forgets it and does not pick it again."""
    rogue = FakeServer(PEM, knows_key=False)
    delivered, pins, state, rejected = _adopt(
        tmp_path, rogue, finds=["http://192.0.2.66:8080", None]
    )
    assert delivered is None and pins == []
    assert not (tmp_path / "paired.json").exists()
    assert setup.load_server(tmp_path) is None
    assert rejected[-1] == {"http://192.0.2.66:8080"}
    assert "could not prove" in state.snapshot()["error"]


def test_a_relay_with_the_real_servers_tag_cannot_pin_its_own_key(tmp_path) -> None:
    """In the middle, passing on the real server's tag (made for the real key)
    with its own key: the tag binds the key, so it fails."""
    relay = FakeServer(VECTOR_PEM, knows_key=True, tag_for=PEM)
    delivered, pins, _, _ = _adopt(tmp_path, relay, finds=["http://192.0.2.66:8080", None])
    assert delivered is None and pins == []


def test_a_server_that_sends_no_tag_is_not_kept(tmp_path) -> None:
    """A relay that strips the setup offer, or a rogue that leaves the tag out:
    a screen from an image keeps nothing without a tag (no downgrade)."""
    for server in (FakeServer(PEM, knows_key=False, no_tag=True),):
        delivered, pins, _, _ = _adopt(tmp_path, server, finds=["http://192.0.2.66:8080", None])
        assert delivered is None and pins == []


def test_a_server_saying_waiting_forever_does_not_keep_the_setup_key(tmp_path) -> None:
    """The screen gives each code and its setup key up after ten minutes, so a
    rogue cannot stall to guess the key from the commitment."""
    from hadash_agent import adopt

    now = {"t": 0.0}
    starts: list[dict] = []

    def post(url, body, _t):
        if url.endswith("/start"):
            starts.append(body)
            return {"pair_id": "p", "secret": "s", "code": "ACD-3FG", "expires_in": 86400}
        now["t"] += 120
        return {"status": "waiting"}

    a = adopt.Adoption("http://192.0.2.66:8080", show=lambda _u: True, notify=lambda _m: None,
                       post=post, advertiser=_NoAdvert(), sleep=lambda _s: None, name="t",
                       start_body=lambda: setup.SetupKey.new("http://192.0.2.66:8080", src="").offer(),
                       clock=lambda: now["t"])
    a.run(stop=lambda: len(starts) >= 3)
    assert len(starts) == 3
    assert len({b["setup"]["nonce"] for b in starts}) == 3
    assert now["t"] <= 3 * (adopt.CODE_LIFE_MAX_S + 120)


def test_each_code_gets_a_new_setup_key(tmp_path) -> None:
    rogue = FakeServer(PEM, knows_key=False)
    _adopt(tmp_path, rogue, finds=["http://192.0.2.66:8080", "http://192.0.2.66:8080", None])
    nonces = [offer["nonce"] for offer in rogue.offers]
    assert len(nonces) == 2 and len(set(nonces)) == 2
    assert len(set(rogue.shown_keys)) == 2


def test_not_this_homeframe_gives_the_code_up_and_forgets_the_server(tmp_path) -> None:
    server = FakeServer(PEM, knows_key=True)
    delivered, pins, state, rejected = _adopt(
        tmp_path, server, finds=["http://192.0.2.8:8080", None], forget=True
    )
    assert delivered is None and pins == [] and server.cancelled == 1
    assert setup.load_server(tmp_path) is None
    assert rejected[-1] == {"http://192.0.2.8:8080"}
    assert state.snapshot()["stage"] == "choose"


def test_a_rejected_server_is_not_picked_again_when_found_alone() -> None:
    state = setup.SetupState()
    rogue = {"name": "rogue", "url": "http://192.0.2.66:8080"}
    calls = {"n": 0}

    def browse():
        calls["n"] += 1
        if calls["n"] == 2:
            state.choose("http://192.0.2.7:8080")
        return [rogue]

    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False,
        browse=browse, healthy=lambda u: True, sleep=lambda _s: None, clock=lambda: 0,
        rejected={"http://192.0.2.66:8080"},
    )
    assert server == "http://192.0.2.7:8080"
    assert state.snapshot()["servers"] == []


# --- Wi-Fi -------------------------------------------------------------------------------


def test_networks_are_read_strongest_first_once_each() -> None:
    out = (
        "Home:WPA2:40\n"
        "Home:WPA2:70\n"
        "Cafe\\:Bar:--:55\n"
        ":WPA2:90\n"
        "Old:WEP:80\n"
        "Work:WPA2 802.1X:85\n"
        "Next:WPA3:30\n"
    )
    assert setup.parse_networks(out) == [
        {"ssid": "Home", "secure": True, "signal": 70},
        {"ssid": "Cafe:Bar", "secure": False, "signal": 55},
        {"ssid": "Next", "secure": True, "signal": 30},
    ]


@pytest.mark.parametrize(
    ("ssid", "psk", "ok"),
    [
        ("Home", "password1", True),
        ("Home", "", True),
        ("Home", "a" * 64, True),
        ("Home", "g" * 64, False),
        ("Home", "short", False),
        ("Home", "tab\there1", False),
        ("x" * 33, "password1", False),
        ("Ünïcødé", "password1", True),
        ("Home\n", "password1", False),
        ("", "password1", False),
    ],
)
def test_wifi_names_and_passwords_are_checked(ssid, psk, ok) -> None:
    assert (setup.valid_ssid(ssid) and setup.valid_psk(psk)) is ok


def test_online_means_a_default_route(tmp_path) -> None:
    route = tmp_path / "route"
    route.write_text("Iface\tDestination\tGateway\neth0\t0002A8C0\t00000000\n")
    assert not setup.online(str(route))
    route.write_text("Iface\tDestination\tGateway\nwlan0\t00000000\t0102A8C0\n")
    assert setup.online(str(route))


def test_the_wifi_desk_asks_root_and_reports_back(tmp_path) -> None:
    state = setup.SetupState()
    asked: list[tuple[str, str]] = []
    result: dict = {}
    is_online = {"now": False}
    desk = setup.WifiDesk(
        state,
        networks=lambda: [{"ssid": "Home", "secure": True, "signal": 70}],
        ask=lambda s, p: asked.append((s, p)) or True,
        result=lambda: result or None,
        is_online=lambda: is_online["now"],
    )
    desk.tick()
    assert state.snapshot()["offline"] is True and state.snapshot()["networks"][0]["ssid"] == "Home"
    state.ask_wifi("Home", "password1")
    desk.tick()
    assert asked == [("Home", "password1")]
    assert "Connecting" in state.snapshot()["wifi_status"]
    assert "password1" not in json.dumps(state.snapshot())
    result.update(ssid="Home", ok=False)
    desk.tick()
    assert "Could not join" in state.snapshot()["wifi_error"]
    is_online["now"] = True
    desk.tick()
    assert state.snapshot()["offline"] is False


def test_wifi_that_is_switched_off_is_turned_on_by_root() -> None:
    """A card written without Imager's settings: the radio is off (no country
    set), so nothing is listed. Root is asked to turn it on, and asked again
    only after a while."""
    state = setup.SetupState()
    radio = {"on": False}
    asks: list[float] = []
    now = {"t": 100.0}
    found: list[dict] = []
    desk = setup.WifiDesk(
        state, networks=lambda: list(found), is_online=lambda: False, result=lambda: None,
        radio=lambda: radio["on"], radio_on=lambda: asks.append(now["t"]) or True,
        joining=lambda: "", clock=lambda: now["t"],
    )
    desk.tick()
    desk.tick()
    assert asks == [100.0] and state.snapshot()["wifi_off"] is True
    now["t"] += setup.RADIO_ASK_EVERY_S
    desk.tick()
    assert asks == [100.0, 120.0]
    radio["on"] = True
    found.append({"ssid": "Home", "secure": True, "signal": 60})
    now["t"] += 60
    desk.tick()
    assert len(asks) == 2 and state.snapshot()["wifi_off"] is False
    # No Wi-Fi at all (a wired PC): nothing to turn on.
    none = setup.WifiDesk(
        setup.SetupState(), networks=lambda: None, is_online=lambda: False, result=lambda: None,
        radio=lambda: False, radio_on=lambda: asks.append(-1) or True, joining=lambda: "",
    )
    none.tick()
    assert -1 not in asks


def test_a_radio_request_is_what_root_reads(tmp_path) -> None:
    path = tmp_path / "run" / "wifi-request"
    assert setup.request_radio(path=path)
    assert path.stat().st_mode & 0o777 == 0o600
    body = json.loads(path.read_text())
    assert body["radio"] == "on" and "ssid" not in body


def test_the_radio_and_the_network_being_joined_are_read_from_nmcli() -> None:
    class Ran:
        def __init__(self, out: str) -> None:
            self.stdout = out

    assert setup.wifi_radio(run=lambda *a, **k: Ran("enabled\n")) is True
    assert setup.wifi_radio(run=lambda *a, **k: Ran("disabled\n")) is False
    assert setup.wifi_radio(run=lambda *a, **k: Ran("")) is None
    devices = "ethernet:unavailable:\nwifi:connecting (getting IP configuration):netplan-wlan0-Home\\: 2.4\nloopback:connected (externally):lo\n"
    assert setup.wifi_joining(run=lambda *a, **k: Ran(devices)) == "Home: 2.4"
    assert setup.wifi_joining(run=lambda *a, **k: Ran("wifi:disconnected:\n")) == ""
    assert setup.wifi_joining(run=lambda *a, **k: Ran("wifi:connected:Home\n")) == ""

    def missing(*_a, **_k):
        raise FileNotFoundError("nmcli")

    assert setup.wifi_radio(run=missing) is None and setup.wifi_joining(run=missing) == ""


def test_the_wifi_desk_says_which_network_is_being_joined() -> None:
    """Wi-Fi given in Raspberry Pi Imager is still coming up when the screen
    first asks: the page says "Joining <name>" instead of asking for one."""
    state = setup.SetupState()
    desk = setup.WifiDesk(
        state, networks=lambda: [{"ssid": "Home", "secure": True, "signal": 40}],
        is_online=lambda: False, result=lambda: None, joining=lambda: "Home",
    )
    desk.tick()
    assert state.snapshot()["wifi_joining"] == "Home" and state.snapshot()["wifi_off"] is False


def test_the_setup_page_fits_a_small_touch_panel() -> None:
    """The 7-inch 800x480 touchscreen has no keyboard: the password is typed on
    the page's own keys, with the list of networks out of the way."""
    page = (Path(setup.__file__).with_name("setup.html")).read_text()
    wifi = page.split('<section id="wifi"', 1)[1].split('<section id="searching"', 1)[0]
    assert 'id="wifiPick"' in wifi and 'id="wifiForm" hidden' in wifi and 'id="pskKeys"' in wifi
    # One step at a time, and Back and Connect are keys beside the letters.
    assert "function wifiStep(form) { $('wifiPick').hidden = form; $('wifiForm').hidden = !form;" in page
    assert "], join, 'Connect', { shown: true, press: () => wifiStep(false) });" in page
    assert "if (back) { const b = add('Back', back.press, 'wide');" in page
    # The address box's Back is a key too (#254: below the keys it ran off a 1280x800 screen).
    assert "{ id: 'backToLooking', shown: false, press:" in page and '<button type="button" class="quiet" id="backToLooking"' not in page
    assert "@media (min-height: 521px) { html, body { font-size: clamp(16px, min(2.2vw, 3vh), 26px); } }" in page
    # Small letters, capitals and every symbol a Wi-Fi password can hold.
    keys = page.split("const psk = keyboard('psk', [", 1)[1].split("], join", 1)[0]
    typed = set(keys.replace("\\'", "'").replace("\\\\", "\\"))
    assert all(chr(c) in typed for c in range(0x20, 0x7F)), sorted(set(map(chr, range(0x20, 0x7F))) - typed)
    assert "@media (max-height: 520px)" in page
    assert "'Joining ' + s.wifi_joining" in page and "Turning Wi-Fi on…" in page
    code = page.split('<section id="code"', 1)[1].split("</section>", 1)[0]
    assert "<h1>Set up this screen</h1>" in code
    assert "Choose Adopt and type the code and the setup key." in code


def test_a_wifi_request_is_private(tmp_path) -> None:
    path = tmp_path / "run" / "wifi-request"
    assert setup.request_wifi("Home", "password1", path=path)
    assert path.stat().st_mode & 0o777 == 0o600
    body = json.loads(path.read_text())
    assert body["ssid"] == "Home" and body["psk"] == "password1" and len(body["id"]) == 32
    assert not setup.request_wifi("Home", "short", path=path)


def test_a_server_cannot_switch_the_codes_life_off() -> None:
    """NaN or a negative life from a server is ten minutes."""
    from hadash_agent import adopt

    for life in (float("nan"), float("inf"), -5, "nan"):
        now = {"t": 0.0}
        starts: list[dict] = []

        def post(url, body, _t, life=life, now=now, starts=starts):
            if url.endswith("/start"):
                starts.append(body)
                return {"pair_id": "p", "secret": "s", "code": "ACD-3FG", "expires_in": life}
            now["t"] += 300
            return {"status": "waiting"}

        a = adopt.Adoption("http://192.0.2.66:8080", show=lambda _u: True, notify=lambda _m: None,
                           post=post, advertiser=_NoAdvert(), sleep=lambda _s: None, name="t",
                           clock=lambda now=now: now["t"])
        a.run(stop=lambda starts=starts: len(starts) >= 2)
        assert now["t"] <= adopt.CODE_LIFE_MAX_S + 300, life


def test_a_setup_key_too_old_proves_nothing(monkeypatch) -> None:
    key = setup.SetupKey.new("http://192.0.2.7:8080", src="")
    tag = setup.pin_tag(key.derived, PEM, key.url)
    assert key.proves(PEM, tag)
    monkeypatch.setattr(setup.time, "monotonic", lambda: key.created + setup.SETUP_KEY_LIFE_S + 1)
    assert not key.proves(PEM, tag)


def test_a_server_answer_that_is_not_an_object_is_no_answer(monkeypatch) -> None:
    import io

    from hadash_agent import adopt

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    for body in (b"[1, 2]", b'{"expires_in": NaN}', b"5"):
        monkeypatch.setattr(adopt.urllib.request, "urlopen", lambda *_a, body=body, **_k: Reply(body))
        assert adopt._post("http://192.0.2.7:8080/api/pair/start", {}, 1) is None


def test_a_server_named_at_install_is_tried_first_and_still_needs_the_setup_key(tmp_path) -> None:
    hint = tmp_path / "server-hint.json"
    hint.write_text(json.dumps({"url": "http://192.0.2.9:8080"}))
    rogue = FakeServer(PEM, knows_key=False)
    delivered, pins, _, rejected = _adopt(tmp_path, rogue, finds=[None], hint=hint)
    assert delivered is None and pins == []
    assert rejected == [{"http://192.0.2.9:8080"}]  # tried, refused, then the search
    honest = FakeServer(PEM, knows_key=True)
    delivered, pins, _, _ = _adopt(tmp_path, honest, finds=[], hint=hint)
    assert pins == [("http://192.0.2.9:8080", PEM)]


def test_the_real_route_source_on_loopback(monkeypatch) -> None:
    monkeypatch.undo()
    assert setup.route_source("http://127.0.0.1:8080") == "127.0.0.1"


# --- found across networks: relayed, by name, and the page's states ------------------


def test_a_relayed_server_is_found_and_still_only_a_candidate(tmp_path) -> None:
    """The one server heard, through a screen on this network: used like one
    heard directly, and kept only with the setup key (the rogue test above is
    the other half: a relayed rogue is the same rogue)."""
    relayed = (
        '=;wlan0;IPv4;Homeframe\\032via\\032kitchen;_homeframe._tcp;local;kitchen.local;198.51.100.7;8080;'
        '"relay=1" "url=http://192.0.2.7:8080" "name=Homeframe"\n'
    )
    state = setup.SetupState()
    asked: list[str] = []
    server, _shown = _find(
        state, browses=[setup.parse_servers(relayed)],
        healthy=lambda url: asked.append(url) or True,
    )
    assert server == "http://192.0.2.7:8080"
    assert asked == ["http://192.0.2.7:8080"], "the health check is the server's, never the relay's"


def test_a_relayed_server_that_does_not_answer_is_not_offered() -> None:
    state = setup.SetupState()
    relayed = [{"name": "Homeframe", "url": "http://192.0.2.7:8080", "relay": True}]

    def browse():
        if state.snapshot()["searches"] >= 1:
            state.choose("http://192.0.2.8:8080")
        return relayed

    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False, browse=browse,
        healthy=lambda url: url.endswith(".8:8080"), sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.8:8080"
    assert state.snapshot()["servers"] == []


def test_one_server_seen_directly_relayed_and_by_name_is_taken_without_asking() -> None:
    state = setup.SetupState()
    table = {"homeframe.lan": "192.0.2.7"}
    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False,
        browse=lambda: [
            {"name": "Homeframe", "url": "http://homeframe.lan:8080", "relay": True},
            {"name": "Homeframe on hub", "url": "http://192.0.2.7:8080"},
        ],
        named=lambda: [{"name": "homeframe.lan", "url": "http://homeframe.lan:8080", "named": True}],
        resolve=table.get, healthy=lambda u: True, sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.7:8080"
    assert state.snapshot()["stage"] == "searching", "one server: nobody was asked to choose"


def test_a_server_found_only_by_name_is_used() -> None:
    state = setup.SetupState()
    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False, browse=list,
        named=lambda: [{"name": "homeframe.lan", "url": "http://homeframe.lan:8080", "named": True}],
        healthy=lambda u: True, sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://homeframe.lan:8080"
    assert state.snapshot()["server_name"] == "homeframe.lan"


def test_a_resolver_in_trouble_does_not_stop_the_search() -> None:
    def named():
        raise OSError("no resolver")

    state = setup.SetupState()
    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False,
        browse=lambda: [{"name": "hub", "url": "http://192.0.2.7:8080"}], named=named,
        healthy=lambda u: True, sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.7:8080"


def test_a_rejected_server_does_not_come_back_under_its_other_name() -> None:
    state = setup.SetupState()
    table = {"homeframe.lan": "192.0.2.7"}
    calls = {"n": 0}

    def browse():
        calls["n"] += 1
        if calls["n"] == 2:
            state.choose("http://192.0.2.9:8080")
        return [{"name": "hub", "url": "http://192.0.2.7:8080"},
                {"name": "Homeframe", "url": "http://homeframe.lan:8080", "relay": True}]

    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False, browse=browse,
        resolve=table.get, healthy=lambda u: True, sleep=lambda _s: None, clock=lambda: 0,
        rejected={"http://192.0.2.7:8080"},
    )
    assert server == "http://192.0.2.9:8080"
    assert calls["n"] == 2 and state.snapshot()["servers"] == []


def test_the_page_is_told_how_the_search_goes_and_a_typed_address_wins_at_once() -> None:
    """The page's states: searching with nothing found yet (the page says so
    after `nothing_after_s`, once a search has finished), and an address typed
    behind "Type the address instead" while the stage is still searching."""
    state = setup.SetupState()
    first = state.snapshot()
    assert first["stage"] == "searching" and first["searches"] == 0
    assert first["nothing_after_s"] == setup.NOTHING_YET_S == 10
    seen: list[dict] = []

    def browse():
        seen.append(state.snapshot())
        if len(seen) == 3:
            state.choose("http://192.0.2.20:8080")  # typed while it was still looking
        return []

    server = setup.find_server(
        state, show=lambda u: True, notify=lambda _m: None, stop=lambda: False, browse=browse,
        healthy=lambda u: True, sleep=lambda _s: None, clock=lambda: 0,
    )
    assert server == "http://192.0.2.20:8080"
    assert [s["searches"] for s in seen] == [0, 1, 2]
    assert all(s["stage"] == "searching" for s in seen), "the address box does not need the minute"


def test_typing_does_not_stop_the_search_from_winning() -> None:
    """"Type the address instead" is the page's own view: the stage stays
    `searching`, so the one server found is still taken by itself."""
    state = setup.SetupState()
    server, _shown = _find(state, browses=[[], [], [{"name": "hub", "url": "http://192.0.2.7:8080"}]])
    assert server == "http://192.0.2.7:8080"


def test_the_setup_page_offers_the_address_from_the_first_moment() -> None:
    page = (Path(setup.__file__).with_name("setup.html")).read_text()
    searching = page.split('<section id="searching"', 1)[1].split("</section>", 1)[0]
    assert 'id="typeIt"' in searching and "Type the address instead" in searching
    assert 'class="progress"' in searching and "this can take a few seconds" in searching
    assert "Nothing found yet. If your Homeframe is on another part of your network, type its address" in page
    assert "192.0.2.20:8080" in page
    assert "prefers-reduced-motion" in page
    # Nothing is loaded from anywhere: the page is the agent's own, whole.
    assert "src=" not in page and "@import" not in page and "url(" not in page


# --- a screen installed for one server: its own page, never a blank one (#252) ---


class _Down:
    """Answers nothing `down` times, then gives a code and pairs."""

    refused = False

    def __init__(self, down: int) -> None:
        self.down = down
        self.states: list[dict] = []
        self.state: setup.SetupState | None = None

    def __call__(self, url, body, timeout):
        if self.state is not None:
            self.states.append(self.state.snapshot())
        if self.down > 0:
            self.down -= 1
            return None
        if url.endswith("/start"):
            return {"pair_id": "p", "secret": "s", "code": "K7P-4QX", "expires_in": 600}
        return {"status": "paired", "token": "tok", "panel_id": "hall"}


def test_a_screen_installed_for_a_server_says_when_it_cannot_reach_it(monkeypatch) -> None:
    from hadash_agent.adopt import Adoption

    monkeypatch.setattr(setup, "online", lambda: False)
    state = setup.SetupState()
    state.port = 4711
    server = _Down(2)
    server.state = state
    shown: list[tuple[str, str]] = []

    def adoption(url, **kw):
        return Adoption(url, post=server, advertiser=_NoAdvert(), sleep=lambda _s: None,
                        name="test", **kw)

    delivered = setup.adopt_configured(
        "http://192.0.2.10:8080/",
        state=state,
        show=lambda url: shown.append((url, state.snapshot()["stage"])) or True,
        notify=lambda _m: None,
        stop=lambda: False,
        adoption=adoption,
    )
    assert delivered and delivered["device_token"] == "tok"
    # The page went up before the first call, saying where it is connecting.
    assert shown[0] == (setup.page_url(state), "connecting")
    first, second, third, fourth = server.states[:4]
    assert first["stage"] == "connecting" and first["server"] == "192.0.2.10:8080" and first["fixed"]
    assert second["stage"] == "unreachable" and second["no_network"] is True
    assert third["stage"] == "unreachable" and not third.get("code")
    # The code, on the same page: no setup key, nothing else to choose.
    assert fourth["stage"] == "code" and fourth["code"] == "K7P-4QX"
    assert fourth["setup_key"] == "" and fourth["server_name"] == "192.0.2.10:8080"
    assert all(url == setup.page_url(state) for url, _stage in shown)


def test_the_page_is_told_what_the_server_did() -> None:
    state = setup.SetupState()
    state.update(stage="code", code="K7P-4QX", setup_key="ABCD-EFGH")
    tell = setup.page_teller(state, "http://192.0.2.10:8080", is_online=lambda: True)
    tell("unreachable", True)
    lost = state.snapshot()
    assert lost["stage"] == "code" and lost["code"] == "K7P-4QX" and lost["unreachable"] is True
    tell("ok", True)
    assert state.snapshot()["unreachable"] is False
    tell("refused", False)
    gone = state.snapshot()
    assert gone["stage"] == "refused" and gone["code"] == "" and gone["setup_key"] == ""
    assert gone["no_network"] is False


def test_the_page_says_something_before_the_agent_does_and_is_dark_from_the_first_byte() -> None:
    page = (Path(setup.__file__).with_name("setup.html")).read_text()
    assert '<html lang="en" style="background:#0b0e13">' in page
    waiting = page[page.index('<section id="waiting">'):]
    assert "hidden" not in waiting[: waiting.index(">") + 1]
    assert "Starting…" in waiting[: waiting.index("</section>")]
    assert "Can't reach Homeframe" in page and "Check this screen's network." in page
    # Nothing from anywhere else: no network is needed to draw it.
    assert "https://" not in page and "@import" not in page and "url(" not in page
