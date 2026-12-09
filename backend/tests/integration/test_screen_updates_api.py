"""Setting Raspberry Pi screens up and updating them from the admin (§16.3,
api/screen_updates.py, provision/{bundle,updatekey,updates}.py): the served,
pinned install line; the signed bundle; screens waiting to be set up; versions,
staged updates that count a screen done only when the Pi confirms it kept the
new version; OS updates on a schedule; the support table.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
import tarfile
from datetime import timedelta

import pytest
import yaml
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from homeframe import __version__
from homeframe.api.agent import _restart_ok
from homeframe.panels.pairing import PairingBook
from homeframe.provision import bundle as bundle_mod
from homeframe.provision.updates import UPDATE_TIMEOUT_S, Hardware, software_of, support
from tests.conftest import AdminClient, without_session

PI5 = {
    "model": "Raspberry Pi 5 Model B Rev 1.0",
    "memory_mb": 8048,
    "os_codename": "bookworm",
    "arch": "aarch64",
}


def _panel(admin: AdminClient, panel_id: str) -> str:
    admin.post("/api/panels", json={"id": panel_id, "name": panel_id.title() + " screen"})
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _report(admin: AdminClient, token: str, **body) -> dict:
    with without_session(admin) as raw:
        reply = raw.post(
            "/api/agent/report",
            json={"agent_version": "0.3.2", "hardware": PI5, "ota": True, **body},
            headers={"X-Panel-Token": token},
        )
    assert reply.status_code == 200, reply.text
    return reply.json()


def _rows(admin: AdminClient) -> dict[str, dict]:
    return {r["id"]: r for r in admin.get("/api/screen-software").json()["screens"]}


def _kept(admin: AdminClient, token: str, told: dict, *, ok: bool = True, **extra) -> dict:
    """The Pi's next report after its helper finished: the result names the request."""
    result = {"request": told["request"], "version": told["version"], "ok": ok}
    if not ok:
        result.update(kept="0.3.2", reason="the new version did not start")
    version = told["version"] if ok else "0.3.2"
    return _report(admin, token, agent_version=version, update_result=result, **extra)


@pytest.fixture
def shipping(monkeypatch):
    monkeypatch.setattr("homeframe.api.agent.shipped_agent_version", lambda: "0.4.0")


# --- the served install ------------------------------------------------------------


def test_the_one_line_pins_the_bootstrap_which_pins_the_bundle(admin_client: AdminClient) -> None:
    line = admin_client.get("/api/provision/one-line").json()
    # The images are release files: the link needs the server's release, which the
    # screen software's own version is not.
    assert line["release"] == __version__
    with without_session(admin_client) as raw:
        script = raw.get("/agent/install.sh")
        tarball = raw.get("/agent/bundle.tar.gz")
    assert script.status_code == 200 and tarball.status_code == 200
    assert hashlib.sha256(script.content).hexdigest() == line["bootstrap_sha256"]
    assert line["bootstrap_sha256"] in line["command"]
    assert hashlib.sha256(tarball.content).hexdigest() == line["bundle_sha256"]
    assert line["bundle_sha256"] in script.text
    assert "sha256sum -c" in script.text and "-4" in script.text
    with tarfile.open(fileobj=io.BytesIO(tarball.content), mode="r:gz") as archive:
        names = archive.getnames()
    assert "agent/install.sh" in names and "agent/hadash_agent/__init__.py" in names
    assert not any("__pycache__" in n for n in names)


def test_the_one_line_uses_its_own_temporary_file(admin_client: AdminClient) -> None:
    found = admin_client.get("/api/provision/one-line").json()
    line = found["command"]
    assert "/tmp/homeframe-install.sh" not in line
    assert line.startswith('f="$(mktemp)"') and 'sudo bash "$f" --pair' in line
    assert f"echo '{found['bootstrap_sha256']}  '\"$f\"" in line


def test_the_bootstrap_cleans_up_after_the_installer(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        script = raw.get("/agent/install.sh").text
    # `exec` would drop the EXIT trap and leave the download behind.
    assert "exec bash" not in script
    assert "trap 'rm -rf \"$work\"' EXIT" in script


def test_the_first_boot_lines_are_valid_cloud_init(admin_client: AdminClient) -> None:
    line = admin_client.get("/api/provision/one-line").json()
    parsed = yaml.safe_load(line["first_boot"])
    assert list(parsed) == ["runcmd"]
    wait, install = parsed["runcmd"]
    assert wait[:2] == ["sh", "-c"] and "/healthz" in wait[2]
    assert install[:2] == ["sh", "-c"] and line["bootstrap_sha256"] in install[2]
    assert install[2].endswith("--pair")


def test_the_bundle_is_signed_by_the_servers_update_key(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        tarball = raw.get("/agent/bundle.tar.gz").content
        signature = raw.get("/agent/bundle.tar.gz.sig").content
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
        pem = archive.extractfile("agent/update-key.pem").read()
    key = load_pem_public_key(pem)
    assert len(signature) == 64
    key.verify(signature, tarball)  # raises when it does not match
    with pytest.raises(InvalidSignature):
        key.verify(signature, tarball + b"\0")
    # What install.sh accepts as a pinned key (agent/lib/updates.sh).
    lines = pem.decode().strip().splitlines()
    assert len(lines) == 3 and re.fullmatch(r"MCowBQYDK2VwAyEA[A-Za-z0-9+/]{43}=", lines[1])


def test_the_update_key_survives_a_restart(admin_client: AdminClient) -> None:
    ctx = admin_client.raw.app.state.ctx
    from homeframe.provision.updatekey import public_pem

    assert public_pem(ctx.secrets) == public_pem(ctx.secrets)


def test_the_bundle_is_the_same_bytes_every_time(admin_client: AdminClient) -> None:
    secrets = admin_client.raw.app.state.ctx.secrets
    bundle_mod._cache.clear()  # noqa: SLF001
    first = bundle_mod.bundle(secrets)
    bundle_mod._cache.clear()  # noqa: SLF001
    assert bundle_mod.bundle(secrets).sha256 == first.sha256


def test_the_code_page_draws_the_code_from_the_address_fragment(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        page = raw.get("/agent/code")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "location.hash" in page.text and "textContent" in page.text
    assert "innerHTML" not in page.text


def test_the_one_line_is_for_admins(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        assert raw.get("/api/provision/one-line").status_code in (401, 403)
        assert raw.get("/api/pair/waiting").status_code in (401, 403)


# --- waiting to be set up -----------------------------------------------------------


def test_a_pi_showing_a_code_is_waiting_without_its_code(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        started = raw.post(
            "/api/pair/start", json={"kind": "agent", "label": "Raspberry Pi 5 · hall-pi"}
        ).json()
        raw.post("/api/pair/start", json={"kind": "browser", "label": "Chromium"})
    # The browser is listed too, with its code (#108); the Pi never with its own.
    [row] = [r for r in admin_client.get("/api/pair/waiting").json()["waiting"]
             if r["kind"] == "agent"]
    assert row["label"] == "Raspberry Pi 5 · hall-pi" and row["kind"] == "agent"
    assert row["shown"] is None, "not said yet"
    text = str(row)
    assert started["code"].replace("-", "") not in text.replace("-", "")
    assert started["secret"] not in text


def test_a_pi_says_whether_its_screen_shows_the_code() -> None:
    book = PairingBook()
    pending, secret = book.start("agent", "Raspberry Pi 5 · hall-pi", "192.0.2.7")
    asyncio.run(book.wait(pending.id, secret, timeout=0, shown=False))
    assert book.waiting()[0]["shown"] is False
    asyncio.run(book.wait(pending.id, secret, timeout=0, shown=True))
    assert book.waiting()[0]["shown"] is True
    # Somebody without the secret cannot say it.
    asyncio.run(book.wait(pending.id, "wrong", timeout=0, shown=False))
    assert book.waiting()[0]["shown"] is True


def test_a_pi_says_why_its_screen_cannot_show_the_code() -> None:
    """The browser has the code and a desktop has the display (#189): the Pi
    says "not shown" and why, and the reason goes when the cause does."""
    book = PairingBook()
    pending, secret = book.start("agent", "Raspberry Pi 4", "192.0.2.7")
    asyncio.run(book.wait(pending.id, secret, timeout=0, shown=True))
    assert "why_not" not in book.waiting()[0]
    asyncio.run(
        book.wait(pending.id, secret, timeout=0, shown=False, why_not="desktop-session:user")
    )
    row = book.waiting()[0]
    assert row["shown"] is False and row["why_not"] == "desktop-session:user"
    # A reason only goes with "not shown".
    asyncio.run(book.wait(pending.id, secret, timeout=0, shown=True, why_not="no-output"))
    assert book.waiting()[0]["shown"] is True and "why_not" not in book.waiting()[0]


# --- versions and updates -------------------------------------------------------------


def test_a_pi_says_what_it_is_and_the_tier_follows_its_model(admin_client: AdminClient) -> None:
    token = _panel(admin_client, "hall")
    reply = _report(
        admin_client, token, hardware={**PI5, "model": "Raspberry Pi 3 Model B Rev 1.2"}
    )
    assert reply["tuning"]["tier"] == "low"
    assert reply["update"] is None and reply["os_updates_policy"]["enabled"] is False
    [screen] = admin_client.get("/api/screen-software").json()["screens"]
    assert screen["support"]["sentence"].startswith("Raspberry Pi 3B: works in the light tier")


def test_an_update_carries_a_request_id_and_no_hash(admin_client: AdminClient, shipping) -> None:
    token = _panel(admin_client, "hall")
    _report(admin_client, token)
    assert admin_client.post("/api/screen-software/hall/update").status_code == 200
    told = _report(admin_client, token)["update"]
    assert told["version"] == "0.4.0" and re.fullmatch(r"[0-9a-f]{32}", told["request"])


def test_a_screen_is_done_only_when_the_pi_confirms_it_kept_the_version(
    admin_client: AdminClient, shipping
) -> None:
    token = _panel(admin_client, "hall")
    _report(admin_client, token)
    admin_client.post("/api/screen-software/hall/update")
    told = _report(admin_client, token)["update"]
    # The new agent reports before the helper has seen it healthy: it may
    # still be rolled back, so this is not done.
    _report(admin_client, token, agent_version="0.4.0")
    assert _rows(admin_client)["hall"]["state"] == "updating"
    _kept(admin_client, token, told)
    row = _rows(admin_client)["hall"]
    assert row["state"] == "done" and row["current"]


def test_a_stale_result_does_not_fail_a_retry(admin_client: AdminClient, shipping) -> None:
    token = _panel(admin_client, "hall")
    _report(admin_client, token)
    admin_client.post("/api/screen-software/hall/update")
    first = _report(admin_client, token)["update"]
    _kept(admin_client, token, first, ok=False)
    assert _rows(admin_client)["hall"]["state"] == "failed"
    admin_client.post("/api/screen-software/hall/update")
    # The Pi still reports the old attempt's result until the helper runs again.
    stale = {"request": first["request"], "version": "0.4.0", "ok": False, "kept": "0.3.2"}
    retry = _report(admin_client, token, update_result=stale)["update"]
    assert _rows(admin_client)["hall"]["state"] == "updating"
    assert retry["request"] != first["request"]


def test_update_all_goes_one_screen_first_then_the_rest(
    admin_client: AdminClient, shipping
) -> None:
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    _report(admin_client, hall)
    _report(admin_client, desk)
    asked = admin_client.post("/api/screen-software/update-all").json()["asked"]
    assert len(asked) == 2
    first, second = asked
    tokens = {"hall": hall, "desk": desk}
    told = _report(admin_client, tokens[first])["update"]
    assert _report(admin_client, tokens[second])["update"] is None, "the rest wait"
    _report(admin_client, tokens[first], agent_version="0.4.0")
    assert _report(admin_client, tokens[second])["update"] is None, "not confirmed yet"
    _kept(admin_client, tokens[first], told)
    assert _report(admin_client, tokens[second])["update"]["version"] == "0.4.0"
    assert _rows(admin_client)[first]["state"] == "done"


def test_a_pi_that_rolled_back_says_what_it_kept_and_the_rest_wait(
    admin_client: AdminClient, shipping
) -> None:
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    _report(admin_client, hall)
    _report(admin_client, desk)
    first, second = admin_client.post("/api/screen-software/update-all").json()["asked"]
    tokens = {"hall": hall, "desk": desk}
    told = _report(admin_client, tokens[first])["update"]
    _kept(admin_client, tokens[first], told, ok=False)
    rows = _rows(admin_client)
    assert rows[first]["state"] == "failed"
    assert rows[first]["message"] == "Kept 0.3.2: the new version did not start."
    assert rows[second]["state"] is None and "the rest waited" in rows[second]["message"]
    assert _report(admin_client, tokens[second])["update"] is None


def test_another_screens_heartbeat_does_not_move_the_queue(
    admin_client: AdminClient, shipping
) -> None:
    den = _panel(admin_client, "den")
    _report(admin_client, den)
    admin_client.post("/api/screen-software/den/update")
    _kept(admin_client, den, _report(admin_client, den)["update"])
    assert _rows(admin_client)["den"]["state"] == "done"
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    _report(admin_client, hall)
    _report(admin_client, desk)
    first, second = admin_client.post("/api/screen-software/update-all").json()["asked"]
    assert "den" not in (first, second)
    tokens = {"hall": hall, "desk": desk}
    # den was done before this batch: its heartbeats are not the leader's news.
    _report(admin_client, den, agent_version="0.4.0")
    _report(admin_client, den, agent_version="0.4.0")
    assert _report(admin_client, tokens[second])["update"] is None
    assert _rows(admin_client)[second]["state"] == "queued"


def test_a_leader_that_never_comes_back_fails_and_the_rest_wait(
    admin_client: AdminClient, shipping
) -> None:
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    _report(admin_client, hall)
    _report(admin_client, desk)
    first, second = admin_client.post("/api/screen-software/update-all").json()["asked"]
    book = software_of(admin_client.raw.app.state.ctx)
    real = book._now  # noqa: SLF001
    book._now = lambda: real() + timedelta(seconds=UPDATE_TIMEOUT_S + 60)  # noqa: SLF001
    # The leader is gone (no heartbeat): the list itself notices.
    rows = _rows(admin_client)
    assert rows[first]["state"] == "failed"
    assert rows[second]["state"] is None and "the rest waited" in rows[second]["message"]


def test_a_pi_without_the_update_helper_is_asked_to_reinstall(
    admin_client: AdminClient, shipping
) -> None:
    old = _panel(admin_client, "old")
    _report(admin_client, old, ota=None)  # 0.3.x says nothing about it
    row = _rows(admin_client)["old"]
    assert row["ota"] is False
    assert row["message"] == "Reinstall from the admin to turn on updates."
    assert admin_client.post("/api/screen-software/old/update").status_code == 409
    assert admin_client.post("/api/screen-software/update-all").json()["asked"] == []


def test_os_updates_are_off_until_scheduled(admin_client: AdminClient) -> None:
    token = _panel(admin_client, "hall")
    saved = admin_client.put("/api/screen-software/os", json={"enabled": True, "at": "04:15"})
    assert saved.status_code == 200, saved.text
    assert _report(admin_client, token, os_updates=14)["os_updates_policy"] == {
        "enabled": True,
        "at": "04:15",
    }
    assert admin_client.get("/api/screen-software").json()["screens"][0]["os_updates"] == 14
    assert admin_client.put("/api/screen-software/os", json={"at": "25:00"}).status_code == 422


def test_a_screen_from_an_image_updates_its_system_until_the_admin_chooses(
    admin_client: AdminClient,
) -> None:
    token = _panel(admin_client, "kitchen")
    assert _report(admin_client, token, image=True)["os_updates_policy"]["enabled"] is True
    assert _report(admin_client, token)["os_updates_policy"]["enabled"] is False
    admin_client.put("/api/screen-software/os", json={"enabled": False, "at": "03:30"})
    assert _report(admin_client, token, image=True)["os_updates_policy"]["enabled"] is False


def _config(admin: AdminClient, token: str) -> dict:
    with without_session(admin) as raw:
        reply = raw.get("/api/agent/config", headers={"X-Panel-Token": token})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_screens_announce_the_server_unless_the_admin_turns_it_off(
    admin_client: AdminClient,
) -> None:
    """Discovery across networks (agent relay.py): on by default, one switch
    for the house, told to each screen in its config and every report reply."""
    token = _panel(admin_client, "hall")
    assert admin_client.get("/api/screen-software").json()["relay"] == {"enabled": True}
    assert _config(admin_client, token)["discovery"] == {"relay": True}
    assert _report(admin_client, token)["discovery"] == {"relay": True}

    saved = admin_client.put("/api/screen-software/relay", json={"enabled": False})
    assert saved.status_code == 200 and saved.json() == {"enabled": False}
    assert admin_client.get("/api/screen-software").json()["relay"] == {"enabled": False}
    assert _config(admin_client, token)["discovery"] == {"relay": False}
    assert _report(admin_client, token)["discovery"] == {"relay": False}
    said = [item["sentence"] for item in admin_client.get("/api/activity").json()["items"]]
    assert any("screens announcing Homeframe on their networks off" in s for s in said), said

    admin_client.put("/api/screen-software/relay", json={"enabled": True})
    assert _report(admin_client, token)["discovery"] == {"relay": True}
    odd = admin_client.put("/api/screen-software/relay", json={"enabled": "maybe"})
    assert odd.status_code == 422


def test_the_relay_switch_is_for_admins(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        refused = raw.put("/api/screen-software/relay", json={"enabled": False})
    assert refused.status_code in (401, 403)
    assert admin_client.get("/api/screen-software").json()["relay"] == {"enabled": True}


def test_a_screen_is_told_the_houses_time_zone(admin_client: AdminClient, monkeypatch) -> None:
    """A screen from an image starts in UTC and showed UTC on its board: the
    server now says where the house is, in the config and in every reply."""
    token = _panel(admin_client, "hall")
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    assert _config(admin_client, token)["timezone"] == "America/Los_Angeles"
    assert _report(admin_client, token)["timezone"] == "America/Los_Angeles"
    # The house moved (Home Assistant's zone changed): the next reply says so.
    monkeypatch.setenv("TZ", "America/Chicago")
    assert _report(admin_client, token)["timezone"] == "America/Chicago"


def test_a_mini_pc_is_told_the_houses_time_zone_too(admin_client: AdminClient, monkeypatch) -> None:
    """#231: a mini PC from the setup stick is the screen that starts in UTC,
    and its platform is `pc`, not `pi`: the zone and the relay switch were
    served to Pis alone, so it was never told. Seen on a virtual PC: its
    config had neither key."""
    token = _panel(admin_client, "office")
    pc = {"model": "Example NUC", "arch": "x86_64", "gpu": "i915"}
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    told = _report(admin_client, token, hardware=pc)
    assert _rows(admin_client)["office"]["hardware"]["arch"] == "x86_64"
    assert told["timezone"] == "America/Los_Angeles"
    assert told["discovery"] == {"relay": True}
    config = _config(admin_client, token)
    assert config["timezone"] == "America/Los_Angeles"
    assert config["discovery"] == {"relay": True}
    assert "rotation" in config


@pytest.mark.parametrize("unchosen", ["", "UTC", "Etc/UTC", "Not/AZone", "../etc/passwd"])
def test_a_house_with_no_zone_chosen_leaves_the_screens_zone_alone(
    admin_client: AdminClient, monkeypatch, unchosen: str
) -> None:
    token = _panel(admin_client, "hall")
    monkeypatch.setenv("TZ", unchosen)
    assert _config(admin_client, token)["timezone"] is None
    assert _report(admin_client, token)["timezone"] is None


def test_a_tablet_is_not_a_pi(admin_client: AdminClient) -> None:
    token = _panel(admin_client, "tab")
    reply = _report(admin_client, token, platform="android")
    assert "update" not in reply
    # Android keeps its own time zone, and the app does not relay.
    assert "timezone" not in reply and "discovery" not in reply
    assert admin_client.get("/api/screen-software").json()["screens"] == []


def test_restart_is_not_safe_near_an_alarm() -> None:
    assert _restart_ok({"ringing": False, "upcoming": []})
    assert not _restart_ok({"ringing": True})
    # The alarms could not be read (#186): not the moment to restart.
    assert not _restart_ok(None)
    # An alarm with no time is not one that is due.
    assert _restart_ok({"upcoming": [{"label": "someday"}]})


# --- the support table ---------------------------------------------------------------------


def test_the_support_table_answers_in_plain_words() -> None:
    assert support(Hardware(**{**PI5, "arch": "armv7l"}))["sentence"] == (
        "32-bit Raspberry Pi OS is not supported. Flash the card again with the 64-bit image."
    )
    old = support(Hardware(**{**PI5, "os_codename": "bullseye"}))
    assert not old["supported"] and old["sentence"].startswith(
        "Raspberry Pi OS Bullseye is too old"
    )
    assert support(Hardware(**PI5))["sentence"] == (
        "Raspberry Pi 5: works in the full tier (everything, with every effect)."
    )


# --- Activity ------------------------------------------------------------------------------


def test_the_update_actions_are_said_in_activity(admin_client: AdminClient, shipping) -> None:
    token = _panel(admin_client, "hall")
    _report(admin_client, token)
    admin_client.post("/api/screen-software/hall/update")
    admin_client.post("/api/screen-software/update-all")
    admin_client.put("/api/screen-software/os", json={"enabled": True, "at": "03:30"})
    said = [item["sentence"] for item in admin_client.get("/api/activity").json()["items"]]
    assert any("asked the screen “Hall screen” to update" in s for s in said), said
    assert any("asked every Raspberry Pi screen to update to 0.4.0" in s for s in said), said
    assert any("turned system updates on the screens on, at 03:30" in s for s in said), said


def test_a_result_for_another_version_is_not_done(admin_client: AdminClient, shipping) -> None:
    """A replayed current bundle: the Pi 'kept' the version it already ran."""
    token = _panel(admin_client, "hall")
    _report(admin_client, token)
    admin_client.post("/api/screen-software/hall/update")
    told = _report(admin_client, token)["update"]
    _report(
        admin_client, token,
        update_result={"request": told["request"], "version": "0.3.2", "ok": True},
    )
    assert _rows(admin_client)["hall"]["state"] == "updating"


def test_a_newer_version_than_asked_for_is_done(admin_client: AdminClient, shipping) -> None:
    """The server's bundle moved on between the request and the Pi's download."""
    token = _panel(admin_client, "hall")
    _report(admin_client, token)
    admin_client.post("/api/screen-software/hall/update")
    told = _report(admin_client, token)["update"]
    _report(
        admin_client, token, agent_version="0.4.1",
        update_result={"request": told["request"], "version": "0.4.1", "ok": True},
    )
    assert _rows(admin_client)["hall"]["state"] == "done"


def test_how_an_update_ended_is_said_in_activity(admin_client: AdminClient, shipping) -> None:
    """The desk's rollback (2026-11-30) showed only "asked … to update"."""
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    _report(admin_client, hall)
    _report(admin_client, desk)
    admin_client.post("/api/screen-software/hall/update")
    _kept(admin_client, hall, _report(admin_client, hall)["update"], ok=False)
    admin_client.post("/api/screen-software/desk/update")
    _kept(admin_client, desk, _report(admin_client, desk)["update"])
    said = [item["sentence"] for item in admin_client.get("/api/activity").json()["items"]]
    assert (
        "The screen “Hall screen” did not update. Kept 0.3.2: the new version did not start."
        in said
    ), said
    assert "The screen “Desk screen” updated to 0.4.0." in said, said


def test_a_screen_already_on_the_shipped_version_is_not_queued(
    admin_client: AdminClient, shipping
) -> None:
    """The Pi ignores a request for the version it runs, so a queued one sat
    'Updating…' until the 15-minute timeout."""
    token = _panel(admin_client, "hall")
    _report(admin_client, token, agent_version="0.4.0")
    reply = admin_client.post("/api/screen-software/hall/update")
    assert reply.status_code == 200
    assert reply.json() == {"state": "current", "version": "0.4.0"}
    assert _rows(admin_client)["hall"]["state"] is None
    assert _report(admin_client, token, agent_version="0.4.0")["update"] is None
