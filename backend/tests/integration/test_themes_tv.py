"""Themes on the TVs: the compact `world` a TV's bundle carries, the TV's own
assignment ("tv:<id>") before its room's and the house's, and the TVs listed
among the screens the admin can assign to."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import time

import pytest

from homeframe.storage.json_store import JsonStore
from homeframe.themes import color as C
from homeframe.themes.derive import compile_theme
from homeframe.themes.store import ORDER, ThemeService, shipped, tv_screen
from homeframe.themes.tv import season_of, tv_world
from homeframe.tv import store as tv_store
from tests.conftest import AdminClient

HEX = r"^#[0-9a-f]{6}([0-9a-f]{2})?$"
STAGE_KEYS = {
    "bg",
    "bg2",
    "surface",
    "surface2",
    "raised",
    "ink",
    "dim",
    "accent",
    "accent_ink",
    "accent_text",
    "alert",
    "alert_ink",
    "ok",
    "border",
    "hues",
    "dark",
}


def _service(tmp_path) -> ThemeService:
    store = JsonStore(tmp_path)
    return ThemeService(store.collection("themes"), store.collection("config_t"))


@pytest.mark.parametrize("theme_id", ORDER)
def test_every_theme_compiles_for_the_tv(theme_id: str) -> None:
    theme = shipped()[theme_id][0]
    world = tv_world(theme, today=dt.date(2026, 11, 29))
    compiled = compile_theme(theme)
    assert world["v"] == 1 and world["id"] == theme_id
    assert set(world["stages"]) == {"day", "evening", "night", "resting"}
    for name, st in world["stages"].items():
        assert STAGE_KEYS <= set(st)
        for k, v in st.items():
            if k in ("hues", "dark"):
                continue
            assert re.match(HEX, v), (k, v)
        if not theme.tokens.seasons:
            assert st["ink"] == compiled["stages"][name]["--hd-text"]
            assert st["accent"] == compiled["stages"][name]["--hd-accent"]
            assert st["dark"] == C.is_dark(getattr(theme.tokens.stages, name).paper)
        assert set(st["hues"]) == {"light", "cover", "presence", "camera", "climate", "media"}
    assert world["axes"]["window"] in ("photos", "theme")
    assert set(world["axes"]) == {
        "chrome",
        "surface",
        "status",
        "window",
        "clock",
        "viz",
        "icons",
        "night_face",
        "rest_face",
        "layout",
    }
    assert world["fonts"]["body"] == theme.tokens.type.body
    assert world["motion"] in ("calm", "snappy", "minimal")
    assert 2 <= world["tv"]["focus_ring"] <= 6
    assert world["radius"]["tile"] >= 0


def test_bloom_on_the_tv_keeps_the_photos_with_a_rose_accent() -> None:
    world = tv_world(shipped()["bloom"][0])
    assert world["axes"]["window"] == "photos"
    assert world["fonts"] == {"body": "geist", "display": "geist", "display_weight": 300}
    assert world["radius"]["tile"] == 20
    assert world["stages"]["day"]["dark"] and world["stages"]["evening"]["dark"]


def test_clear_draws_a_four_pixel_ring_and_its_own_ground() -> None:
    world = tv_world(shipped()["clear"][0])
    assert world["tv"]["focus_ring"] == 4
    assert world["axes"]["window"] == "theme"
    assert not world["stages"]["day"]["dark"]


def test_the_tvs_own_layout_wins_over_the_walls() -> None:
    assert tv_world(shipped()["paper"][0])["axes"]["layout"] == "hero"
    assert tv_world(shipped()["cinema"][0])["axes"]["layout"] == "shelf"


def test_seasons_turns_with_the_year_on_the_tv() -> None:
    theme = shipped()["seasons"][0]
    winter = tv_world(theme, today=dt.date(2026, 1, 10))
    summer = tv_world(theme, today=dt.date(2026, 7, 10))
    assert (winter["season"], summer["season"]) == ("winter", "summer")
    assert winter["stages"]["day"] != summer["stages"]["day"]
    assert season_of(dt.date(2026, 12, 1)) == "winter"
    assert season_of(dt.date(2026, 11, 30)) == "autumn"


def test_a_tv_wears_its_own_then_its_rooms_then_the_houses(tmp_path) -> None:
    svc = _service(tmp_path)
    svc.assign("house", "bloom")
    assert svc.for_tv(tv_id="office", room_id="office")["id"] == "bloom"
    svc.assign("room", "mono", "office")
    assert svc.for_tv(tv_id="office", room_id="office")["id"] == "mono"
    # A panel that happens to share the TV's id is a different screen.
    svc.assign("screen", "paper", "office")
    assert svc.for_tv(tv_id="office", room_id="office")["id"] == "mono"
    svc.assign("screen", "clear", tv_screen("office"))
    assert svc.for_tv(tv_id="office", room_id="office")["id"] == "clear"
    assert svc.resolve(panel_id="office", room_id="office") == "paper"
    # Back to the room's with one click, and a deleted theme is never sent.
    svc.revert("screen", tv_screen("office"))
    assert svc.for_tv(tv_id="office", room_id="office")["id"] == "mono"


def test_the_tv_world_is_cached_until_the_theme_changes(tmp_path) -> None:
    svc = _service(tmp_path)
    fork = svc.fork("bloom")
    svc.assign("house", fork.id)
    first = svc.for_tv(tv_id="t", room_id=None)
    assert svc.for_tv(tv_id="t", room_id=None) is first
    data = fork.dump()
    data["tokens"]["stages"]["day"]["accent"] = "oklch(70% 0.15 250)"
    from homeframe.themes.schema import Theme

    svc.save(Theme.model_validate(data))
    again = svc.for_tv(tv_id="t", room_id=None)
    assert again["stages"]["day"]["accent"] != first["stages"]["day"]["accent"]


def test_the_bundle_carries_the_world_and_none_without_a_library(app, monkeypatch) -> None:
    from homeframe.tv import tv_api

    monkeypatch.setattr(tv_api, "appearance", app.state.ctx.appearance)
    monkeypatch.setattr(tv_api, "screensavers", app.state.ctx.screensavers)
    tv = {
        "id": "office",
        "room": "office",
        "name": "Office",
        "config": json.dumps({"notes": False}),
    }
    monkeypatch.setattr(tv_api, "themes", None)
    bundle = asyncio.run(tv_api.bundle_for(tv))
    assert "world" not in bundle

    themes = app.state.ctx.themes
    monkeypatch.setattr(tv_api, "themes", themes)
    themes.assign("room", "linen", "office")
    bundle = asyncio.run(tv_api.bundle_for(tv))
    assert bundle["world"]["id"] == "linen"
    themes.assign("screen", "cinema", tv_screen("office"))
    assert asyncio.run(tv_api.bundle_for(tv))["world"]["id"] == "cinema"

    # A theme that leaves the TVs their own look ("Your current look"): the
    # bundle is the one a TV got before themes, with no world in it.
    before = asyncio.run(tv_api.bundle_for(tv))
    fork = themes.fork("cinema")
    data = fork.dump()
    data["variants"]["tv_look"] = "app"
    from homeframe.themes.schema import Theme

    themes.save(Theme.model_validate(data))
    themes.assign("screen", fork.id, tv_screen("office"))
    own = asyncio.run(tv_api.bundle_for(tv))
    assert "world" not in own
    assert {k: v for k, v in before.items() if k != "world"} == own


def test_a_broken_library_still_sends_the_config(monkeypatch) -> None:
    from homeframe.tv import tv_api

    class Broken:
        def for_tv(self, **_kw):
            raise RuntimeError("boom")

    monkeypatch.setattr(tv_api, "themes", Broken())
    assert tv_api.world_for({"id": "x", "room": "y"}) is None


def test_the_admin_lists_tvs_among_the_screens(admin_client: AdminClient) -> None:
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "garage",
        "garage",
        "Garage TV",
        "x",
        json.dumps({}),
        time.time(),
    )
    body = admin_client.get("/api/themes").json()
    tvs = [s for s in body["screens"] if s["kind"] == "tv"]
    assert tvs == [{"id": "tv:garage", "name": "Garage TV", "kind": "tv", "room": "garage"}]
    assert all({"id", "name", "kind"} <= set(s) for s in body["screens"])
    saved = admin_client.put(
        "/api/themes/assignments", json={"scope": "screen", "target": "tv:garage", "theme": "clear"}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["screens"]["tv:garage"] == "clear"
