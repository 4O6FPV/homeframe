"""The try-it demo's front door (docs/DEMO.md): `/` is a "Start here" page in the
demo image, and the redirect to the admin everywhere else."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homeframe.api.pages import PAGES_DIR
from homeframe.app import create_app
from homeframe.core.settings import Settings


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=tmp_path)), follow_redirects=False)


def test_a_real_install_still_sends_the_root_to_the_admin(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HOMEFRAME_INSTALL", raising=False)
    response = client.get("/")
    assert response.status_code == 307
    assert response.headers["location"] == "/admin"


def test_the_demo_image_shows_start_here(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOMEFRAME_INSTALL", "demo")
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    page = response.text
    assert "Start here" in page
    # A wall screen, a phone and the admin, each with the account that opens it.
    for user, where in (("sam", "/panel"), ("demo", "/admin")):
        assert f'data-user="{user}" data-next="{where}"' in page
    assert "data-phone" in page
    # No inline script: the page's script is a file, as the server's policy asks.
    assert '<script src="/pages/demo-start.js" defer></script>' in page
    assert "script-src 'self'" in response.headers["content-security-policy"]
    for name in ("demo-start.js", "demo-start.css"):
        assert client.get(f"/pages/{name}").status_code == 200


def test_the_start_page_uses_the_seeders_accounts() -> None:
    """The page's buttons sign in as the accounts demo/seed.py makes."""
    seed = (Path(__file__).resolve().parents[3] / "demo" / "seed.py").read_text()
    script = (PAGES_DIR / "demo-start.js").read_text()
    page = (PAGES_DIR / "demo-start.html").read_text()
    assert 'DEMO_USER = "demo"' in seed and 'PHONE_USER = "sam"' in seed
    assert 'DEMO_PASSWORD = "homeframe-demo"' in seed
    assert "var PASSWORD = 'homeframe-demo';" in script
    assert 'data-user="demo"' in page and 'data-user="sam"' in page
