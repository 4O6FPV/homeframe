"""Which way up the picture is (display.py): the names, the files, the turning.

What these cannot prove is the glass: that `transform 90` is the right way
for a frame on a wall, or that a tap lands under the finger. That is the
device check (docs/PI-SETUP.md).
"""

from __future__ import annotations

import json
import signal
import subprocess
from pathlib import Path

import pytest

from hadash_agent.display import (
    TRANSFORMS,
    Rotation,
    calibration_matrix,
    calibration_text,
    kanshi_config,
    kanshi_transform,
    labwc_config,
    parse_outputs,
    parse_transform,
    transform_for,
)

UID = 995

WLR_RANDR = """\
HDMI-A-1 "DZX KYY 000000000000 (HDMI-A-1)"
  Physical size: 350x190 mm
  Enabled: yes
  Modes:
    1920x1080 px, 60.000000 Hz (preferred, current)
  Position: 0,0
  Transform: {transform}
  Scale: 1.000000
HDMI-A-2 "Unplugged"
  Enabled: no
  Transform: normal
"""

TEMPLATE = """<?xml version="1.0"?>
<labwc_config>
  <core><gap>0</gap></core>
</labwc_config>
"""

TOUCH_DEVICE = """\
I: Bus=0003 Vendor=222a Product=0001 Version=0110
N: Name="ILITEK ILITEK-TP"
B: PROP=2
B: EV=1b
B: KEY=400 0 0 0 0 0
B: ABS=3273800000000003
H: Handlers=mouse0 event4
"""


# --- names -----------------------------------------------------------------


def test_the_eight_transforms_are_kanshis_and_wlr_randrs_names() -> None:
    assert TRANSFORMS == (
        "normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270",
    )


@pytest.mark.parametrize(
    ("degrees", "flip", "name"),
    [
        (0, False, "normal"), (90, False, "90"), (180, False, "180"), (270, False, "270"),
        (0, True, "flipped"), (90, True, "flipped-90"), (180, True, "flipped-180"),
        (270, True, "flipped-270"),
    ],
)
def test_a_turn_and_a_mirror_name_one_transform_and_back(degrees, flip, name) -> None:
    assert transform_for(degrees, flip) == name
    assert parse_transform(name) == (degrees, flip)


@pytest.mark.parametrize("bad", ["45", "rotate-90", "", "Flipped"])
def test_anything_else_is_refused(bad) -> None:
    with pytest.raises(ValueError):
        parse_transform(bad)
    with pytest.raises(ValueError):
        kanshi_config(bad)


def test_a_turn_that_is_not_a_quarter_is_refused() -> None:
    with pytest.raises(ValueError):
        transform_for(45)


# --- kanshi ----------------------------------------------------------------


@pytest.mark.parametrize("name", TRANSFORMS)
def test_kanshi_turns_every_output_and_reads_back(name) -> None:
    text = kanshi_config(name)
    assert "profile {" in text
    assert f"  output * transform {name}\n" in text
    assert kanshi_transform(text) == name


def test_the_installers_old_kanshi_config_still_reads() -> None:
    old = "# Installed by hadash (--rotate 90). Undo: install.sh --rotate 0.\nprofile {\n  output * transform 90\n}\n"
    assert kanshi_transform(old) == "90"
    assert kanshi_transform("profile {\n}\n") is None


# --- touch -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "matrix"),
    [
        ("normal", "1 0 0 0 1 0"),
        # The right-turn matrix every X touch guide gives ("rotate right").
        ("90", "0 1 0 -1 0 1"),
        ("180", "-1 0 1 0 -1 1"),
        ("270", "0 -1 1 1 0 0"),
        ("flipped", "-1 0 1 0 1 0"),
        ("flipped-90", "0 -1 1 -1 0 1"),
        ("flipped-180", "1 0 0 0 -1 1"),
        ("flipped-270", "0 1 0 1 0 0"),
    ],
)
def test_touch_calibration_follows_each_transform(name, matrix) -> None:
    assert calibration_text(name) == matrix


@pytest.mark.parametrize("name", TRANSFORMS)
def test_a_tap_on_the_glass_lands_on_the_same_spot_of_the_picture(name) -> None:
    """Where the page's top-left corner is drawn on the glass, a tap maps
    back to the page's (0, 0) — for every transform."""
    degrees, flipped = parse_transform(name)
    # The page's top-left corner, drawn: mirrored, then turned clockwise.
    x, y = (1.0, 0.0) if flipped else (0.0, 0.0)
    for _ in range(degrees // 90):
        x, y = 1.0 - y, x
    a, b, c, d, e, f = calibration_matrix(name)
    assert (a * x + b * y + c, d * x + e * y + f) == (0.0, 0.0)


def test_labwc_gets_the_template_plus_the_calibration() -> None:
    out = labwc_config(TEMPLATE, "90")
    assert out.startswith('<?xml version="1.0"?>\n<labwc_config>\n  <core><gap>0</gap></core>\n')
    assert '<device category="touch">' in out
    assert "<calibrationMatrix>0 1 0 -1 0 1</calibrationMatrix>" in out
    assert out.rstrip().endswith("</labwc_config>")
    # Unturned: the template exactly.
    assert labwc_config(TEMPLATE, "normal") == TEMPLATE


# --- wlr-randr ---------------------------------------------------------------


def test_wlr_randrs_plain_listing_gives_the_enabled_outputs() -> None:
    assert parse_outputs(WLR_RANDR.format(transform="90")) == {"HDMI-A-1": "90"}
    assert parse_outputs(WLR_RANDR.format(transform="flipped-270")) == {"HDMI-A-1": "flipped-270"}
    assert parse_outputs("") == {}


# --- the Rotation --------------------------------------------------------------


class FakeDisplay:
    """A compositor that keeps a transform per output, behind wlr-randr."""

    def __init__(self, transform: str = "normal") -> None:
        self.transform = transform
        self.calls: list[list[str]] = []
        self.envs: list[dict] = []

    def run(self, argv, *, env=None, **_kwargs):
        self.calls.append(list(argv))
        self.envs.append(env or {})
        if argv[:1] == ["wlr-randr"] and "--transform" in argv:
            self.transform = argv[argv.index("--transform") + 1]
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, WLR_RANDR.format(transform=self.transform), "")


def _process(proc: Path, pid: int, argv: list[str]) -> None:
    entry = proc / str(pid)
    entry.mkdir(parents=True)
    (entry / "cmdline").write_bytes(b"\0".join(part.encode() for part in argv) + b"\0")


def make(tmp_path, *, compositor="labwc", own_labwc=True, touch=False, transform="normal", clock=None):
    proc = tmp_path / "proc"
    proc.mkdir(parents=True)
    state = tmp_path / "state"
    runtime = tmp_path / "run"
    runtime.mkdir()
    (runtime / "wayland-0").touch()
    (runtime / "wayland-0.lock").touch()
    template = tmp_path / "rc.xml"
    template.write_text(TEMPLATE)
    labwc_dir = state / "display" / "labwc" if own_labwc else Path("/etc/hadash-kiosk/labwc")
    if compositor == "labwc":
        _process(proc, 614, ["/usr/bin/labwc", "-C", str(labwc_dir), "-S", "/usr/lib/hadash-kiosk/hadash-browser"])
    elif compositor == "cage":
        _process(proc, 614, ["/usr/bin/cage", "-d", "--", "/usr/bin/chromium", "--user-data-dir=/var/lib/hadash-kiosk"])
    elif compositor == "desktop":
        _process(proc, 614, ["/usr/bin/labwc"])
    _process(proc, 773, ["kanshi", "-c", str(state / "display" / "kanshi")])
    _process(proc, 774, ["kanshi", "-c", "/etc/hadash-kiosk/kanshi/config"])
    devices = tmp_path / "devices"
    devices.write_text(TOUCH_DEVICE if touch else "")
    display = FakeDisplay(transform)
    signals: list[tuple[int, int]] = []
    now = [0.0]
    rotation = Rotation(
        state,
        environ={"XDG_RUNTIME_DIR": str(runtime)},
        run=display.run,
        which=lambda name: f"/usr/bin/{name}",
        proc=proc,
        input_devices=devices,
        labwc_template=template,
        kill=lambda pid, sig: signals.append((pid, sig)),
        monotonic=clock or (lambda: now[0]),
        uid=Path(proc).stat().st_uid,
    )
    return rotation, display, signals, now


def test_a_setting_turns_the_glass_now_and_writes_kanshi_for_the_next_start(tmp_path) -> None:
    rotation, display, signals, _now = make(tmp_path)
    assert rotation.set("90") == "turned"
    assert display.transform == "90"
    assert ["wlr-randr", "--output", "HDMI-A-1", "--transform", "90"] in display.calls
    # As the kiosk's own user, on its Wayland socket (not the .lock).
    assert display.envs[-1]["WAYLAND_DISPLAY"] == "wayland-0"
    assert kanshi_transform(rotation.kanshi_path.read_text()) == "90"
    # Only the kanshi reading the agent's config is told; the old one is not.
    assert (773, signal.SIGHUP) in signals
    assert (774, signal.SIGHUP) not in signals
    assert rotation.current == "90"


def test_the_setting_survives_a_restart_of_the_agent(tmp_path) -> None:
    rotation, *_ = make(tmp_path)
    rotation.set("flipped-180")
    again = Rotation(tmp_path / "state")
    assert again.wanted == "flipped-180"
    assert json.loads((tmp_path / "state" / "display" / "rotation.json").read_text()) == {
        "transform": "flipped-180"
    }


def test_the_check_puts_back_a_transform_changed_behind_its_back(tmp_path) -> None:
    """A Pi installed before this: its old kanshi (config in /etc) turns an
    output that came back to the install-time value. The check turns it again."""
    rotation, display, _signals, now = make(tmp_path)
    rotation.set("90")
    display.transform = "270"
    assert rotation.check() == "throttled"
    now[0] += 31
    assert rotation.check() == "turned"
    assert display.transform == "90"
    now[0] += 31
    assert rotation.check() == "as-asked"


def test_a_wake_reads_it_back_at_once(tmp_path) -> None:
    rotation, display, _signals, _now = make(tmp_path)
    rotation.set("180")
    display.transform = "normal"  # the monitor came back as a new output
    assert rotation.check(force=True) == "turned"
    assert display.transform == "180"


def test_not_set_leaves_the_glass_as_installed(tmp_path) -> None:
    """The frame CM4 is at 90 by hand; a server with no setting for it must
    never turn it back to 0."""
    rotation, display, _signals, now = make(tmp_path, transform="90")
    assert rotation.set(None) == "unchanged"
    now[0] += 31
    assert rotation.check() == "not-set"
    assert display.transform == "90"
    assert rotation.current == "90"
    assert not any("--transform" in call for call in display.calls)


def test_released_stops_checking_but_turns_nothing(tmp_path) -> None:
    rotation, display, _signals, now = make(tmp_path)
    rotation.set("90")
    assert rotation.set(None) == "released"
    display.transform = "180"
    now[0] += 31
    rotation.check()
    assert display.transform == "180"


def test_a_name_from_nowhere_changes_nothing(tmp_path) -> None:
    rotation, _display, _signals, _now = make(tmp_path)
    assert rotation.set("sideways") == "refused"
    assert rotation.wanted is None
    assert not rotation.kanshi_path.exists()


def test_touch_follows_under_labwc_reading_the_agents_config(tmp_path) -> None:
    rotation, _display, signals, _now = make(tmp_path, touch=True)
    rotation.set("270")
    rc = (rotation.labwc_dir / "rc.xml").read_text()
    assert "<calibrationMatrix>0 -1 1 1 0 0</calibrationMatrix>" in rc
    assert (614, signal.SIGHUP) in signals
    assert rotation.report() == {
        "display_transform": "270", "rotate_ok": True, "rotate_why_not": None, "touch_follows": True,
    }
    # Back to normal: the template exactly, and labwc told again.
    signals.clear()
    rotation.set("normal")
    assert (rotation.labwc_dir / "rc.xml").read_text() == TEMPLATE
    assert (614, signal.SIGHUP) in signals


def test_touch_does_not_follow_on_a_pi_reading_labwc_from_etc_or_under_cage(tmp_path) -> None:
    old, *_ = make(tmp_path / "old", touch=True, own_labwc=False)
    assert old.touch_follows() is False
    cage, *_ = make(tmp_path / "cage", compositor="cage", touch=True)
    assert cage.touch_follows() is False
    assert cage.can_rotate
    none, *_ = make(tmp_path / "none")
    assert none.touch_follows() is None


def test_a_desktops_own_compositor_is_the_desktops_to_turn(tmp_path) -> None:
    rotation, display, _signals, _now = make(tmp_path, compositor="desktop")
    assert rotation.why_not() == "no-kiosk-compositor"
    assert rotation.set("90") == "no-kiosk-compositor"
    assert display.calls == []
    assert rotation.report()["rotate_ok"] is False


def test_without_wlr_randr_it_says_so(tmp_path) -> None:
    rotation, *_ = make(tmp_path)
    rotation._which = lambda name: None
    assert rotation.why_not() == "no-wlr-randr"
    assert rotation.report()["rotate_ok"] is False
