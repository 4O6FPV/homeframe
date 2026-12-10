"""Restart totals (#134): every way the screen put itself back, counted.

A wall that heals itself looks fine on every morning it is looked at; the
totals are what let the admin see that it keeps needing to.
"""

from __future__ import annotations

import json
import types

from hadash_agent.kiosk import KioskController
from hadash_agent.restarts import RestartLedger, unit_nrestarts


def ledger(tmp_path, **kwargs):
    kwargs.setdefault("wifi_counter", tmp_path / "wifi-resets")
    kwargs.setdefault("boot", lambda: "boot-1")
    kwargs.setdefault("clock", lambda: 1_700_000_000.0)
    return RestartLedger(tmp_path / "restarts.json", **kwargs)


def test_a_restart_is_counted_kept_and_reported(tmp_path) -> None:
    book = ledger(tmp_path)
    book.note("kiosk", "the page stopped answering for 95 s")
    book.note("kiosk", "again")
    again = ledger(tmp_path)  # a reboot later
    assert again.report() == {
        "restarts": {"kiosk": 2},
        "last_restart": {"kind": "kiosk", "reason": "again", "at": 1_700_000_000},
    }


def test_unknown_kinds_are_not_counted_and_reasons_are_cut(tmp_path) -> None:
    book = ledger(tmp_path)
    book.note("bogus", "nope")
    book.note("reboot", "x" * 500)
    assert book.counts == {"reboot": 1}
    assert book.last is not None
    assert len(book.last["reason"]) == 200


def test_a_junk_file_starts_from_zero(tmp_path) -> None:
    (tmp_path / "restarts.json").write_text(
        json.dumps({"counts": {"kiosk": "many", "agent": -1, "wifi": 2, "bogus": 3}})
    )
    assert ledger(tmp_path).counts == {"wifi": 2}


def test_an_agent_that_died_in_this_boot_is_one_agent_restart(tmp_path) -> None:
    marker = tmp_path / "agent-running"
    book = ledger(tmp_path)
    assert book.agent_started(marker) is False  # first start ever
    # No clean stop, and started again in the same boot: a crash or a kill.
    assert ledger(tmp_path).agent_started(marker) is True
    assert ledger(tmp_path).counts == {"agent": 1}


def test_a_clean_stop_or_a_new_boot_is_not_an_agent_restart(tmp_path) -> None:
    marker = tmp_path / "agent-running"
    book = ledger(tmp_path)
    book.agent_started(marker)
    RestartLedger.agent_stopped(marker)
    assert ledger(tmp_path).agent_started(marker) is False
    # The machine went down with the agent (a power cut): not the agent's.
    assert ledger(tmp_path, boot=lambda: "boot-2").agent_started(marker) is False
    assert ledger(tmp_path).counts == {}


def test_the_wifi_keepers_resets_are_picked_up_once(tmp_path) -> None:
    counter = tmp_path / "wifi-resets"
    counter.write_text("2\n")
    book = ledger(tmp_path)
    book.refresh()
    assert book.counts == {"wifi": 2}
    assert book.last is not None and book.last["kind"] == "wifi"
    book.refresh()
    assert book.counts == {"wifi": 2}, "the same total is the same resets"
    counter.write_text("3\n")
    ledger(tmp_path).refresh()
    assert ledger(tmp_path).counts == {"wifi": 3}


def test_a_garbled_wifi_file_counts_nothing(tmp_path) -> None:
    (tmp_path / "wifi-resets").write_text("lots")
    book = ledger(tmp_path)
    book.refresh()
    assert book.counts == {}


def test_systemds_browser_restarts_count_as_app_across_boots(tmp_path) -> None:
    seen = {"n": 2}
    boot = {"id": "boot-1"}
    mono = {"t": 0.0}
    book = ledger(
        tmp_path,
        unit_restarts=lambda: seen["n"],
        boot=lambda: boot["id"],
        monotonic=lambda: mono["t"],
    )
    book.refresh()
    assert book.counts == {"app": 2}
    seen["n"] = 3
    book.refresh()
    assert book.counts == {"app": 2}, "asked at most every five minutes"
    mono["t"] += 301
    book.refresh()
    assert book.counts == {"app": 3}
    # A new boot: NRestarts counts from zero again.
    boot["id"], seen["n"] = "boot-2", 1
    mono["t"] += 301
    book.refresh()
    assert book.counts == {"app": 4}


def test_unit_nrestarts_reads_systemctl_show() -> None:
    calls = []

    def runner(argv, **_k):
        calls.append(argv)
        return types.SimpleNamespace(returncode=0, stdout="4\n")

    assert unit_nrestarts("hadash-kiosk.service", user_service=False, runner=runner) == 4
    assert calls == [["systemctl", "show", "-p", "NRestarts", "--value", "hadash-kiosk.service"]]
    refused = lambda *_a, **_k: types.SimpleNamespace(returncode=1, stdout="")
    assert unit_nrestarts("x", user_service=True, runner=refused) is None


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_watchdogs_browser_restart_is_counted_with_its_reason(tmp_path) -> None:
    book = ledger(tmp_path)
    clock = _Clock()
    ok = lambda *_a, **_k: types.SimpleNamespace(returncode=0)

    def opener(_url, _timeout, method="GET"):
        raise OSError("connection refused")

    kiosk = KioskController(
        runner=ok, opener=opener, clock=clock, restarts=book, uptime=lambda: 3600.0
    )
    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restarted"
    assert book.counts == {"kiosk": 1}
    assert book.last is not None
    assert "browser stopped answering" in book.last["reason"]


def test_a_restart_for_new_flags_is_not_counted(tmp_path) -> None:
    book = ledger(tmp_path)
    ok = lambda *_a, **_k: types.SimpleNamespace(returncode=0)
    kiosk = KioskController(runner=ok, restarts=book, uptime=lambda: 3600.0)
    assert kiosk.restart() is True
    assert book.counts == {}


def test_the_watchdogs_reboot_is_counted(tmp_path) -> None:
    book = ledger(tmp_path)
    clock = _Clock()

    def opener(_url, _timeout, method="GET"):
        raise OSError("connection refused")

    kiosk = KioskController(
        restart_strategy="reboot", opener=opener, clock=clock, restarts=book,
        uptime=lambda: 3600.0,
    )
    (tmp_path / "run").mkdir()
    kiosk.RESTART_REQUEST = str(tmp_path / "run" / "kiosk-restart")
    kiosk.check()
    clock.now = 200.0
    assert kiosk.check() == "restarted"
    assert book.counts == {"reboot": 1}


def test_how_the_kiosk_ended_is_read_from_systemd() -> None:
    """#189: a compositor killed by SIGSEGV at every start."""
    from types import SimpleNamespace

    from hadash_agent.restarts import unit_last_exit

    def answers(text, returncode=0):
        return lambda argv, **_k: SimpleNamespace(stdout=text, returncode=returncode)

    ask = {"user_service": False}
    assert unit_last_exit(
        "hadash-kiosk.service", runner=answers("Result=signal\nExecMainStatus=11\n"), **ask
    ) == "killed by SIGSEGV"
    assert unit_last_exit(
        "hadash-kiosk.service", runner=answers("Result=core-dump\nExecMainStatus=6\n"), **ask
    ) == "killed by SIGABRT"
    assert unit_last_exit(
        "hadash-kiosk.service", runner=answers("Result=exit-code\nExecMainStatus=1\n"), **ask
    ) == "exited with status 1"
    assert unit_last_exit(
        "hadash-kiosk.service", runner=answers("Result=success\nExecMainStatus=0\n"), **ask
    ) is None
    assert unit_last_exit("hadash-kiosk.service", runner=answers("", 1), **ask) is None


def test_an_app_restart_says_how_the_kiosk_ended(tmp_path) -> None:
    book = ledger(
        tmp_path, unit_restarts=lambda: 4, unit_exit=lambda: "killed by SIGSEGV",
        boot=lambda: "boot-1",
    )
    book.refresh()
    assert book.counts == {"app": 4}
    assert book.last["reason"] == "the kiosk was killed by SIGSEGV and systemd started it again"


def test_a_browser_stopped_on_request_is_counted_as_asked(tmp_path) -> None:
    seen = {"n": 0}
    mono = {"t": 0.0}
    book = ledger(tmp_path, unit_restarts=lambda: seen["n"], monotonic=lambda: mono["t"])
    book.refresh()
    ok = lambda *_a, **_k: types.SimpleNamespace(returncode=0)
    kiosk = KioskController(runner=ok, restarts=book, uptime=lambda: 60.0, user_service=False)
    assert kiosk.restart_for_flags() is True
    seen["n"] = 1
    mono["t"] += 301
    book.refresh()
    assert book.counts == {"app": 1}
    assert book.last["reason"].startswith("after asked")


def test_a_failure_beside_an_asked_restart_stays_a_failure(tmp_path) -> None:
    seen = {"n": 0}
    mono = {"t": 0.0}
    book = ledger(tmp_path, unit_restarts=lambda: seen["n"], monotonic=lambda: mono["t"])
    book.refresh()
    book.expect_restart("flags")
    seen["n"] = 2
    mono["t"] += 301
    book.refresh()
    assert book.counts == {"app": 2}
    assert not book.last["reason"].startswith("after asked")


def test_an_old_request_is_not_taken_for_a_later_crash(tmp_path) -> None:
    seen = {"n": 0}
    mono = {"t": 0.0}
    book = ledger(tmp_path, unit_restarts=lambda: seen["n"], monotonic=lambda: mono["t"])
    book.refresh()
    book.expect_restart("flags")
    seen["n"] = 1
    mono["t"] += 3600
    book.refresh()
    assert not book.last["reason"].startswith("after asked")
