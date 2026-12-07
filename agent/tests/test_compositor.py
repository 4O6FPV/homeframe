"""compositor.py (#189): labwc killed by a signal at every start, and the
kiosk run under cage instead: when, how, and when labwc gets another try."""

from __future__ import annotations

import json
from pathlib import Path

from hadash_agent.compositor import LOOKS, MARKER, Fallback

CRASHING = "kiosk-crashing:SIGSEGV"


def machine(tmp_path: Path, *, reads_marker: bool = True, boot: str = "boot-1", **kwargs):
    dropin = tmp_path / "20-hadash-kiosk-labwc.conf"
    dropin.write_text(
        "[Service]\nExecStart=/bin/sh -c 'f=/var/lib/hadash-agent/display/"
        + (MARKER if reads_marker else "labwc")
        + "; exec labwc'\n"
    )
    labwc = tmp_path / "labwc"
    if not labwc.exists():
        labwc.write_text("program, as shipped")
    kwargs.setdefault("version", "0.6.0")
    return Fallback(
        tmp_path / "state", dropin=dropin, labwc=labwc, boot=lambda: boot,
        clock=lambda: 1_800_000_000.0, **kwargs,
    )


def test_labwc_dying_of_a_signal_at_every_start_is_replaced_by_cage(tmp_path: Path) -> None:
    fallback = machine(tmp_path)
    for _ in range(LOOKS - 1):
        assert fallback.consider(CRASHING) is None, "not on one look"
    written = fallback.consider(CRASHING)
    assert written and written["compositor"] == "cage"
    assert written["why"] == "labwc was killed by SIGSEGV at every start"
    kept = json.loads((tmp_path / "state" / "display" / MARKER).read_text())
    assert kept == written == fallback.active()
    # Said once: the kiosk is on its way to cage.
    for _ in range(LOOKS):
        assert fallback.consider(CRASHING) is None


def test_the_looks_must_be_in_a_row(tmp_path: Path) -> None:
    fallback = machine(tmp_path)
    for _ in range(LOOKS - 1):
        fallback.consider(CRASHING)
    fallback.consider(None)  # a report that did not find the loop
    assert fallback.consider(CRASHING) is None
    assert fallback.active() is None


def test_a_kiosk_that_exits_without_a_signal_is_not_labwcs_crash(tmp_path: Path) -> None:
    fallback = machine(tmp_path)
    for _ in range(LOOKS * 2):
        assert fallback.consider("kiosk-crashing:exit-1") is None
    assert fallback.active() is None


def test_a_pi_whose_labwc_worked_this_boot_is_never_switched(tmp_path: Path) -> None:
    fallback = machine(tmp_path)
    fallback.note_working("labwc")
    for _ in range(LOOKS * 2):
        assert fallback.consider(CRASHING) is None
    assert fallback.active() is None
    # Known to an agent started again in the same boot...
    again = machine(tmp_path)
    for _ in range(LOOKS * 2):
        assert again.consider(CRASHING) is None
    # ...and not held against labwc in the next one.
    next_boot = machine(tmp_path, boot="boot-2")
    for _ in range(LOOKS - 1):
        next_boot.consider(CRASHING)
    assert next_boot.consider(CRASHING) is not None


def test_a_browser_answering_under_cage_says_nothing_about_labwc(tmp_path: Path) -> None:
    fallback = machine(tmp_path)
    fallback.note_working("cage")
    fallback.note_working(None)
    for _ in range(LOOKS - 1):
        fallback.consider(CRASHING)
    assert fallback.consider(CRASHING) is not None


def test_a_drop_in_from_before_is_left_alone_and_nothing_is_claimed(tmp_path: Path) -> None:
    """It does not read the file: writing it would change nothing, and the
    agent would say "cage" about a kiosk still crashing under labwc."""
    fallback = machine(tmp_path, reads_marker=False)
    for _ in range(LOOKS * 2):
        assert fallback.consider(CRASHING) is None
    assert fallback.active() is None


def test_labwc_gets_another_try_after_an_update_and_not_at_every_boot(tmp_path: Path) -> None:
    fallback = machine(tmp_path)
    for _ in range(LOOKS):
        fallback.consider(CRASHING)
    assert fallback.active() is not None
    # The same agent and the same labwc, another boot: cage stays.
    assert machine(tmp_path, boot="boot-2").expire() is False
    assert machine(tmp_path, boot="boot-2").active() is not None
    # A new agent: labwc is tried again.
    newer = machine(tmp_path, boot="boot-3", version="0.6.1")
    assert newer.expire() is True and newer.active() is None
    # And a new labwc program.
    for _ in range(LOOKS):
        newer.consider(CRASHING)
    assert newer.active() is not None
    (tmp_path / "labwc").write_text("program, after an OS update, a different size")
    upgraded = machine(tmp_path, boot="boot-4", version="0.6.1")
    assert upgraded.expire() is True and upgraded.active() is None
