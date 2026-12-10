"""Fakes for the screen agent.

The point of every one of these is to make the *hardware-independent* half of
M4 testable here: a fake sysfs tree, a fake broker, a fake input device. What
they cannot prove is FR-P-2's "measured: panel backlight off, not a black div" —
that needs the Pi, and no fake substitutes for it.
"""

from __future__ import annotations

import errno
import ipaddress
import json
import socket
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

# --- no test leaves this machine ---------------------------------------------
# Every broker or device a test talks to is a fake (above) or on loopback. A
# connect anywhere else is a test reaching a real network: from the house's
# server that is the house (2026-11-30: a tablet test port-scanned a made-up
# address, 31,000 connects, each waiting out its timeout). It is refused here,
# at once, on every host, and the test that tried fails, naming the address.
#
# The guard lives on the socket module, installed once: this conftest is also
# imported as `tests.conftest` by test files that borrow its helpers, and a
# second copy would wrap the first and keep its own list.
_GUARD = getattr(socket, "_tests_stay_on_this_machine", None)
if _GUARD is None:
    _GUARD = {"seen": [], "connect": socket.socket.connect, "connect_ex": socket.socket.connect_ex}
    socket._tests_stay_on_this_machine = _GUARD  # type: ignore[attr-defined]

    def _stays_here(address: object) -> bool:
        if not isinstance(address, tuple):  # AF_UNIX: a path on this machine
            return True
        host = str(address[0]).split("%", 1)[0]
        if host in ("localhost", ""):
            return True
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False  # a name: resolving and reaching it would leave the box
        return ip.is_loopback or ip.is_unspecified

    def _guarded_connect(self, address):
        if not _stays_here(address):
            _GUARD["seen"].append(repr(address))
            raise OSError(errno.ENETUNREACH, f"tests do not leave this machine ({address!r})")
        return _GUARD["connect"](self, address)

    def _guarded_connect_ex(self, address):
        if not _stays_here(address):
            _GUARD["seen"].append(repr(address))
            return errno.ENETUNREACH
        return _GUARD["connect_ex"](self, address)

    socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
_left_the_box: list[str] = _GUARD["seen"]


@pytest.fixture(autouse=True)
def _no_connection_leaves_the_box() -> Iterator[None]:
    _left_the_box.clear()
    yield
    if _left_the_box:
        seen = sorted(set(_left_the_box))
        _left_the_box.clear()
        pytest.fail(f"the test tried to reach {len(seen)} address(es) off this machine: "
                    + ", ".join(seen[:5]))


@pytest.fixture(autouse=True)
def _no_sound_hardware(monkeypatch, tmp_path_factory) -> None:
    """No test asks this machine's sound server or reads its cameras (av.py),
    and none starts a thread for it: an agent built without an `av` of its
    own sees a screen with no devices and no sound tools."""
    from hadash_agent import av, camera, looking, support, voice

    def no_tool(*_a, **_k):
        raise FileNotFoundError("pactl")

    monkeypatch.setattr(av, "_run", no_tool)
    monkeypatch.setattr(av, "signature", lambda *_a, **_k: "")
    # Asked with a folder of its own (a test's fake /sys or /proc) they are the
    # real ones; asked for this machine's, they find nothing.
    cameras, cards = av.list_cameras, av.alsa_cards
    monkeypatch.setattr(av, "list_cameras", lambda *a, **k: cameras(*a, **k) if a or k else [])
    monkeypatch.setattr(av, "alsa_cards", lambda *a, **k: cards(*a, **k) if a or k else [])
    monkeypatch.setattr(av, "THREADED", False)
    # Nor does the who's-looking watch start a thread or open a camera.
    monkeypatch.setattr(looking, "THREADED", False)
    # Nor is this machine's house camera unit looked for, or signaled.
    monkeypatch.setattr(camera, "UNITS_DIR", tmp_path_factory.mktemp("no-camera-unit"))
    # Nor root's results on this machine, nor its helper.
    monkeypatch.setattr(av, "ROOT_STATE", tmp_path_factory.mktemp("no-root-state"))
    monkeypatch.setattr(av, "HELPER", tmp_path_factory.mktemp("no-helper") / "hadash-helper")
    monkeypatch.setattr(voice, "VOICE_ROOT", tmp_path_factory.mktemp("no-voice"))
    # Nor does a test read this machine for a device report, or ask its root
    # helper for anything (support.py).
    nowhere = tmp_path_factory.mktemp("no-support")
    monkeypatch.setattr(support, "THREADED", False)
    monkeypatch.setattr(support, "_run", lambda *_a, **_k: None)
    monkeypatch.setattr(support, "ROOT_DIR", nowhere / "root")
    monkeypatch.setattr(support, "HELPER", nowhere / "hadash-helper")
    monkeypatch.setattr(support, "UNITS_DIR", nowhere / "units")


@dataclass
class FakeTransport:
    """Records what would have gone to the broker."""

    published: list[tuple[str, str, bool]] = field(default_factory=list)
    subscribed: list[str] = field(default_factory=list)
    connected: bool = False
    disconnected: bool = False

    def connect(self) -> None:
        self.connected = True

    def publish(self, topic: str, payload: str, *, retain: bool = False) -> None:
        self.published.append((topic, payload, retain))

    def subscribe(self, topic: str) -> None:
        self.subscribed.append(topic)

    def loop_forever(self) -> None:  # pragma: no cover - not used in tests
        pass

    def disconnect(self) -> None:
        self.disconnected = True

    # --- helpers ----------------------------------------------------------

    def last(self, topic: str) -> str | None:
        for candidate, payload, _retain in reversed(self.published):
            if candidate == topic:
                return payload
        return None

    def payloads(self, topic: str) -> list[str]:
        return [payload for candidate, payload, _ in self.published if candidate == topic]

    def json_for(self, topic: str) -> dict | None:
        raw = self.last(topic)
        return json.loads(raw) if raw else None

    def retained(self, topic: str) -> bool:
        for candidate, _payload, retain in reversed(self.published):
            if candidate == topic:
                return retain
        return False


def make_backlight_sysfs(
    root: Path, name: str = "10-0045", *, max_brightness: int = 255, bl_power: bool = True
) -> Path:
    device = root / name
    device.mkdir(parents=True, exist_ok=True)
    (device / "max_brightness").write_text(f"{max_brightness}\n")
    (device / "brightness").write_text(f"{max_brightness}\n")
    if bl_power:
        (device / "bl_power").write_text("0\n")
    return device


@pytest.fixture
def sysfs(tmp_path: Path) -> Path:
    root = tmp_path / "backlight"
    root.mkdir()
    return root


@pytest.fixture
def transport() -> FakeTransport:
    return FakeTransport()


@dataclass
class FakeRunner:
    """Stands in for subprocess.run."""

    calls: list[list[str]] = field(default_factory=list)
    returncode: int = 0
    raises: Exception | None = None
    display: object | None = None

    def __call__(self, command, **_kwargs):
        if self.raises:
            raise self.raises
        self.calls.append(list(command))
        if self.display is not None and self.returncode == 0:
            self.display.apply(command)

        @dataclass
        class Result:
            returncode: int

        return Result(returncode=self.returncode)


@pytest.fixture
def base_config():
    from hadash_agent.config import AgentConfig

    return AgentConfig(
        panel_id="kitchen",
        panel_name="Kitchen Panel",
        mqtt_host="broker.lan",
        server_url=None,
        device_token=None,
        heartbeat_seconds=30,
    )


@pytest.fixture(autouse=True)
def _tests_run_on_an_x_less_headless_box(request, monkeypatch):
    """Pin the compositor probe: the default reads the host's /proc, so a dev
    machine running sway/mutter would silently flip every xset assertion.
    Tests that care about the Wayland behavior inject their own probe; the
    one test of the real scan opts out with @pytest.mark.real_compositor_probe."""
    if request.node.get_closest_marker("real_compositor_probe"):
        return
    monkeypatch.setattr(
        "hadash_agent.backlight.wayland_compositor", lambda proc=None: None
    )


@pytest.fixture(autouse=True)
def _no_test_reads_this_machines_sessions(tmp_path_factory, monkeypatch):
    """Pin the on-screen check (onscreen.py) to an empty root: its default
    reads the host's logind sessions and display connectors, so a dev machine
    with a desktop would report "a desktop has the display" in every agent
    test. Tests of the check hand it their own root."""
    monkeypatch.setattr(
        "hadash_agent.onscreen.ROOT", tmp_path_factory.mktemp("no-machine")
    )


@pytest.fixture(autouse=True)
def _no_test_asks_this_networks_dns(monkeypatch):
    """Pin the search by name (discovery.named_servers): its default asks the
    host's resolver for `homeframe`, which on the house's own network is the
    house's server. Tests of it call the function they imported, with their
    own resolver."""
    monkeypatch.setattr("hadash_agent.discovery.named_servers", lambda **_k: [])
    monkeypatch.setattr("hadash_agent.setup.named_servers", lambda **_k: [])


@pytest.fixture(autouse=True)
def _no_test_asks_this_machines_monitor(monkeypatch):
    """The agent looks for a monitor that answers DDC/CI (ddc.py) wherever it
    finds no backlight device: never the monitor of the machine the tests run
    on. A test of ddc.py gives its own `which` and `buses`."""
    from hadash_agent import ddc

    monkeypatch.setattr(ddc, "_which", lambda _name: None)
    monkeypatch.setattr(ddc, "_buses", lambda *_a: (0, 0))
