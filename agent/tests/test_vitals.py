"""The Pi's vitals (#123): Wi-Fi signal, network, temperature and uptime.

Each reading comes from one kernel file under a fake root; a file that is
missing or unreadable is `None` and is left out of the report, never a
failed report.
"""

from __future__ import annotations

from pathlib import Path

from hadash_agent import vitals

WIRELESS = """Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE
 face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22
 wlan0: 0000   58.  -52.  -256        0      0      0      0     11        0
"""


def put(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def iface(root: Path, name: str, state: str, *, wireless: bool = False) -> None:
    put(root, f"sys/class/net/{name}/operstate", f"{state}\n")
    (root / f"sys/class/net/{name}/device").mkdir(parents=True, exist_ok=True)
    if wireless:
        (root / f"sys/class/net/{name}/wireless").mkdir(parents=True, exist_ok=True)


def test_the_wifi_signal_is_read_in_dbm(tmp_path) -> None:
    put(tmp_path, "proc/net/wireless", WIRELESS)
    assert vitals.wifi_rssi_dbm(tmp_path) == -52


def test_no_wireless_interface_says_nothing(tmp_path) -> None:
    header_only = "\n".join(WIRELESS.splitlines()[:2]) + "\n"
    put(tmp_path, "proc/net/wireless", header_only)
    assert vitals.wifi_rssi_dbm(tmp_path) is None
    assert vitals.wifi_rssi_dbm(tmp_path / "missing") is None


def test_a_driver_with_nothing_to_say_is_not_a_signal(tmp_path) -> None:
    put(tmp_path, "proc/net/wireless", WIRELESS.replace("-52.", "0."))
    assert vitals.wifi_rssi_dbm(tmp_path) is None


def test_the_network_is_wifi_when_the_radio_is_up(tmp_path) -> None:
    iface(tmp_path, "eth0", "down")
    iface(tmp_path, "wlan0", "up", wireless=True)
    assert vitals.network(tmp_path) == "wifi"


def test_the_network_is_ethernet_with_a_cable_and_no_wifi(tmp_path) -> None:
    iface(tmp_path, "eth0", "up")
    iface(tmp_path, "wlan0", "down", wireless=True)
    assert vitals.network(tmp_path) == "ethernet"


def test_nothing_up_is_no_network(tmp_path) -> None:
    iface(tmp_path, "eth0", "down")
    assert vitals.network(tmp_path) is None
    assert vitals.network(tmp_path / "missing") is None


def test_the_temperature_is_in_degrees_to_a_tenth(tmp_path) -> None:
    put(tmp_path, "sys/class/thermal/thermal_zone0/temp", "52615\n")
    assert vitals.temp_c(tmp_path) == 52.6


def test_a_nonsense_temperature_is_not_said(tmp_path) -> None:
    put(tmp_path, "sys/class/thermal/thermal_zone0/temp", "255000\n")
    assert vitals.temp_c(tmp_path) is None
    put(tmp_path, "sys/class/thermal/thermal_zone0/temp", "garbage")
    assert vitals.temp_c(tmp_path) is None


def test_uptime_is_whole_seconds(tmp_path) -> None:
    put(tmp_path, "proc/uptime", "86412.37 340021.10\n")
    assert vitals.uptime_s(tmp_path) == 86412


def test_the_report_leaves_out_what_it_could_not_read(tmp_path) -> None:
    put(tmp_path, "proc/uptime", "120.5 30.0\n")
    assert vitals.report(tmp_path) == {"uptime_s": 120}
