"""Pinning the server by its key, and test builds (api/screen_updates.py,
provision/testbuild.py, provision/updates.py).

- /agent/identity-proof signs a screen root helper's nonce and the Host it was
  asked on with the update key, so the screen can follow the server to a new
  address and to no other server (agent/tests/test_helper_locate.py runs the
  helper against it);
- "Allow test builds" lasts an hour; while it is on, a screen's Device tab can
  send it a test build (this server's agent, stamped, or one staged by
  tools/agent-test-build.py), on the `test` channel, served at /agent/test/;
- the push and how it ended are both in Activity; the next normal update
  replaces a test build.
"""

from __future__ import annotations

import io
import json
import tarfile
import time
from datetime import timedelta

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from homeframe.api.screen_updates import identity_message
from homeframe.provision import testbuild
from homeframe.provision.updatekey import public_pem
from homeframe.provision.updates import TEST_BUILDS_FOR_S, software_of
from tests.conftest import AdminClient, without_session
from tests.integration.test_screen_updates_api import _panel, _report

NONCE = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def shipping(monkeypatch):
    monkeypatch.setattr("homeframe.api.agent.shipped_agent_version", lambda: "0.4.0")


def _key(admin: AdminClient):
    return load_pem_public_key(public_pem(admin.raw.app.state.ctx.secrets))


def _said(admin: AdminClient) -> list[str]:
    return [item["sentence"] for item in admin.get("/api/activity").json()["items"]]


def _tiny_agent(version: str = "0.4.0") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in {
            "agent/hadash_agent/__init__.py": f'__version__ = "{version}"\n'.encode(),
            "agent/hadash_agent/__main__.py": b"print('hello')\n",
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


# --- the identity proof ----------------------------------------------------------


def test_the_proof_signs_the_nonce_and_the_address_asked_on(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        reply = raw.get(f"/agent/identity-proof?nonce={NONCE}", headers={"host": "192.0.2.7:8080"})
    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    signature = bytes.fromhex(reply.json()["signature"])
    key = _key(admin_client)
    key.verify(signature, identity_message(NONCE, "192.0.2.7:8080"))
    # Over another address it is not a proof: a relay cannot pass it on.
    with pytest.raises(InvalidSignature):
        key.verify(signature, identity_message(NONCE, "192.0.2.99:8080"))
    # Never a bundle's signature: the message is never a tarball.
    assert not identity_message(NONCE, "h").startswith(b"\x1f\x8b")


@pytest.mark.parametrize("nonce", ["short", "0123456789ABCDEF0123456789ABCDEF", "x" * 32, "0" * 64])
def test_the_proof_signs_only_a_nonce(admin_client: AdminClient, nonce: str) -> None:
    with without_session(admin_client) as raw:
        assert raw.get(f"/agent/identity-proof?nonce={nonce}").status_code == 400


# --- allowing test builds ---------------------------------------------------------------


def test_test_builds_are_off_until_allowed_and_then_for_an_hour(
    admin_client: AdminClient, shipping
) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    assert admin_client.get("/api/screen-software").json()["test_builds_until"] is None
    refused = admin_client.post("/api/screen-software/hall/test-build")
    assert refused.status_code == 409 and "Allow test builds" in refused.json()["detail"]
    with without_session(admin_client) as raw:
        assert raw.get("/agent/test/0.4.0+test.1/bundle.tar.gz").status_code == 404

    until = admin_client.put("/api/screen-software/test-builds", json={"enabled": True}).json()
    assert until["test_builds_until"]
    listed = admin_client.get("/api/screen-software").json()
    assert listed["test_builds_until"] == until["test_builds_until"]

    book = software_of(admin_client.raw.app.state.ctx)
    real = book._now  # noqa: SLF001
    book._now = lambda: real() + timedelta(seconds=TEST_BUILDS_FOR_S + 1)  # noqa: SLF001
    assert admin_client.get("/api/screen-software").json()["test_builds_until"] is None
    assert admin_client.post("/api/screen-software/hall/test-build").status_code == 409


def test_turning_test_builds_off_stops_serving_them(admin_client: AdminClient, shipping) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    sent = admin_client.post("/api/screen-software/hall/test-build")
    assert sent.status_code == 200
    version = sent.json()["version"]
    with without_session(admin_client) as raw:
        assert raw.get(f"/agent/test/{version}/bundle.tar.gz").status_code == 200
    admin_client.put("/api/screen-software/test-builds", json={"enabled": False})
    with without_session(admin_client) as raw:
        assert raw.get(f"/agent/test/{version}/bundle.tar.gz").status_code == 404
        assert raw.get(f"/agent/test/{version}/bundle.tar.gz.sig").status_code == 404
    said = _said(admin_client)
    assert any("turned test builds for screens on for an hour" in s for s in said), said
    assert any("turned test builds for screens off" in s for s in said), said


# --- sending one --------------------------------------------------------------------------


def test_a_test_build_is_this_servers_agent_stamped_and_signed(
    admin_client: AdminClient, shipping
) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    sent = admin_client.post("/api/screen-software/hall/test-build").json()
    assert sent["kind"] == "normal" and testbuild.is_test_version(sent["version"])

    told = _report(admin_client, hall)["update"]
    assert told == {"version": sent["version"], "request": told["request"], "channel": "test"}
    with without_session(admin_client) as raw:
        data = raw.get(f"/agent/test/{sent['version']}/bundle.tar.gz").content
        signature = raw.get(f"/agent/test/{sent['version']}/bundle.tar.gz.sig").content
    _key(admin_client).verify(signature, data)
    version, stamp = testbuild.read_stamp(data)
    assert version == sent["version"]
    assert stamp["test"] is True and stamp["kind"] == "normal"
    assert 0 < stamp["expires"] - stamp["built"] <= testbuild.LIFE_S
    row = {r["id"]: r for r in admin_client.get("/api/screen-software").json()["screens"]}["hall"]
    assert row["state"] == "updating" and row["channel"] == "test"


def test_the_push_and_how_it_ended_are_in_activity(admin_client: AdminClient, shipping) -> None:
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    for token in (hall, desk):
        _report(admin_client, token)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    for panel_id, token, ok in (("hall", hall, True), ("desk", desk, False)):
        sent = admin_client.post(f"/api/screen-software/{panel_id}/test-build").json()
        told = _report(admin_client, token)["update"]
        result = {"request": told["request"], "version": sent["version"], "ok": ok}
        if not ok:
            result.update(kept="0.3.2", reason="the new version did not start")
        _report(admin_client, token, agent_version=sent["version"] if ok else "0.3.2",
                update_result=result)
    said = _said(admin_client)
    pushed = f"sent the test build {sent['version']} to the screen “Desk screen”."
    assert any(s.endswith(pushed) for s in said), said
    installed = "The screen “Hall screen” installed the test build "
    assert any(s.startswith(installed) and "+test." in s for s in said), said
    failed = (
        "The screen “Desk screen” did not install the test build. "
        "Kept 0.3.2: the new version did not start."
    )
    assert failed in said, said


def test_the_next_normal_update_replaces_a_test_build(admin_client: AdminClient, shipping) -> None:
    hall = _panel(admin_client, "hall")
    test_version = "0.4.0+test.1796030663"
    _report(admin_client, hall, agent_version=test_version)
    row = {r["id"]: r for r in admin_client.get("/api/screen-software").json()["screens"]}["hall"]
    assert row["current"] is False
    assert admin_client.post("/api/screen-software/hall/update").json()["state"] == "updating"
    told = _report(admin_client, hall, agent_version=test_version)["update"]
    assert told["version"] == "0.4.0" and "channel" not in told
    _report(admin_client, hall, agent_version="0.4.0",
            update_result={"request": told["request"], "version": "0.4.0", "ok": True})
    row = {r["id"]: r for r in admin_client.get("/api/screen-software").json()["screens"]}["hall"]
    assert row["state"] == "done" and row["current"] is True and row["channel"] == "stable"


def test_a_screen_that_cannot_update_or_is_updating_is_not_sent_one(
    admin_client: AdminClient, shipping
) -> None:
    old, busy = _panel(admin_client, "old"), _panel(admin_client, "busy")
    _report(admin_client, old, ota=False)
    _report(admin_client, busy)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    assert admin_client.post("/api/screen-software/old/test-build").status_code == 409
    admin_client.post("/api/screen-software/busy/update")
    assert admin_client.post("/api/screen-software/busy/test-build").status_code == 409
    assert admin_client.post("/api/screen-software/nobody/test-build").status_code == 404


# --- staged by tools/agent-test-build.py ----------------------------------------------------


def _stage(admin: AdminClient, data: bytes, signature: bytes | None = None):
    staged = admin.raw.app.state.ctx.settings.data_dir / "agent-test"
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "bundle.tar.gz").write_bytes(data)
    if signature is not None:
        (staged / "bundle.tar.gz.sig").write_bytes(signature)
    return staged


def test_a_staged_broken_build_is_sent_signed(admin_client: AdminClient, shipping) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    data, version = testbuild.stamp(_tiny_agent(), kind="broken")
    _stage(admin_client, data)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    sent = admin_client.post("/api/screen-software/hall/test-build").json()
    assert sent == {"state": "updating", "version": version, "kind": "broken"}
    with without_session(admin_client) as raw:
        served = raw.get(f"/agent/test/{version}/bundle.tar.gz").content
        signature = raw.get(f"/agent/test/{version}/bundle.tar.gz.sig").content
    assert served == data
    _key(admin_client).verify(signature, served)


def test_a_staged_tampered_build_is_sent_with_its_own_signature(
    admin_client: AdminClient, shipping
) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    data, _version = testbuild.stamp(_tiny_agent())
    _stage(admin_client, data, b"\x01" * 64)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    sent = admin_client.post("/api/screen-software/hall/test-build").json()
    assert sent["kind"] == "tampered"
    with without_session(admin_client) as raw:
        signature = raw.get(f"/agent/test/{sent['version']}/bundle.tar.gz.sig").content
    with pytest.raises(InvalidSignature):
        _key(admin_client).verify(signature, data)


@pytest.mark.parametrize("why", ["expired", "unstamped"])
def test_a_staged_build_that_is_not_a_live_test_build_is_not_sent(
    admin_client: AdminClient, shipping, why: str
) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    if why == "expired":
        data, _ = testbuild.stamp(_tiny_agent(), built=int(time.time()) - 7200, life_s=3600)
    else:
        data = _tiny_agent()
    _stage(admin_client, data)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    refused = admin_client.post("/api/screen-software/hall/test-build")
    assert refused.status_code == 409, refused.text
    assert software_of(admin_client.raw.app.state.ctx).get("hall").get("state") is None


# --- the stamp itself ------------------------------------------------------------------------


def test_the_stamp_names_the_release_and_carries_its_expiry() -> None:
    data, version = testbuild.stamp(_tiny_agent("0.4.2"), built=1796030663, life_s=600)
    assert version == "0.4.2+test.1796030663"
    assert testbuild.release_of(version) == "0.4.2"
    assert testbuild.read_stamp(data) == (
        version, {"test": True, "built": 1796030663, "expires": 1796031263, "kind": "normal"},
    )
    # A test build stamped again is a new test of the same release.
    _, again = testbuild.stamp(data, built=1796030700)
    assert again == "0.4.2+test.1796030700"


def test_a_broken_build_exits_at_start() -> None:
    data, _ = testbuild.stamp(_tiny_agent(), kind="broken")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        main = archive.extractfile("agent/hadash_agent/__main__.py").read()  # type: ignore[union-attr]
    assert b"raise SystemExit" in main


@pytest.mark.parametrize("kwargs", [{"kind": "tampered"}, {"life_s": 0}, {"life_s": 2 * 86400}])
def test_the_stamp_refuses_what_it_cannot_make(kwargs: dict) -> None:
    with pytest.raises(testbuild.TestBuildError):
        testbuild.stamp(_tiny_agent(), **kwargs)


def test_the_stamp_is_json_the_helper_reads() -> None:
    data, _ = testbuild.stamp(_tiny_agent(), built=1796030663)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        raw = archive.extractfile(testbuild.STAMP).read()  # type: ignore[union-attr]
    assert json.loads(raw)["expires"] == 1796030663 + testbuild.LIFE_S


def test_each_screen_fetches_the_build_it_was_sent(admin_client: AdminClient, shipping) -> None:
    """Sent to the hall, then the desk, before either fetched: both builds stay."""
    hall, desk = _panel(admin_client, "hall"), _panel(admin_client, "desk")
    for token in (hall, desk):
        _report(admin_client, token)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    first = admin_client.post("/api/screen-software/hall/test-build").json()["version"]
    time.sleep(1.1)  # the stamp's version is the build's second
    second = admin_client.post("/api/screen-software/desk/test-build").json()["version"]
    assert first != second
    assert _report(admin_client, hall)["update"]["version"] == first
    with without_session(admin_client) as raw:
        for version in (first, second):
            data = raw.get(f"/agent/test/{version}/bundle.tar.gz").content
            assert testbuild.read_stamp(data)[0] == version
        assert raw.get("/agent/test/..%2F..%2Fsecrets.enc/bundle.tar.gz").status_code == 404


def test_a_second_click_does_not_send_twice(admin_client: AdminClient, shipping) -> None:
    hall = _panel(admin_client, "hall")
    _report(admin_client, hall)
    admin_client.put("/api/screen-software/test-builds", json={"enabled": True})
    assert admin_client.post("/api/screen-software/hall/test-build").status_code == 200
    assert admin_client.post("/api/screen-software/hall/test-build").status_code == 409
