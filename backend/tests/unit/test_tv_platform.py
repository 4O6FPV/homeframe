"""An Apple TV among the TVs (tv/platform.py, #93): known by what its app says,
never reached over ADB, and not a fault while its app is closed."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from homeframe.core import screen_status as ss
from homeframe.tv import actions, deploy, platform, watch_link
from homeframe.tv import store as db

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def tvs(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    for tv_id, state in (("den", {"platform": "tvos"}), ("living", {"android": "14"})):
        db.x(
            "insert into tvs (id, room, name, token_hash, config, created, last_ip, state) "
            "values (?,?,?,?,?,?,?,?)",
            tv_id, tv_id, tv_id.title(), "x" + tv_id, "{}", 1.0, "192.0.2.20", json.dumps(state),
        )
    return db


def test_a_platform_is_one_the_server_knows_or_android() -> None:
    assert platform.clean("tvOS ") == "tvos"
    assert platform.clean("android") == "android"
    for odd in (None, "", "roku", 7, {"a": 1}):
        assert platform.clean(odd) == "android"


def test_a_tv_row_says_its_platform_parsed_or_as_stored() -> None:
    assert platform.of({"state": {"platform": "tvos"}}) == "tvos"
    assert platform.of({"state": json.dumps({"platform": "tvos"})}) == "tvos"
    assert platform.is_apple({"state": '{"platform": "tvos"}'})
    # Every TV from before the Apple TV app says nothing: an Android TV.
    for row in ({}, None, {"state": None}, {"state": ""}, {"state": "{}"}, {"state": "not json"},
                {"state": "[]"}, {"state": {"android": "14"}}):
        assert platform.of(row) == "android" and not platform.is_apple(row)


def test_pairing_notes_the_platform_before_the_first_hello(tvs) -> None:
    platform.note("living", "tvos")
    state = json.loads(db.q("select state from tvs where id = 'living'")[0]["state"])
    assert state == {"android": "14", "platform": "tvos"}
    platform.note("living", "android")
    assert not platform.is_apple(db.q("select * from tvs where id = 'living'")[0])
    platform.note("nobody", "tvos")  # a TV that is gone: nothing to do


def test_nothing_is_installed_on_an_apple_tv_from_here(tvs, monkeypatch) -> None:
    import asyncio

    from homeframe.core.errors import ServiceError

    tried: list[str] = []

    async def install(tv_id, _body):
        tried.append(tv_id)
        return {}

    monkeypatch.setattr(deploy, "deploy", install)
    out = asyncio.run(deploy.deploy_all())
    assert tried == ["living"]
    assert out["results"]["den"] == "updated on the Apple TV"
    with pytest.raises(ServiceError) as refused:
        asyncio.run(deploy._deploy("den", deploy.AdbTarget()))
    assert "Apple TV" in str(refused.value.detail)


def test_an_apple_tv_is_never_reached_over_adb(tvs, monkeypatch) -> None:
    import asyncio

    async def connect(*_a, **_k):
        raise AssertionError("ADB was tried on an Apple TV")

    monkeypatch.setattr(actions.adb, "connect", connect)
    monkeypatch.setattr(watch_link.adb, "connect", connect)
    row = db.tv_row(db.q("select * from tvs where id = 'den'")[0])
    with pytest.raises(actions.ActionError, match="Apple TV"):
        asyncio.run(actions.TvActions.tv_off(None, row))  # type: ignore[arg-type]
    link = watch_link.TvWatchLink()
    assert "Apple TV" in (asyncio.run(link.wake("den")) or "")
    assert asyncio.run(link.playback("den")) is None


def tv(**over) -> dict:
    base = {
        "id": "den", "name": "Den Apple TV", "room": "den", "app_version": "0.1.0",
        "connected": True, "last_seen": NOW.timestamp() - 20,
        "state": {"platform": "tvos", "home_visible": True},
    }
    base.update(over)
    return base


def test_a_closed_apple_tv_app_is_not_a_fault() -> None:
    assert ss.tv_status(tv(), NOW).state == "working"
    closed = ss.tv_status(tv(connected=False, last_seen=NOW.timestamp() - 86_400), NOW)
    assert (closed.state, closed.tone) == ("asleep", "idle")
    assert "only while it is" in closed.detail
    # An Android TV that is gone is still said so.
    gone = ss.tv_status(tv(connected=False, state={}), NOW)
    assert (gone.state, gone.tone) == ("offline", "alert")
    fresh = ss.tv_status(tv(app_version=None, connected=False, last_seen=None), NOW)
    assert fresh.state == "setup" and "Apple TV" in fresh.detail


def test_the_apple_tv_app_is_not_an_old_android_app() -> None:
    from homeframe.tv import migrate

    apple = {"app_version": "0.1.0", "state": {"platform": "tvos", "package": "app.homeframe.ios"}}
    assert migrate.on_legacy(apple) is False
    assert migrate.on_legacy({"app_version": "3.0", "state": {}}) is True
