"""The provisioning endpoints.

Two things matter more than the rest: that a credential typed into a form is
never stored and never echoed back, and that a probe changes nothing on the
machine it is pointed at. A probe that could alter a working panel is a probe
nobody dares run against one.
"""

from __future__ import annotations

from homeframe.provision.probe import Probe, ProbeError
from tests.conftest import AdminClient, without_session


def test_probing_needs_an_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        assert anon.post(
            "/api/provision/probe", json={"host": "pi.lan", "user": "pi", "password": "x"}
        ).status_code in (401, 403)


def test_it_asks_for_something_to_connect_with(admin_client: AdminClient) -> None:
    response = admin_client.post("/api/provision/probe", json={"host": "pi.lan", "user": "pi"})
    assert response.status_code == 422
    assert "password or a key" in response.json()["detail"]


def test_a_probe_reports_what_it_found(admin_client: AdminClient, monkeypatch) -> None:
    async def fake(host, user, **_kwargs):
        return Probe(
            host=host, user=user, model="Raspberry Pi Zero 2 W Rev 1.0",
            desktop_user="", memory_mb=512, can_sudo=True,
        )

    monkeypatch.setattr("homeframe.api.provision.probe_host", fake)
    body = admin_client.post(
        "/api/provision/probe",
        json={"host": "pi.lan", "user": "pi", "password": "secret-one"},
    ).json()

    # The two answers a person currently guesses, derived instead.
    assert body["tier"] == "low"
    assert body["kiosk_mode"] == "own"


def test_the_credential_never_comes_back(admin_client: AdminClient, monkeypatch) -> None:
    # An operator pasting a server response into a chat window must not be
    # pasting a password with it.
    async def fake(host, user, **_kwargs):
        return Probe(host=host, user=user, model="Raspberry Pi 5")

    monkeypatch.setattr("homeframe.api.provision.probe_host", fake)
    response = admin_client.post(
        "/api/provision/probe",
        json={"host": "pi.lan", "user": "pi", "password": "hunter2-and-friends"},
    )
    assert "hunter2" not in response.text


def test_the_credential_is_not_echoed_in_an_error_either(
    admin_client: AdminClient, monkeypatch
) -> None:
    # The likelier place for it to leak: an error is what gets copied out.
    async def fail(_host, _user, **_kwargs):
        raise ProbeError("nope", code="unreachable")

    monkeypatch.setattr("homeframe.api.provision.probe_host", fail)
    response = admin_client.post(
        "/api/provision/probe",
        json={"host": "pi.lan", "user": "pi", "password": "hunter2-and-friends"},
    )
    assert response.status_code == 502
    assert "hunter2" not in response.text


def test_a_timeout_is_told_apart_from_a_refusal(admin_client: AdminClient, monkeypatch) -> None:
    # One means the machine is off or elsewhere; the other means it is there
    # and said no. They send somebody to different places.
    async def slow(_host, _user, **_kwargs):
        raise ProbeError("too slow", code="timeout")

    monkeypatch.setattr("homeframe.api.provision.probe_host", slow)
    assert admin_client.post(
        "/api/provision/probe",
        json={"host": "pi.lan", "user": "pi", "key_path": "/k"},
    ).status_code == 504


# --- installing ------------------------------------------------------------


import pytest  # noqa: E402

from homeframe.api.provision import _reset_jobs  # noqa: E402
from homeframe.provision.install import InstallError, InstallResult  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_jobs():
    _reset_jobs()
    yield
    _reset_jobs()


def _finished(**overrides):
    async def fake(host, user, *, panel_id, on_progress=None, **_kwargs):
        on_progress and on_progress("Asking the panel what it is")
        return InstallResult(
            host=host, panel_id=panel_id, kiosk_mode="desktop", tier="high",
            agent_active=True, **overrides,
        )

    return fake


def _register(client: AdminClient, panel_id: str = "spare") -> None:
    client.post("/api/panels", json={"id": panel_id, "name": panel_id.title()})


def _settled(client: AdminClient, panel_id: str = "spare") -> dict:
    """Poll until the background install has actually run.

    The install POST returns after `asyncio.create_task`, with no guarantee the
    job body — and therefore the monkeypatched install_agent — has executed.
    Asserting on the fake's side effects right after the POST is a scheduling
    race, and it lost twice in CI (#110). Each status GET yields the event loop
    through the test portal, which is what lets the task run.
    """
    for _ in range(100):
        status = client.get(f"/api/provision/install/{panel_id}").json()
        if status.get("state") != "running":
            return status
    raise AssertionError(f"install for {panel_id} never settled: {status}")


def test_installing_needs_an_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        assert anon.post(
            "/api/provision/install",
            json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"},
        ).status_code in (401, 403)


def test_it_will_not_install_onto_a_panel_that_was_never_registered(
    admin_client: AdminClient,
) -> None:
    # The panel record is what the token and the dashboard assignment hang off.
    response = admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "ghost"},
    )
    assert response.status_code == 404


def test_it_starts_and_reports_progress(admin_client: AdminClient, monkeypatch) -> None:
    """Returns immediately and is followed by polling.

    Apt on a Pi Zero from a slow card takes minutes, and an HTTP request held
    open that long is one a proxy eventually closes — leaving an install
    running with nobody able to see how it went.
    """
    _register(admin_client)
    monkeypatch.setattr("homeframe.api.provision.install_agent", _finished())

    started = admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"},
    ).json()
    assert started["state"] == "running"

    status = admin_client.get("/api/provision/install/spare").json()
    assert status["state"] in ("running", "done")
    assert status["panel_id"] == "spare"


def test_a_failed_install_never_echoes_the_password(
    admin_client: AdminClient, monkeypatch
) -> None:
    # An operator pasting a server error into a chat window must not be pasting
    # a password with it.
    _register(admin_client)

    async def fails(*_a, **_k):
        raise InstallError("apt could not reach the archive", code="install_failed")

    monkeypatch.setattr("homeframe.api.provision.install_agent", fails)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "hunter2", "panel_id": "spare"},
    )

    # Same scheduling hazard as the fresh-token test: the error only exists in
    # the status once the background job has actually run and failed.
    body = _settled(admin_client)
    assert "hunter2" not in str(body)


def test_the_panel_gets_a_fresh_token(admin_client: AdminClient, monkeypatch) -> None:
    """The server mints it — the Pi cannot, and a human copying one by hand is
    the step this whole endpoint exists to delete."""
    _register(admin_client)
    seen: dict = {}

    async def capture(host, user, *, panel_id, kiosk_url=None, on_progress=None, **_k):
        seen["kiosk_url"] = kiosk_url
        return InstallResult(
            host=host, panel_id=panel_id, kiosk_mode="own", tier="low", agent_active=True
        )

    monkeypatch.setattr("homeframe.api.provision.install_agent", capture)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"},
    )
    _settled(admin_client)

    # `/panel?token=…`, never the board's own path: a dashboard id baked into
    # the boot URL is a decision written onto the device, and the admin's next
    # reassignment would not survive a reboot (ENDPOINT-CONTRACT.md).
    assert seen["kiosk_url"].startswith("http://testserver/panel?token=")


def test_the_install_carries_the_discovery_secret(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    """security-3: the proof an agent demands from a discovered host, written
    into the toml by install.sh from the same environment the token rides."""
    from homeframe.core.discovery import discovery_secret

    _register(admin_client)
    seen: dict = {}

    async def capture(host, user, *, panel_id, on_progress=None, **kwargs):
        seen.update(kwargs)
        return InstallResult(
            host=host, panel_id=panel_id, kiosk_mode="own", tier="low", agent_active=True
        )

    monkeypatch.setattr("homeframe.api.provision.install_agent", capture)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"},
    )
    _settled(admin_client)

    assert seen["discovery_secret"] == discovery_secret(app.state.ctx.secrets)
    assert seen["device_token"], "the minted token rides the same call"


def test_two_installs_onto_one_panel_do_not_race(
    admin_client: AdminClient, monkeypatch
) -> None:
    """Each would rotate the token the other just wrote, and the panel would
    end up holding neither."""
    _register(admin_client)

    async def slow(*_a, **_k):
        import asyncio

        await asyncio.sleep(5)
        raise AssertionError("should not finish during this test")

    monkeypatch.setattr("homeframe.api.provision.install_agent", slow)
    payload = {"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"}
    assert admin_client.post("/api/provision/install", json=payload).status_code == 200
    assert admin_client.post("/api/provision/install", json=payload).status_code == 409


def test_asking_about_an_install_nobody_started(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/provision/install/spare").status_code == 404


def test_it_asks_for_something_to_connect_with_before_touching_the_token(
    admin_client: AdminClient,
) -> None:
    # Rotating first would break a working panel over a form the operator had
    # not finished filling in.
    _register(admin_client)
    before = admin_client.get("/api/panels/spare").json()

    assert admin_client.post(
        "/api/provision/install", json={"host": "pi.lan", "user": "pi", "panel_id": "spare"}
    ).status_code == 422
    assert admin_client.get("/api/panels/spare").json() == before


def test_install_records_the_kiosk_topology(admin_client, monkeypatch) -> None:
    """#130: the install is the one moment the server truly knows the
    topology — it chose it. A desktop-mode install must not be told to
    restart hadash-kiosk.service, which it does not have."""
    import homeframe.api.provision as provision_api

    _register(admin_client, "spare")
    monkeypatch.setattr(provision_api, "install_agent", _finished())
    response = admin_client.post(
        "/api/provision/install",
        json={"host": "192.0.2.9", "user": "pi", "password": "pw",
              "panel_id": "spare"},
    )
    assert response.status_code == 200
    _settled(admin_client, "spare")

    panel = next(
        p for p in admin_client.get("/api/panels").json()["panels"] if p["id"] == "spare"
    )
    assert panel["kiosk"]["service"] == "kiosk.service"
    assert panel["kiosk"]["user_service"] is True
    # The tier the install recorded is shown, not just stored.
    assert panel["performance_tier"] == "high"


def _token_created(client: AdminClient, panel_id: str = "spare") -> str | None:
    return client.get(f"/api/panels/{panel_id}").json().get("token_created_at")


def test_a_reinstall_that_fails_before_writing_the_token_keeps_the_old_one(
    admin_client: AdminClient, monkeypatch
) -> None:
    """The desk Pi 3B, 2026-11-30: apt refused a held package, and the screen
    was left locked out with a token the server had already revoked."""
    _register(admin_client)
    before = _token_created(admin_client)

    async def fails(*_a, **_k):
        raise InstallError("apt: unable to satisfy dependencies", code="install_failed")

    monkeypatch.setattr("homeframe.api.provision.install_agent", fails)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"},
    )
    assert _settled(admin_client)["state"] == "failed"
    assert _token_created(admin_client) == before


def test_the_server_switches_to_the_new_token_once_the_pi_has_it(
    admin_client: AdminClient, monkeypatch
) -> None:
    _register(admin_client)
    before = _token_created(admin_client)

    async def installs(host, user, *, panel_id, on_token_written=None, **_k):
        on_token_written()
        return InstallResult(
            host=host, panel_id=panel_id, kiosk_mode="own", tier="low", agent_active=True
        )

    monkeypatch.setattr("homeframe.api.provision.install_agent", installs)
    admin_client.post(
        "/api/provision/install",
        json={"host": "pi.lan", "user": "pi", "password": "x", "panel_id": "spare"},
    )
    assert _settled(admin_client)["state"] == "done"
    assert _token_created(admin_client) != before
