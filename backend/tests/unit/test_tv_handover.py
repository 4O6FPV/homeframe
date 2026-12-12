"""A new device token is offered beside the old one and promoted when the TV uses it
(tv/handover.py), so a provision that never reached the app can't lock the TV out
(the living room Shield, 403 for 40 minutes after a deploy, 2026-11-27)."""

from __future__ import annotations

import asyncio
import sqlite3
import time

import pytest

from homeframe.tv import deploy, handover, health
from homeframe.tv import store as db
from homeframe.tv.tv_api import HTTPException, token_hash, tv_for_token


@pytest.fixture
def tv(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setattr(handover, "POLL", 0.01)
    monkeypatch.setattr(handover, "WAITS", (0.05, 0.05, 0.05))
    monkeypatch.setattr(handover, "PAUSES", (0.0, 0.0, 0.0))
    db.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "den", "den", "Den", token_hash("old"), "{}", time.time(),
    )
    return "den"


def _row() -> dict:
    return db.q("select token_hash, pending_token_hash from tvs where id = 'den'")[0]


def test_old_and_new_tokens_both_open_the_tv_during_a_hand_over(tv) -> None:
    handover.offer(tv, token_hash("new"))
    assert tv_for_token("old")["id"] == tv
    assert _row()["pending_token_hash"] == token_hash("new"), "the old token doesn't promote"


def test_the_new_token_is_promoted_on_first_use_and_the_old_one_then_refused(tv) -> None:
    handover.offer(tv, token_hash("new"))
    assert tv_for_token("new")["id"] == tv
    assert _row() == {"token_hash": token_hash("new"), "pending_token_hash": None}
    with pytest.raises(HTTPException):
        tv_for_token("old")
    assert tv_for_token("new")["id"] == tv


def test_a_second_offer_replaces_the_first_unused_one(tv) -> None:
    handover.offer(tv, token_hash("lost"))
    handover.offer(tv, token_hash("new"))
    with pytest.raises(HTTPException):
        tv_for_token("lost")
    assert tv_for_token("old")["id"] == tv


def test_rotating_offers_the_token_without_cutting_off_the_old_one(tv) -> None:
    token = asyncio.run(deploy.rotate_token(tv))
    assert tv_for_token("old")["id"] == tv
    assert tv_for_token(token)["id"] == tv
    with pytest.raises(HTTPException):
        tv_for_token("old")


def test_a_provision_the_app_never_ran_is_retried_until_the_tv_comes_back(tv) -> None:
    tries: list[int] = []

    async def provision() -> str:
        tries.append(1)
        if len(tries) == 2:  # only the second one reaches the app
            tv_for_token("new")
        return "Starting: Intent { cmp=app.homeframe.tv/.ProvisionActivity }"

    result = asyncio.run(handover.hand_over(tv, token_hash("new"), provision))
    assert result == {"confirmed": True, "attempts": 2}
    assert _row()["token_hash"] == token_hash("new")


def test_am_start_errors_and_adb_failures_are_retried(tv) -> None:
    outs = iter(["Error: Activity class does not exist.", RuntimeError("device offline")])

    async def provision() -> str:
        nxt = next(outs, None)
        if isinstance(nxt, Exception):
            raise nxt
        if nxt is None:
            tv_for_token("new")
            return "Starting: Intent { cmp=x }"
        return nxt

    result = asyncio.run(handover.hand_over(tv, token_hash("new"), provision))
    assert result == {"confirmed": True, "attempts": 3}


def test_a_tv_that_never_picks_the_token_up_stays_on_its_old_one(tv) -> None:
    async def provision() -> str:
        return "Starting: Intent { cmp=x }"

    result = asyncio.run(handover.hand_over(tv, token_hash("new"), provision))
    assert result == {"confirmed": False, "attempts": 3}
    # Never locked out: the old token still works, and the new one if it lands later.
    assert tv_for_token("old")["id"] == tv
    assert tv_for_token("new")["id"] == tv
    assert _row()["token_hash"] == token_hash("new")


def test_an_older_hub_db_gains_the_column(tmp_path, monkeypatch) -> None:
    folder = tmp_path / "old"
    folder.mkdir()
    conn = sqlite3.connect(folder / "hub.db")
    conn.execute(
        "create table tvs (id text primary key, room text not null, name text not null,"
        " token_hash text not null, config text not null, last_seen real default 0,"
        " last_ip text default '', adb_port integer default 5555, app_version text default '',"
        " state text default '{}', apps text default '[]', created real not null)"
    )
    conn.execute(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        ("den", "den", "Den", token_hash("old"), "{}", 0),
    )
    conn.commit()
    conn.close()
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(folder))
    assert tv_for_token("old")["pending_token_hash"] is None


# --- the key service after an update -----------------------------------------------------

SVC = "app.homeframe.tv/app.homeframe.tv.KeyService"
CRASHED = f"     Bound services:{{}}\n     Crashed services:{{{{{SVC}}}}}]\n"
BOUND = (
    "     Bound services:{Service[label=Homeframe, feedbackType[], capabilities=8]}\n"
    "     Crashed services:{}]\n"
)


def _fake_tv(monkeypatch, dumps: list[str]) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(health, "REBIND_SETTLE_S", 0.0)

    async def shell(target, cmd, timeout=30):
        calls.append(cmd)
        if cmd == "dumpsys accessibility":
            return dumps.pop(0)
        if cmd == "settings get secure enabled_accessibility_services":
            return SVC
        return ""

    from homeframe.tv import adb

    monkeypatch.setattr(adb, "shell", shell)
    return calls


@pytest.mark.parametrize(
    ("dumps", "expected", "reset"),
    [
        ([BOUND], "bound", False),
        ([CRASHED, BOUND], "rebound", True),
        ([CRASHED, CRASHED], "crashed", True),
        (["     Bound services:{}\n", BOUND], "rebound", True),
    ],
)
def test_a_crashed_or_unbound_key_service_is_bound_again(
    monkeypatch, dumps, expected, reset
) -> None:
    calls = _fake_tv(monkeypatch, list(dumps))
    assert asyncio.run(health.ensure_key_service("tv:5555", SVC)) == expected
    re_set = "settings put secure enabled_accessibility_services null" in calls
    assert re_set is reset
    if reset:
        assert f"settings put secure enabled_accessibility_services {SVC}" in calls
        assert "settings put secure accessibility_enabled 1" in calls


def test_a_tv_from_google_play_is_never_installed_over(tv, monkeypatch) -> None:
    """Play updates it (tv/deploy.py from_store): no ADB install, and Update all says so."""
    import json

    from homeframe.core.errors import Conflict

    db.x("update tvs set state = ?, last_ip = ? where id = 'den'",
         json.dumps({"distribution": "play"}), "10.0.0.9")
    with pytest.raises(Conflict, match="Google Play"):
        asyncio.run(deploy._deploy(tv, deploy.AdbTarget()))
    assert asyncio.run(deploy.deploy_all())["results"] == {"den": "updated by Google Play"}


def test_a_tv_from_the_amazon_appstore_is_never_installed_over(tv, monkeypatch) -> None:
    """Amazon signs it with its own key (#91): no ADB install, and Update all says so."""
    import json

    from homeframe.core.errors import Conflict

    db.x("update tvs set state = ?, last_ip = ? where id = 'den'",
         json.dumps({"distribution": "amazon"}), "10.0.0.9")
    with pytest.raises(Conflict, match="the Amazon Appstore"):
        asyncio.run(deploy._deploy(tv, deploy.AdbTarget()))
    assert asyncio.run(deploy.deploy_all())["results"] == {"den": "updated by the Amazon Appstore"}
