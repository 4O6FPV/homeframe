"""The root helper pins the server by its key, not its address, and installs
test builds only from the test channel (systemd/hadash-helper: `reach`,
`locate`, `_test_refusal`).

A screen pinned the address its server had when it was set up. A new DHCP
lease used to stop its updates until it was reinstalled. Now the address is
only where the server was last seen: before a download the helper asks it to
sign a fresh nonce with the pinned key, and when it cannot, the helper looks
for the server (the agent's address, the mDNS name, a browse) and follows it
only to an address that proves the key. A rogue that answers mDNS, or now
holds the old address, cannot sign.

Run for real in a throwaway tree, like test_root_helper.py, with a fetch that
plays several servers on several addresses.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.test_root_helper import REQUEST_ID, House, _openssl, _tarball

OLD, NEW, ROGUE = "192.0.2.10:8080", "192.0.2.20:8080", "192.0.2.66:8080"

_FETCH = '''#!{python}
import json, os, re, subprocess, sys, tempfile
from urllib.parse import parse_qs, urlsplit
url = sys.argv[-1]
with open({log!r}, "a") as log:
    log.write(url + "\\n")
servers = json.load(open({config!r}))
parts = urlsplit(url)
server = servers.get(parts.netloc)
if server is None:
    sys.exit(7)  # nobody at that address (curl: could not connect)
if parts.path == "/agent/identity-proof":
    if not server.get("key"):
        sys.exit(22)  # a server from before the proof: 404
    nonce = parse_qs(parts.query)["nonce"][0]
    # The Host curl sends: no default port.
    netloc = re.sub(r":80$", "", parts.netloc) if parts.scheme == "http" else parts.netloc
    host = server.get("signs_host", netloc)
    with tempfile.TemporaryDirectory() as tmp:
        message, signature = os.path.join(tmp, "m"), os.path.join(tmp, "s")
        with open(message, "wb") as out:
            out.write(b"homeframe-identity-v1\\0" + nonce.encode() + b"\\0" + host.encode())
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", server["key"], "-rawin",
                        "-in", message, "-out", signature], check=True, capture_output=True)
        sys.stdout.write(json.dumps({{"signature": open(signature, "rb").read().hex()}}))
    sys.exit(0)
path = re.sub(r"^/agent/test/[^/]+/", "/agent/test/", parts.path)
if path != parts.path:
    with open({log!r}, "a") as log:
        log.write("test-version " + parts.path.split("/")[3] + "\\n")
name = server.get("files", {{}}).get(path)
if name is None:
    sys.exit(22)
sys.stdout.buffer.write(open(name, "rb").read())
'''


class Network:
    """Servers by address, each with a key and what it serves."""

    def __init__(self, house: House) -> None:
        self.house = house
        self.config = house.root / "servers.json"
        self.log = house.root / "fetched.log"
        self.servers: dict[str, dict] = {}
        self.fetch = house.root / "bin" / "netfetch"
        self.fetch.write_text(_FETCH.format(python=sys.executable, log=str(self.log), config=str(self.config)))
        self.fetch.chmod(0o755)
        self.rogue_key = house.root / "rogue.pem"
        _openssl("genpkey", "-algorithm", "ed25519", "-out", str(self.rogue_key))
        self._save()

    def _save(self) -> None:
        self.config.write_text(json.dumps(self.servers))

    def real(self, address: str, **extra) -> None:
        """The house's server (the pinned key), serving its bundle."""
        served = self.house.served
        self.servers[address] = {
            "key": str(self.house.key),
            "files": {
                "/agent/bundle.tar.gz": str(served / "bundle.tar.gz"),
                "/agent/bundle.tar.gz.sig": str(served / "bundle.sig"),
                "/agent/test/bundle.tar.gz": str(served / "test.tar.gz"),
                "/agent/test/bundle.tar.gz.sig": str(served / "test.sig"),
            },
            **extra,
        }
        self._save()

    def rogue(self, address: str, **extra) -> None:
        """Another key, serving a newer bundle signed with it."""
        folder = self.house.root / f"rogue-{address.replace(':', '_')}"
        folder.mkdir(exist_ok=True)
        (folder / "bundle.tar.gz").write_bytes(_tarball("9.9.9"))
        _openssl("pkeyutl", "-sign", "-inkey", str(self.rogue_key), "-rawin",
                 "-in", str(folder / "bundle.tar.gz"), "-out", str(folder / "bundle.sig"))
        self.servers[address] = {
            "key": str(self.rogue_key),
            "files": {
                "/agent/bundle.tar.gz": str(folder / "bundle.tar.gz"),
                "/agent/bundle.tar.gz.sig": str(folder / "bundle.sig"),
            },
            **extra,
        }
        self._save()

    def fetched(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def browse(self, *records: tuple[str, str]) -> None:
        """What `avahi-browse --parsable --resolve` prints: (host name, address:port)."""
        lines = []
        for host, address in records:
            ip, port = address.split(":")
            lines.append(f'=;eth0;IPv4;Homeframe on {host.split(".")[0]};_homeframe._tcp;local;{host};{ip};{port};"path=/healthz"')
        (self.house.root / "browse.txt").write_text("\n".join(lines) + "\n")

    def resolve(self, name: str, ip: str) -> None:
        (self.house.root / "resolve.txt").write_text(f"{name}\t{ip}\n")

    def helper(self, command: str, **extra: str) -> subprocess.CompletedProcess:
        return self.house.helper(command, HADASH_HELPER_FETCH=str(self.fetch), **extra)


@pytest.fixture
def house(tmp_path: Path) -> House:
    house = House(tmp_path)
    # Pinned the way every screen up to 0.4.1 was: an address, nothing else.
    (house.trust / "update.json").write_text(json.dumps({"server": f"http://{OLD}"}))
    return house


@pytest.fixture
def net(house: House) -> Network:
    return Network(house)


def _pinned(house: House) -> dict:
    return json.loads((house.trust / "update.json").read_text())


def _fingerprint(house: House) -> str:
    import base64
    import hashlib

    body = (house.trust / "update-key.pem").read_text().strip().split("\n")[1]
    return hashlib.sha256(base64.b64decode(body)[-32:]).hexdigest()


# --- the server moved ---------------------------------------------------------------------


def test_a_new_address_the_agent_reaches_is_followed_once_it_proves_the_key(
    house: House, net: Network
) -> None:
    net.real(NEW)  # nothing answers at OLD any more: a new DHCP lease
    house.request(server=f"http://{NEW}")
    net.helper("update")
    assert house.result()["ok"] is True, house.result()
    pinned = _pinned(house)
    assert pinned["server"] == f"http://{NEW}"
    assert pinned["addresses"] == [f"http://{NEW}", f"http://{OLD}"]
    assert pinned["version"] == 2 and pinned["key_sha256"] == _fingerprint(house)
    assert f"http://{NEW}/agent/bundle.tar.gz" in net.fetched()


def test_the_mdns_name_finds_the_server_at_its_new_address(house: House, net: Network) -> None:
    (house.trust / "update.json").write_text(json.dumps(
        {"version": 2, "server": f"http://{OLD}", "name": "homeframe-box.local",
         "addresses": [f"http://{OLD}"]}
    ))
    net.real("192.0.2.30:8080")
    net.resolve("homeframe-box.local", "192.0.2.30")
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True, house.result()
    pinned = _pinned(house)
    assert pinned["server"] == "http://192.0.2.30:8080"
    assert pinned["name"] == "homeframe-box.local"


def test_a_browse_finds_the_server_and_its_name(house: House, net: Network) -> None:
    net.real("192.0.2.40:8080")
    net.browse(("homeframe-box.local", "192.0.2.40:8080"))
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True, house.result()
    assert _pinned(house)["server"] == "http://192.0.2.40:8080"
    assert _pinned(house)["name"] == "homeframe-box.local"


def test_the_key_itself_is_never_changed_by_a_move(house: House, net: Network) -> None:
    key = (house.trust / "update-key.pem").read_bytes()
    net.real(NEW)
    house.request(server=f"http://{NEW}")
    net.helper("update")
    assert (house.trust / "update-key.pem").read_bytes() == key


# --- rogues ----------------------------------------------------------------------------------


def test_a_rogue_at_a_new_address_is_never_pinned_or_fetched_from(house: House, net: Network) -> None:
    net.rogue(ROGUE)
    net.browse(("evil.local", ROGUE))
    house.request(server=f"http://{ROGUE}")
    before = (house.trust / "update.json").read_text()
    net.helper("update")
    result = house.result()
    assert result["ok"] is False
    assert "not found on the network" in result["reason"]
    assert (house.trust / "update.json").read_text() == before
    assert not any(url.startswith(f"http://{ROGUE}/agent/bundle") for url in net.fetched())
    assert (house.prefix / "venv" / "VERSION").read_text().strip() == "0.3.2"


def test_a_rogue_on_the_old_address_is_left_for_the_real_server(house: House, net: Network) -> None:
    """Another device got the old lease and answers like a Homeframe."""
    net.rogue(OLD)
    net.real(NEW)
    net.browse(("evil.local", OLD), ("homeframe-box.local", NEW))
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True and house.result()["version"] == "0.4.0"
    assert _pinned(house)["server"] == f"http://{NEW}"
    assert not any(url.startswith(f"http://{OLD}/agent/bundle") for url in net.fetched())


def test_a_relay_that_proves_but_withholds_updates_is_left_for_the_real_server(
    house: House, net: Network
) -> None:
    """A relay forwards the challenge to the real server, Host and all, so it
    proves the key; it then serves nothing. The screen looks again and finds
    the real server instead of staying stuck behind it."""
    net.real(ROGUE)
    net.servers[ROGUE]["files"] = {}
    net._save()
    net.real(NEW)
    net.browse(("homeframe-box.local", NEW))
    house.request(server=f"http://{ROGUE}")
    net.helper("update")
    assert house.result()["ok"] is True, house.result()
    assert _pinned(house)["server"] == f"http://{NEW}"


def test_a_server_on_the_default_port_proves_itself(house: House, net: Network) -> None:
    """curl sends Host without :80, and the proof is over what it sends."""
    net.real("192.0.2.50:80")
    net.browse(("homeframe-box.local", "192.0.2.50:80"))
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True, house.result()
    assert _pinned(house)["server"] == "http://192.0.2.50:80"


# --- no mDNS ---------------------------------------------------------------------------------


def test_without_mdns_a_moved_server_is_reported_and_nothing_changes(house: House, net: Network) -> None:
    net.real(NEW)  # there, but nothing says where
    house.request()
    done = net.helper("update", HADASH_HELPER_BROWSE=str(house.root / "no-avahi-browse"),
                      HADASH_HELPER_RESOLVE=str(house.root / "no-avahi-resolve"))
    assert done.returncode == 0, done.stderr
    result = house.result()
    assert result["ok"] is False and result["kept"] == "0.3.2"
    assert "not found on the network" in result["reason"]
    assert _pinned(house) == {"server": f"http://{OLD}"}


def test_without_mdns_a_server_that_stayed_put_updates_as_before(house: House, net: Network) -> None:
    net.real(OLD)
    house.request()
    net.helper("update", HADASH_HELPER_BROWSE=str(house.root / "no-avahi-browse"),
               HADASH_HELPER_RESOLVE=str(house.root / "no-avahi-resolve"))
    assert house.result()["ok"] is True
    pinned = _pinned(house)
    assert pinned["server"] == f"http://{OLD}" and pinned["name"] is None and pinned["version"] == 2


def test_a_server_from_before_the_proof_still_updates_its_screens(house: House, net: Network) -> None:
    """Server rolled back to a release without /agent/identity-proof: the
    pinned address is used as before, and the signature still decides."""
    net.real(OLD, key=None)
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True
    assert _pinned(house) == {"server": f"http://{OLD}"}


# --- migration ---------------------------------------------------------------------------------


def test_a_screen_pinned_by_address_is_pinned_by_name_once_its_server_proves_itself(
    house: House, net: Network
) -> None:
    """The desk, kitchen and bedroom ran 0.4.1: update.json said only an
    address. The first locate after this helper arrives keeps the address and
    adds the name, the address list and the key's fingerprint."""
    net.real(OLD)
    net.browse(("homeframe-box.local", OLD))
    (house.run / "locate-request").write_text(json.dumps({"server": f"http://{OLD}"}))
    done = net.helper("locate")
    assert done.returncode == 0, done.stderr
    assert _pinned(house) == {
        "version": 2, "server": f"http://{OLD}", "name": "homeframe-box.local",
        "addresses": [f"http://{OLD}"], "key_sha256": _fingerprint(house),
    }
    assert not (house.run / "locate-request").exists()


# --- locate ----------------------------------------------------------------------------------------


def test_locate_follows_a_move_before_any_update_needs_it(house: House, net: Network) -> None:
    net.real(NEW)
    (house.run / "locate-request").write_text(json.dumps({"server": f"http://{NEW}"}))
    net.helper("locate")
    assert _pinned(house)["server"] == f"http://{NEW}"
    assert not (house.state / "update-result.json").exists(), "locate never installs anything"


def test_locate_runs_at_most_every_two_minutes(house: House, net: Network) -> None:
    net.real(NEW)
    (house.run / "locate-request").write_text(json.dumps({"server": f"http://{ROGUE}"}))
    net.helper("locate")
    (house.run / "locate-request").write_text(json.dumps({"server": f"http://{NEW}"}))
    net.helper("locate")
    assert _pinned(house)["server"] == f"http://{OLD}", "the second ask came too soon"
    (house.run / "locate-request").write_text(json.dumps({"server": f"http://{NEW}"}))
    net.house.helper("locate", HADASH_HELPER_FETCH=str(net.fetch), HADASH_HELPER_LOCATE_EVERY_S="0")
    assert _pinned(house)["server"] == f"http://{NEW}"


@pytest.mark.parametrize("hint", ["file:///etc/shadow", "http://a b", 42, None,
                                  "http://127.0.0.1:8080", "http://169.254.1.1:8080"])
def test_locate_takes_only_an_address_as_a_hint(house: House, net: Network, hint) -> None:
    (house.run / "locate-request").write_text(json.dumps({"server": hint}))
    done = net.helper("locate")
    assert done.returncode == 0, done.stderr
    assert not any(url.startswith(("file:", "http://127.", "http://169.254.")) or " " in url
                   for url in net.fetched())


def test_locate_without_a_pinned_key_does_nothing(house: House, net: Network) -> None:
    (house.trust / "update-key.pem").unlink()
    (house.run / "locate-request").write_text(json.dumps({"server": f"http://{NEW}"}))
    assert net.helper("locate").returncode == 0
    assert net.fetched() == []


def test_locate_steps_aside_while_an_update_runs(house: House, net: Network) -> None:
    import fcntl
    import os

    house.state.mkdir(mode=0o755)
    fd = os.open(house.state, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        (house.run / "locate-request").write_text(json.dumps({"server": f"http://{NEW}"}))
        started = time.monotonic()
        assert net.helper("locate").returncode == 0
        assert time.monotonic() - started < 10
    finally:
        os.close(fd)
    assert net.fetched() == []


def test_a_screen_updated_by_an_older_helper_gets_the_locate_units_at_boot(house: House) -> None:
    """0.4.1's helper installed this helper but did not know the new units."""
    slot = house.prefix / "slots" / "b"
    (slot / "venv").mkdir(parents=True)
    (slot / "venv" / "VERSION").write_text("0.4.2\n")
    (slot / "bundle" / "systemd").mkdir(parents=True)
    for name in ("hadash-locate.path", "hadash-locate.service"):
        (slot / "bundle" / "systemd" / name).write_text(f"[Unit]\nDescription={name}\n")
    venv = house.prefix / "venv"
    (house.prefix / "slots" / "a").mkdir(parents=True)
    venv.rename(house.prefix / "slots" / "a" / "venv")
    venv.symlink_to(slot / "venv")
    (house.units / "hadash-locate.service").write_text("kept\n")  # never replaced
    done = house.helper("recover")
    assert done.returncode == 0, done.stderr
    assert (house.units / "hadash-locate.path").read_text().startswith("[Unit]")
    assert (house.units / "hadash-locate.service").read_text() == "kept\n"
    log = (house.root / "systemctl.log").read_text()
    assert "daemon-reload" in log and "enable --now hadash-locate.path" in log


# --- test builds ---------------------------------------------------------------------------------


def _stamped(version: str, *, built: int | None = None, life: int = 3600, stamp: dict | None = None) -> bytes:
    built = int(time.time()) if built is None else built
    body = stamp if stamp is not None else {"test": True, "built": built, "expires": built + life, "kind": "normal"}
    return _tarball(version, {"agent/hadash_agent/TEST_BUILD.json": json.dumps(body).encode()})


def _serve_test(house: House, data: bytes, *, sign: bool = True) -> None:
    (house.served / "test.tar.gz").write_bytes(data)
    key = house.key if sign else house.root / "rogue.pem"
    _openssl("pkeyutl", "-sign", "-inkey", str(key), "-rawin",
             "-in", str(house.served / "test.tar.gz"), "-out", str(house.served / "test.sig"))


def test_a_test_build_comes_from_the_test_channel_and_says_it_is_one(house: House, net: Network) -> None:
    net.real(OLD)
    _serve_test(house, _stamped("0.3.2+test.1796030663"))
    house.request(channel="test", version="0.3.2+test.1796030663")
    net.helper("update")
    result = house.result()
    assert result["ok"] is True and result["version"] == "0.3.2+test.1796030663", result
    assert (house.prefix / "venv" / "VERSION").read_text().strip() == "0.3.2+test.1796030663"
    assert f"http://{OLD}/agent/test/0.3.2+test.1796030663/bundle.tar.gz" in net.fetched()


def test_the_next_normal_update_replaces_a_test_build_at_the_same_version(house: House, net: Network) -> None:
    net.real(OLD)
    (house.prefix / "venv" / "VERSION").write_text("0.4.0+test.1796030663\n")
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True and house.result()["version"] == "0.4.0"


def test_a_test_build_sent_as_a_normal_update_is_refused(house: House, net: Network) -> None:
    """A replayed test build: signed, newer, and still not a release."""
    net.real(OLD)
    house.serve(_stamped("0.4.0+test.1796030663"))
    house.request()
    net.helper("update")
    assert house.result()["ok"] is False
    assert house.result()["reason"] == "a test build came as a normal update"


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (_tarball("0.4.0"), "it is not a test build"),
        (_tarball("0.4.0+test.1796030663"), "it is not a test build"),
        (None, "the test build has expired: send a new one"),
        (_tarball("0.4.0+test.1", {"agent/hadash_agent/TEST_BUILD.json": b"{"}), "its test stamp does not parse"),
    ],
)
def test_the_test_channel_installs_only_a_live_stamped_build(
    house: House, net: Network, data: bytes | None, reason: str
) -> None:
    net.real(OLD)
    if data is None:
        data = _stamped("0.4.0+test.1", built=int(time.time()) - 7200, life=3600)
    _serve_test(house, data)
    house.request(channel="test", version="0.4.0+test.1796030663")
    net.helper("update")
    assert house.result()["ok"] is False
    assert house.result()["reason"] == reason
    assert (house.prefix / "venv" / "VERSION").read_text().strip() == "0.3.2"


def test_a_stamp_that_claims_more_than_a_day_is_refused(house: House, net: Network) -> None:
    net.real(OLD)
    _serve_test(house, _stamped("0.4.0+test.1", life=3 * 86400))
    house.request(channel="test", version="0.4.0+test.1")
    net.helper("update")
    assert house.result()["reason"] == "its test stamp does not parse"


def test_a_tampered_test_build_is_refused(house: House, net: Network) -> None:
    net.real(OLD)
    _serve_test(house, _stamped("0.4.0+test.1796030663"), sign=False)
    house.request(channel="test", version="0.4.0+test.1796030663")
    net.helper("update")
    assert house.result()["reason"] == "the download was not signed by your Homeframe server"


def test_a_broken_test_build_is_rolled_back(tmp_path: Path) -> None:
    house = House(tmp_path, healthy=False)
    (house.trust / "update.json").write_text(json.dumps({"server": f"http://{OLD}"}))
    net = Network(house)
    net.real(OLD)
    _serve_test(house, _stamped("0.4.0+test.1796030663"))
    house.request(channel="test", version="0.4.0+test.1796030663")
    net.helper("update")
    result = house.result()
    assert result["ok"] is False and result["kept"] == "0.3.2"
    assert result["reason"] == "the new version did not start"
    assert house.link().endswith("slots/a/venv")


def test_a_test_build_older_than_the_running_release_is_refused(house: House, net: Network) -> None:
    net.real(OLD)
    _serve_test(house, _stamped("0.3.1+test.1796030663"))
    house.request(channel="test", version="0.3.1+test.1796030663")
    net.helper("update")
    assert house.result()["reason"] == "it is older than the version this screen runs"


def test_the_request_names_its_channel_and_nothing_else_selects_it(house: House) -> None:
    """Anything but "test" is the normal channel."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    path = str(Path(__file__).resolve().parents[1] / "systemd" / "hadash-helper")
    loader = SourceFileLoader("hadash_helper_for_test", path)
    helper = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(helper)
    for channel, expected in (("test", "test"), ("TEST", "stable"), (None, "stable"), (["test"], "stable")):
        raw = json.dumps({"request": REQUEST_ID, "channel": channel, "version": "0.4.0+test.1"}).encode()
        assert helper.parse_request((raw, None))["channel"] == expected
    # A test build is fetched by its version: without one there is no request.
    raw = json.dumps({"request": REQUEST_ID, "channel": "test", "version": "0.4.0"}).encode()
    assert helper.parse_request((raw, None)) is None
    assert helper.host_header("http://h:80") == "h" and helper.host_header("https://h:443/x") == "h"
    assert helper.host_header("http://h:8080") == "h:8080"


def test_the_test_build_installed_is_the_one_asked_for(house: House, net: Network) -> None:
    """The admin sent screen A one build and screen B another: each fetches
    its own by version, and a mismatch is refused."""
    net.real(OLD)
    _serve_test(house, _stamped("0.4.0+test.1796030700"))
    house.request(channel="test", version="0.4.0+test.1796030663")
    net.helper("update")
    assert "test-version 0.4.0+test.1796030663" in net.fetched()
    assert house.result()["reason"] == "the server sent another test build than the one asked for"


# --- announced by a screen on the server's behalf (agent relay.py) -----------------------------


def _relayed(house: House, *urls: str) -> None:
    lines = [
        f'=;wlan0;IPv4;Homeframe via r{n};_homeframe._tcp;local;r{n}.local;198.51.100.{n + 1};8080;'
        f'"path=/healthz" "name=Homeframe" "url={url}" "relay=1"'
        for n, url in enumerate(urls)
    ]
    (house.root / "browse.txt").write_text("\n".join(lines) + "\n")


def test_a_relayed_announcement_leads_to_the_server_once_it_proves_the_key(
    house: House, net: Network
) -> None:
    net.real("192.0.2.40:8080")
    _relayed(house, "http://192.0.2.40:8080")
    house.request()
    net.helper("update")
    assert house.result()["ok"] is True, house.result()
    assert _pinned(house)["server"] == "http://192.0.2.40:8080"
    # The relaying screen's own address was never asked anything.
    assert not any("198.51.100." in line for line in net.fetched())


def test_a_relayed_rogue_or_nonsense_is_never_pinned(house: House, net: Network) -> None:
    net.rogue(ROGUE)
    _relayed(house, f"http://{ROGUE}", "file:///etc/passwd", "http://user:pw@192.0.2.9:8080",
             "http://192.0.2.9:8080/?x=1", "")
    house.request()
    before = (house.trust / "update.json").read_text()
    net.helper("update")
    assert house.result()["ok"] is False
    assert (house.trust / "update.json").read_text() == before
    asked = " ".join(net.fetched())
    assert "198.51.100." not in asked and "passwd" not in asked and "user:pw" not in asked
