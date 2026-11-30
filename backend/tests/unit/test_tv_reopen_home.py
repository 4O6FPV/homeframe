"""An update puts Home back at once when Homeframe was in front (adb.install reopen)."""

import asyncio

from homeframe.tv import adb

PKG = "app.homeframe.tv"
HOME = "  mFocusedApp=ActivityRecord{cde194c u0 app.homeframe.tv/.HomeActivity t1574}"
YOUTUBE = "  mFocusedApp=ActivityRecord{1 u0 com.google.android.youtube.tv/.MainActivity t9}"
DREAM = "  mFocusedApp=ActivityRecord{2 u0 app.homeframe.tv/android.service.dreams.DreamActivity}"


def test_in_front_is_homeframe_or_nothing_never_an_app_someone_chose() -> None:
    assert adb.in_front(HOME, PKG)
    assert adb.in_front("  mFocusedApp=null", PKG)
    assert adb.in_front("", PKG)
    assert not adb.in_front(YOUTUBE, PKG)


def test_under_the_screensaver_the_tvs_report_says_what_is_underneath() -> None:
    assert adb.in_front(DREAM, PKG, PKG)
    assert adb.in_front(DREAM, PKG, "")
    assert not adb.in_front(DREAM, PKG, "com.google.android.youtube.tv")


def _fake(monkeypatch):
    calls: list[str] = []

    async def run(*args: str, timeout: float = 30) -> str:
        cmd = " ".join(args)
        calls.append(cmd)
        if " install " in f" {cmd} ":
            return "Success"
        if "enabled_accessibility_services" in cmd:
            return "null"
        return "Success"

    monkeypatch.setattr(adb, "_run", run)
    return calls


def test_reopen_starts_home_right_after_the_install_and_with_the_compile_stop(monkeypatch) -> None:
    calls = _fake(monkeypatch)
    asyncio.run(adb.install("tv:5555", "/x.apk", PKG, reopen=True))
    at = lambda key: next(i for i, c in enumerate(calls) if key in c)  # noqa: E731
    assert at(" install -r ") < at(f"am start -n {PKG}/.HomeActivity") < at("compile -f")
    assert at("compile -f") < at(f"am start -S -n {PKG}/.HomeActivity") < at("SYSTEM_ALERT_WINDOW")
    assert not any("force-stop" in c for c in calls)


def test_without_reopen_nothing_is_brought_forward(monkeypatch) -> None:
    calls = _fake(monkeypatch)
    asyncio.run(adb.install("tv:5555", "/x.apk", PKG))
    assert not any("am start" in c for c in calls)
    assert any(f"force-stop {PKG}" in c for c in calls)
