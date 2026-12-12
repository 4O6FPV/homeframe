"""A restricted TV reaches Home Assistant only through the server (#113,
tv/access.py `guard_transport`, `ha_token_for`).

A TV on "direct" calls Home Assistant with its own token, past the server's
profile check, so a Kid, Guest or Simple TV is never handed a token, is told to
erase one it holds, and is always sent the server transport."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from homeframe.permissions.model import Options
from homeframe.permissions.policy import policy_for
from homeframe.tv import access, deploy, devices, handover, health, tv_api, tvs
from homeframe.tv import store as db
from homeframe.tv.tv_api import tv_for_token


class Permissions:
    """Each TV's policies, by id: none for an Adult TV."""

    def __init__(self, **by_tv) -> None:
        self.by_tv = by_tv

    def policies_for(self, caller):
        policy = self.by_tv.get(caller.removeprefix("tv:"))
        return [policy] if policy is not None else []


class Broken:
    def policies_for(self, caller):
        raise RuntimeError("the record could not be read")


KID = policy_for("kid", Options(), here="den")
GUEST = policy_for("guest", Options(), here="den")
SIMPLE = policy_for("simple", Options(), here="den")
TV = {"id": "den", "room": "den"}


def test_an_adult_tv_keeps_the_transport_its_admin_chose() -> None:
    for cfg in ({"ha_transport": "direct"}, {"ha_transport": "proxy"}):
        sent = access.guard_transport(Permissions(), TV, cfg)
        assert sent["ha_transport"] == cfg["ha_transport"]
        assert sent["ha_direct"] is True
    # A server with no profiles at all (a bare TV app's test, an old setup).
    assert access.guard_transport(None, TV, {"ha_transport": "direct"})["ha_direct"] is True


@pytest.mark.parametrize("policy", [KID, GUEST, SIMPLE], ids=["kid", "guest", "simple"])
def test_a_restricted_tv_is_always_sent_through_the_server(policy) -> None:
    cfg = {"ha_transport": "direct", "notes": True}
    sent = access.guard_transport(Permissions(den=policy), TV, cfg)
    assert sent["ha_transport"] == "proxy"
    assert sent["ha_direct"] is False
    assert sent["notes"] is True
    assert cfg["ha_transport"] == "direct", "the stored config is not changed"


def test_an_adult_tv_with_its_music_narrowed_is_restricted_too() -> None:
    queue = policy_for("adult", None, here="den", music="queue")
    assert queue is not None
    assert access.guard_transport(Permissions(den=queue), TV, {})["ha_direct"] is False


def test_a_record_that_cannot_be_read_fails_closed() -> None:
    sent = access.guard_transport(Broken(), TV, {"ha_transport": "direct"})
    assert (sent["ha_transport"], sent["ha_direct"]) == ("proxy", False)
    assert access.ha_token_for(Broken(), "den", "ha-secret") == ""


def test_a_restricted_tv_is_handed_no_home_assistant_token() -> None:
    assert access.ha_token_for(Permissions(), "den", "ha-secret") == "ha-secret"
    assert access.ha_token_for(None, "den", "ha-secret") == "ha-secret"
    for policy in (KID, GUEST, SIMPLE):
        assert access.ha_token_for(Permissions(den=policy), "den", "ha-secret") == ""


class Connection:
    def lan_url(self):
        return "http://screens:8520"

    hub_url = lan_url

    def ha_url(self):
        return "http://ha:8123"

    def ha_token(self):
        return "ha-secret"


def _bind(monkeypatch, permissions, platform: str = "") -> dict:
    from homeframe.api import pairing
    from homeframe.tv import platform as tv_platform

    monkeypatch.setattr(tv_platform, "note", lambda tv_id, platform: None)

    monkeypatch.setattr(tvs, "_connection", Connection())
    monkeypatch.setattr(tvs, "_tv", lambda tv_id: {"id": tv_id, "name": "Den TV", "room": "den"})

    async def rotate(tv_id):
        return "new-tv-token"

    monkeypatch.setattr(deploy, "rotate_token", rotate)
    monkeypatch.setattr(pairing, "discovery_secret", lambda secrets: "proof")
    ctx = SimpleNamespace(permissions=permissions, secrets=None)
    body = pairing.ClaimRequest(code="ABC-DEFG", existing="den")
    pending = SimpleNamespace(kind="tv", platform=platform)
    _bound, delivery = asyncio.run(pairing._bind_tv(ctx, body, pending))
    return delivery


def test_pairing_a_kid_tv_again_hands_it_no_token(monkeypatch) -> None:
    assert _bind(monkeypatch, Permissions())["ha_token"] == "ha-secret"
    delivery = _bind(monkeypatch, Permissions(den=KID))
    assert delivery["ha_token"] == ""
    assert delivery["token"] == "new-tv-token" and delivery["ha_url"] == "http://ha:8123"


@pytest.mark.parametrize("permissions", [Permissions(), Permissions(den=KID)])
def test_pairing_an_apple_tv_hands_it_no_token_whatever_its_profile(
    monkeypatch, permissions
) -> None:
    """The Apple TV app reaches Home Assistant only through the server, so no
    profile, a Kid's or an adult's, is handed the token or the address."""
    delivery = _bind(monkeypatch, permissions, platform="tvos")
    assert delivery["ha_token"] == "" and delivery["ha_url"] == ""
    assert delivery["token"] == "new-tv-token"


def test_deploying_a_guest_tv_provisions_it_without_a_token(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setattr(tvs, "_connection", Connection())
    monkeypatch.setattr(handover, "POLL", 0.01)
    monkeypatch.setattr(health, "REBIND_SETTLE_S", 0.0)
    monkeypatch.setattr(tv_api, "permissions", Permissions(den=GUEST))
    db.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "den", "den", "Den", deploy.token_hash("first"), "{}", time.time(),
    )
    handed: list[str] = []

    async def target(tv, body):
        return "tv:5555"

    async def shell(target, cmd, timeout=30):
        return ""

    async def install(target, apk, package=None, reopen=False):
        return "Success"

    async def provision(target, room, hub, token, ha_url, ha_token, package=None):
        handed.append(ha_token)
        tv_for_token(token)  # the app reconnects with it
        return "Starting"

    async def installed(target):
        return set()

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(deploy, "_apks", lambda: ["homeframe.apk"])
    monkeypatch.setattr(deploy.adb, "first_backup", lambda room: None)
    monkeypatch.setattr(deploy.adb, "shell", shell)
    monkeypatch.setattr(deploy.adb, "install", install)
    monkeypatch.setattr(deploy.adb, "provision", provision)
    monkeypatch.setattr(deploy.migrate, "installed", installed)

    asyncio.run(deploy._deploy("den", devices.AdbTarget()))
    assert handed == [""]

    monkeypatch.setattr(tv_api, "permissions", Permissions())
    handed.clear()
    asyncio.run(deploy._deploy("den", devices.AdbTarget()))
    assert handed == ["ha-secret"]
