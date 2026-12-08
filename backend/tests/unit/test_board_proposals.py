"""An assistant's proposed board change, on its own (core/board_proposals.py, #71):
the board as it reads it, the four changes, and what a proposal changes in words."""

from __future__ import annotations

import pytest

from homeframe.core import board_proposals as proposals
from homeframe.core.board_proposals import ProposalError, Working
from homeframe.models.board_proposal import MAX_TILES, Content
from homeframe.models.dashboard import Arrange, Dashboard
from tests.doubles.boards import window_board

LIGHTS = {"kind": "light", "entity": "light.kitchen_main", "label": "Lights"}
TIMER = {"kind": "timer", "entity": "timer.oven", "label": "Timer"}
CAMERA = {"kind": "camera", "camera": "front_door", "label": "Front door"}
DRIVE = {"kind": "camera", "camera": "driveway", "label": "Driveway"}
SPEAKER = {"kind": "media", "entity": "media_player.kitchen", "label": "Music"}


def _content(*tiles: dict, arrange: dict | None = None) -> Content:
    return Content(
        tiles=[dict(t) for t in tiles], arrange=Arrange.model_validate(arrange) if arrange else None
    )


def _keys(work: Working) -> list[str]:
    return [row["tile"] for row in work.rows()]


def test_the_layout_is_the_arranged_order_with_hidden_tiles_marked() -> None:
    rows = proposals.layout(_content(
        LIGHTS, TIMER, CAMERA,
        arrange={"order": ["timer:timer.oven"],
                 "tiles": {"camera:front_door": {"pinned": True, "size": "l"},
                           "light": {"hidden": True}}},
    ))
    assert [(r["position"], r["tile"]) for r in rows] == [
        (1, "camera:front_door"), (2, "timer:timer.oven"), (3, "light"),
    ]
    assert rows[0]["size"] == "l" and rows[0]["pinned"] and rows[0]["camera"] == "front_door"
    assert rows[1]["size"] == "auto" and rows[1]["entity"] == "timer.oven"
    assert rows[2]["hidden"] is True


def test_a_tile_is_found_by_its_key_or_its_label() -> None:
    rows = proposals.layout(_content(LIGHTS, TIMER))
    assert proposals.find_tile(rows, "light")["label"] == "Lights"
    assert proposals.find_tile(rows, "timer")["tile"] == "timer:timer.oven"
    with pytest.raises(ProposalError) as missing:
        proposals.find_tile(rows, "fridge")
    assert "timer:timer.oven" in str(missing.value)


def test_adding_puts_the_tile_where_asked_and_refuses_a_second_or_a_seventh() -> None:
    work = Working(_content(LIGHTS, TIMER))
    key = work.add(CAMERA, position=1, size="l")
    assert key == "camera:front_door"
    assert _keys(work) == ["camera:front_door", "light", "timer:timer.oven"]
    assert work.rows()[0]["size"] == "l"
    with pytest.raises(ProposalError, match="already"):
        work.add(CAMERA)
    full = Working(_content(*[
        {"kind": "camera", "camera": f"cam{n}", "label": f"Cam {n}"} for n in range(MAX_TILES)
    ]))
    with pytest.raises(ProposalError, match="full"):
        full.add(TIMER)


def test_adding_without_a_place_leaves_the_arrangement_alone() -> None:
    work = Working(_content(LIGHTS))
    work.add(TIMER)
    assert work.content().arrange is None
    assert _keys(work) == ["light", "timer:timer.oven"]


def test_moving_resizing_pinning_and_hiding() -> None:
    work = Working(_content(LIGHTS, TIMER, CAMERA))
    work.move("camera:front_door", position=1)
    assert _keys(work) == ["camera:front_door", "light", "timer:timer.oven"]
    work.move("light", size="s", hidden=True)
    work.move("timer:timer.oven", pinned=True)
    rows = {row["tile"]: row for row in work.rows()}
    assert rows["light"]["size"] == "s" and rows["light"]["hidden"]
    assert rows["timer:timer.oven"]["position"] == 1, "pinned tiles lead"
    work.move("light", size="auto")
    assert {row["tile"]: row for row in work.rows()}["light"]["size"] == "auto"


def test_removing_takes_the_tile_its_place_and_its_second_showing() -> None:
    work = Working(_content(
        LIGHTS, CAMERA,
        arrange={"order": ["camera:front_door", "light"],
                 "tiles": {"camera:front_door": {"size": "l"}},
                 "copies": {"camera:front_door~2": "camera:front_door"}},
    ))
    work.remove("camera:front_door")
    after = work.content()
    assert after.tiles == [LIGHTS]
    assert after.arrange is not None and after.arrange.order == ["light"]
    assert after.arrange.copies == {} and after.arrange.tiles == {}


def test_rebinding_keeps_the_place_and_size_and_refuses_another_kind() -> None:
    work = Working(_content(
        LIGHTS, CAMERA,
        arrange={"order": ["camera:front_door", "light"],
                 "tiles": {"camera:front_door": {"size": "l"}}},
    ))
    assert work.rebind("camera:front_door", DRIVE) == "camera:driveway"
    rows = work.rows()
    assert rows[0]["tile"] == "camera:driveway" and rows[0]["size"] == "l"
    with pytest.raises(ProposalError, match="own kind"):
        work.rebind("camera:driveway", SPEAKER)
    work.add(CAMERA)
    with pytest.raises(ProposalError, match="already"):
        work.rebind("camera:driveway", CAMERA)


def test_a_phones_own_arrangement_is_carried_along_untouched() -> None:
    phone = {"order": ["light"], "tiles": {}}
    work = Working(_content(LIGHTS, TIMER, arrange={"order": [], "tiles": {},
                                                    "shapes": {"phone": phone}}))
    work.move("timer:timer.oven", position=1)
    arrange = work.content().arrange
    assert arrange is not None and arrange.order == ["timer:timer.oven", "light"]
    assert arrange.shapes["phone"].order == ["light"]


def test_the_diff_says_what_changes_by_label() -> None:
    before = _content(LIGHTS, TIMER, CAMERA)
    work = Working(before)
    work.remove("timer:timer.oven")
    work.add(SPEAKER)
    work.move("camera:front_door", position=1, size="l")
    work.move("light", hidden=True)
    changes = proposals.diff(before, work.content())
    assert changes["added"] == ["Music"] and changes["removed"] == ["Timer"]
    assert changes["moved"] == ["Front door"]
    assert changes["resized"] == [{"tile": "Front door", "size": "l"}]
    assert changes["hidden"] == ["Lights"] and changes["shown"] == []
    assert changes["count"] == 5
    assert proposals.diff(before, before)["count"] == 0


def test_a_proposal_goes_onto_a_board_and_leaves_everything_else() -> None:
    board = Dashboard.model_validate(
        window_board("kitchen", tiles=[LIGHTS], config={"scenes": [{"entity": "scene.relax"}]})
    )
    work = Working(proposals.content(board))
    work.add(TIMER, position=1)
    changed = proposals.with_content(board, work.content())
    config = proposals.window_config(changed)
    assert config is not None and [t["kind"] for t in config["tiles"]] == ["light", "timer"]
    assert config["scenes"] == [{"entity": "scene.relax"}]
    assert changed.arrange is not None and changed.arrange.order[0] == "timer:timer.oven"
    before = proposals.window_config(board)
    assert before is not None and before["tiles"] == [LIGHTS], "the board itself is not touched"
    assert proposals.same(proposals.content(changed), work.content())
