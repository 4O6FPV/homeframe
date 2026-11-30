"""The end of the recovery ladder: counted on disk, entered once, spaced out."""

from hadash_agent.safemode import (
    SAFE_FLAGS,
    SAFE_REBOOT_GAP,
    RecoveryLedger,
    with_safe_flags,
)


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def test_three_reboots_in_two_hours_enter_safe_mode(tmp_path):
    clock = Clock()
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=clock)
    assert ledger.note_reboot() is False
    clock.t += 1200
    assert ledger.note_reboot() is False
    clock.t += 1200
    assert ledger.note_reboot() is True
    assert ledger.safe


def test_spread_out_reboots_never_add_up(tmp_path):
    clock = Clock()
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=clock)
    for _ in range(6):
        ledger.note_reboot()
        clock.t += 3 * 3600
    assert not ledger.safe


def test_the_count_survives_the_reboot_it_counts(tmp_path):
    clock = Clock()
    path = tmp_path / "recovery.json"
    for _ in range(2):
        RecoveryLedger(path, clock=clock).note_reboot()  # a fresh agent each boot
        clock.t += 600
    assert RecoveryLedger(path, clock=clock).note_reboot() is True
    assert RecoveryLedger(path, clock=clock).safe


def test_safe_mode_spaces_reboots_and_an_admin_clears_it(tmp_path):
    clock = Clock()
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=clock)
    for _ in range(3):
        ledger.note_reboot()
    assert not ledger.may_reboot()
    clock.t += SAFE_REBOOT_GAP
    assert ledger.may_reboot()
    ledger.leave()
    assert not ledger.safe and ledger.may_reboot()


def test_safe_flags_ride_on_top_of_the_served_ones():
    assert with_safe_flags(["--enable-features=X", "--disable-gpu"]) == [
        "--enable-features=X", "--disable-gpu", "--disable-gpu-compositing",
    ]
    assert with_safe_flags(None) == list(SAFE_FLAGS)


def test_a_corrupt_ledger_is_an_empty_one(tmp_path):
    path = tmp_path / "recovery.json"
    path.write_text("{not json")
    assert not RecoveryLedger(path).safe


def test_a_clock_set_back_does_not_make_old_reboots_recent(tmp_path):
    """A Pi has no clock of its own. Reboots stamped before the clock was set
    back a day must not count as recent, or two ordinary reboots tip a
    healthy screen into safe mode (resilience drill 2026-11-30)."""
    clock = Clock()
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=clock)
    ledger.note_reboot()
    clock.t += 600
    ledger.note_reboot()
    clock.t -= 86_400  # NTP (or a missing NTP) moves the clock back a day
    assert ledger.note_reboot() is False
    assert not ledger.safe


def test_a_safe_mode_screen_may_reboot_after_the_clock_went_back(tmp_path):
    clock = Clock()
    ledger = RecoveryLedger(tmp_path / "recovery.json", clock=clock)
    for _ in range(3):
        ledger.note_reboot()
        clock.t += 60
    assert ledger.safe
    assert not ledger.may_reboot()
    clock.t -= 86_400
    assert ledger.may_reboot()
