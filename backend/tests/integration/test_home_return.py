"""Going back to the home board after a quiet spell (issue #56): the screen's
setting, saved through the admin, sent with `hello`, and told to a screen that
is up now. Made-up screens throughout."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from homeframe.api.panel_ws.hello import HelloMixin
from homeframe.models.panel import Panel
from tests.conftest import AdminClient

RUNTIME = Path(__file__).resolve().parents[3] / "frontend" / "src" / "runtime" / "home-return.js"


def test_a_new_screen_goes_home_after_two_minutes() -> None:
    assert Panel(id="hall", name="Hallway").home_after_s == 120


def test_a_screen_saves_its_quiet_spell_and_the_screen_hears_at_once(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        app.state.ctx.directives, "send", lambda panel_id, d: sent.append((panel_id, d)) or 1
    )
    assert admin_client.get("/api/panels/hall").json()["home_after_s"] == 120
    saved = admin_client.patch("/api/panels/hall", json={"home_after_s": 300})
    assert saved.status_code == 200, saved.text
    assert saved.json()["home_after_s"] == 300
    told = [d for pid, d in sent if d.get("type") == "home_return"]
    # What stays open rides along (the house's choice here: the screen has none).
    assert told == [{"type": "home_return", "after_s": 300, "stay_open": ["kitchen", "music-mode"]}]
    # Never is a choice; the same value again tells nobody anything new.
    admin_client.patch("/api/panels/hall", json={"home_after_s": 0})
    admin_client.patch("/api/panels/hall", json={"home_after_s": 0})
    told = [d for pid, d in sent if d.get("type") == "home_return"]
    assert told[-1]["after_s"] == 0 and len(told) == 2
    assert admin_client.patch("/api/panels/hall", json={"home_after_s": -1}).status_code == 422
    assert admin_client.patch("/api/panels/hall", json={"home_after_s": 99_999}).status_code == 422


class _Hello(HelloMixin):
    def __init__(self, ctx, panel_id=None) -> None:
        self._ctx = ctx
        self._panel_id = panel_id


def test_hello_says_the_screens_spell_and_nothing_for_a_persons_phone() -> None:
    hall = SimpleNamespace(home_after_s=300)
    quiet = SimpleNamespace(home_after_s=0)
    panels = {"hall": hall, "den": quiet}
    ctx = SimpleNamespace(panels=SimpleNamespace(get=panels.get))
    assert _Hello(ctx, panel_id="hall")._home_after_s() == 300
    assert _Hello(ctx, panel_id="den")._home_after_s() == 0
    # A signed-in phone or browser is a person's own: no panel, no going home.
    assert _Hello(ctx)._home_after_s() is None


def test_the_runtime_default_is_the_servers() -> None:
    said = re.search(r"HOME_AFTER_DEFAULT_S = (\d+)", RUNTIME.read_text())
    assert said, "home-return.js HOME_AFTER_DEFAULT_S not found"
    assert int(said.group(1)) == Panel.model_fields["home_after_s"].default


# --- what stays open through the quiet spell (models/stay_open.py) ----------


def test_recipes_and_music_mode_stay_open_unless_the_house_says_otherwise() -> None:
    from homeframe.models.appearance import Appearance
    from homeframe.models.stay_open import STAY_OPEN_DEFAULT

    assert Appearance().home_stay_open == ["kitchen", "music-mode"]
    assert list(STAY_OPEN_DEFAULT) == ["kitchen", "music-mode"]
    # A screen follows the house until it picks its own.
    assert Panel(id="hall", name="Hallway").home_stay_open is None
    # A repeated tick is one.
    twice = Panel(id="hall", name="Hallway", home_stay_open=["cameras", "cameras"])
    assert twice.home_stay_open == ["cameras"]


def test_the_runtime_default_stay_open_is_the_servers() -> None:
    from homeframe.models.stay_open import STAY_OPEN_DEFAULT

    said = re.search(r"STAY_OPEN_DEFAULT = Object\.freeze\(\[([^\]]*)\]\)", RUNTIME.read_text())
    assert said, "home-return.js STAY_OPEN_DEFAULT not found"
    assert re.findall(r"'([\w-]+)'", said.group(1)) == list(STAY_OPEN_DEFAULT)


def test_a_screen_saves_what_stays_open_and_hears_it_at_once(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    admin_client.post("/api/panels", json={"id": "hall", "name": "Hallway"})
    sent: list[dict] = []
    monkeypatch.setattr(
        app.state.ctx.directives, "send", lambda panel_id, d: sent.append(d) or 1
    )
    assert admin_client.get("/api/panels/hall").json()["home_stay_open"] is None
    saved = admin_client.patch("/api/panels/hall", json={"home_stay_open": ["cameras", "calendar"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["home_stay_open"] == ["cameras", "calendar"]
    told = [d for d in sent if d.get("type") == "home_return"]
    assert told[-1] == {"type": "home_return", "after_s": 120, "stay_open": ["cameras", "calendar"]}
    # Nothing at all stays open: a choice too, not "follow the house".
    admin_client.patch("/api/panels/hall", json={"home_stay_open": []})
    assert admin_client.get("/api/panels/hall").json()["home_stay_open"] == []
    # null goes back to the house's choice, and the screen hears the house's list.
    admin_client.patch("/api/panels/hall", json={"home_stay_open": None})
    assert admin_client.get("/api/panels/hall").json()["home_stay_open"] is None
    told = [d for d in sent if d.get("type") == "home_return"]
    assert told[-1]["stay_open"] == ["kitchen", "music-mode"]
    refused = admin_client.patch("/api/panels/hall", json={"home_stay_open": ["the-garage"]})
    assert refused.status_code == 422


def test_the_house_default_is_saved_with_the_appearance(admin_client: AdminClient) -> None:
    house = admin_client.get("/api/appearance").json()
    assert house["home_stay_open"] == ["kitchen", "music-mode"]
    saved = admin_client.put("/api/appearance", json={**house, "home_stay_open": ["timers"]})
    assert saved.status_code == 200, saved.text
    assert admin_client.get("/api/appearance").json()["home_stay_open"] == ["timers"]


def test_hello_says_the_screens_own_list_or_the_houses() -> None:
    house = SimpleNamespace(home_stay_open=["kitchen", "music-mode"])
    own = SimpleNamespace(home_after_s=120, home_stay_open=["cameras"])
    follows = SimpleNamespace(home_after_s=120, home_stay_open=None)
    panels = {"hall": own, "den": follows}
    ctx = SimpleNamespace(
        panels=SimpleNamespace(get=panels.get), appearance=SimpleNamespace(get=lambda: house)
    )
    assert _Hello(ctx, panel_id="hall")._home_stay_open() == ["cameras"]
    assert _Hello(ctx, panel_id="den")._home_stay_open() == ["kitchen", "music-mode"]
    assert _Hello(ctx)._home_stay_open() is None
