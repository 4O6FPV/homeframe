"""Two deploys to one TV at once leave the server and the TV holding the same token."""

import asyncio
import time

from homeframe.tv import admin, deploy, devices, handover, health, tvs
from homeframe.tv import store as db
from homeframe.tv.tv_api import tv_for_token


def test_concurrent_deploys_to_one_tv_end_with_matching_tokens(monkeypatch, tmp_path) -> None:
    class Connection:
        def lan_url(self):
            return "http://screens:8520"

        hub_url = lan_url

        def ha_url(self):
            return "http://ha:8123"

        def ha_token(self):
            return "ha"

    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setattr(tvs, "_connection", Connection())
    monkeypatch.setattr(handover, "POLL", 0.01)
    monkeypatch.setattr(health, "REBIND_SETTLE_S", 0.0)
    db.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "bedroom", "bedroom", "Bedroom", deploy.token_hash("first"), "{}", time.time(),
    )
    held = ["first"]  # what the TV holds

    async def target(tv, body):
        return "tv:5555"

    async def shell(target, cmd, timeout=30):
        return ""

    async def install(target, apk, package=None, reopen=False):
        await asyncio.sleep(0.01)
        return "Success"

    calls = []

    async def provision(target, room, hub, token, ha_url, ha_token, package=None):
        # The race: the first deploy's hand-over to the TV finishes last.
        calls.append(token)
        await asyncio.sleep(0.05 if len(calls) == 1 else 0)
        held.append(token)
        tv_for_token(token)  # the app reconnects with it
        return "Starting: Intent { cmp=app.homeframe.tv/.ProvisionActivity }"

    monkeypatch.setattr(devices, "_target", target)
    monkeypatch.setattr(deploy, "_apks", lambda: ["homeframe.apk"])
    monkeypatch.setattr(deploy.adb, "first_backup", lambda room: None)
    monkeypatch.setattr(deploy.adb, "shell", shell)
    monkeypatch.setattr(deploy.adb, "install", install)
    monkeypatch.setattr(deploy.adb, "provision", provision)
    monkeypatch.setattr(deploy.migrate, "installed", lambda target: _none())

    async def go():
        return await asyncio.gather(
            admin.adb_deploy("bedroom", admin.AdbTarget()),
            admin.adb_deploy("bedroom", admin.AdbTarget()),
        )

    results = asyncio.run(go())
    assert len(held) == 3
    assert all(r["token_handover"]["confirmed"] for r in results)
    stored = db.q("select token_hash, pending_token_hash from tvs where id = 'bedroom'")[0]
    assert stored["token_hash"] == deploy.token_hash(held[-1]), "the server keeps the TV's token"
    assert stored["pending_token_hash"] is None


async def _none() -> set[str]:
    return set()
