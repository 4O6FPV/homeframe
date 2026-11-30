"""The TV app is compiled ahead of time on install (adb.compile_ahead)."""

import asyncio

from homeframe.tv import adb


def _fake(monkeypatch, fail: str = ""):
    calls: list[str] = []

    async def run(*args: str, timeout: float = 30) -> str:
        cmd = " ".join(args)
        calls.append(cmd)
        if fail and fail in cmd:
            raise adb.AdbError("refused")
        if " install " in f" {cmd} ":
            return "Performing Streamed Install\nSuccess"
        if "settings get secure enabled_accessibility_services" in cmd:
            return "null"
        return "Success"

    monkeypatch.setattr(adb, "_run", run)
    return calls


def test_install_compiles_from_the_profile_then_restarts_before_the_grants(monkeypatch) -> None:
    calls = _fake(monkeypatch)
    asyncio.run(adb.install("tv:5555", "/x.apk", "app.homeframe.tv"))
    order = [next(i for i, c in enumerate(calls) if key in c) for key in (
        " install -r ", "INSTALL_PROFILE", "compile -f -m speed-profile app.homeframe.tv",
        "force-stop app.homeframe.tv", "put secure enabled_accessibility_services")]
    assert order == sorted(order)


def test_a_tv_that_refuses_to_compile_still_gets_its_grants(monkeypatch) -> None:
    calls = _fake(monkeypatch, fail="cmd package compile")
    asyncio.run(adb.install("tv:5555", "/x.apk", "app.homeframe.tv"))
    assert not any("force-stop" in c for c in calls)
    assert any("appops set app.homeframe.tv SYSTEM_ALERT_WINDOW allow" in c for c in calls)
