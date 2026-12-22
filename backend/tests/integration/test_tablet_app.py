"""The Homeframe tablet app: its report, its setup over ADB, its store, its updates.

adb itself is scripted (no tablet is touched): every command the server would
send is recorded and asserted, the way the TV setup's tests do. Pinned:

- an `android` report is kept beside `health` and served to the admin, a Pi's
  report (no platform) is a Pi's, and lockdown and the charger are events;
- the first app report on a Fully panel makes it an agent and the Fully
  bridge lets go of it, keeping the password for the way back;
- the tablet's APKs are their own store, never the TVs';
- provisioning hands over a token that is never in a response, a log line or
  a file on disk, and a refused hand-over leaves the old token working;
- the device-owner step refuses, with the reason, on a tablet with accounts —
  and never repeats an account's name;
- one ADB operation per tablet at a time, and update-when-idle waits for idle.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

import pytest

from homeframe.panels import android
from homeframe.tv import adb, deploy
from tests.conftest import AdminClient, without_session
from tests.doubles.recording_log import RecordingLog

APK = b"PK\x03\x04" + b"\x00" * 64


@pytest.fixture(autouse=True)
def tablet_data(tmp_path, monkeypatch):
    # A tablet that does not answer at its address makes the server look for the
    # port wireless debugging moved to (adb.find_wireless_port): a TCP connect to
    # each of 31,000 ports. A report starts that check in the background, so any
    # test here can. The made-up tablet is no machine: no port is open. Without
    # this the scan went out on the real network from the test host, each port
    # waiting out its timeout (the CI runner's egress log, 2026-11-30).
    async def no_open_port(ip: str, port: int, gate) -> None:
        return None

    monkeypatch.setattr(adb, "_open", no_open_port)
    monkeypatch.setenv("HOMEFRAME_TABLET_DATA", str(tmp_path / "tablet"))
    monkeypatch.setenv("HOMEFRAME_TABLET_APK_DIR", str(tmp_path / "no-bundle"))
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    yield
    android._queue.clear()


class FakeAdb:
    """adb answers by the first key found in its joined arguments; every call kept."""

    def __init__(self, answers: dict[str, str | Exception] | None = None) -> None:
        self.answers = {
            "connect": "connected to 10.0.0.7:37123",
            "get-state": "device",
            "install": "Performing Streamed Install\nSuccess",
            "ro.build.version.sdk": "34",
            "settings get global adb_allowed_connection_time": "0",
            "ProvisionActivity": (
                "Starting: Intent { cmp=app.homeframe.tablet/.ProvisionActivity (has extras) }"
            ),
            **(answers or {}),
        }
        self.calls: list[str] = []

    async def __call__(self, *args: str, timeout: float = 30) -> str:
        line = " ".join(args)
        self.calls.append(line)
        # The most specific key wins ("connect" is inside "adb_allowed_connection_time").
        for key, answer in sorted(self.answers.items(), key=lambda item: -len(item[0])):
            if key in line:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return ""

    def shells(self) -> list[str]:
        return [call.split(" shell ", 1)[1] for call in self.calls if " shell " in call]


@pytest.fixture
def fake_adb(monkeypatch) -> FakeAdb:
    fake = FakeAdb()
    monkeypatch.setattr(adb, "_run", fake)
    return fake


def _tablet(admin: AdminClient, panel_id: str = "hall") -> str:
    """A registered agent panel and its device token."""
    assert (
        admin.post("/api/panels", json={"id": panel_id, "name": "Hall tablet"}).status_code == 201
    )
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _report(admin: AdminClient, token: str, **body) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


ANDROID = {
    "platform": "android",
    "screen_state": "on",
    "agent_version": "0.1.0",
    "battery": 63,
    "plugged": True,
    "battery_temp_c": 31.5,
    "battery_health": "GOOD",
    "lockdown": "home_app",
    "app_foreground": True,
}


# --- the report -----------------------------------------------------------------


def test_an_android_report_is_kept_and_served(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID)
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["kind"] == "agent"
    assert panel["platform"] == "android"
    seen = panel["android"]
    assert seen["battery"] == 63 and seen["plugged"] is True
    assert seen["battery_temp_c"] == 31.5 and seen["battery_health"] == "good"
    assert seen["lockdown"] == "home_app" and seen["app_foreground"] is True
    assert seen["reported_at"]
    assert panel["health"]["agent_version"] == "0.1.0"
    assert (panel["charge_low"], panel["charge_high"], panel["charger_switch"]) == (40, 80, None)


def test_a_report_without_a_platform_is_a_pi(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, screen_state="on", agent_version="0.2.4")
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["platform"] == "pi"
    assert panel["android"] is None


def test_an_agent_on_an_x86_processor_is_a_mini_pc(admin_client: AdminClient) -> None:
    """The Pi's agent runs a mini PC too: the processor it reports says which."""
    token = _tablet(admin_client)
    pc = {"model": "Example NUC", "arch": "x86_64", "gpu": "i915"}
    _report(admin_client, token, screen_state="on", agent_version="0.6.4", hardware=pc)
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["platform"] == "pc"
    assert panel["android"] is None
    # A report that leaves the hardware out does not turn it back into a Pi,
    # and the PC is still told which way up to draw (the agent's, not the app's).
    told = _report(admin_client, token, screen_state="on", agent_version="0.6.4")
    assert admin_client.get("/api/panels/hall").json()["platform"] == "pc"
    assert "rotation" in told


def test_an_agent_on_an_arm_processor_is_a_pi(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    pi = {"model": "Raspberry Pi 5 Model B Rev 1.0", "arch": "aarch64"}
    told = _report(admin_client, token, screen_state="on", agent_version="0.6.4", hardware=pi)
    assert admin_client.get("/api/panels/hall").json()["platform"] == "pi"
    assert "rotation" in told


def test_lockdown_and_the_charger_are_events_once_per_change(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID)
    _report(admin_client, token, **ANDROID)
    _report(admin_client, token, **{**ANDROID, "plugged": False})
    _report(admin_client, token, **{**ANDROID, "plugged": False, "lockdown": "device_owner"})
    events = admin_client.get("/api/panels/hall/events").json()["events"]
    mine = [event for event in events if event["kind"] in ("lockdown", "plugged")]
    # Newest first: the first report says both, then one change each.
    assert [event["kind"] for event in mine] == ["lockdown", "plugged", "plugged", "lockdown"]
    assert mine[0]["level"] == "device_owner" and mine[0]["was"] == "home_app"


def test_the_first_app_report_on_a_fully_panel_makes_it_an_agent(
    app, admin_client: AdminClient
) -> None:
    ctx = app.state.ctx
    panel, token = ctx.panels.create(
        "living", "Living tablet", kind="fully", fully_host="tablet.local"
    )
    ctx.fully.store_credentials("living", password="pw", start_url="http://screens/panel?token=x")
    ctx.fully.watch("living")
    ctx.fully.pause("living")

    _report(admin_client, token, **ANDROID)

    after = admin_client.get("/api/panels/living").json()
    assert after["kind"] == "agent" and after["platform"] == "android"
    # Same record: id, name, the Fully address kept for the way back.
    assert after["name"] == "Living tablet" and after["fully_host"] == "tablet.local"
    assert "living" not in ctx.fully._unsubscribes
    assert ctx.fully.start_url_for("living") is not None, "Fully's secrets stay for switching back"
    kinds = [
        event["kind"] for event in admin_client.get("/api/panels/living/events").json()["events"]
    ]
    assert "switched_to_app" in kinds

    def no_polls(_panel):
        raise AssertionError("the bridge polled a panel that is an agent now")

    ctx.fully.client_for = no_polls
    asyncio.run(ctx.fully.poll_once())


# --- the APK store ----------------------------------------------------------------


def test_tablet_apks_are_their_own_store(admin_client: AdminClient) -> None:
    refused = admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", b"not a zip")})
    assert refused.status_code == 422
    saved = admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    assert saved.status_code == 200, saved.text
    name = saved.json()["apk"]
    assert name.startswith("homeframe-tablet-")
    listed = admin_client.get("/api/panels/android/apk").json()
    assert listed == {"apks": [name], "newest": name, "newest_build": None}, "not a real APK"
    assert deploy._apks() == [], "never mixed with the TV builds"
    assert os.path.dirname(android.apk_dir()).endswith("tablet")


def test_the_store_answers_newest_by_upload_time(tmp_path) -> None:
    store = Path(android.apk_dir())
    store.mkdir(parents=True)
    (store / "zz-old.apk").write_bytes(APK)
    (store / "aa-new.apk").write_bytes(APK)
    os.utime(store / "zz-old.apk", (1_700_000_000, 1_700_000_000))
    os.utime(store / "aa-new.apk", (1_800_000_000, 1_800_000_000))
    assert android.newest() == "aa-new.apk"


def test_the_bundled_tablet_app_is_seeded_keeping_its_build_time(tmp_path) -> None:
    bundled = tmp_path / "bundled-tablet"
    bundled.mkdir()
    apk = bundled / "homeframe-tablet-0.1.0.apk"
    apk.write_bytes(APK)
    os.utime(apk, (1_700_000_000, 1_700_000_000))
    (bundled / "README.md").write_text("not an apk")
    assert android.seed(str(bundled)) == ["homeframe-tablet-0.1.0.apk"]
    assert os.path.getmtime(Path(android.apk_dir()) / apk.name) == 1_700_000_000
    assert android.seed(str(bundled)) == [], "already there: left alone"
    assert android.seed(str(tmp_path / "missing")) == []


# --- check, pair, install -----------------------------------------------------------


def test_check_keeps_the_address_that_answered(admin_client: AdminClient, fake_adb) -> None:
    _tablet(admin_client)
    assert admin_client.post("/api/panels/hall/android/check", json={}).status_code == 400
    r = admin_client.post("/api/panels/hall/android/check", json={"ip": "10.0.0.7", "port": 37123})
    assert r.status_code == 200 and r.json()["state"] == "ready"
    assert admin_client.get("/api/panels/hall").json()["adb_address"] == "10.0.0.7:37123"
    assert (
        admin_client.post("/api/panels/nope/android/check", json={"ip": "10.0.0.7"}).status_code
        == 404
    )


def test_pairing_pairs_then_checks(admin_client: AdminClient, fake_adb) -> None:
    _tablet(admin_client)
    fake_adb.answers = {"pair": "Successfully paired to 10.0.0.7:41234", **fake_adb.answers}
    r = admin_client.post(
        "/api/panels/hall/android/pair",
        json={"ip": "10.0.0.7", "pair_port": 41234, "code": "123456", "port": 37123},
    )
    assert r.status_code == 200, r.text
    assert r.json()["check"]["state"] == "ready"
    assert "pair 10.0.0.7:41234 123456" in fake_adb.calls
    fake_adb.answers["pair"] = "Failed: Wrong password"
    refused = admin_client.post(
        "/api/panels/hall/android/pair",
        json={"ip": "10.0.0.7", "pair_port": 41234, "code": "123456"},
    )
    assert refused.status_code == 409 and "Wrong password" in refused.json()["detail"]


def test_install_puts_the_newest_tablet_build_on_and_nothing_of_the_tvs(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    nothing = admin_client.post(
        "/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123}
    )
    assert nothing.status_code == 400 and "no tablet APK" in nothing.json()["detail"]
    uploaded = admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    name = uploaded.json()["apk"]
    r = admin_client.post(
        "/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123}
    )
    assert r.status_code == 200, r.text
    assert r.json()["apk"] == name
    path = os.path.join(android.apk_dir(), name)
    assert f"-s 10.0.0.7:37123 install -r {path}" in fake_adb.calls
    assert not any(adb.PACKAGE in call for call in fake_adb.calls), "no TV grants on a tablet"
    # The tablet's own grants, at install: the home-app watchdog draws over apps.
    assert "appops set app.homeframe.tablet SYSTEM_ALERT_WINDOW allow" in fake_adb.shells()
    # The address is remembered, so the console's Update app needs none.
    fake_adb.calls.clear()
    assert admin_client.post("/api/panels/hall/android/install", json={}).status_code == 200
    assert f"-s 10.0.0.7:37123 install -r {path}" in fake_adb.calls


def test_reinstalling_a_running_app_puts_it_back_on_the_glass(
    admin_client: AdminClient, fake_adb
) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID)
    admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    admin_client.post("/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123})
    assert "am start -n app.homeframe.tablet/.KioskActivity" in fake_adb.shells()


def test_a_tablet_from_google_play_is_never_installed_over(
    admin_client: AdminClient, fake_adb
) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID, distribution="play")
    assert admin_client.get("/api/panels/hall").json()["android"]["distribution"] == "play"
    admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    refused = admin_client.post(
        "/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123}
    )
    assert refused.status_code == 409 and "Google Play" in refused.json()["detail"]
    assert not any(" install " in call for call in fake_adb.calls)


# --- provisioning: the token -----------------------------------------------------------


def _files_contain(root: Path, needle: str) -> list[str]:
    found = []
    for path in root.rglob("*"):
        if path.is_file():
            try:
                if needle.encode() in path.read_bytes():
                    found.append(str(path))
            except OSError:
                continue
    return found


def test_provision_hands_over_a_token_that_is_never_said_back(
    admin_client: AdminClient, fake_adb, monkeypatch, settings
) -> None:
    old = _tablet(admin_client)
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.panels.android.log", recorder)
    r = admin_client.post(
        "/api/panels/hall/android/provision",
        json={"ip": "10.0.0.7", "port": 37123, "server_url": "http://192.0.2.10:8080/"},
    )
    assert r.status_code == 200, r.text
    started = [cmd for cmd in fake_adb.shells() if "ProvisionActivity" in cmd]
    assert len(started) == 1
    match = re.fullmatch(
        r"am start -n app\.homeframe\.tablet/\.ProvisionActivity --es server_url http://192\.0\.2\.10:8080"
        r" --es panel_token (\S+) --es discovery_secret (\S+) --es panel_id hall",
        started[0],
    )
    assert match, started[0]
    token, secret = match.group(1), match.group(2)

    # Never in the answer, a log line, or a file on disk.
    assert token not in r.text and secret not in r.text
    assert not any(token in repr(line) for line in recorder.lines)
    assert _files_contain(settings.data_dir, token) == []

    # The tablet's token is the panel's now; the old one stopped working.
    with without_session(admin_client) as anon:
        assert anon.get("/api/agent/config", headers={"X-Panel-Token": token}).status_code == 200
        assert anon.get("/api/agent/config", headers={"X-Panel-Token": old}).status_code == 401


def test_a_refused_provision_keeps_the_old_token_and_hides_the_new(
    admin_client: AdminClient, fake_adb, monkeypatch
) -> None:
    old = _tablet(admin_client)

    async def echoing(*args: str, timeout: float = 30) -> str:
        line = " ".join(args)
        fake_adb.calls.append(line)
        if "ProvisionActivity" in line:
            # A shell that echoes the command back with its error.
            return f"Error: Activity not started, unable to resolve Intent: {line}"
        return "device" if "get-state" in line else "connected"

    monkeypatch.setattr(adb, "_run", echoing)
    r = admin_client.post(
        "/api/panels/hall/android/provision", json={"ip": "10.0.0.7", "port": 37123}
    )
    assert r.status_code == 409
    sent = re.search(r"--es panel_token (\S+)", fake_adb.calls[-1]).group(1)
    assert sent not in r.text and "***" in r.text
    with without_session(admin_client) as anon:
        assert anon.get("/api/agent/config", headers={"X-Panel-Token": old}).status_code == 200


def test_provision_defaults_to_the_address_the_admin_was_opened_on(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    r = admin_client.post(
        "/api/panels/hall/android/provision", json={"ip": "10.0.0.7", "port": 37123}
    )
    assert r.status_code == 200
    assert r.json()["server_url"] == "http://testserver"
    bad = admin_client.post(
        "/api/panels/hall/android/provision", json={"ip": "10.0.0.7", "server_url": "ftp://x"}
    )
    assert bad.status_code == 422


def test_the_exit_pin_reaches_only_the_tablet(admin_client: AdminClient, fake_adb) -> None:
    token = _tablet(admin_client)
    assert (
        admin_client.put("/api/panels/hall/android/exit-pin", json={"pin": "12ab"}).status_code
        == 422
    )
    sent: list[dict] = []
    admin_client.raw.app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    r = admin_client.put("/api/panels/hall/android/exit-pin", json={"pin": "482913"})
    assert r.status_code == 200 and r.json() == {"has_exit_pin": True}
    # The tablet is told to fetch its config at once, so the new PIN works right away.
    assert {"type": "agent_config"} in sent
    assert admin_client.get("/api/panels/hall").json()["has_exit_pin"] is True
    listed = admin_client.get("/api/panels").json()["panels"]
    assert listed[0]["has_exit_pin"] is True and "482913" not in str(listed)
    with without_session(admin_client) as anon:
        # Not a tablet yet: a Pi has no exit, and is not told the PIN.
        assert (
            "exit_pin" not in anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()
        )

    admin_client.post("/api/panels/hall/android/provision", json={"ip": "10.0.0.7", "port": 37123})
    started = next(cmd for cmd in fake_adb.shells() if "ProvisionActivity" in cmd)
    assert started.endswith("--es exit_pin 482913")
    new = re.search(r"--es panel_token (\S+)", started).group(1)
    with without_session(admin_client) as anon:
        config = anon.get("/api/agent/config", headers={"X-Panel-Token": new}).json()
    assert config["exit_pin"] == "482913"

    cleared = admin_client.put("/api/panels/hall/android/exit-pin", json={"pin": None})
    assert cleared.json() == {"has_exit_pin": False}


# --- lockdown -----------------------------------------------------------------------


def test_home_app_and_permissions(admin_client: AdminClient, fake_adb) -> None:
    _tablet(admin_client)
    where = {"ip": "10.0.0.7", "port": 37123}
    assert admin_client.post("/api/panels/hall/android/home", json=where).status_code == 200
    assert "cmd package set-home-activity app.homeframe.tablet/.KioskActivity" in fake_adb.shells()

    fake_adb.answers = {"dumpsys deviceidle": "Added: app.homeframe.tablet", **fake_adb.answers}
    r = admin_client.post("/api/panels/hall/android/permissions", json=where)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "granted": {"write_settings": True, "draw_over_apps": True,
                    "battery_optimisation": True, "adb_keeper": True, "camera": True,
                    "microphone": True, "bluetooth": True, "notifications": True,
                    "screen_timeout": True,
                    "usage_access": True},
        "keeps_authorization": True,
    }
    shells = fake_adb.shells()
    for command in (
        "appops set app.homeframe.tablet WRITE_SETTINGS allow",
        "dumpsys deviceidle whitelist +app.homeframe.tablet",
        "pm grant app.homeframe.tablet android.permission.WRITE_SECURE_SETTINGS",
        "pm grant app.homeframe.tablet android.permission.CAMERA",
        "pm grant app.homeframe.tablet android.permission.RECORD_AUDIO",
        "settings put system screen_off_timeout 120000",
        "appops set app.homeframe.tablet GET_USAGE_STATS allow",
    ):
        assert command in shells
    # Notifications on Android 13 and later only (an older Android has no such permission).
    notify = next(c for c in shells if "POST_NOTIFICATIONS" in c)
    assert notify.startswith(
        'if [ "$(getprop ro.build.version.sdk)" -ge 33 ]; then pm grant app.homeframe.tablet '
    )


ACCOUNTS = """Accounts: 1
    Account {name=someone@example.com, type=com.google}
"""
ONE_USER = "Users:\n\tUserInfo{0:Owner:c13} running\n"


def test_device_owner_refuses_a_tablet_with_accounts_and_says_why(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    fake_adb.answers = {"dumpsys account": ACCOUNTS, "pm list users": ONE_USER, **fake_adb.answers}
    where = {"ip": "10.0.0.7", "port": 37123}
    checked = admin_client.post("/api/panels/hall/android/device-owner/check", json=where).json()
    assert checked["eligible"] is False and checked["accounts"] == 1
    assert checked["account_types"] == ["com.google"]
    assert "1 account" in checked["reason"]
    refused = admin_client.post("/api/panels/hall/android/device-owner", json=where)
    assert refused.status_code == 409
    for answer in (checked, refused.json()):
        assert "someone@example.com" not in str(answer), "an account's name never leaves the tablet"
    assert not any("dpm set-device-owner" in cmd for cmd in fake_adb.shells())


def test_device_owner_on_a_clean_tablet(admin_client: AdminClient, fake_adb) -> None:
    _tablet(admin_client)
    fake_adb.answers = {
        "dumpsys account": "Accounts: 0\n",
        "pm list users": ONE_USER,
        "dpm set-device-owner": "Success: Device owner set to package app.homeframe.tablet",
        **fake_adb.answers,
    }
    r = admin_client.post(
        "/api/panels/hall/android/device-owner", json={"ip": "10.0.0.7", "port": 37123}
    )
    assert r.status_code == 200, r.text
    assert "dpm set-device-owner app.homeframe.tablet/.AdminReceiver" in fake_adb.shells()


def test_a_second_user_also_blocks_device_owner(admin_client: AdminClient, fake_adb) -> None:
    _tablet(admin_client)
    fake_adb.answers = {
        "dumpsys account": "Accounts: 0\n",
        "pm list users": ONE_USER + "\tUserInfo{10:Guest:404}\n",
        **fake_adb.answers,
    }
    checked = admin_client.post(
        "/api/panels/hall/android/device-owner/check", json={"ip": "10.0.0.7", "port": 37123}
    ).json()
    assert checked["eligible"] is False and "more than one user" in checked["reason"]


# --- one at a time, and update when idle -----------------------------------------------


def test_two_operations_on_one_tablet_never_overlap(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    ctx = app.state.ctx
    _tablet(admin_client)
    admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123"})
    running = {"now": 0, "most": 0}

    async def connect(ip, port=5555):
        return f"{ip}:{port}"

    async def slow_install(target, apk):
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        await asyncio.sleep(0.02)
        running["now"] -= 1
        return "Success"

    monkeypatch.setattr(adb, "connect", connect)
    async def shell(target, cmd, timeout=30):
        return ""

    monkeypatch.setattr(adb, "install_apk", slow_install)
    monkeypatch.setattr(adb, "shell", shell)
    android._locks.clear()

    async def both():
        await asyncio.gather(android.install(ctx, "hall"), android.install(ctx, "hall"))

    asyncio.run(both())
    assert running["most"] == 1


def test_update_when_idle_waits_for_nobody_at_the_glass(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    ctx = app.state.ctx
    token = _tablet(admin_client)
    _report(admin_client, token, **{**ANDROID, "screen_state": "screensaver"})
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123"})
    installed: list[str] = []

    async def install(ctx_, panel_id, ip=None, port=None):
        installed.append(panel_id)
        android._queue.discard(panel_id)
        return {"ok": True}

    monkeypatch.setattr(android, "install", install)
    monkeypatch.setattr(android, "_loop", lambda: asyncio.sleep(0))
    queued = admin_client.post("/api/panels/android/update-when-idle", json={}).json()["queued"]
    assert queued == ["hall"]
    assert admin_client.get("/api/panels/android/update-when-idle").json()["queued"] == ["hall"]
    assert Path(android._queue_file()).read_text() == '["hall"]', "the queue survives a restart"

    # Touched a minute ago: not now.
    monkeypatch.setattr(ctx.screens, "seconds_since_activity", lambda _id: 60.0)
    assert asyncio.run(android.run_queue_once(ctx)) == [] and installed == []
    # Somebody using it, by the page's own account: not now either.
    monkeypatch.setattr(ctx.screens, "seconds_since_activity", lambda _id: 600.0)
    ctx.browser_reports["hall"] = {"active": True}
    assert asyncio.run(android.run_queue_once(ctx)) == []
    # Quiet five minutes and resting: now.
    ctx.browser_reports["hall"] = {"active": False}
    assert asyncio.run(android.run_queue_once(ctx)) == ["hall"]


def test_a_pi_is_never_queued_for_the_tablet_app(app, admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, screen_state="on")
    app.state.ctx.panels.update("hall", {"adb_address": "10.0.0.7:5555"})
    assert admin_client.post("/api/panels/android/update-when-idle", json={}).json()["queued"] == []


# --- the way back to Fully --------------------------------------------------------------


def test_switching_back_to_fully_rotates_the_token_and_rewatches(
    app, admin_client: AdminClient
) -> None:
    ctx = app.state.ctx
    _panel, token = ctx.panels.create(
        "living", "Living tablet", kind="fully", fully_host="tablet.local"
    )
    ctx.fully.store_credentials("living", password="pw", start_url="http://screens/panel?token=x")
    _report(admin_client, token, **ANDROID)
    assert ctx.panels.get("living").kind == "agent"

    pushed: list[str] = []

    async def configure(panel):
        pushed.append(panel.id)

    ctx.fully.configure_device = configure
    r = admin_client.post("/api/panels/living/android/switch-back")
    assert r.status_code == 200, r.text
    assert ctx.panels.get("living").kind == "fully"
    assert "living" in ctx.fully._unsubscribes and pushed == ["living"]
    with without_session(admin_client) as anon:
        assert anon.get("/api/agent/config", headers={"X-Panel-Token": token}).status_code == 401
    assert "token" not in r.json()

    # A screen that never was Fully has nothing to go back to.
    _tablet(admin_client)
    assert admin_client.post("/api/panels/hall/android/switch-back").status_code == 409


def test_the_routes_are_admin_only(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    with without_session(admin_client) as anon:
        for path in ("/api/panels/hall/android/install", "/api/panels/hall/android/provision"):
            assert anon.post(path, json={}).status_code in (401, 403)
        assert anon.get("/api/panels/android/apk").status_code in (401, 403)


# --- battery care settings and the alert ---------------------------------------------


def test_battery_care_settings_are_editable_and_checked(admin_client: AdminClient) -> None:
    _tablet(admin_client)
    ok = admin_client.patch(
        "/api/panels/hall",
        json={"charger_switch": "switch.tablet_charger", "charge_low": 35, "charge_high": 75},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert (body["charger_switch"], body["charge_low"], body["charge_high"]) == (
        "switch.tablet_charger", 35, 75)
    assert (
        admin_client.patch("/api/panels/hall", json={"charger_switch": "light.tablet"}).status_code
        == 422
    )
    assert (
        admin_client.patch(
            "/api/panels/hall", json={"charger_switch": "switch.bad__id"}
        ).status_code
        == 422
    )
    narrow = admin_client.patch("/api/panels/hall", json={"charge_low": 70, "charge_high": 75})
    assert narrow.status_code == 422 and "at least 10" in narrow.json()["detail"]
    cleared = admin_client.patch("/api/panels/hall", json={"charger_switch": None})
    assert cleared.json()["charger_switch"] is None


def test_a_hot_tablet_is_a_live_alert(admin_client: AdminClient) -> None:
    rules = {rule["id"] for rule in admin_client.get("/api/alerts").json()["alerts"]}
    assert "panel_battery" in rules
    token = _tablet(admin_client)
    _report(admin_client, token, **{**ANDROID, "battery_temp_c": 47.0})
    live = admin_client.get("/api/alerts/live").json()["alerts"]
    assert [alert["entity_id"] for alert in live] == ["panel_battery.hall"]
    assert live[0]["text"] == "Hall tablet: the tablet's battery is hot"
    _report(admin_client, token, **ANDROID)
    assert admin_client.get("/api/alerts/live").json()["alerts"] == []


def test_a_moved_wireless_debugging_port_is_found_and_remembered(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    """Wireless debugging takes a new port at every restart; the paired tablet
    still trusts this server, so the port that connects is the new one."""
    ctx = app.state.ctx
    _tablet(admin_client)
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123"})
    tried: list[int] = []

    async def connect(ip, port=5555):
        tried.append(port)
        if port != 41077:
            raise adb.AdbError(f"can't connect to {ip}:{port}")
        return f"{ip}:{port}"

    async def find(ip):
        return await connect(ip, 41077)

    async def shell(target, cmd, timeout=30):
        return ""

    held: list[str] = []

    async def tcpip(target, ip, port=5555, wait=8.0):
        held.append(target)
        return f"{ip}:{port}"

    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb, "find_wireless_port", find)
    monkeypatch.setattr(adb, "shell", shell)
    monkeypatch.setattr(adb, "tcpip", tcpip)
    android._locks.clear()

    r = admin_client.post("/api/panels/hall/android/home", json={})
    assert r.status_code == 200, r.text
    # The address it had, then classic network ADB, then the scan.
    assert tried == [37123, 5555, 41077]
    # Reached over wireless debugging: held on 5555 from now on.
    assert held == ["10.0.0.7:41077"]
    assert ctx.panels.get("hall").adb_address == "10.0.0.7:5555"
    assert ctx.panels.get("hall").android.adb_reachable is True


def test_network_adb_on_5555_is_tried_before_a_port_scan(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    """Held on 5555 (adb tcpip), a tablet whose Wi-Fi came back is reached
    there at once: no scan, no switch again."""
    ctx = app.state.ctx
    _tablet(admin_client)
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123"})
    tried: list[int] = []

    async def connect(ip, port=5555):
        tried.append(port)
        if port != 5555:
            raise adb.AdbError(f"can't connect to {ip}:{port}")
        return f"{ip}:{port}"

    async def find(ip):
        raise AssertionError("no scan when 5555 answers")

    async def tcpip(target, ip, port=5555, wait=8.0):
        raise AssertionError("already on 5555")

    async def shell(target, cmd, timeout=30):
        return ""

    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb, "find_wireless_port", find)
    monkeypatch.setattr(adb, "tcpip", tcpip)
    monkeypatch.setattr(adb, "shell", shell)
    android._locks.clear()

    r = admin_client.post("/api/panels/hall/android/home", json={})
    assert r.status_code == 200, r.text
    assert tried == [37123, 5555]
    assert ctx.panels.get("hall").adb_address == "10.0.0.7:5555"


def test_a_tablet_that_will_not_hold_5555_keeps_its_wireless_port(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    ctx = app.state.ctx
    _tablet(admin_client)
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:41077"})

    async def connect(ip, port=5555):
        if port != 41077:
            raise adb.AdbError(f"can't connect to {ip}:{port}")
        return f"{ip}:{port}"

    async def tcpip(target, ip, port=5555, wait=8.0):
        raise adb.AdbError("5555 did not answer")

    async def shell(target, cmd, timeout=30):
        return ""

    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb, "tcpip", tcpip)
    monkeypatch.setattr(adb, "shell", shell)
    android._locks.clear()

    r = admin_client.post("/api/panels/hall/android/home", json={})
    assert r.status_code == 200, r.text
    assert ctx.panels.get("hall").adb_address == "10.0.0.7:41077"


def test_the_adb_link_is_looked_at_from_reports_and_its_finding_kept(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    """A reporting tablet is on the network; its ADB link is checked in the
    background (half-hourly, five-minutely while lost), the finding is the
    admin's `adb_reachable`, and a report does not blank it."""
    ctx = app.state.ctx
    token = _tablet(admin_client)
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123", "platform": "android"})
    checked: list[str] = []

    async def check(ctx_, panel_id):
        checked.append(panel_id)
        return True

    monkeypatch.setattr(android, "check_adb", check)
    android._adb_tried.clear()
    _report(admin_client, token, **ANDROID)
    _report(admin_client, token, **ANDROID)
    assert checked == ["hall"], "once, then not again within the half hour"

    monkeypatch.undo()
    reachable = {"yes": False}

    async def connect(ip, port=5555):
        if not reachable["yes"]:
            raise adb.AdbError(f"can't connect to {ip}:{port}")
        return f"{ip}:{port}"

    async def find(ip):
        return None

    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb, "find_wireless_port", find)
    android._locks.clear()
    assert asyncio.run(android.check_adb(ctx, "hall")) is False
    assert ctx.panels.get("hall").android.adb_reachable is False
    # Lost: due again after five minutes, not thirty.
    android._adb_tried["hall"] = 1000.0
    assert not android.adb_due(ctx.panels.get("hall"), 1000.0 + 4 * 60)
    assert android.adb_due(ctx.panels.get("hall"), 1000.0 + 5 * 60)
    # A report carries the server's finding forward.
    _report(admin_client, token, **ANDROID)
    assert ctx.panels.get("hall").android.adb_reachable is False
    shown = admin_client.get("/api/panels").json()
    items = shown if isinstance(shown, list) else shown.get("panels", shown)
    assert next(p for p in items if p["id"] == "hall")["android"]["adb_reachable"] is False

    reachable["yes"] = True
    android._locks.clear()
    assert asyncio.run(android.check_adb(ctx, "hall")) is True
    assert ctx.panels.get("hall").android.adb_reachable is True
    assert ctx.panels.get("hall").adb_address == "10.0.0.7:37123"
    android._adb_tried.clear()


def test_a_typed_address_is_not_second_guessed(app, admin_client: AdminClient, monkeypatch) -> None:
    _tablet(admin_client)
    looked: list[str] = []

    async def connect(ip, port=5555):
        raise adb.AdbError(f"can't connect to {ip}:{port}")

    async def find(ip):
        looked.append(ip)
        return None

    monkeypatch.setattr(adb, "connect", connect)
    monkeypatch.setattr(adb, "find_wireless_port", find)
    android._locks.clear()

    r = admin_client.post("/api/panels/hall/android/home", json={"ip": "10.0.0.7", "port": 40000})
    assert r.status_code == 409
    assert looked == []


# --- the tablet's own charge limit (panels/charge_limit.py) -------------------------------


SAMSUNG = {"getprop ro.product.manufacturer": "samsung"}


def test_install_switches_the_tablet_s_own_charge_limit_on(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    fake_adb.answers = {**SAMSUNG, "settings get global protect_battery": "1", **fake_adb.answers}
    admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    assert (
        admin_client.post(
            "/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123}
        ).status_code
        == 200
    )
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["battery_care"] == "builtin"
    assert (panel["android"]["charge_limit"], panel["android"]["manufacturer"]) == ("on", "samsung")
    assert panel["charge_limit_percent"] == 85
    assert not any(
        "protect_battery" in cmd and "settings put" in cmd for cmd in fake_adb.shells()
    ), "already on: only read"
    events = admin_client.get("/api/panels/hall/events").json()["events"]
    assert any(event["kind"] == "charge_limit" and event["state"] == "on" for event in events)


def test_provision_switches_it_on_and_a_limit_that_will_not_stay_is_off(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    fake_adb.answers = {**SAMSUNG, "settings get global protect_battery": "0", **fake_adb.answers}
    r = admin_client.post("/api/panels/hall/android/provision",
                          json={"ip": "10.0.0.7", "port": 37123, "server_url": "http://192.0.2.10:8080"})
    assert r.status_code == 200, r.text
    assert "settings put global protect_battery 1" in fake_adb.shells()
    assert admin_client.get("/api/panels/hall").json()["android"]["charge_limit"] == "off"


def test_an_unknown_brand_is_unsupported_and_install_still_succeeds(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    fake_adb.answers = {"getprop ro.product.manufacturer": "otherbrand", **fake_adb.answers}
    admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    assert (
        admin_client.post(
            "/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123}
        ).status_code
        == 200
    )
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["android"]["charge_limit"] == "unsupported"
    assert panel["charge_limit_percent"] is None


def test_smart_plug_mode_leaves_the_tablet_s_settings_alone(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    assert (
        admin_client.patch("/api/panels/hall", json={"battery_care": "smart_plug"}).status_code
        == 200
    )
    fake_adb.answers = {**SAMSUNG, **fake_adb.answers}
    admin_client.post("/api/panels/android/apk", files={"file": ("x.apk", APK)})
    admin_client.post("/api/panels/hall/android/install", json={"ip": "10.0.0.7", "port": 37123})
    # (the notifications and Bluetooth grants read the SDK level: not a battery setting)
    battery = [cmd for cmd in fake_adb.shells()
               if "POST_NOTIFICATIONS" not in cmd and "BLUETOOTH_SCAN" not in cmd]
    assert not any("protect_battery" in cmd or "getprop" in cmd for cmd in battery)


def test_battery_care_mode_is_editable_and_checked(app, admin_client: AdminClient) -> None:
    from homeframe.panels import charge_limit

    _tablet(admin_client)
    assert admin_client.get("/api/panels/hall").json()["battery_care"] == "builtin"
    plug = admin_client.patch("/api/panels/hall", json={
        "battery_care": "smart_plug", "charger_switch": "switch.tablet_charger"})
    assert plug.status_code == 200 and plug.json()["battery_care"] == "smart_plug"
    assert (
        admin_client.patch("/api/panels/hall", json={"battery_care": "sometimes"}).status_code
        == 422
    )
    # Back to the tablet's own limit: checked at its next report, and the plug kept.
    charge_limit._asked.clear()
    back = admin_client.patch("/api/panels/hall", json={"battery_care": "builtin"}).json()
    assert back["battery_care"] == "builtin" and back["charger_switch"] == "switch.tablet_charger"
    assert "hall" in charge_limit._asked
    charge_limit._asked.clear()


def test_a_due_report_checks_the_limit_in_the_background(
    app, admin_client: AdminClient, monkeypatch
) -> None:
    from homeframe.panels import charge_limit

    ctx = app.state.ctx
    token = _tablet(admin_client)
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123"})
    checked: list[str] = []

    async def check(ctx_, panel_id):
        checked.append(panel_id)
        return "on"

    monkeypatch.setattr(android, "check_charge_limit", check)
    charge_limit.forget("hall")
    _report(admin_client, token, **ANDROID)
    _report(admin_client, token, **ANDROID)
    assert checked == ["hall"], "once, then not again within the hour"
    charge_limit.forget("hall")


def test_the_check_waits_for_another_operation_and_reaches_the_tablet_otherwise(
    app, admin_client: AdminClient, fake_adb
) -> None:
    ctx = app.state.ctx
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID)
    ctx.panels.update("hall", {"adb_address": "10.0.0.7:37123"})
    fake_adb.answers = {**SAMSUNG, "settings get global protect_battery": "1", **fake_adb.answers}
    android._locks.clear()

    async def while_busy():
        async with android._lock("hall"):
            return await android.check_charge_limit(ctx, "hall")

    assert asyncio.run(while_busy()) is None
    assert not any("protect_battery" in cmd for cmd in fake_adb.shells())
    android._locks.clear()
    assert asyncio.run(android.check_charge_limit(ctx, "hall")) == "on"
    android._locks.clear()


def test_a_tablet_holding_at_its_limit_raises_no_alert(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **{**ANDROID, "battery": 80, "charging": False})
    panel = admin_client.get("/api/panels/hall").json()
    assert panel["android"]["charging"] is False
    assert admin_client.get("/api/alerts/live").json()["alerts"] == []


def test_webview_debugging_is_switched_per_tablet_over_adb_only(
    admin_client: AdminClient, fake_adb
) -> None:
    _tablet(admin_client)
    where = {"ip": "10.0.0.7", "port": 37123}
    r = admin_client.put(
        "/api/panels/hall/android/webview-debugging", json={**where, "on": True}
    )
    assert r.status_code == 200 and r.json() == {"ok": True, "webview_debugging": True}
    assert (
        "am start -n app.homeframe.tablet/.ProvisionActivity --es webview_debug on"
        in fake_adb.shells()
    )
    r = admin_client.put(
        "/api/panels/hall/android/webview-debugging", json={**where, "on": False}
    )
    assert r.status_code == 200
    assert fake_adb.shells()[-1].endswith("--es webview_debug off")
    with without_session(admin_client) as anon:
        assert (
            anon.put(
                "/api/panels/hall/android/webview-debugging", json={**where, "on": True}
            ).status_code
            in (401, 403)
        )
