

# --- NFR-8: a clean host must yield something you can actually use ----------


def test_a_fresh_instance_serves_the_setup_wizard(tmp_path) -> None:
    """Requiring an admin account to reach /admin locks the setup wizard behind
    a credential that can only be created *through* the setup wizard. `docker
    compose up` then yields a system configurable only with curl."""
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings

    app = create_app(Settings(data_dir=tmp_path / "fresh"))
    with TestClient(app) as client:
        response = client.get("/admin")
        # 503 is acceptable when the SPA is not built in this checkout; 401 is
        # not, because that is the door being locked.
        assert response.status_code in (200, 503), response.status_code


def test_the_door_closes_the_moment_an_account_exists(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings

    app = create_app(Settings(data_dir=tmp_path / "fresh2"))
    with TestClient(app) as client:
        client.post(
            "/api/setup/admin",
            json={"username": "admin", "display_name": "A",
                  "password": "a-sufficiently-long-password"},
        )
        client.cookies.clear()
        assert client.get("/admin").status_code == 401


def test_the_root_redirects_somewhere_useful(tmp_path) -> None:
    """A 404 at the root is a working system that looks broken."""
    from fastapi.testclient import TestClient

    from homeframe.app import create_app
    from homeframe.core.settings import Settings

    app = create_app(Settings(data_dir=tmp_path / "fresh3"))
    with TestClient(app) as client:
        response = client.get("/", follow_redirects=False)
        assert response.status_code in (307, 302)
        assert response.headers["location"] == "/admin"
