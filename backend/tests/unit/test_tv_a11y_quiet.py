"""The app's key service is let go before the server stops the app (adb.quiet_key_service).

On Android 11 an app stopped while its accessibility service is bound can take the
system down: the living room Shield's system_server died ("Service not registered:
AccessibilityServiceConnection", onNullBinding) at a deploy's force-stop, 2026-11-27.
"""

from __future__ import annotations

import asyncio
import shlex

import pytest

from homeframe.tv import adb

OURS = adb.key_service(adb.PACKAGE)
OTHER = "com.example.reader/com.example.reader.Service"


class Shield:
    """A TV over adb whose accessibility manager lets a service go `lag` dumpsys looks
    after it is disabled (`lag=None`: never)."""

    def __init__(self, enabled: str, lag: int | None = 0, fail_install: bool = False) -> None:
        self.enabled = enabled
        self.bound = {x for x in enabled.split(":") if x and x != "null"}
        self.lag = lag
        self.fail_install = fail_install
        self.calls: list[str] = []
        self.stopped_bound: list[str] = []

    def _enabled(self) -> list[str]:
        return [x for x in self.enabled.split(":") if x and x != "null"]

    def _stop(self, what: str) -> None:
        if OURS in self.bound:
            self.stopped_bound.append(what)
        self.bound.discard(OURS)  # its process is gone

    async def __call__(self, *args: str, timeout: float = 30) -> str:
        line = " ".join(args)
        self.calls.append(line)
        if args[2] == "install":
            self._stop("install")
            if self.fail_install:
                return "Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]"
            return "Success"
        cmd = args[3]
        if cmd == "settings get secure enabled_accessibility_services":
            return self.enabled
        if cmd.startswith("settings put secure enabled_accessibility_services "):
            self.enabled = shlex.split(cmd)[-1]
            if OURS in self._enabled():
                self.bound.add(OURS)
        elif cmd == "dumpsys accessibility":
            if OURS not in self._enabled() and OURS in self.bound:
                if self.lag is not None:
                    if self.lag == 0:
                        self.bound.discard(OURS)
                    else:
                        self.lag -= 1
            bound = ",".join(sorted(self.bound))
            return f"     Bound services:{{{bound}}}\n     Crashed services:{{}}]\n"
        elif cmd.startswith("am force-stop ") or cmd.startswith("am start -S "):
            self._stop(cmd)
        elif cmd.startswith("cmd package compile"):
            return "Success"
        return ""


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(adb, "QUIET_POLL", 0.0)


def _run(shield: Shield, monkeypatch, coro):
    monkeypatch.setattr(adb, "_run", shield)
    return asyncio.run(coro)


def test_our_service_is_disabled_and_waited_for_others_kept(monkeypatch) -> None:
    shield = Shield(f"{OTHER}:{OURS}", lag=2)
    assert _run(shield, monkeypatch, adb.quiet_key_service("tv:5555")) == "unbound"
    assert shield.enabled == OTHER
    assert OURS not in shield.bound
    assert sum("dumpsys accessibility" in c for c in shield.calls) == 3, "waited for it to go"


def test_nothing_is_changed_when_it_is_not_enabled(monkeypatch) -> None:
    shield = Shield(OTHER)
    assert _run(shield, monkeypatch, adb.quiet_key_service("tv:5555")) == "off"
    assert not any("settings put" in c for c in shield.calls)


def test_a_service_that_never_lets_go_is_given_up_on(monkeypatch) -> None:
    monkeypatch.setattr(adb, "QUIET_TIMEOUT", 0.0)
    shield = Shield(OURS, lag=None)
    assert _run(shield, monkeypatch, adb.quiet_key_service("tv:5555")) == "still_bound"
    assert shield.enabled == "null"


@pytest.mark.parametrize("reopen", [False, True])
def test_an_install_never_stops_the_app_with_its_key_service_bound(monkeypatch, reopen) -> None:
    shield = Shield(f"{OTHER}:{OURS}", lag=1)
    _run(shield, monkeypatch, adb.install("tv:5555", "homeframe.apk", reopen=reopen))
    assert shield.stopped_bound == []
    # ...and turned back on after, the TV's other service kept.
    assert shield.enabled.split(":") == [OTHER, OURS]
    assert OURS in shield.bound


def test_a_failed_install_turns_the_key_service_back_on(monkeypatch) -> None:
    shield = Shield(f"{OTHER}:{OURS}", fail_install=True)
    with pytest.raises(adb.AdbError):
        _run(shield, monkeypatch, adb.install("tv:5555", "homeframe.apk"))
    assert shield.enabled.split(":") == [OTHER, OURS]
    assert shield.stopped_bound == []


def test_compile_ahead_alone_lets_the_service_go_before_its_stop(monkeypatch) -> None:
    shield = Shield(OURS)
    assert _run(shield, monkeypatch, adb.compile_ahead("tv:5555")) is True
    assert shield.stopped_bound == []
