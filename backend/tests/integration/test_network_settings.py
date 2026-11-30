"""Network and sign-in settings live in Setup, not the environment (Phase 5, 2026-10-30).

The environment gives the starting value; a value saved in Setup replaces it.
Home networks, embed hosts and secure cookies are live at once; the Host list,
the proxy and the session length wait for a restart, and the page is told so.
A value that would lock out the admin saving it is refused.
"""

from __future__ import annotations

from homeframe.core.settings import Settings
from homeframe.storage.json_store import JsonStore
from homeframe.storage.network import NetworkStore, load_saved


def _save(client, **values):
    return client.put("/api/setup/network", json=values)


def test_the_home_network_is_live_once_saved(admin_client, app) -> None:
    out = _save(
        admin_client, trusted_local_cidrs="192.0.2.0/24", allowed_embed_hosts="plex.lan:32400"
    )

    assert out.status_code == 200, out.text
    settings = app.state.ctx.settings
    assert [str(net) for net in settings.trusted_local_networks] == ["192.0.2.0/24"]
    assert settings.allowed_embed_hosts_list == ["plex.lan:32400"]
    assert out.json()["needs_restart"] == []


def test_the_host_list_waits_for_a_restart_and_says_so(admin_client, app) -> None:
    out = _save(admin_client, allowed_hosts="testserver,screens.local")

    assert out.status_code == 200, out.text
    assert out.json()["allowed_hosts"] == "testserver,screens.local"
    assert out.json()["needs_restart"] == ["allowed_hosts"]
    assert app.state.ctx.settings.allowed_hosts == ""


def test_a_host_list_without_the_address_in_use_is_refused(admin_client) -> None:
    out = _save(admin_client, allowed_hosts="screens.local")

    assert out.status_code == 422
    assert "testserver" in out.json()["detail"]


def test_a_bad_network_or_proxy_is_refused(admin_client) -> None:
    assert _save(admin_client, trusted_local_cidrs="192.168.1/24x").status_code == 422
    assert _save(admin_client, trusted_proxy_ips="npm.lan").status_code == 422


def test_only_an_admin_may_read_or_change_them(app) -> None:
    from fastapi.testclient import TestClient

    with TestClient(app) as anon:
        assert anon.get("/api/setup/network").status_code in (401, 403)


def test_a_restart_starts_with_what_was_saved(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path)
    collection = JsonStore(settings.store_dir).collection("config")
    NetworkStore(collection, settings).save(
        NetworkStore(collection, settings)
        .current()
        .model_copy(update={"trusted_proxy_ips": "192.0.2.10", "session_max_age_seconds": 7200})
    )

    fresh = Settings(data_dir=tmp_path)
    store = NetworkStore(JsonStore(fresh.store_dir).collection("config"), fresh)

    assert fresh.trusted_proxy_ips_list == ["192.0.2.10"]
    assert fresh.session_max_age_seconds == 7200
    assert store.needs_restart() == []
    assert load_saved(fresh.store_dir)["trusted_proxy_ips"] == "192.0.2.10"


def test_networks_to_scan_are_private_small_and_few(admin_client, app) -> None:
    out = _save(admin_client, scan_cidrs="10.20.30.0/24, 172.20.4.0/22")
    assert out.status_code == 200, out.text
    assert app.state.ctx.settings.scan_cidrs == "10.20.30.0/24, 172.20.4.0/22"
    assert out.json()["scan_cidrs"] == "10.20.30.0/24, 172.20.4.0/22"
    for bad in (
        "8.8.8.0/24",
        "10.0.0.0/16",
        "10.0.1.0/24,10.0.2.0/24,10.0.3.0/24,10.0.4.0/24,10.0.5.0/24",
    ):
        assert _save(admin_client, scan_cidrs=bad).status_code == 422
