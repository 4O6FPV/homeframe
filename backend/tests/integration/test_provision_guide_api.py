"""The guide's endpoints: find, sign in once, then everything with the key.

The property above the rest: a password typed into the guide is used once and
never comes back — not in a response, not in an error, not in the install's
progress — and every step after sign-in works without it.
"""

from __future__ import annotations

import pytest

from homeframe.api.provision import _reset_jobs
from homeframe.provision.find import Found
from homeframe.provision.install import InstallResult
from homeframe.provision.probe import Probe, ProbeError
from homeframe.provision.signin import SignIn
from tests.conftest import AdminClient, without_session


@pytest.fixture(autouse=True)
def _clean_jobs():
    _reset_jobs()
    yield
    _reset_jobs()


def test_the_guide_needs_an_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        found = anon.post("/api/provision/find", json={"host": "kitchen-screen"})
        assert found.status_code in (401, 403)
        assert anon.get("/api/provision/server-key").status_code in (401, 403)
        assert anon.post(
            "/api/provision/sign-in", json={"host": "p", "user": "u", "password": "x"}
        ).status_code in (401, 403)


def test_finding_a_pi_is_an_answer_either_way(admin_client: AdminClient, monkeypatch) -> None:
    async def nowhere(host, port=22):
        return Found(name=f"{host}.local")

    monkeypatch.setattr("homeframe.api.provision_guide.find_host", nowhere)
    body = admin_client.post("/api/provision/find", json={"host": "kitchen-screen"}).json()
    assert body["found"] is False
    # Nothing but a name or an address is accepted as one.
    assert admin_client.post("/api/provision/find", json={"host": "a b;c"}).status_code == 422


def test_the_server_key_is_one_key_and_only_its_public_half(admin_client: AdminClient) -> None:
    first = admin_client.get("/api/provision/server-key").json()["public_key"]
    assert first.startswith("ssh-ed25519 ")
    assert "PRIVATE" not in first
    assert admin_client.get("/api/provision/server-key").json()["public_key"] == first


def test_sign_in_never_echoes_the_password(admin_client: AdminClient, monkeypatch) -> None:
    async def ok(host, user, **_kwargs):
        return SignIn(host=host, user=user, key_installed=True, can_sudo=True)

    monkeypatch.setattr("homeframe.api.provision_guide.sign_in", ok)
    response = admin_client.post(
        "/api/provision/sign-in",
        json={"host": "kitchen-screen.local", "user": "alex", "password": "hunter2-and-friends"},
    )
    assert response.status_code == 200
    assert response.json()["key_installed"] is True
    assert "hunter2" not in response.text


def test_a_failed_sign_in_never_echoes_it_either(admin_client: AdminClient, monkeypatch) -> None:
    async def refused(_host, _user, **_kwargs):
        raise ProbeError("kitchen-screen.local refused those credentials.", code="unreachable")

    monkeypatch.setattr("homeframe.api.provision_guide.sign_in", refused)
    response = admin_client.post(
        "/api/provision/sign-in",
        json={"host": "kitchen-screen.local", "user": "alex", "password": "hunter2-and-friends"},
    )
    assert response.status_code == 502
    assert "hunter2" not in response.text


def test_a_pasted_key_that_is_not_a_key_is_refused_plainly(admin_client: AdminClient) -> None:
    response = admin_client.post(
        "/api/provision/sign-in",
        json={"host": "pi.lan", "user": "alex", "private_key": "not-a-key-but-secret-words"},
    )
    assert response.status_code == 422
    assert "BEGIN" in response.text
    assert "secret-words" not in response.text


def test_after_sign_in_the_server_key_is_enough(admin_client: AdminClient, monkeypatch) -> None:
    seen: dict = {}

    async def fake(host, user, **kwargs):
        seen.update(kwargs)
        return Probe(host=host, user=user, model="Raspberry Pi 4 Model B", can_sudo=True)

    monkeypatch.setattr("homeframe.api.provision.probe_host", fake)
    response = admin_client.post(
        "/api/provision/probe",
        json={"host": "pi.lan", "user": "alex", "use_server_key": True},
    )
    assert response.status_code == 200
    assert seen["client_key"] is not None
    assert "password" not in seen


def test_the_install_reports_its_steps_and_takes_the_guides_answers(
    admin_client: AdminClient, monkeypatch
) -> None:
    admin_client.post("/api/panels", json={"id": "kitchen-screen", "name": "Kitchen screen"})
    seen: dict = {}

    async def fake(host, user, *, panel_id, on_progress=None, on_stage=None, **kwargs):
        seen.update(kwargs)
        on_stage("prepare")
        on_stage("packages")
        return InstallResult(host=host, panel_id=panel_id, kiosk_mode="own", tier="standard",
                             agent_active=True, rebooted=True)

    monkeypatch.setattr("homeframe.api.provision.install_agent", fake)
    started = admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "alex", "use_server_key": True,
              "panel_id": "kitchen-screen", "rotate": 90, "timezone": "Europe/London",
              "reboot": True},
    )
    assert started.status_code == 200
    for _ in range(100):
        status = admin_client.get("/api/provision/install/kitchen-screen").json()
        if status["state"] != "running":
            break
    assert status["state"] == "done"
    assert [s["state"] for s in status["stages"]] == ["done"] * len(status["stages"])
    assert status["stages"][-1]["id"] == "restart"
    assert seen["rotate"] == 90 and seen["timezone"] == "Europe/London" and seen["reboot"] is True
    # The guide's answer is the screen's Rotation from here on (models/rotation.py).
    assert admin_client.get("/api/panels/kitchen-screen").json()["rotation"] == "90"


def test_the_guides_flip_mirrors_the_turn_on_the_pi_and_in_the_record(
    admin_client: AdminClient, monkeypatch
) -> None:
    admin_client.post("/api/panels", json={"id": "mirror", "name": "Mirror"})
    seen: dict = {}

    async def fake(host, user, *, panel_id, on_progress=None, on_stage=None, **kwargs):
        seen.update(kwargs)
        return InstallResult(host=host, panel_id=panel_id, kiosk_mode="own", tier="standard",
                             agent_active=True, rebooted=False)

    monkeypatch.setattr("homeframe.api.provision.install_agent", fake)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "alex", "use_server_key": True,
              "panel_id": "mirror", "rotate": 270, "flip": True},
    )
    for _ in range(100):
        if admin_client.get("/api/provision/install/mirror").json()["state"] != "running":
            break
    assert seen["rotate"] == "flipped-270"
    assert admin_client.get("/api/panels/mirror").json()["rotation"] == "flipped-270"


def test_no_turn_asked_leaves_the_screens_rotation_alone(
    admin_client: AdminClient, monkeypatch
) -> None:
    admin_client.post("/api/panels", json={"id": "kept", "name": "Kept"})
    admin_client.patch("/api/panels/kept", json={"rotation": "180"})

    async def fake(host, user, *, panel_id, on_progress=None, on_stage=None, **kwargs):
        assert kwargs["rotate"] is None
        return InstallResult(host=host, panel_id=panel_id, kiosk_mode="own", tier="standard",
                             agent_active=True, rebooted=False)

    monkeypatch.setattr("homeframe.api.provision.install_agent", fake)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "alex", "use_server_key": True, "panel_id": "kept"},
    )
    for _ in range(100):
        if admin_client.get("/api/provision/install/kept").json()["state"] != "running":
            break
    assert admin_client.get("/api/panels/kept").json()["rotation"] == "180"


def test_a_rotation_that_is_not_a_quarter_turn_is_refused(admin_client: AdminClient) -> None:
    admin_client.post("/api/panels", json={"id": "spare", "name": "Spare"})
    response = admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "u", "password": "x", "panel_id": "spare", "rotate": 45},
    )
    assert response.status_code == 422
