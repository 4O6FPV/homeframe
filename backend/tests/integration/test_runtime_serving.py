"""Serving the panel runtime — FR-SEC-2, FR-SEC-3, NFR-2."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from homeframe.api.runtime import runtime_available
from tests.conftest import AdminClient
from tests.doubles.boards import lights, window_board
from tests.doubles.html_scripts import scripts


@pytest.fixture(autouse=True)
def _needs_bundle(app) -> None:
    """Skip if the bundle is not there — checked per test, not once at import.

    It was a module-level `skipif`, which asks the question exactly once, at
    collection. The bundle can go away *during* a run: `vite build` has
    `emptyOutDir: true`, so a `npm run build` in another terminal empties
    `homeframe/web/runtime` and puts it back a second later. A suite that collected
    before that and requested after it saw a 503 from `/dashboards/...` and
    reported six failures that look like a serving bug and vanish on a re-run.

    Asking per test, against the app's own settings rather than the global ones,
    makes a missing bundle read as "not built" wherever it goes missing.
    """
    if not runtime_available(app.state.ctx.settings):
        pytest.skip("runtime bundle not built (run `npm run build` in frontend/)")


def board(dashboard_id: str = "kitchen") -> dict:
    return window_board(dashboard_id, name="Kitchen", tiles=lights("light.kitchen_main"))


def publish(admin: AdminClient, dashboard_id: str = "kitchen") -> None:
    admin.put(f"/api/dashboards/{dashboard_id}", json=board(dashboard_id))
    admin.post(f"/api/dashboards/{dashboard_id}/publish")


def test_serves_the_runtime_shell(admin_client: AdminClient) -> None:
    publish(admin_client)
    response = admin_client.get("/dashboards/kitchen")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert 'id="hd-root"' in response.text
    assert "/assets/runtime-" in response.text


def test_injects_config_without_secrets(admin_client: AdminClient) -> None:
    publish(admin_client)
    response = admin_client.get("/dashboards/kitchen")
    assert 'id="hd-config"' in response.text
    assert "allowed_embed_hosts" in response.text
    # FR-SEC-3: the shell is visible in view-source on every panel.
    for forbidden in ("token", "password", "secret"):
        assert forbidden not in response.text.lower()


def test_shell_is_not_cached_but_assets_are_servable(admin_client: AdminClient) -> None:
    publish(admin_client)
    response = admin_client.get("/dashboards/kitchen")
    assert response.headers["cache-control"] == "no-store"

    # The hashed asset it references must actually resolve.
    import re

    match = re.search(r'src="(/assets/runtime-[^"]+\.js)"', response.text)
    assert match, "no runtime script tag found"
    asset = admin_client.get(match.group(1))
    assert asset.status_code == 200


def test_unknown_dashboard_404s(admin_client: AdminClient) -> None:
    assert admin_client.get("/dashboards/ghost").status_code == 404


def test_unpublished_dashboard_404s(admin_client: AdminClient) -> None:
    admin_client.put("/api/dashboards/kitchen", json=board())
    assert admin_client.get("/dashboards/kitchen").status_code == 404


def test_an_unpublished_board_tells_a_browser_and_looks_again(admin_client: AdminClient) -> None:
    """A screen at a board that was unpublished gets a dark page that reloads
    by itself, not the JSON refusal for good; an API client keeps its JSON."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    page = admin_client.get("/dashboards/kitchen", headers={"Accept": "text/html"})
    assert page.status_code == 404
    assert "isn't published" in page.text
    assert 'http-equiv="refresh" content="60"' in page.text
    assert page.headers["cache-control"] == "no-store"
    assert "detail" not in page.text
    api = admin_client.get("/dashboards/kitchen", headers={"Accept": "application/json"})
    assert api.status_code == 404
    assert api.json()["detail"]


@pytest.mark.adversarial
def test_the_shell_starts_on_the_boards_last_photo_from_a_script_file(
    admin_client: AdminClient,
) -> None:
    """A reload paints the remembered photo before any app code runs
    (runtime/backgrounds.js keeps it); the boot script is a file from this
    origin, stamped with the build, and honors only our own wallpaper URLs."""
    import re

    publish(admin_client)
    response = admin_client.get("/dashboards/kitchen")
    assert response.status_code == 200
    boot = re.search(r'<script src="(/pages/wall-boot\.js\?v=[^"]+)"></script>', response.text)
    assert boot is not None
    # Every script is a file from this origin or JSON data: none runs inline.
    assert all(
        tag.get("src") or tag.get("type") == "application/json" for tag in scripts(response.text)
    )
    config = re.search(
        r'<script type="application/json" id="hd-config">(.*?)</script>', response.text
    )
    assert config is not None and '"build"' in config.group(1)
    script = admin_client.get(boot.group(1)).text
    assert "hd-wall-last:" in script
    assert "\\/api\\/wallpapers\\/img\\/" in script


def test_runtime_requires_authentication(app) -> None:
    """FR-SEC-2: hitting /dashboards/kitchen without a session is denied."""
    with TestClient(app) as anon:
        assert anon.get("/dashboards/kitchen").status_code == 401


@pytest.mark.adversarial
def test_runtime_bundle_contains_no_framework(admin_client: AdminClient) -> None:
    """NFR-2 / §13.1: builder assets must not ship to the runtime."""
    import re

    publish(admin_client)
    shell = admin_client.get("/dashboards/kitchen").text
    match = re.search(r'src="(/assets/runtime-[^"]+\.js)"', shell)
    bundle = admin_client.get(match.group(1)).text

    for forbidden in ("react-dom", "React.createElement", "gridstack", "flowbite"):
        assert forbidden not in bundle, f"{forbidden} leaked into the runtime bundle"


def test_the_shell_says_which_features_are_off(admin_client: AdminClient) -> None:
    """A feature switched off vanishes from the screens too (ADMIN-UX-PLAN §16.2):
    the page is told which, and its tiles for them are not drawn."""
    import json
    import re

    publish(admin_client)

    def off() -> list[str]:
        page = admin_client.get("/dashboards/kitchen").text
        blob = re.search(r'<script type="application/json" id="hd-config">(.*?)</script>', page)
        assert blob is not None
        return json.loads(blob.group(1))["features_off"]

    # Before the switches exist, nothing is off.
    assert off() == []
    admin_client.get("/api/features")  # a fresh install: only the core is on
    assert "cameras" in off()
    admin_client.put("/api/features/cameras", json={"enabled": True})
    assert "cameras" not in off()


def test_an_admin_opens_a_drafts_shell_and_a_wall_cannot(admin_client: AdminClient, app) -> None:
    """The board editor's frame loads `?draft=1`: a session may open a board
    that only has a draft; a panel's token never may."""
    admin_client.put("/api/dashboards/kitchen", json=board())
    assert admin_client.get("/dashboards/kitchen?draft=1").status_code == 200
    publish(admin_client, "hall")
    token = admin_client.post(
        "/api/panels", json={"id": "kiosk", "name": "Kiosk", "dashboard_id": "hall"}
    ).json()["token"]
    admin_client.raw.cookies.clear()
    shell = admin_client.raw.get(
        "/dashboards/kitchen?draft=1", headers={"X-Panel-Token": token}
    )
    assert shell.status_code == 404


def test_an_old_browser_gets_a_stylesheet_it_can_draw_or_a_page_that_says_why(
    admin_client: AdminClient,
) -> None:
    """An iPad on iOS 15 (no color-mix()) has its stylesheet swapped for the
    build's legacy copy before the first paint; one too old to run the screens
    at all is sent to the basic face (tests/integration/test_basic_face.py),
    which sends whoever is not a paired screen to a plain page that says what
    to do, not left blank."""
    import re

    publish(admin_client)
    response = admin_client.get("/dashboards/kitchen")
    boot = re.search(r'<script src="(/pages/wall-boot\.js\?v=[^"]+)"></script>', response.text)
    assert boot is not None
    script = admin_client.get(boot.group(1)).text
    assert "color-mix(in srgb, red 50%, blue)" in script
    assert ".legacy.css" in script
    assert "'basic'" in script
    assert "unsupported.html" not in script
    assert "unsupported.html" in admin_client.get("/pages/basic.js").text
    page = admin_client.get("/pages/unsupported.html")
    assert page.status_code == 200
    assert "Safari 15.4" in page.text
    assert admin_client.get("/pages/unsupported.css").status_code == 200
