"""A screen's own Now Playing switch (#202): on until somebody turns it off,
told to the page in hello and at once when it changes."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.api.panel_ws.hello import HelloMixin
from homeframe.models.panel import Panel
from tests.conftest import AdminClient


class _Hello(HelloMixin):
    def __init__(self, ctx, panel_id=None) -> None:
        self._ctx = ctx
        self._panel_id = panel_id


def test_now_playing_is_on_until_turned_off_and_the_screen_hears_at_once(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    assert Panel(id="hall", name="Hallway").now_playing is True
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        app.state.ctx.directives, "send", lambda panel_id, d: sent.append((panel_id, d)) or 1
    )
    assert admin_client.get("/api/panels/hall").json()["now_playing"] is True
    saved = admin_client.patch("/api/panels/hall", json={"now_playing": False})
    assert saved.status_code == 200, saved.text
    assert saved.json()["now_playing"] is False
    # The same value again tells nobody anything new.
    admin_client.patch("/api/panels/hall", json={"now_playing": False})
    # Another setting saved leaves the switch where it was.
    admin_client.patch("/api/panels/hall", json={"home_after_s": 300})
    assert admin_client.get("/api/panels/hall").json()["now_playing"] is False
    admin_client.patch("/api/panels/hall", json={"now_playing": True})
    told = [(pid, d) for pid, d in sent if d.get("type") == "now_playing"]
    assert told == [
        ("hall", {"type": "now_playing", "on": False}),
        ("hall", {"type": "now_playing", "on": True}),
    ]


def test_hello_says_whether_the_screen_shows_now_playing() -> None:
    panels = {
        "hall": SimpleNamespace(now_playing=False),
        "den": SimpleNamespace(now_playing=True),
        # A screen saved before the switch existed.
        "old": SimpleNamespace(),
    }
    ctx = SimpleNamespace(panels=SimpleNamespace(get=panels.get))
    assert _Hello(ctx, panel_id="hall")._now_playing() is False
    assert _Hello(ctx, panel_id="den")._now_playing() is True
    assert _Hello(ctx, panel_id="old")._now_playing() is True
    # A browser that is no screen.
    assert _Hello(ctx)._now_playing() is True
