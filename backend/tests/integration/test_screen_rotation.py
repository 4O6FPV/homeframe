"""A screen's Rotation (models/rotation.py): set in the admin, turned by
whoever can — the Pi's agent, the page itself, or (a tablet) not this setting.
"""

from __future__ import annotations

import pytest

from homeframe.models.rotation import page_rotation, transform_for, turned_by
from tests.conftest import AdminClient, without_session


@pytest.fixture
def pi(admin_client: AdminClient, app) -> tuple[AdminClient, str]:
    """A Pi whose agent has reported once (agent >= 0.5: it can turn the display)."""
    admin_client.post("/api/panels", json={"id": "frame", "name": "Hall frame"})
    token = admin_client.post("/api/panels/frame/token").json()["token"]
    report(admin_client, token, agent_version="0.5.0", display_transform="90",
           rotate_ok=True, rotate_why_not=None, touch_follows=None)
    return admin_client, token


def report(client: AdminClient, token: str, **fields) -> dict:
    with without_session(client) as anon:
        response = anon.post("/api/agent/report", json=fields, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text
    return response.json()


def config(client: AdminClient, token: str) -> dict:
    with without_session(client) as anon:
        return anon.get("/api/agent/config", headers={"X-Panel-Token": token}).json()


def test_a_new_screen_has_no_rotation_so_what_it_was_installed_with_stays(pi) -> None:
    """The frame CM4 was turned to 90 by hand. A server with no setting must
    say "not set" (null), never "normal", or the agent would turn it back."""
    client, token = pi
    assert client.get("/api/panels/frame").json()["rotation"] is None
    assert config(client, token)["rotation"] is None


def test_the_admins_rotation_reaches_the_agent_now_and_on_every_reply(pi, app) -> None:
    client, token = pi
    received: list[dict] = []
    app.state.ctx.directives.subscribe("frame", received.append, kind="agent")
    browser: list[dict] = []
    app.state.ctx.directives.subscribe("frame", browser.append, kind="browser")

    response = client.patch("/api/panels/frame", json={"rotation": "flipped-90"})
    assert response.status_code == 200
    body = response.json()
    assert body["rotation"] == "flipped-90"
    assert body["rotation_by"] == "agent"

    assert {"type": "rotation", "transform": "flipped-90"} in received
    # The agent turns the display; the page must not turn itself as well.
    assert not [d for d in browser if d.get("type") in ("rotation", "page_rotation")]
    assert config(client, token)["rotation"] == "flipped-90"
    assert report(client, token, agent_version="0.5.0")["rotation"] == "flipped-90"


def test_null_clears_it_back_to_not_set(pi) -> None:
    client, token = pi
    client.patch("/api/panels/frame", json={"rotation": "180"})
    assert client.patch("/api/panels/frame", json={"rotation": None}).json()["rotation"] is None
    assert config(client, token)["rotation"] is None


def test_a_name_from_nowhere_is_refused(pi) -> None:
    client, _token = pi
    assert client.patch("/api/panels/frame", json={"rotation": "45"}).status_code == 422
    assert client.patch("/api/panels/frame", json={"rotation": "upside-down"}).status_code == 422


def test_the_agents_display_report_is_kept_and_carried_forward(pi) -> None:
    client, token = pi
    health = client.get("/api/panels/frame").json()["health"]
    assert health["display_transform"] == "90"
    assert health["rotate_ok"] is True
    # An older agent's report says nothing of it: the last word stays.
    report(client, token, agent_version="0.4.3")
    assert client.get("/api/panels/frame").json()["health"]["rotate_ok"] is True
    # A transform this server does not know is "not said", never a refused heartbeat.
    report(client, token, agent_version="0.5.0", display_transform="sideways", rotate_ok=False,
           rotate_why_not="no-kiosk-compositor")
    health = client.get("/api/panels/frame").json()["health"]
    assert health["display_transform"] is None
    assert health["rotate_why_not"] == "no-kiosk-compositor"


def test_a_plain_browser_screen_turns_its_own_page(admin_client: AdminClient, app) -> None:
    admin_client.post("/api/panels", json={"id": "lobby", "name": "Lobby"})
    browser: list[dict] = []
    app.state.ctx.directives.subscribe("lobby", browser.append, kind="browser")

    body = admin_client.patch("/api/panels/lobby", json={"rotation": "270"}).json()
    assert body["rotation_by"] == "browser"
    assert browser == [{"type": "page_rotation", "transform": "270"}]
    panel = app.state.ctx.panels.get("lobby")
    assert page_rotation(panel) == "270"

    browser.clear()
    admin_client.patch("/api/panels/lobby", json={"rotation": "normal"})
    assert browser == [{"type": "page_rotation", "transform": None}]


def test_a_browser_screen_that_gets_its_agent_stops_turning_its_page(
    admin_client: AdminClient, app
) -> None:
    admin_client.post("/api/panels", json={"id": "lobby", "name": "Lobby"})
    token = admin_client.post("/api/panels/lobby/token").json()["token"]
    admin_client.patch("/api/panels/lobby", json={"rotation": "90"})
    browser: list[dict] = []
    app.state.ctx.directives.subscribe("lobby", browser.append, kind="browser")

    report(admin_client, token, agent_version="0.5.0", rotate_ok=True)
    assert {"type": "page_rotation", "transform": None} in browser
    assert turned_by(app.state.ctx.panels.get("lobby")) == "agent"


def test_a_tablet_app_keeps_its_own_orientation(admin_client: AdminClient) -> None:
    admin_client.post("/api/panels", json={"id": "tab", "name": "Tablet"})
    token = admin_client.post("/api/panels/tab/token").json()["token"]
    report(admin_client, token, agent_version="0.14.0", platform="android")
    response = admin_client.patch("/api/panels/tab", json={"rotation": "90"})
    assert response.status_code in (400, 422)
    assert "orientation" in response.text
    assert admin_client.get("/api/panels/tab").json()["rotation_by"] == "android"
    assert "rotation" not in config(admin_client, token)


def test_the_page_hears_its_turn_in_hello(admin_client: AdminClient, app) -> None:
    from homeframe.api.panel_ws.hello import HelloMixin

    admin_client.post("/api/panels", json={"id": "lobby", "name": "Lobby"})
    admin_client.patch("/api/panels/lobby", json={"rotation": "flipped"})

    class Hello(HelloMixin):
        _ctx = app.state.ctx
        _panel_id = "lobby"

    assert Hello()._page_rotation() == "flipped"
    Hello._panel_id = None
    assert Hello()._page_rotation() is None


@pytest.mark.parametrize(
    ("degrees", "flip", "name"),
    [(0, False, "normal"), (90, False, "90"), (270, True, "flipped-270"), (0, True, "flipped")],
)
def test_the_guides_answer_names_the_same_transform_as_the_agent(degrees, flip, name) -> None:
    assert transform_for(degrees, flip) == name
