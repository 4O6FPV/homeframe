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
        assert state.take_wifi() == ("Home", "password1", False)
        # A name typed on the screen ("My network is not listed"): only the word true.
        assert _call(port, "/wifi", {"ssid": "Quiet", "psk": "", "hidden": True}, **token) == 200
        assert state.take_wifi() == ("Quiet", "", True)
        assert _call(port, "/wifi", {"ssid": "Quiet", "psk": "", "hidden": "yes"}, **token) == 200
        assert state.take_wifi() == ("Quiet", "", False)
        # The list of countries and the one picked: the same token.
        assert _call(port, "/countries") == 403
        assert _call(port, "/countries", Host="evil.example:80", **token) == 403
        assert _call(port, "/country", {"country": "US"}) == 403 and state.take_country() is None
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
    # The mini PC setup stick's words for it (#233).
    assert state.snapshot()["wifi_error"] == (
        "Could not connect to Home. Check the password, or move this screen closer to your router."
    )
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
    assert "function wifiStep(form) { $('wifiPick').hidden = form; $('wifiForm').hidden = !form; $('wifiCountry').hidden = true;" in page
    assert "const psk = keyboard('psk', TYPED, join, 'Connect', { shown: true, press: () => (typedName ? otherStep() : wifiStep(false)) });" in page
    assert "if (back) { const b = add('Back', back.press, 'wide');" in page
    # The address box's Back is a key too (#254: below the keys it ran off a 1280x800 screen).
    assert "{ id: 'backToLooking', shown: false, press:" in page and '<button type="button" class="quiet" id="backToLooking"' not in page
    assert "@media (min-height: 521px) { html, body { font-size: clamp(16px, min(2.2vw, 3vh), 26px); } }" in page
    # Small letters, capitals and every symbol a Wi-Fi password can hold.
    keys = page.split("const TYPED = [", 1)[1].split("];", 1)[0]
    typed = set(keys.replace("\\'", "'").replace("\\\\", "\\"))
    assert all(chr(c) in typed for c in range(0x20, 0x7F)), sorted(set(map(chr, range(0x20, 0x7F))) - typed)
    assert "@media (max-height: 520px)" in page
    assert "'Joining ' + s.wifi_joining" in page and "Turning Wi-Fi on…" in page
    code = page.split('<section id="code"', 1)[1].split("</section>", 1)[0]
    assert "<h1>Set up this screen</h1>" in code
    assert "Choose Adopt and type the code and the setup key." in code


# --- the Wi-Fi country, picked on the screen (#254) -----------------------------


def _regdb(path: Path, codes: list[str]) -> Path:
    """A regulatory.db with these countries: the header, one record each, the end."""
    body = b"RGDB" + (20).to_bytes(4, "big")
    for at, code in enumerate(codes):
        body += code.encode() + (40 + at).to_bytes(2, "big")
    path.write_bytes(body + b"\x00\x00\x00\x00" + b"\xff" * 64)
    return path


@pytest.fixture
def country_files(tmp_path, monkeypatch) -> Path:
    """tzdata's and wireless-regdb's files, small: a card without Imager's
    settings (Raspberry Pi OS's own time zone and language)."""
    (tmp_path / "iso3166.tab").write_text(
        "# code\tname\nAQ\tAntarctica\nAT\tAustria\nCI\tC\u00f4te d\u2019Ivoire\nDE\tGermany\n"
        "GB\tBritain (UK)\nSE\tSweden\nUS\tUnited States\nxx\tnot a code\nZZ\t\n"
    )
    (tmp_path / "zone.tab").write_text(
        "# codes\nDE\t+5230+01322\tEurope/Berlin\tmost of Germany\nGB\t+513030-0000731\tEurope/London\n"
        "US\t+404251-0740023\tAmerica/New_York\tEastern (most areas)\n"
    )
    _regdb(tmp_path / "regulatory.db", ["00", "AT", "CI", "DE", "GB", "SE", "US"])
    (tmp_path / "localtime").symlink_to("/usr/share/zoneinfo/Europe/London")
    (tmp_path / "locale").write_text("#  File generated by update-locale\nLANG=en_GB.UTF-8\n")
    for name, file in (("ISO3166", "iso3166.tab"), ("ZONE_TAB", "zone.tab"), ("REGDB", "regulatory.db"),
                       ("LOCALTIME", "localtime"), ("LOCALE_FILE", "locale")):
        monkeypatch.setattr(setup, name, tmp_path / file)
    return tmp_path


def test_the_countries_offered_are_the_ones_the_radio_has_rules_for(country_files: Path) -> None:
    """By name, under the letter a person looks for, no accents needed; a
    place with no Wi-Fi rules (Antarctica) is not in the list."""
    choices = setup.country_choices()
    assert choices["countries"] == [
        ["AT", "Austria", "A"], ["CI", "C\u00f4te d\u2019Ivoire", "C"], ["DE", "Germany", "G"],
        ["SE", "Sweden", "S"], ["GB", "United Kingdom", "U"], ["US", "United States", "U"],
    ]
    # Raspberry Pi OS's own defaults say nothing about where the screen is.
    assert choices["suggested"] == []
    # Without wireless-regdb's file: every country tzdata lists.
    (country_files / "regulatory.db").write_bytes(b"not it")
    assert [c[0] for c in setup.country_choices()["countries"]] == ["AQ", "AT", "CI", "DE", "SE", "GB", "US"]
    (country_files / "iso3166.tab").unlink()
    assert setup.country_choices() == {"countries": [], "suggested": []}


def test_the_time_zone_and_the_language_put_a_country_first(country_files: Path) -> None:
    def settings(zone: str, lang: str) -> list[str]:
        (country_files / "localtime").unlink()
        (country_files / "localtime").symlink_to(f"/usr/share/zoneinfo/{zone}")
        (country_files / "locale").write_text(f"LANG={lang}\n")
        return setup.country_choices()["suggested"]

    assert settings("Europe/Berlin", "en_GB.UTF-8") == ["DE"]  # the time zone set in Imager
    assert settings("Europe/Berlin", "sv_SE.UTF-8") == ["DE", "SE"]
    assert settings("Europe/Berlin", '"de_DE.UTF-8"') == ["DE"]
    assert settings("America/New_York", "en_US.UTF-8") == ["US"]
    assert settings("Etc/UTC", "de_AT.UTF-8") == ["AT"]
    # A person in Britain who set their time zone and a language: it counts.
    assert settings("Europe/London", "en_US.UTF-8") == ["GB"]
    # Installers' defaults, and settings that name no country offered.
    assert settings("Europe/London", "en_GB.UTF-8") == []
    assert settings("Etc/UTC", "en_US.UTF-8") == []
    assert settings("Etc/UTC", "C.UTF-8") == []
    assert settings("Antarctica/Troll", "eo") == []
    (country_files / "localtime").unlink()
    (country_files / "locale").unlink()
    assert setup.country_choices()["suggested"] == []


def test_the_page_gets_the_countries_and_hands_back_the_one_picked(country_files: Path) -> None:
    state = setup.SetupState()
    server = setup.serve(state)
    token = {"X-Setup-Token": state.token}
    try:
        reply = json.loads(urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{state.port}/countries", headers=token)).read())
        assert ["DE", "Germany", "G"] in reply["countries"] and reply["suggested"] == []
        for bad in ("de", "DEU", "ZZ", "XX", "", 5, None):
            assert _call(state.port, "/country", {"country": bad}, **token) == 400
        assert state.take_country() is None
        assert _call(state.port, "/country", {"country": "DE"}, **token) == 200
        assert state.take_country() == "DE" and state.take_country() is None
    finally:
        server.shutdown()


def test_a_country_request_is_what_root_reads(tmp_path) -> None:
    path = tmp_path / "run" / "wifi-request"
    ask_id = setup.request_country("US", path=path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text()) == {"country": "US", "id": ask_id} and len(ask_id) == 32
    look = setup.request_country(path=path)
    assert json.loads(path.read_text()) == {"country": "", "id": look} and look != ask_id
    assert setup.request_country("us", path=path) == "" and setup.request_country("USA", path=path) == ""


class _Root:
    """Root's side of the Wi-Fi country: answers the last request when told to."""

    def __init__(self, country: str = "", heard: str = "", ours: bool = False) -> None:
        self.country, self.heard, self.ours = country, heard, ours
        self.asked: list[str] = []
        self.ids: list[str] = []
        self.told: dict | None = None

    def ask(self, country: str) -> str:
        self.asked.append(country)
        self.ids.append(f"{len(self.ids):032x}")
        return self.ids[-1]

    def answer(self, known: bool = True) -> None:
        if self.asked[-1]:
            self.country, self.ours = self.asked[-1], True
        self.told = {"id": self.ids[-1], "known": known, "country": self.country, "ours": self.ours,
                     "heard": self.heard}


def _country_desk(root: _Root, now: dict, networks: list | None = None):
    state = setup.SetupState()
    desk = setup.WifiDesk(
        state, networks=lambda: [] if networks is None else networks, is_online=lambda: False,
        result=lambda: None, radio=lambda: True, joining=lambda: "", clock=lambda: now["t"],
        country=lambda: root.told, ask_country=root.ask,
        names=lambda: {"US": "United States", "DE": "Germany"},
        ask=lambda _s, _p: True,
    )
    return state, desk


def test_the_list_of_countries_is_offered_where_no_country_is_set_or_announced() -> None:
    root, now = _Root(), {"t": 100.0}
    state, desk = _country_desk(root, now)
    # What an earlier start was told is not this start's answer.
    root.told = {"id": "f" * 32, "known": True, "country": "", "ours": False, "heard": ""}
    desk.tick()
    assert root.asked == [""] and "wifi_country_ask" not in state.snapshot()
    desk.tick()
    assert root.asked == [""], "asked once, not every second"
    root.answer()
    desk.tick()
    assert state.snapshot()["wifi_country_ask"] is True and state.snapshot()["wifi_country_ours"] is False
    # Asked again after a while: the networks in range change.
    now["t"] += setup.COUNTRY_ASK_EVERY_S
    desk.tick()
    assert root.asked == ["", ""]
    root.heard = "DE"
    root.answer()
    desk.tick()
    assert state.snapshot()["wifi_country_ask"] is False, "a network announces one: set when it is joined"


def test_the_country_picked_goes_to_root_and_the_page_is_told_how_it_went() -> None:
    root, now = _Root(), {"t": 100.0}
    state, desk = _country_desk(root, now)
    desk.tick()
    root.answer()
    desk.tick()
    state.ask_country("US")
    desk.tick()
    assert root.asked == ["", "US"] and state.snapshot()["wifi_status"] == "Setting the Wi-Fi country…"
    desk.tick()
    assert root.asked == ["", "US"], "nothing else is asked while root has the choice"
    root.answer()
    desk.tick()
    told = state.snapshot()
    assert told["wifi_status"] == "Wi-Fi country set to United States." and told["wifi_error"] == ""
    assert told["wifi_country"] == "US" and told["wifi_country_name"] == "United States"
    assert told["wifi_country_ask"] is False and told["wifi_country_ours"] is True  # may be changed here
    # Root would not set it (one set in Imager, say).
    state.ask_country("DE")
    desk.tick()
    root.told = {"id": root.ids[-1], "known": True, "country": "GB", "ours": False, "heard": ""}
    desk.tick()
    told = state.snapshot()
    assert told["wifi_error"] == "The Wi-Fi country could not be set." and told["wifi_status"] == ""
    assert told["wifi_country"] == "GB" and told["wifi_country_ours"] is False and told["wifi_country_ask"] is False
    # A country set elsewhere: nothing more to ask.
    now["t"] += 10 * setup.COUNTRY_ASK_EVERY_S
    desk.tick()
    assert root.asked == ["", "US", "DE"]


def test_a_screen_that_cannot_know_its_country_offers_no_list() -> None:
    root, now = _Root(), {"t": 100.0}
    state, desk = _country_desk(root, now)
    desk.tick()
    root.answer(known=False)  # no iw
    desk.tick()
    assert state.snapshot()["wifi_country_ask"] is False and state.snapshot()["wifi_country_ours"] is False


def test_a_join_and_a_country_never_share_roots_one_request() -> None:
    """One file is the request: the second of two in a second would replace the first."""
    root, now = _Root(), {"t": 100.0}
    state, desk = _country_desk(root, now, [{"ssid": "Home", "secure": True, "signal": 70}])
    state.ask_wifi("Home", "password1")
    desk.tick()
    assert root.asked == [], "the join has the request this second"
    state.ask_wifi("Home", "password1")
    state.ask_country("US")
    desk.tick()
    assert root.asked == []
    desk.tick()
    assert root.asked == ["US"], "the country waits its turn, and is not lost"


def test_the_page_says_when_no_networks_are_found_and_when_there_is_no_wifi() -> None:
    """The setup stick's states (#233): an empty list is said after a while,
    and a screen with no Wi-Fi at all says to plug in a cable, where it looked
    for Homeframe for good."""
    now = {"t": 100.0}
    found: dict = {"now": []}
    state = setup.SetupState()
    desk = setup.WifiDesk(
        state, networks=lambda: found["now"], is_online=lambda: False, result=lambda: None,
        radio=lambda: True, joining=lambda: "", clock=lambda: now["t"],
        country=lambda: None, ask_country=lambda _c: "",
    )
    desk.tick()
    assert state.snapshot()["wifi_none"] is False and state.snapshot()["no_wifi"] is False
    now["t"] += setup.NO_NETWORKS_AFTER_S
    desk.tick()
    assert state.snapshot()["wifi_none"] is True
    found["now"] = [{"ssid": "Home", "secure": True, "signal": 60}]
    desk.tick()
    assert state.snapshot()["wifi_none"] is False
    # One look that found no Wi-Fi (nmcli timed out) is not a screen without it.
    found["now"] = None
    for _ in range(setup.NO_WIFI_LOOKS - 1):
        desk.tick()
    assert state.snapshot()["no_wifi"] is False and state.snapshot()["offline"] is False
    desk.tick()
    assert state.snapshot()["no_wifi"] is True
    found["now"] = []
    desk.tick()
    assert state.snapshot()["no_wifi"] is False and state.snapshot()["offline"] is True


def test_the_country_pages_need_no_keyboard_and_fit_a_small_touch_panel() -> None:
    page = (Path(setup.__file__).with_name("setup.html")).read_text()
    wifi = page.split('<section id="wifi"', 1)[1].split('<section id="searching"', 1)[0]
    assert 'id="wifiCountry" hidden' in wifi and 'id="countryOpen" hidden' in wifi
    # Offered only where root says none is set and none announced, or to change one picked here.
    assert "$('countryOpen').hidden = !(s.wifi_country_ask || s.wifi_country_ours);" in page
    assert "'Choose your Wi-Fi country'" in page
    # A letter, then twelve countries to a page: buttons only.
    assert "const COUNTRIES_A_PAGE = 12;" in page and "<input" not in page
    assert "post('/country', { country: country[0] })" in page
    assert "fetch('/countries'" in page
    # The setup stick's words (#233).
    assert "Wi-Fi passwords have at least 8 characters." in page
    assert "No Wi-Fi networks found yet." in page and "Plug in a network cable" in page


def test_a_screen_installed_for_a_server_with_no_network_lists_wifi_on_the_same_page(monkeypatch) -> None:
    """The one-line install (#254): no network at all, so the same Wi-Fi pages
    and the same desk as a screen from an image, beside the adoption."""
    import threading

    from hadash_agent.adopt import Adoption

    monkeypatch.setattr(setup, "online", lambda: False)
    state = setup.SetupState()
    state.port = 4711
    looked = threading.Event()
    joined = threading.Event()
    asked: list[tuple[str, str]] = []

    def networks() -> list[dict]:
        looked.set()
        return [{"ssid": "Home", "secure": True, "signal": 70}]

    def ask(ssid: str, psk: str) -> bool:
        asked.append((ssid, psk))
        joined.set()
        return True

    desk = setup.WifiDesk(
        state, networks=networks, ask=ask, result=lambda: None, is_online=joined.is_set,
        radio=lambda: True, joining=lambda: "", country=lambda: None, ask_country=lambda _c: "",
    )
    seen: list[dict] = []

    class Server:
        def __call__(self, url, body, timeout):
            if not joined.is_set():
                # No network: the list is on the page, and a network is picked on it.
                assert looked.wait(10)
                for _ in range(200):
                    if state.snapshot().get("offline"):
                        break
                    threading.Event().wait(0.02)
                seen.append(state.snapshot())
                state.ask_wifi("Home", "password1")
                assert joined.wait(10)
                return None
            if url.endswith("/start"):
                return {"pair_id": "p", "secret": "s", "code": "K7P-4QX", "expires_in": 600}
            return {"status": "paired", "token": "tok", "panel_id": "hall"}

    def adoption(url, **kw):
        return Adoption(url, post=Server(), advertiser=_NoAdvert(), sleep=lambda _s: None,
                        name="test", **kw)

    delivered = setup.adopt_configured(
        "http://192.0.2.10:8080/", state=state, show=lambda _url: True, notify=lambda _m: None,
        stop=lambda: False, adoption=adoption, wifi=desk,
    )
    assert delivered and delivered["device_token"] == "tok"
    assert seen[0]["offline"] is True and seen[0]["networks"][0]["ssid"] == "Home" and seen[0]["fixed"]
    assert asked == [("Home", "password1")]


def test_a_network_typed_by_name_is_asked_for_as_hidden(tmp_path) -> None:
    """ "My network is not listed" (#233): the desk hands root the name with
    `hidden`, and a failed join says the name may be wrong too."""
    path = tmp_path / "run" / "wifi-request"
    state = setup.SetupState()
    result: dict = {}
    desk = setup.WifiDesk(
        state,
        networks=lambda: [{"ssid": "Home", "secure": True, "signal": 70}],
        ask=lambda s, p, **more: setup.request_wifi(s, p, path=path, **more),
        result=lambda: result or None,
        is_online=lambda: False,
    )
    state.ask_wifi("Quiet Net", "password1", True)
    desk.tick()
    body = json.loads(path.read_text())
    assert body["ssid"] == "Quiet Net" and body["hidden"] is True
    assert state.snapshot()["wifi_status"].startswith("Connecting to Quiet Net")
    result.update(ssid="Quiet Net", ok=False)
    desk.tick()
    assert state.snapshot()["wifi_error"] == (
        "Could not connect to Quiet Net. Check the name and the password, "
        "or move this screen closer to your router."
    )
    # A listed network's request says nothing about it (an older helper reads the same file).
    state.ask_wifi("Home", "password1")
    desk.tick()
    assert "hidden" not in json.loads(path.read_text())


def test_the_wifi_page_types_a_name_marks_networks_and_keeps_its_buttons_on_screen() -> None:
    """#233: a hidden network by name, lock and signal marks, and a few
    networks to a page so what is under the list needs no scrolling."""
    page = (Path(setup.__file__).with_name("setup.html")).read_text()
    wifi = page.split('<section id="wifi"', 1)[1].split('<section id="searching"', 1)[0]
    assert 'id="netOther">My network is not listed</button>' in wifi
    assert 'id="wifiOther" hidden' in wifi and 'id="ssidKeys"' in wifi and "<input" not in page
    assert "What is your network called?" in wifi and "Type the name exactly, capital letters included." in wifi
    assert "const ssid = keyboard('ssid', TYPED, named, 'Next'," in page
    assert "{ ssid: network, psk: psk.value(), hidden: true }" in page
    assert "Leave this empty if the network has no password." in wifi
    assert "new TextEncoder().encode(typed).length > 32" in page
    # The marks, and words for them for a screen reader.
    assert "if (n.secure) b.appendChild(lock());" in page and "b.appendChild(bars(n.level));" in page
    assert "'Strong signal'" in page and "'needs a password'" in page
    # Four to a page on the 7-inch panel; More, the name and the country in one row under them.
    assert "const NETWORKS_A_PAGE = innerHeight <= 520 ? 4 : 5;" in page
    foot = wifi.split('<div class="row foot">', 1)[1].split("</div>", 1)[0]
    assert [part.split('"', 1)[0] for part in foot.split('id="')[1:]] == ["netMore", "netOther", "countryOpen"]
    # Drawn again only when what is shown changed (bars, not raw signal).
    assert "const now = JSON.stringify([netPage, rows]);" in page


def test_country_names_are_the_ones_people_look_for(tmp_path) -> None:
    """tzdata's short forms written out (#233), under the letter a person
    looks under; a code the map does not know keeps tzdata's name."""
    tab = tmp_path / "iso3166.tab"
    tab.write_text(
        "KR\tKorea (South)\nKP\tKorea (North)\nGB\tBritain (UK)\nVI\tVirgin Islands (US)\n"
        "LC\tSt Lucia\nTC\tTurks & Caicos Is\nCD\tCongo (Dem. Rep.)\nSE\tSweden\nQQ\tNew Place (East)\n"
    )
    names = setup.country_names(tab)
    assert names == {
        "KR": "South Korea", "KP": "North Korea", "GB": "United Kingdom", "VI": "U.S. Virgin Islands",
        "LC": "Saint Lucia", "TC": "Turks and Caicos Islands", "CD": "Congo (Democratic Republic)",
        "SE": "Sweden", "QQ": "New Place (East)",
    }
    assert setup._letter(names["KR"]) == "S" and setup._letter(names["LC"]) == "S"
    # A small map kept by hand: real codes, names that fit a button.
    for code, name in setup._COUNTRY_NAMES.items():
        assert setup.valid_country(code) and 0 < len(name) <= 40 and "&" not in name, code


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


def test_a_tapped_screen_key_does_not_keep_focus_and_enter_is_the_pages_own() -> None:
    page = (Path(setup.__file__).with_name("setup.html")).read_text()
    # A tap on a key must not leave focus on it (a physical Enter would press it again).
    assert "addEventListener('mousedown', (event) => event.preventDefault())" in page
    # A key that has focus anyway (Tab) gives it up before Enter is handled.
    assert "document.activeElement.closest('.keys')" in page
