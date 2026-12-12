"""The Wi-Fi keeper script, run against a stand-in `nmcli`."""
from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "systemd" / "hadash-wifi-keeper.sh"


def _run(tmp_path: Path, devices: str, misses: dict[str, int] | None = None) -> tuple[list[str], Path]:
    """Run the keeper with `devices` as nmcli's device list; its nmcli calls."""
    calls = tmp_path / "calls"
    state = tmp_path / "state"
    resets = tmp_path / "resets"
    for dev, n in (misses or {}).items():
        Path(f"{state}.{dev}").write_text(f"{n}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "nmcli").write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{calls}"\n'
        'case "$*" in\n'
        f"  *DEVICE,TYPE,STATE*) printf '{devices}' ;;\n"
        f"  *TYPE,STATE*) printf '{devices}' | cut -d: -f2- ;;\n"
        "esac\n"
    )
    for name in ("logger", "sleep"):
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n")
    for tool in bin_dir.iterdir():
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
    text = SCRIPT.read_text()
    text = text.replace("STATE=/run/hadash-wifi-keeper", f"STATE={state}")
    text = text.replace("RESETS_DIR=/var/lib/hadash-wifi", f"RESETS_DIR={resets}")
    copy = tmp_path / "keeper.sh"
    copy.write_text(text)
    subprocess.run(
        ["sh", str(copy)], check=True, timeout=30,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}"},
    )
    done = calls.read_text().splitlines() if calls.exists() else []
    return [c for c in done if not c.startswith("-t")], state


def test_an_idle_second_radio_is_left_alone_while_one_is_connected(tmp_path) -> None:
    # The desk, 2026-12-11: a USB adapter connected, the onboard radio idle for
    # its fifth minute. Nothing is reset and nothing is asked to connect.
    acted, state = _run(
        tmp_path,
        "wlan1:wifi:connected\\nwlan0:wifi:disconnected\\nlo:loopback:unmanaged\\n",
        misses={"wlan0": 4},
    )
    assert acted == []
    assert not Path(f"{state}.wlan0").exists()


def test_a_lone_disconnected_radio_is_asked_to_connect(tmp_path) -> None:
    acted, state = _run(tmp_path, "wlan0:wifi:disconnected\\n")
    assert acted == ["device connect wlan0"]
    assert Path(f"{state}.wlan0").read_text().strip() == "1"


def test_the_radio_is_reset_on_the_fifth_miss_when_none_is_up(tmp_path) -> None:
    acted, _ = _run(
        tmp_path, "wlan1:wifi:disconnected\\nwlan0:wifi:unavailable\\n", misses={"wlan1": 4}
    )
    assert acted[:3] == ["radio wifi off", "radio wifi on", "device connect wlan1"]
    assert (tmp_path / "resets" / "resets").read_text().strip() == "1"


def test_a_wired_wall_does_nothing(tmp_path) -> None:
    acted, _ = _run(tmp_path, "eth0:ethernet:connected\\nwlan0:wifi:disconnected\\n")
    assert acted == []
