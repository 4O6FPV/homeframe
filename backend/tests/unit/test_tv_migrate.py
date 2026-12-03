"""Moving a TV from the TV app's old id to the current one (tv/migrate.py), through an update.

A pretend TV answers adb: which apps it has, its home app, screensaver and
accessibility services, and — when the new app is started — the new app saying
hello to the server with the token it was handed (or not, to time out).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import shlex
import struct
import time
import zipfile

import pytest

from homeframe.core.settings import get_settings
from homeframe.tv import adb, apk_info, deploy, devices, handover, health, migrate, tvs
from homeframe.tv import store as db
from homeframe.tv.devices import AdbTarget

NEW, OLD = adb.PACKAGE, "org.example.oldtv"
STOCK_HOME = "com.google.android.apps.tv.launcherx/.home.HomeActivity"
OTHER_SERVICE = "com.example.reader/com.example.reader.Service"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class FakeTv:
    """A TV over adb. `connects`: the new app reaches the server once started."""

    def __init__(self, *, packages: set[str], home: str, connects: bool = True,
                 fail: str = "", build: str = NEW) -> None:
        self.build = build  # the id the APK installs as
        self.packages = set(packages)
        self.home = home
        self.saver = adb.dream(OLD) if OLD in packages else "null"
        self.services = f"{OTHER_SERVICE}:{adb.key_service(OLD)}" if OLD in packages else "null"
        self.connects = connects
        self.fail = fail  # a command that errors on the TV
        self.running: set[str] = set(packages)
        self.handed: dict[str, str] = {}  # package -> token from ProvisionActivity
        self.calls: list[str] = []
        # Android 11 after the install killed the app: the key service left "crashed"
        # until its setting is re-set.
        self.key_crashed = False
        # Apps stopped (installed over, force-stopped, uninstalled) while their key service
        # was bound: what took the living room Shield's system down (2026-11-27).
        self.stopped_bound: list[str] = []

    def _bound(self) -> list[str]:
        return [x for x in self.services.split(":") if x and x != "null"]

    def _stopping(self, package: str) -> None:
        if adb.key_service(package) in self._bound():
            self.stopped_bound.append(package)

    async def __call__(self, *args: str, timeout: float = 30) -> str:
        line = " ".join(args)
        self.calls.append(line)
        if self.fail and self.fail in line:
            return "Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]"
        verb = args[2]
        if verb in ("install", "uninstall"):
            self._stopping(self.build if verb == "install" else args[3])
        if verb == "install":
            self.packages.add(self.build)
            return "Performing Streamed Install\nSuccess"
        if verb == "uninstall":
            self.packages.discard(args[3])
            self.running.discard(args[3])
            return "Success"
        return self.shell(args[3])

    def shell(self, cmd: str) -> str:
        if cmd == "pm list packages":
            return "\n".join(f"package:{p}" for p in ["com.netflix.ninja", *sorted(self.packages)])
        if "resolve-activity" in cmd and "HOME" in cmd:
            return ("priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 "
                    f"isDefault=true\n{self.home}")
        if cmd == "settings get secure screensaver_components":
            return self.saver
        if cmd == "settings get secure enabled_accessibility_services":
            return self.services
        if cmd == "dumpsys accessibility":
            crashed = adb.key_service(self.build) if self.key_crashed else ""
            bound = ",".join(x for x in self._bound() if x != crashed)
            return f"     Bound services:{{{bound}}}\n     Crashed services:{{{crashed}}}]\n"
        if cmd == "settings put secure enabled_accessibility_services null":
            self.key_crashed = False
        if cmd.startswith("settings put secure screensaver_components "):
            self.saver = shlex.split(cmd)[-1]
        elif cmd.startswith("settings put secure enabled_accessibility_services "):
            self.services = shlex.split(cmd)[-1]
        elif cmd.startswith("cmd package set-home-activity "):
            self.home = shlex.split(cmd)[-1]
        elif cmd.startswith("am force-stop "):
            self._stopping(cmd.split()[-1])
            self.running.discard(cmd.split()[-1])
        elif cmd.startswith("am start -S "):
            self._stopping(cmd.split("-n ", 1)[1].split("/", 1)[0])
        elif "/.ProvisionActivity" in cmd:
            package = cmd.split("-n ", 1)[1].split("/", 1)[0]
            self.handed[package] = re.search(r"--es tv_token (\S+)", cmd).group(1)
            if self.connects:
                # The app reconnects with the token it was handed (a plain update's
                # hand-over, tv/handover.py; a move's token isn't offered there).
                handover.match(_hash(self.handed[package]))

        elif cmd.startswith("am start -n ") and cmd.endswith("/.HomeActivity"):
            package = cmd.split("-n ", 1)[1].split("/", 1)[0]
            self.running.add(package)
            # (Home reopened before provisioning runs on the token it already had: no hello here.)
            if package == NEW and self.connects and NEW in self.handed:
                # The new app connects and says hello with the token it was handed.
                migrate.note_hello("living", _hash(self.handed[NEW]))
        return ""


@pytest.fixture
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setattr(migrate, "_pending", {})
    monkeypatch.setattr(migrate, "_connected", set())
    monkeypatch.setattr(migrate, "_running", set())
    monkeypatch.setattr(migrate, "_loaded", False)
    monkeypatch.setattr(migrate, "POLL", 0.01)
    monkeypatch.setattr(handover, "POLL", 0.01)
    monkeypatch.setattr(handover, "WAITS", (0.05, 0.05, 0.05))
    monkeypatch.setattr(handover, "PAUSES", (0.0, 0.0, 0.0))
    monkeypatch.setattr(health, "REBIND_SETTLE_S", 0.0)
    monkeypatch.setattr(adb, "QUIET_POLL", 0.01)
    monkeypatch.setattr(migrate, "legacy_package", lambda: OLD)
    monkeypatch.setattr(deploy, "_idle_queue", set())
    monkeypatch.setattr(deploy, "_tv_locks", {})

    class Connection:
        def lan_url(self):
            return "http://server:8080"

        hub_url = lan_url

        def ha_url(self):
            return "http://ha:8123"

        def ha_token(self):
            return "ha-token"

    monkeypatch.setattr(tvs, "_connection", Connection())

    async def target(tv, body):
        return "tv:5555"

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(deploy, "_apks", lambda: ["homeframe-new.apk"])
    monkeypatch.setattr(apk_info, "package", lambda apk: NEW)
    monkeypatch.setattr(adb, "first_backup", lambda room: {})
    db.x(
        "insert into tvs (id, room, name, token_hash, config, created, last_ip, "
        "app_version, state) "
        "values (?,?,?,?,?,?,?,?,?)",
        "living",
        "living",
        "Living room",
        _hash("old-token"),
        "{}",
        time.time(),
        "10.0.0.20",
        "0.9.30",
        json.dumps({"home_visible": True}),
    )
    return tmp_path


def _token_hash() -> str:
    return db.q("select token_hash from tvs where id = 'living'")[0]["token_hash"]


def _events() -> list[str]:
    return [r["kind"] for r in db.q("select kind from events where tv = 'living' order by ts")]


def _update(fake: FakeTv, monkeypatch) -> dict:
    monkeypatch.setattr(adb, "_run", fake)
    return asyncio.run(deploy.deploy("living", AdbTarget()))


# --- the move ------------------------------------------------------------------------


def test_a_tv_on_the_old_id_is_moved_and_the_old_app_removed(tv_data, monkeypatch) -> None:
    fake = FakeTv(packages={OLD}, home=adb.home_activity(OLD))

    result = _update(fake, monkeypatch)

    assert result["migrated"] is True
    assert result["steps"] == [
        "detected", "installed", "provisioned", "home_set", "connected", "promoted", "old_removed",
    ]
    # Token carried: the new app holds the server's only token, the old one no longer opens.
    assert _token_hash() == _hash(fake.handed[NEW]) != _hash("old-token")
    assert migrate.tv_for_pending(_hash(fake.handed[NEW])) is None
    # Home app, screensaver and grants moved with it; the old app is gone.
    assert fake.packages == {NEW}
    assert fake.home == adb.home_activity(NEW)
    assert fake.saver == adb.dream(NEW)
    assert fake.services.split(":") == [OTHER_SERVICE, adb.key_service(NEW)]
    shells = " | ".join(fake.calls)
    for grant in (
        f"appops set {NEW} SYSTEM_ALERT_WINDOW allow",
        f"appops set {NEW} WRITE_SETTINGS allow",
        f"appops set {NEW} GET_USAGE_STATS allow",
        f"cmd notification allow_listener {NEW}/{NEW}.MediaWatch",
        f"pm grant {NEW} android.permission.WRITE_SECURE_SETTINGS",
    ):
        assert grant in shells
    # Its room, server and Home Assistant were handed over with the token: no pairing at the TV.
    provision = next(c for c in fake.calls if f"{NEW}/.ProvisionActivity" in c)
    assert "--es room living" in provision and "--es hub_url http://server:8080" in provision
    assert "--es ha_token ha-token" in provision
    # The old app was stopped before the new one took the screen.
    assert fake.calls.index(f"-s tv:5555 shell am force-stop {OLD}") < fake.calls.index(
        f"-s tv:5555 shell am start -n {NEW}/.HomeActivity"
    )
    assert _events()[-1] == "migrated"
    assert fake.stopped_bound == [], "no app stopped with its key service bound"


def test_a_new_app_that_never_connects_is_rolled_back(tv_data, monkeypatch) -> None:
    monkeypatch.setattr(migrate, "CONNECT_TIMEOUT", 0.05)
    fake = FakeTv(packages={OLD}, home=adb.home_activity(OLD), connects=False)
    before = (fake.saver, fake.services)

    with pytest.raises(deploy.Conflict) as caught:
        _update(fake, monkeypatch)

    assert "back on the app it had" in str(caught.value.detail)
    # The old app is back where it was, with the token it always had.
    assert fake.packages == {OLD}
    assert fake.home == adb.home_activity(OLD)
    assert (fake.saver, fake.services) == before
    assert OLD in fake.running
    assert fake.calls[-1] == f"-s tv:5555 shell am start -n {OLD}/.HomeActivity"
    assert _token_hash() == _hash("old-token")
    # The token handed to the new app opens nothing.
    assert migrate.tv_for_pending(_hash(fake.handed[NEW])) is None
    assert _events()[-1] == "migration_rolled_back"
    assert fake.stopped_bound == []


def test_a_failed_install_rolls_back_without_touching_the_old_app(tv_data, monkeypatch) -> None:
    fake = FakeTv(packages={OLD}, home=adb.home_activity(OLD), fail=" install ")

    with pytest.raises(deploy.Conflict):
        _update(fake, monkeypatch)

    assert fake.packages == {OLD}
    assert fake.home == adb.home_activity(OLD)
    assert not any(f"am force-stop {OLD}" in c for c in fake.calls)
    assert _token_hash() == _hash("old-token")


def test_the_stock_launcher_stays_home_when_the_old_app_was_not(tv_data, monkeypatch) -> None:
    fake = FakeTv(packages={OLD}, home=STOCK_HOME)

    result = _update(fake, monkeypatch)

    assert result["migrated"] is True
    assert fake.home == STOCK_HOME
    assert not any("set-home-activity" in c for c in fake.calls)


def test_the_pending_token_opens_the_tv_only_during_the_move(tv_data, monkeypatch) -> None:
    from homeframe.tv import tv_api

    migrate._begin("living", _hash("moving-token"))
    assert tv_api.tv_for_token("moving-token")["id"] == "living"
    assert tv_api.tv_for_token("old-token")["id"] == "living", "the old app keeps working meanwhile"
    migrate.forget("living")
    with pytest.raises(tv_api.HTTPException):
        tv_api.tv_for_token("moving-token")


def test_a_move_cut_short_by_a_restart_finishes_when_the_new_app_connects(
    tv_data, monkeypatch
) -> None:
    migrate._begin("living", _hash("moving-token"))
    # A restart: the pending token is read back from its file.
    monkeypatch.setattr(migrate, "_pending", {})
    monkeypatch.setattr(migrate, "_loaded", False)

    migrate.note_hello("living", _hash("moving-token"))

    assert _token_hash() == _hash("moving-token")
    assert migrate.tv_for_pending(_hash("moving-token")) is None


def test_the_next_update_removes_an_old_app_left_behind(tv_data, monkeypatch) -> None:
    db.x("update tvs set state = ? where id = 'living'", json.dumps({"package": NEW}))
    fake = FakeTv(packages={OLD, NEW}, home=adb.home_activity(NEW))

    result = _update(fake, monkeypatch)

    assert "migrated" not in result, "already on the new app: a plain update"
    assert fake.packages == {NEW}


# --- plain updates -------------------------------------------------------------------


def test_a_tv_on_the_new_id_is_updated_in_place(tv_data, monkeypatch) -> None:
    db.x("update tvs set state = ? where id = 'living'", json.dumps({"package": NEW}))
    fake = FakeTv(packages={NEW}, home=adb.home_activity(NEW))
    fake.services = f"{OTHER_SERVICE}:{adb.key_service(NEW)}"

    result = _update(fake, monkeypatch)

    assert "migrated" not in result
    assert fake.services.split(":") == [OTHER_SERVICE, adb.key_service(NEW)], "others kept"
    assert _token_hash() == _hash(fake.handed[NEW])
    assert result["token_handover"] == {"confirmed": True, "attempts": 1}
    assert result["key_service"] == "bound"
    assert fake.stopped_bound == [], "the update let the key service go before stopping the app"
    assert not any(" uninstall " in c for c in fake.calls)


def test_a_key_service_left_crashed_by_the_update_is_bound_again(tv_data, monkeypatch) -> None:
    db.x("update tvs set state = ? where id = 'living'", json.dumps({"package": NEW}))
    fake = FakeTv(packages={NEW}, home=adb.home_activity(NEW))
    real_install = adb.install

    async def install(target, apk, package=adb.PACKAGE, reopen=False):
        out = await real_install(target, apk, package, reopen)
        fake.key_crashed = True  # the app's process died after the grants
        return out

    monkeypatch.setattr(adb, "install", install)
    result = _update(fake, monkeypatch)

    assert result["key_service"] == "rebound"
    assert not fake.key_crashed


def test_an_update_the_app_never_picks_up_leaves_the_tv_on_its_old_token(
    tv_data, monkeypatch
) -> None:
    db.x("update tvs set state = ? where id = 'living'", json.dumps({"package": NEW}))
    fake = FakeTv(packages={NEW}, home=adb.home_activity(NEW), connects=False)

    result = _update(fake, monkeypatch)

    assert result["token_handover"] == {"confirmed": False, "attempts": 3}
    assert sum("/.ProvisionActivity" in c for c in fake.calls) == 3
    assert _token_hash() == _hash("old-token"), "the TV's own token keeps working"
    assert "token_handover_unconfirmed" in _events()


def test_an_old_build_still_updates_the_old_app_in_place(tv_data, monkeypatch) -> None:
    monkeypatch.setattr(apk_info, "package", lambda apk: OLD)
    fake = FakeTv(packages={OLD}, home=adb.home_activity(OLD), build=OLD)

    result = _update(fake, monkeypatch)

    assert "migrated" not in result
    assert fake.packages == {OLD}
    assert f"{OLD}/.ProvisionActivity" in " ".join(fake.calls)


def test_needs_move(monkeypatch) -> None:
    monkeypatch.setattr(migrate, "legacy_package", lambda: OLD)
    assert migrate.needs_move(NEW, {OLD}, None)
    assert migrate.needs_move(NEW, {OLD, NEW}, None), "a move that died half way is retried"
    assert not migrate.needs_move(NEW, {OLD, NEW}, NEW)
    assert not migrate.needs_move(NEW, {NEW}, NEW)
    assert not migrate.needs_move(NEW, set(), None), "a new TV just installs"
    assert not migrate.needs_move(OLD, {OLD}, None)


def test_an_install_without_an_old_id_never_moves_a_tv(monkeypatch) -> None:
    """The old id is a setting with no default (it named one household): unset, no
    TV is looked at for it, and an update is a plain install."""
    monkeypatch.delenv("HOMEFRAME_TV_LEGACY_PACKAGE", raising=False)
    monkeypatch.delenv("HADASH_TV_LEGACY_PACKAGE", raising=False)
    get_settings.cache_clear()
    try:
        assert migrate.legacy_package() == ""
        assert not migrate.needs_move(NEW, {OLD}, None)
        asked: list[tuple[str, ...]] = []

        async def installed(target: str, packages: tuple[str, ...]) -> set[str]:
            asked.append(packages)
            return {NEW}

        monkeypatch.setattr(adb, "installed", installed)
        assert asyncio.run(migrate.installed("tv:5555")) == {NEW}
        assert asked == [(NEW,)]
        assert asyncio.run(migrate.remove_legacy("living", "tv:5555"))
        monkeypatch.setenv("HOMEFRAME_TV_LEGACY_PACKAGE", OLD)
        get_settings.cache_clear()
        assert migrate.legacy_package() == OLD
    finally:
        get_settings.cache_clear()


def test_the_admin_is_told_which_tvs_will_move() -> None:
    assert migrate.on_legacy({"app_version": "0.9.30", "state": {}})
    assert not migrate.on_legacy({"app_version": "0.9.31", "state": {"package": NEW}})
    assert not migrate.on_legacy({"app_version": "", "state": {}}), "nothing installed yet"


# --- reading an APK's id -------------------------------------------------------------


def _axml(strings: list[str], utf8: bool) -> bytes:
    """A minimal binary AndroidManifest.xml: <manifest package="strings[1]">."""
    pool = b""
    offsets = []
    for s in strings:
        offsets.append(len(pool))
        if utf8:
            raw = s.encode()
            pool += bytes([len(s), len(raw)]) + raw + b"\x00"
        else:
            pool += struct.pack("<H", len(s)) + s.encode("utf-16-le") + b"\x00\x00"
    pool += b"\x00" * (-len(pool) % 4)
    header = 28
    start = header + 4 * len(strings)
    chunk = (
        struct.pack(
            "<HHIIIIII",
            0x0001,
            header,
            start + len(pool),
            len(strings),
            0,
            0x100 if utf8 else 0,
            start,
            0,
        )
        + b"".join(struct.pack("<I", o) for o in offsets)
        + pool
    )
    attr = struct.pack("<IIIHBBI", 0xFFFFFFFF, 2, 1, 8, 0, 0x03, 1)
    element = struct.pack("<HHIII", 0x0102, 16, 16 + 20 + len(attr), 1, 0xFFFFFFFF)
    element += struct.pack("<IIHHHHHH", 0xFFFFFFFF, 0, 20, 20, 1, 0, 0, 0) + attr
    body = chunk + element
    return struct.pack("<HHI", 0x0003, 8, 8 + len(body)) + body


@pytest.mark.parametrize("utf8", [True, False])
def test_the_id_an_apk_installs_as_is_read_from_it(tmp_path, utf8) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("AndroidManifest.xml", _axml(["manifest", NEW, "package"], utf8))
    apk = tmp_path / "homeframe.apk"
    apk.write_bytes(buf.getvalue())

    assert apk_info.package(str(apk)) == NEW


def test_an_unreadable_apk_has_no_id(tmp_path) -> None:
    apk = tmp_path / "broken.apk"
    apk.write_bytes(b"PK\x03\x04 not really")
    assert apk_info.package(str(apk)) is None
