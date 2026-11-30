"""Serving the builder and widget plugins — FR-SEC-1, FR-W-16."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homeframe.api.admin import admin_available
from homeframe.core.settings import Settings
from tests.conftest import AdminClient

SAMPLE_PLUGIN = Path(__file__).resolve().parents[3] / "examples" / "plugins" / "sample-badge.js"


@pytest.fixture
def plugins_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "plugins"
    directory.mkdir()
    return directory


@pytest.fixture
def settings(tmp_path: Path, plugins_dir: Path) -> Settings:
    from homeframe.core.logging import configure_logging

    s = Settings(data_dir=tmp_path, plugins_dir=plugins_dir)
    configure_logging(s)
    return s


# --- /admin ----------------------------------------------------------------


@pytest.mark.skipif(not admin_available(Settings()), reason="builder not built")
def test_admin_is_served_to_an_admin(admin_client: AdminClient) -> None:
    response = admin_client.get("/admin")
    assert response.status_code == 200
    assert 'id="admin-root"' in response.text
    assert "/admin-assets/" in response.text


@pytest.mark.adversarial
def test_admin_requires_authentication(app) -> None:
    """FR-SEC-1: unauthenticated access to /admin is denied.

    Once an account exists. On a genuinely fresh instance the shell is served
    so the setup wizard can run at all (NFR-8) — requiring a credential that
    can only be created through the wizard locks the wizard behind itself. The
    precondition is created explicitly here rather than assumed, because the
    distinction is the whole point.
    """
    with TestClient(app) as anon:
        anon.post(
            "/api/setup/admin",
            json={"username": "admin", "display_name": "A",
                  "password": "a-sufficiently-long-password"},
        )
        anon.cookies.clear()
        assert anon.get("/admin").status_code == 401
        assert anon.get("/admin/dashboards/kitchen").status_code == 401


# --- plugins (FR-W-16) -----------------------------------------------------


def test_empty_plugins_directory(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/plugins").json() == {"plugins": []}


def test_dropped_plugin_is_listed_and_served(
    admin_client: AdminClient, plugins_dir: Path
) -> None:
    """The literal FR-W-16 criterion: drop a file in, it becomes available."""
    plugins_dir.joinpath("sample-badge.js").write_text(SAMPLE_PLUGIN.read_text())

    listed = admin_client.get("/api/plugins").json()["plugins"]
    assert listed == [{"name": "sample-badge", "url": "/plugins/sample-badge.js"}]

    served = admin_client.get("/plugins/sample-badge.js")
    assert served.status_code == 200
    assert "text/javascript" in served.headers["content-type"]
    assert "sample-badge" in served.text
    # It must be a real module the browser can import.
    assert "export default" in served.text


def test_multiple_plugins_are_listed_sorted(
    admin_client: AdminClient, plugins_dir: Path
) -> None:
    for name in ("zulu.js", "alpha.js", "mike.js"):
        plugins_dir.joinpath(name).write_text("export default {};")
    names = [p["name"] for p in admin_client.get("/api/plugins").json()["plugins"]]
    assert names == ["alpha", "mike", "zulu"]


@pytest.mark.adversarial
def test_non_javascript_files_are_not_served(
    admin_client: AdminClient, plugins_dir: Path
) -> None:
    """The plugins directory is on the data volume; only .js is offered."""
    plugins_dir.joinpath("secret.env").write_text("TOKEN=abc123")
    plugins_dir.joinpath("notes.txt").write_text("hello")

    assert admin_client.get("/api/plugins").json()["plugins"] == []
    assert admin_client.get("/plugins/secret.env").status_code == 404
    assert admin_client.get("/plugins/notes.txt").status_code == 404


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "name",
    [
        "../../../etc/passwd",
        "..%2F..%2Fsecrets.enc",
        "sub/dir.js",
        ".hidden.js",
        "a" * 200 + ".js",
    ],
)
def test_plugin_path_traversal_rejected(admin_client: AdminClient, name: str) -> None:
    response = admin_client.get(f"/plugins/{name}")
    assert response.status_code in (404, 422), f"{name} was served"


@pytest.mark.adversarial
def test_symlink_out_of_the_plugins_dir_is_refused(
    admin_client: AdminClient, plugins_dir: Path, tmp_path: Path
) -> None:
    """A name check alone is not enough — a symlink inside the directory can
    still point outside it."""
    outside = tmp_path / "secrets.enc"
    outside.write_text("super secret")
    plugins_dir.joinpath("escape.js").symlink_to(outside)

    response = admin_client.get("/plugins/escape.js")
    assert response.status_code == 404 or "super secret" not in response.text


@pytest.mark.adversarial
def test_plugins_require_authentication(app) -> None:
    with TestClient(app) as anon:
        assert anon.get("/api/plugins").status_code == 401
        assert anon.get("/plugins/anything.js").status_code == 401


def test_missing_plugins_directory_is_not_an_error(admin_client: AdminClient) -> None:
    # The default location is on the data volume and may simply not exist.
    assert admin_client.get("/api/plugins").json() == {"plugins": []}
