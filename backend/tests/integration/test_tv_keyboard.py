"""A TV whose default keyboard draws nothing (Google TV's phone bridge): the TV says
which input method it has, the admin's TV page sees it, and "Use the on-screen
keyboard" sets Gboard (or Leanback) back over ADB, only when asked. adb is
scripted: no TV is touched."""

from __future__ import annotations

import json

import pytest

from homeframe.tv import adb, devices, keyboards
from homeframe.tv import store as db

BRIDGE = "com.google.android.tv.remote.service/.ImeBridgeService"
GBOARD = "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"
LEANBACK = "com.google.android.leanback.ime/com.google.leanback.ime.LeanbackImeService"


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


@pytest.mark.parametrize(("ime", "on_screen"), [
    (GBOARD, True), (LEANBACK, True), (BRIDGE, False),
    ("com.nvidia.shield.remote.server/com.nvidia.beyonder.services.inputmethodmonitor.BeyonderIME",
     False),
    ("com.google.android.tts/com.google.android.apps.speech.tts.googletts.settings.asr.voiceime."
     "VoiceInputMethodService", False),
    ("", False), (None, False),
])
def test_which_keyboards_draw_on_the_screen(ime, on_screen) -> None:
    assert keyboards.draws_on_screen(ime) is on_screen


def test_gboard_is_preferred_then_leanback() -> None:
    assert keyboards.pick([BRIDGE, LEANBACK, GBOARD]) == GBOARD
    assert keyboards.pick([BRIDGE, LEANBACK]) == LEANBACK
    assert keyboards.pick([BRIDGE]) is None


def _office(admin) -> None:
    assert admin.post("/api/tv-hub/tvs",
                      json={"id": "office", "room": "office", "name": "Office"}).status_code == 200


def _report(ime: str | None) -> None:
    db.x("update tvs set state = ? where id = ?",
         json.dumps({"keyboard": ime} if ime is not None else {}), "office")


def test_the_admin_sees_a_tv_that_types_on_a_phone(admin_client) -> None:
    _office(admin_client)
    assert admin_client.get("/api/tv-hub/tvs/office").json()["keyboard"] is None  # an older app
    _report(BRIDGE)
    assert admin_client.get("/api/tv-hub/tvs/office").json()["keyboard"] == {
        "default": BRIDGE, "on_screen": False}
    _report(GBOARD)
    assert admin_client.get("/api/tv-hub/tvs/office").json()["keyboard"]["on_screen"] is True


def test_use_the_on_screen_keyboard_sets_gboard_over_adb(admin_client, monkeypatch) -> None:
    _office(admin_client)
    _report(BRIDGE)
    seen: list[str] = []
    current = {"ime": BRIDGE}

    async def target(*_args, **_kwargs):
        return "10.0.0.5:5555"

    async def shell(_target: str, cmd: str, timeout: float = 30) -> str:
        seen.append(cmd)
        if cmd == "ime list -a -s":
            return "\n".join([GBOARD, BRIDGE, LEANBACK])
        if cmd.startswith("ime set "):
            current["ime"] = cmd.removeprefix("ime set ").strip("'")
        if cmd == "settings get secure default_input_method":
            return current["ime"] + "\n"
        return ""

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(adb, "shell", shell)
    r = admin_client.post("/api/tv-hub/tvs/office/adb/keyboard", json={})
    assert r.status_code == 200, r.text
    assert r.json() == {"keyboard": GBOARD}
    assert f"ime set {GBOARD}" in seen and f"ime enable {GBOARD}" in seen
    assert admin_client.get("/api/tv-hub/tvs/office").json()["keyboard"] == {
        "default": GBOARD, "on_screen": True}


def test_a_tv_without_an_on_screen_keyboard_says_so(admin_client, monkeypatch) -> None:
    _office(admin_client)

    async def target(*_args, **_kwargs):
        return "10.0.0.5:5555"

    async def shell(_target: str, cmd: str, timeout: float = 30) -> str:
        return BRIDGE if cmd == "ime list -a -s" else ""

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(adb, "shell", shell)
    r = admin_client.post("/api/tv-hub/tvs/office/adb/keyboard", json={})
    assert r.status_code == 409
    assert "no on-screen keyboard" in r.text
