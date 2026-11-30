"""Which cameras a TV shows, and in what order (tv/config.py `effective_cameras`).

A TV shows all of Frigate's cameras by default, read each time its config is sent, so
a camera added to Frigate reaches every TV without anyone editing them; or only the ones
chosen for it. Either way the ones favourited on the TV come first, as favourited.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from homeframe.core.errors import Invalid
from homeframe.frigate.config import parse_cameras
from homeframe.tv import config, defaults, tv_api, tvs

FRIGATE = ["front_porch", "driveway", "living_room", "living_room_tablet", "kennel"]


def test_a_new_tv_follows_frigate() -> None:
    cfg = config.default_config("office")
    assert cfg["cameras_mode"] == "all"
    assert config.effective_cameras(cfg, FRIGATE) == FRIGATE
    assert config.effective_cameras(cfg, [*FRIGATE, "garage"]) == [*FRIGATE, "garage"], (
        "a camera added to Frigate appears"
    )


def test_chosen_shows_only_those_in_frigates_order() -> None:
    cfg = {"cameras_mode": "chosen", "cameras": ["kennel", "front_porch", "gone"]}
    assert config.effective_cameras(cfg, FRIGATE) == ["front_porch", "kennel"], (
        "Frigate's order; one Frigate no longer has is left out"
    )
    assert config.effective_cameras(cfg, None) == ["kennel", "front_porch", "gone"], (
        "Frigate not answering: the list as chosen"
    )


def test_a_tv_stored_before_the_choice_keeps_its_list() -> None:
    old = {"cameras": ["driveway", "front_porch"]}
    assert config.camera_mode(old) == "chosen"
    assert config.effective_cameras(old, FRIGATE) == ["front_porch", "driveway"]


def test_favourites_lead_in_the_order_they_were_favourited() -> None:
    cfg = {"cameras_mode": "all", "camera_favorites": ["kennel", "gone", "driveway"]}
    assert config.effective_cameras(cfg, FRIGATE) == [
        "kennel", "driveway", "front_porch", "living_room", "living_room_tablet",
    ], "a favourite Frigate no longer has is skipped"


def test_favourites_apply_within_the_chosen_set() -> None:
    cfg = {
        "cameras_mode": "chosen",
        "cameras": ["front_porch", "living_room", "kennel"],
        "camera_favorites": ["driveway", "kennel"],
    }
    assert config.effective_cameras(cfg, FRIGATE) == ["kennel", "front_porch", "living_room"]


def test_the_editor_and_the_tv_cannot_store_a_wrong_shape() -> None:
    cfg = config.default_config("office")
    with pytest.raises(Invalid):
        config.merge(cfg, {"cameras_mode": "some"})
    with pytest.raises(Invalid):
        config.merge(cfg, {"camera_favorites": "kennel"})
    out = config.merge(cfg, {"cameras_mode": "chosen", "cameras": ["a", "a", "b"]})
    assert (out["cameras_mode"], out["cameras"]) == ("chosen", ["a", "b"])
    assert "camera_favorites" in tv_api.TV_EDITABLE, "favourited on the TV itself"


def test_frigates_order_is_its_dashboards() -> None:
    cams = parse_cameras({"cameras": {
        "zeta": {"ui": {"order": 0}},
        "alpha": {"ui": {"order": 2}},
        "mid": {},
        "first": {"ui": {"order": -1}},
    }})
    assert [c.name for c in cams] == ["first", "zeta", "mid", "alpha"]


class FakeClient:
    def __init__(self, cameras):
        self.list = cameras

    def cached_cameras(self):
        return self.list

    async def cameras(self):
        raise RuntimeError("down")


def _bind(client, connected=True):
    connection = SimpleNamespace(base_url="http://nvr.example:5000") if connected else None
    defaults.bind(None, SimpleNamespace(get=lambda: connection), client)


def test_frigates_cameras_are_the_ones_it_has_on(monkeypatch) -> None:
    on = [SimpleNamespace(name=n, enabled=n != "kennel") for n in FRIGATE]
    try:
        _bind(FakeClient(on))
        assert asyncio.run(defaults.frigate_cameras()) == FRIGATE[:-1]
        _bind(FakeClient(None))
        assert asyncio.run(defaults.frigate_cameras()) is None, "not answered yet: unknown"
        _bind(FakeClient(on), connected=False)
        assert asyncio.run(defaults.frigate_cameras()) == [], "no Frigate: no cameras"
    finally:
        defaults.bind(None)


def test_old_tvs_are_marked_chosen_and_new_ones_left(monkeypatch) -> None:
    rows = {
        "office": {"cameras": ["driveway"]},
        "den": {"cameras_mode": "all", "cameras": []},
    }
    monkeypatch.setattr(tvs.db, "q", lambda sql, *a: [
        {"id": k, "config": json.dumps(v)} for k, v in rows.items()
    ])
    monkeypatch.setattr(
        tvs.db, "x", lambda sql, cfg, tv_id: rows.__setitem__(tv_id, json.loads(cfg))
    )

    assert tvs.mark_camera_choices() == ["office"]
    assert rows["office"] == {"cameras": ["driveway"], "cameras_mode": "chosen"}
    assert rows["den"]["cameras_mode"] == "all"


def test_a_change_in_frigate_is_pushed_to_the_tvs_it_changes(monkeypatch) -> None:
    rows = {
        "office": {"cameras_mode": "all"},
        "den": {"cameras_mode": "chosen", "cameras": ["driveway"]},
    }
    monkeypatch.setattr(tvs.db, "q", lambda sql, *a: [
        {"id": k, "config": json.dumps(v)} for k, v in rows.items()
    ])
    monkeypatch.setattr(tvs.hub, "online", lambda tv_id: True)
    pushed = []

    async def push(tv_id):
        pushed.append(tv_id)
        return True

    monkeypatch.setattr(tvs, "push_config", push)

    async def frigate():
        return [*FRIGATE, "garage"]

    monkeypatch.setattr(defaults, "frigate_cameras", frigate)
    monkeypatch.setattr(tv_api, "cameras_sent", {"office": FRIGATE, "den": ["driveway"]})

    assert asyncio.run(tvs.push_camera_changes()) == ["office"]
    assert pushed == ["office"], "the TV showing only the driveway is not disturbed"
