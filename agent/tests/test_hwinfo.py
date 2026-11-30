"""What the machine is (hwinfo.py), read from fixture /proc and /sys trees:
a Raspberry Pi names itself in the device tree; a mini PC in DMI, whose
fields are often a board maker's placeholder; the GPU is the DRM driver."""

from __future__ import annotations

from pathlib import Path

from hadash_agent import hwinfo


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _card(root: Path, name: str, driver: str) -> None:
    drivers = root / "sys/bus/pci/drivers" / driver
    drivers.mkdir(parents=True, exist_ok=True)
    device = root / "sys/devices/pci0000:00" / name
    device.mkdir(parents=True, exist_ok=True)
    (device / "driver").symlink_to(drivers)
    card = root / "sys/class/drm" / name
    card.mkdir(parents=True, exist_ok=True)
    (card / "device").symlink_to(device)


def test_a_pi_names_itself_in_the_device_tree(tmp_path: Path) -> None:
    _write(tmp_path, "proc/device-tree/model", "Raspberry Pi 5 Model B Rev 1.0\x00")
    _write(tmp_path, "sys/class/dmi/id/sys_vendor", "ignored\n")
    assert hwinfo.model(tmp_path) == "Raspberry Pi 5 Model B Rev 1.0"


def test_a_mini_pc_names_itself_in_dmi(tmp_path: Path) -> None:
    _write(tmp_path, "sys/class/dmi/id/sys_vendor", "BOSGAME\n")
    _write(tmp_path, "sys/class/dmi/id/product_name", "E5\n")
    assert hwinfo.model(tmp_path) == "BOSGAME E5"


def test_placeholder_dmi_falls_back_to_the_board(tmp_path: Path) -> None:
    _write(tmp_path, "sys/class/dmi/id/sys_vendor", "To Be Filled By O.E.M.\n")
    _write(tmp_path, "sys/class/dmi/id/product_name", "Default string\n")
    _write(tmp_path, "sys/class/dmi/id/board_vendor", "AZW\n")
    _write(tmp_path, "sys/class/dmi/id/board_name", "SER\n")
    assert hwinfo.model(tmp_path) == "AZW SER"


def test_all_placeholders_is_no_model(tmp_path: Path) -> None:
    for field in ("sys_vendor", "product_name", "board_vendor", "board_name"):
        _write(tmp_path, f"sys/class/dmi/id/{field}", "Default string\n")
    assert hwinfo.model(tmp_path) is None


def test_the_vendor_is_not_repeated(tmp_path: Path) -> None:
    _write(tmp_path, "sys/class/dmi/id/sys_vendor", "Intel(R) Client Systems\n")
    _write(tmp_path, "sys/class/dmi/id/product_name", "Intel(R) Client Systems NUC12WSHi5\n")
    assert hwinfo.model(tmp_path) == "Intel(R) Client Systems NUC12WSHi5"


def test_the_cpu_is_the_model_name(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "proc/cpuinfo",
        "processor\t: 0\nmodel name\t: AMD Ryzen 3 5300U with Radeon Graphics\n\n"
        "processor\t: 1\nmodel name\t: AMD Ryzen 3 5300U with Radeon Graphics\n",
    )
    assert hwinfo.cpu(tmp_path) == "AMD Ryzen 3 5300U with Radeon Graphics"


def test_an_arm_cpuinfo_has_no_model_name(tmp_path: Path) -> None:
    _write(tmp_path, "proc/cpuinfo", "processor\t: 0\nCPU part\t: 0xd0b\n")
    assert hwinfo.cpu(tmp_path) is None


def test_the_gpu_is_the_drm_driver(tmp_path: Path) -> None:
    _card(tmp_path, "card0", "amdgpu")
    # Connector entries are not cards.
    (tmp_path / "sys/class/drm/card0-HDMI-A-1").mkdir()
    assert hwinfo.gpu(tmp_path) == "amdgpu"


def test_several_drivers_are_listed_once_each(tmp_path: Path) -> None:
    _card(tmp_path, "card1", "vc4")
    _card(tmp_path, "card0", "v3d")
    assert hwinfo.gpu(tmp_path) == "v3d,vc4"


def test_no_cards_is_no_gpu(tmp_path: Path) -> None:
    assert hwinfo.gpu(tmp_path) is None
