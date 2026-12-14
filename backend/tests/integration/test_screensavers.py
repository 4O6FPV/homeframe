"""Screensaver profiles: one place for every resting screen (models/screensaver.py)."""

from __future__ import annotations

import io
import json
import time

import pytest
from PIL import Image

from homeframe.core.screensavers import board_for_wall, manifest_refs, tv_block, wall_idle
from homeframe.models.screensaver import Screensaver
from homeframe.pictures import library, migrate
from homeframe.tv import store as tv_store


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))
    monkeypatch.setenv("HOMEFRAME_TV_BUNDLED", str(tmp_path / "bundled"))
    (tmp_path / "bundled").mkdir()
    return tmp_path / "tv"


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (30, 60, 90)).save(buf, "JPEG")
    return buf.getvalue()


def test_a_profile_sets_the_walls_idle_timer_and_look():
    assert wall_idle(Screensaver(id="a", name="A", start_after_minutes=7)) == {
        "idle_seconds": 420,
        "idle_mode": "ambient",
    }
    assert wall_idle(Screensaver(id="a", name="A", style="frame"))["idle_mode"] == "photos"
    assert wall_idle(Screensaver(id="a", name="A", enabled=False))["idle_seconds"] == 0


def test_a_window_board_draws_the_walls_screensaver_photos():
    board = {"id": "k", "background": {"kind": "album", "value": "old"}}
    out = board_for_wall(
        board, Screensaver(id="a", name="A", albums=["family", "trips"], interval_seconds=60)
    )
    assert (
        out["background"]["value"] == "family,trips" and out["background"]["interval_seconds"] == 60
    )
    assert board["background"]["value"] == "old"  # the stored board is untouched
    colour = {"id": "c", "background": {"kind": "color", "value": "#000"}}
    assert board_for_wall(colour, Screensaver(id="a", name="A", albums=["family"])) == colour
    empty = board_for_wall(board, Screensaver(id="a", name="A"))
    assert empty["background"]["value"] == "bundled"  # a profile without photos: the built-in set


def test_a_boards_own_photo_pace_and_its_after_dark_album_reach_the_wall():
    profile = Screensaver(id="a", name="A", albums=["family"], interval_seconds=30)
    board = {"id": "k", "background": {
        "kind": "album", "value": "screensaver", "rotate_minutes": 60,
        "night_variant": {"kind": "album", "value": "screensaver", "rotate_minutes": 0}}}
    out = board_for_wall(board, profile)["background"]
    # The board's own pace is kept beside the profile's; the panel picks it.
    assert out["rotate_minutes"] == 60 and out["interval_seconds"] == 30
    night = out["night_variant"]
    assert night["value"] == "family" and night["rotate_minutes"] == 0
    # A color by day, photos after dark: only the night is rewritten.
    dusk = {"id": "d", "background": {"kind": "solid", "value": "#000",
                                      "night_variant": {"kind": "album", "value": "screensaver"}}}
    drawn = board_for_wall(dusk, profile)["background"]
    assert drawn["value"] == "#000" and drawn["night_variant"]["value"] == "family"


def test_a_board_background_photo_pace_is_bounded():
    from pydantic import ValidationError

    from homeframe.models.dashboard import Background

    assert Background(kind="album", value="screensaver").rotate_minutes is None
    assert Background(kind="album", rotate_minutes=0).rotate_minutes == 0
    assert Background(kind="album", rotate_minutes=1440).rotate_minutes == 1440
    for bad in (-1, 1441):
        with pytest.raises(ValidationError):
            Background(kind="album", rotate_minutes=bad)


def test_the_tvs_block_comes_from_the_profile_and_off_is_a_day_long_wait():
    block = tv_block(
        Screensaver(id="t", name="T", albums=["family"], interval_seconds=25, memories=True),
        {"extra": 1},
    )
    assert (
        block["albums"] == ["family"]
        and block["interval_seconds"] == 25
        and block["memories"]
        and block["extra"] == 1
    )
    assert tv_block(Screensaver(id="t", name="T", enabled=False), None)["timeout_minutes"] == 1440
    # The admin's transition is the TV's, over whatever the TV had (#240).
    assert tv_block(Screensaver(id="t", name="T", effect="slide"),
                    {"effect": "crossfade_pan"})["effect"] == "slide"


def test_the_photo_frame_list_is_stable():
    refs = ["u/a", "u/b", "u/c"]
    assert manifest_refs(refs) == manifest_refs(list(reversed(refs)))
    assert manifest_refs(["u/a"])[0]["url"] == "/api/wallpapers/img/u/a?size=hd"


def test_profiles_api_lists_users_saves_applies_and_refuses_deleting_one_in_use(admin_client, app):
    ctx = app.state.ctx
    ctx.panels.create("kitchen", "Kitchen")
    made = admin_client.post(
        "/api/screensavers", json={"name": "Trips", "albums": ["trips"], "start_after_minutes": 5}
    ).json()
    assert made["id"] == "trips"
    assert (
        admin_client.patch("/api/panels/kitchen", json={"screensaver_id": "trips"}).status_code
        == 200
    )
    assert ctx.panels.get("kitchen").screen.idle_seconds == 300          # applied from the profile
    listed = {s["id"]: s for s in admin_client.get("/api/screensavers").json()["screensavers"]}
    assert [u["id"] for u in listed["trips"]["used_by"]] == ["kitchen"]
    body = {
        **{k: v for k, v in made.items() if k not in ("id", "used_by", "schema_version")},
        "start_after_minutes": 2,
    }
    assert admin_client.put("/api/screensavers/trips", json=body).status_code == 200
    assert ctx.panels.get("kitchen").screen.idle_seconds == 120          # an edit reaches the wall
    assert admin_client.delete("/api/screensavers/trips").status_code == 409
    assert (
        admin_client.patch("/api/panels/kitchen", json={"screensaver_id": "default"}).status_code
        == 200
    )
    assert admin_client.delete("/api/screensavers/trips").status_code == 200
    assert (
        admin_client.patch("/api/panels/kitchen", json={"screensaver_id": "nope"}).status_code
        == 422
    )


def test_migration_keeps_every_screen_as_it_was(app):
    ctx = app.state.ctx
    # The family album, as the one-time copy out of the old photo store left it.
    tv_store.x(
        "insert into albums (id, name, kind, created)"
        " values ('family', 'Family photos', 'upload', ?)",
        time.time(),
    )
    for _ in range(3):
        library.save_upload("family", _jpeg())
    ctx.panels.create("kitchen", "Kitchen")
    ctx.panels.create("tablet", "Tablet")
    k = ctx.panels.get("kitchen")
    ctx.panels.update(
        "kitchen", {"screen": {**k.screen.model_dump(mode="json"), "idle_seconds": 600}}
    )
    t = ctx.panels.get("tablet")
    ctx.panels.update(
        "tablet",
        {
            "screen": {
                **t.screen.model_dump(mode="json"),
                "idle_seconds": 180,
                "idle_mode": "photos",
            }
        },
    )
    tv_store.x(
        "insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
        "office",
        "office",
        "Office TV",
        "x",
        json.dumps(
            {"screensaver": {"albums": ["bundled"], "timeout_minutes": 10, "memories": True}}
        ),
        time.time(),
    )

    migrate.run(ctx)
    migrate.run(ctx)  # a second start changes nothing

    assert len(tv_store.q("select id from images where album_id = 'family'")) == 3
    assert {p.id for p in ctx.screensavers.list()} == {"default", "photo-frame", "tvs"}
    assert (
        ctx.panels.get("kitchen").screen.idle_seconds == 600
        and ctx.panels.get("kitchen").screen.idle_mode == "ambient"
    )
    assert ctx.panels.get("tablet").screensaver_id == "photo-frame"
    assert (
        ctx.panels.get("tablet").screen.idle_seconds == 180
        and ctx.panels.get("tablet").screen.idle_mode == "photos"
    )
    assert json.loads(tv_store.q("select config from tvs")[0]["config"])["screensaver_id"] == "tvs"
    assert ctx.screensavers.get("tvs").memories
    assert asyncio_run(library.album_items(["family"])).__len__() == 3


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)
