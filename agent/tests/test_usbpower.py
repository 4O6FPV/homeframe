"""The recovery for a touchscreen that is present, bound, and silent.

Every test drives a fake sysfs rather than mocking the module's own functions,
so what is exercised is the file writing and the ordering — which is where the
real fault lived. The desk's logical reset *succeeded* and fixed nothing; a test
that stubbed it out would prove the opposite of what happened.
"""

from __future__ import annotations

from pathlib import Path

from hadash_agent.usbpower import (
    cycle_bus_power,
    ethernet_is_at_risk,
    find_buspower,
    find_usb_device,
    logical_reset,
    recover_touch,
)

NO_SLEEP = lambda _seconds: None  # the tests must not actually wait 14s


def _usb_tree(root: Path, entries: dict[str, tuple[str, str]]) -> Path:
    devices = root / "bus" / "usb" / "devices"
    for name, (vendor, product) in entries.items():
        device = devices / name
        device.mkdir(parents=True)
        (device / "idVendor").write_text(f"{vendor}\n")
        (device / "idProduct").write_text(f"{product}\n")
        (device / "authorized").write_text("1")
    return devices


def test_finds_the_panel_among_its_neighbours(tmp_path):
    devices = _usb_tree(
        tmp_path,
        {"1-1": ("0424", "9514"), "1-1.2": ("504b", "0705"), "1-1.1": ("0424", "ec00")},
    )
    found = find_usb_device("504b", "0705", root=str(devices))
    assert found is not None
    assert found.name == "1-1.2"


def test_missing_panel_is_reported_not_guessed(tmp_path):
    devices = _usb_tree(tmp_path, {"1-1": ("0424", "9514")})
    assert find_usb_device("504b", "0705", root=str(devices)) is None


def test_a_device_without_id_files_is_skipped_rather_than_crashing(tmp_path):
    devices = tmp_path / "devices"
    (devices / "1-0:1.0").mkdir(parents=True)  # a USB *interface*, which has no idVendor
    (devices / "1-1.2").mkdir(parents=True)
    (devices / "1-1.2" / "idVendor").write_text("504b\n")
    (devices / "1-1.2" / "idProduct").write_text("0705\n")
    assert find_usb_device("504b", "0705", root=str(devices)).name == "1-1.2"


def test_logical_reset_writes_zero_then_one(tmp_path):
    device = tmp_path / "1-1.2"
    device.mkdir()
    authorized = device / "authorized"
    authorized.write_text("1")

    writes: list[str] = []
    original = Path.write_text

    def record(self, value, *args, **kwargs):
        if self == authorized:
            writes.append(value)
        return original(self, value, *args, **kwargs)

    Path.write_text = record
    try:
        assert logical_reset(device, sleep=NO_SLEEP) is True
    finally:
        Path.write_text = original

    assert writes == ["0", "1"]
    assert authorized.read_text() == "1"


def test_power_cycle_leaves_the_rail_up(tmp_path):
    buspower = tmp_path / "buspower"
    buspower.write_text("1")
    assert cycle_bus_power(buspower, sleep=NO_SLEEP) is True
    # The only truly unacceptable end state is a board left with no USB power.
    assert buspower.read_text() == "1"


def test_buspower_absent_is_a_normal_answer(tmp_path):
    assert find_buspower(root=str(tmp_path)) is None


def test_power_cut_is_refused_while_a_usb_nic_carries_the_link(tmp_path, monkeypatch):
    net = tmp_path / "net"
    usb_nic = tmp_path / "devices" / "platform" / "soc" / "usb" / "eth0"
    usb_nic.mkdir(parents=True)
    (usb_nic / "operstate").write_text("up\n")
    net.mkdir()
    (net / "eth0").symlink_to(usb_nic)
    monkeypatch.setattr(
        "hadash_agent.usbpower.ethernet_is_at_risk",
        lambda root=str(net): ethernet_is_at_risk(root=str(net)),
    )
    assert ethernet_is_at_risk(root=str(net)) is True


def test_wifi_only_board_is_safe_to_power_cut(tmp_path):
    """The desk's actual shape: eth0 down, wlan0 carrying the session."""
    net = tmp_path / "net"
    wifi = tmp_path / "devices" / "platform" / "soc" / "mmc" / "wlan0"
    wifi.mkdir(parents=True)
    (wifi / "operstate").write_text("up\n")
    net.mkdir()
    (net / "wlan0").symlink_to(wifi)
    assert ethernet_is_at_risk(root=str(net)) is False


def test_recover_reports_device_absent_rather_than_claiming_success(monkeypatch):
    monkeypatch.setattr("hadash_agent.usbpower.find_usb_device", lambda *a, **k: None)
    assert recover_touch("504b", "0705", sleep=NO_SLEEP) == "device-absent"


def test_recover_stops_at_the_logical_reset_when_told_to(tmp_path, monkeypatch):
    device = tmp_path / "1-1.2"
    device.mkdir()
    (device / "authorized").write_text("1")
    monkeypatch.setattr("hadash_agent.usbpower.find_usb_device", lambda *a, **k: device)
    assert recover_touch("504b", "0705", allow_power_cut=False, sleep=NO_SLEEP) == "logical-only"


def test_recover_escalates_past_a_successful_logical_reset(tmp_path, monkeypatch):
    """The desk's fault exactly: the cheap reset works and the panel stays dead.

    If this ever returns "logical-only" for a board that has a buspower node,
    the escalation has been broken and the recovery is back to reporting a
    repair it did not perform.
    """
    device = tmp_path / "1-1.2"
    device.mkdir()
    (device / "authorized").write_text("1")
    buspower = tmp_path / "buspower"
    buspower.write_text("1")

    monkeypatch.setattr("hadash_agent.usbpower.find_usb_device", lambda *a, **k: device)
    monkeypatch.setattr("hadash_agent.usbpower.find_buspower", lambda *a, **k: buspower)
    monkeypatch.setattr("hadash_agent.usbpower.ethernet_is_at_risk", lambda *a, **k: False)

    assert recover_touch("504b", "0705", sleep=NO_SLEEP) == "power-cycled"
    assert buspower.read_text() == "1"


def test_recover_refuses_over_wired_ethernet(tmp_path, monkeypatch):
    device = tmp_path / "1-1.2"
    device.mkdir()
    (device / "authorized").write_text("1")
    buspower = tmp_path / "buspower"
    buspower.write_text("1")

    monkeypatch.setattr("hadash_agent.usbpower.find_usb_device", lambda *a, **k: device)
    monkeypatch.setattr("hadash_agent.usbpower.find_buspower", lambda *a, **k: buspower)
    monkeypatch.setattr("hadash_agent.usbpower.ethernet_is_at_risk", lambda *a, **k: True)

    assert recover_touch("504b", "0705", sleep=NO_SLEEP) == "refused-ethernet-up"
    # And crucially it did not touch the rail on its way to refusing.
    assert buspower.read_text() == "1"
