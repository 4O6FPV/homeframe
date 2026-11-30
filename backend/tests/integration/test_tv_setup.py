"""The "Add a TV" guide's ADB steps, with adb itself scripted (no TV is touched).

Pinned: `check` turns what adb says into the four states the guide shows and
never raises for the TV's part; a TV adb already holds is not connected again
(that raised a second Allow prompt); the authorization timeout is read and set
through `adb_allowed_connection_time`, and an Android older than 11 needs
nothing; pairing wants the six digits and says when the TV refused; and the
routes keep the address that answered, as discovery does.
"""

from __future__ import annotations

import pytest

from homeframe.tv import adb, devices


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()


def _script(
    monkeypatch, answers: dict[str, str | Exception], seen: list[str] | None = None
) -> None:
    """adb answers by the first key found in its joined arguments."""

    async def run(*args: str, timeout: float = 30) -> str:
        line = " ".join(args)
        if seen is not None:
            seen.append(line)
        for key, answer in answers.items():
            if key in line:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return ""

    monkeypatch.setattr(adb, "_run", run)


READY = {
    "get-state": "device",
    "ro.product.model": "Google TV Streamer",
    "ro.build.version.release": "14",
    "ro.build.version.sdk": "34",
    "settings get global adb_allowed_connection_time": "604800000",
}


# --- adb.check ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answers", "state"),
    [
        (
            {
                "get-state": "error: device '10.0.0.5:5555' not found",
                "connect": "failed to connect to '10.0.0.5:5555': Connection refused",
            },
            "unreachable",
        ),
        (
            {
                "get-state": "error: no devices/emulators found",
                "connect": "cannot connect to 10.0.0.5:5555: No route to host (113)",
            },
            "unreachable",
        ),
        ({"get-state": adb.AdbError("adb -s 10.0.0.5:5555 timed out")}, "unreachable"),
        (
            {
                "get-state": "error: device '10.0.0.5:5555' not found",
                "connect": "failed to authenticate to 10.0.0.5:5555",
            },
            "unauthorized",
        ),
        (
            {"get-state": "error: device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is set"},
            "unauthorized",
        ),
        ({"get-state": "error: device offline"}, "offline"),
    ],
)
async def test_check_says_where_the_tv_stands(monkeypatch, answers, state) -> None:
    _script(monkeypatch, answers)
    result = await adb.check("10.0.0.5", 5555)
    assert result["state"] == state
    assert result["target"] == "10.0.0.5:5555"


async def test_a_ready_tv_says_its_model_and_whether_the_permission_lasts(monkeypatch) -> None:
    _script(monkeypatch, READY)
    result = await adb.check("10.0.0.5", 37123)
    assert result == {
        "state": "ready",
        "target": "10.0.0.5:37123",
        "model": "Google TV Streamer",
        "android": "14",
        "keeps_authorization": False,
    }
    _script(monkeypatch, READY | {"settings get global adb_allowed_connection_time": "0"})
    assert (await adb.check("10.0.0.5", 37123))["keeps_authorization"] is True


async def test_an_android_older_than_11_keeps_its_permission_anyway(monkeypatch) -> None:
    seen: list[str] = []
    _script(monkeypatch, READY | {"ro.build.version.sdk": "28"}, seen)
    assert (await adb.check("10.0.0.5"))["keeps_authorization"] is True
    assert not any("adb_allowed_connection_time" in line for line in seen)


async def test_a_tv_adb_already_holds_is_not_connected_again(monkeypatch) -> None:
    seen: list[str] = []
    _script(monkeypatch, {"get-state": "error: device unauthorized."}, seen)
    await adb.check("10.0.0.5")
    assert not any(line.startswith("connect") for line in seen)


async def test_a_connect_that_works_is_followed_by_the_state(monkeypatch) -> None:
    states = iter(["error: device '10.0.0.5:5555' not found", "device"])
    seen: list[str] = []

    async def run(*args: str, timeout: float = 30) -> str:
        seen.append(" ".join(args))
        if "get-state" in args:
            return next(states)
        if args[0] == "connect":
            return "connected to 10.0.0.5:5555"
        return READY.get(next((k for k in READY if k in " ".join(args)), ""), "")

    monkeypatch.setattr(adb, "_run", run)
    assert (await adb.check("10.0.0.5"))["state"] == "ready"
    assert "connect 10.0.0.5:5555" in seen


async def test_adb_missing_is_the_servers_fault_not_the_tvs(monkeypatch) -> None:
    _script(monkeypatch, {"get-state": adb.AdbError("adb could not start: no such file")})
    with pytest.raises(adb.AdbError):
        await adb.check("10.0.0.5")


# --- authorization timeout, pairing ------------------------------------------------


async def test_keeping_the_permission_writes_the_developer_option(monkeypatch) -> None:
    seen: list[str] = []
    value = {"now": "604800000"}

    async def run(*args: str, timeout: float = 30) -> str:
        line = " ".join(args)
        seen.append(line)
        if "settings put global adb_allowed_connection_time 0" in line:
            value["now"] = "0"
        if "settings get global adb_allowed_connection_time" in line:
            return value["now"]
        return "34" if "sdk" in line else ""

    monkeypatch.setattr(adb, "_run", run)
    assert await adb.keep_authorized("10.0.0.5:5555") is True
    assert "-s 10.0.0.5:5555 shell settings put global adb_allowed_connection_time 0" in seen


async def test_a_tv_that_refuses_the_setting_says_so(monkeypatch) -> None:
    _script(monkeypatch, {"sdk": "34", "settings get": "604800000"})
    assert await adb.keep_authorized("10.0.0.5:5555") is False


async def test_pairing_takes_six_digits_and_says_when_the_tv_refused(monkeypatch) -> None:
    seen: list[str] = []
    _script(monkeypatch, {"pair": "Successfully paired to 10.0.0.5:41234 [guid=adb-x]"}, seen)
    await adb.pair("10.0.0.5", 41234, " 123456 ")
    assert seen == ["pair 10.0.0.5:41234 123456"]
    with pytest.raises(adb.AdbError, match="6 digits"):
        await adb.pair("10.0.0.5", 41234, "12345a")
    _script(monkeypatch, {"pair": "Failed: Wrong password or connection was dropped."})
    with pytest.raises(adb.AdbError, match="Wrong password"):
        await adb.pair("10.0.0.5", 41234, "123456")


# --- the routes -------------------------------------------------------------------


def _office(admin) -> None:
    assert (
        admin.post(
            "/api/tv-hub/tvs", json={"id": "office", "room": "office", "name": "Office"}
        ).status_code
        == 200
    )


def test_the_check_route_keeps_the_address_that_answered(admin_client, monkeypatch) -> None:
    _office(admin_client)
    assert admin_client.post("/api/tv-hub/tvs/office/adb/check", json={}).status_code == 400

    async def waiting(ip, port):
        return {"state": "unauthorized", "target": f"{ip}:{port}"}

    monkeypatch.setattr(adb, "check", waiting)
    r = admin_client.post("/api/tv-hub/tvs/office/adb/check", json={"ip": "10.0.0.5"})
    assert r.status_code == 200 and r.json()["state"] == "unauthorized"
    # Not yet: only an address that let us in becomes the TV's.
    assert admin_client.get("/api/tv-hub/tvs/office").json()["last_ip"] == ""

    async def ready(ip, port):
        return {"state": "ready", "target": f"{ip}:{port}", "model": "SHIELD Android TV"}

    monkeypatch.setattr(adb, "check", ready)
    r = admin_client.post("/api/tv-hub/tvs/office/adb/check", json={"ip": "10.0.0.5", "port": 5555})
    assert r.json()["model"] == "SHIELD Android TV"
    tv = admin_client.get("/api/tv-hub/tvs/office").json()
    assert (tv["last_ip"], tv["adb_port"]) == ("10.0.0.5", 5555)
    assert (
        admin_client.post("/api/tv-hub/tvs/nope/adb/check", json={"ip": "10.0.0.5"}).status_code
        == 404
    )


def test_the_pair_route_pairs_then_checks_the_connect_port(admin_client, monkeypatch) -> None:
    _office(admin_client)
    calls: list[tuple] = []

    async def pair(ip, pair_port, code):
        calls.append(("pair", ip, pair_port, code))
        return "Successfully paired"

    async def check(ip, port):
        calls.append(("check", ip, port))
        return {"state": "ready", "target": f"{ip}:{port}", "model": "Google TV Streamer"}

    monkeypatch.setattr(adb, "pair", pair)
    monkeypatch.setattr(adb, "check", check)
    r = admin_client.post(
        "/api/tv-hub/tvs/office/adb/pair",
        json={"ip": "10.0.0.5", "pair_port": 41234, "code": "123456", "port": 37123},
    )
    assert r.status_code == 200, r.text
    assert r.json()["check"]["state"] == "ready"
    assert calls == [("pair", "10.0.0.5", 41234, "123456"), ("check", "10.0.0.5", 37123)]
    tv = admin_client.get("/api/tv-hub/tvs/office").json()
    assert (tv["last_ip"], tv["adb_port"]) == ("10.0.0.5", 37123)

    # Without the connect port it only pairs.
    r = admin_client.post(
        "/api/tv-hub/tvs/office/adb/pair",
        json={"ip": "10.0.0.5", "pair_port": 41234, "code": "123456"},
    )
    assert r.json() == {"paired": True}


def test_a_refused_pairing_is_a_conflict_with_the_tvs_words(admin_client, monkeypatch) -> None:
    _office(admin_client)

    async def refused(*_args):
        raise adb.AdbError("pairing with 10.0.0.5:41234 failed: Wrong password")

    monkeypatch.setattr(adb, "pair", refused)
    r = admin_client.post(
        "/api/tv-hub/tvs/office/adb/pair",
        json={"ip": "10.0.0.5", "pair_port": 41234, "code": "123456"},
    )
    assert r.status_code == 409
    assert "Wrong password" in r.json()["detail"]
    short = admin_client.post(
        "/api/tv-hub/tvs/office/adb/pair",
        json={"ip": "10.0.0.5", "pair_port": 41234, "code": "123"},
    )
    assert short.status_code == 422


def test_the_keep_authorized_route_reports_what_the_tv_took(admin_client, monkeypatch) -> None:
    _office(admin_client)

    async def target(*_args, **_kwargs):
        return "10.0.0.5:5555"

    async def kept(target):
        return target == "10.0.0.5:5555"

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(adb, "keep_authorized", kept)
    r = admin_client.post("/api/tv-hub/tvs/office/adb/keep-authorized", json={})
    assert r.status_code == 200
    assert r.json() == {"keeps_authorization": True}


def test_a_check_with_no_adb_on_the_server_is_a_bad_gateway(admin_client, monkeypatch) -> None:
    _office(admin_client)

    async def broken(*_args):
        raise adb.AdbError("adb could not start: no such file")

    monkeypatch.setattr(adb, "check", broken)
    r = admin_client.post("/api/tv-hub/tvs/office/adb/check", json={"ip": "10.0.0.5"})
    assert r.status_code == 502
