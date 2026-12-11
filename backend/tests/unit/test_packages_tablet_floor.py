"""A shared board that carries a tablet's own arrangement asks for the first
Homeframe that reads one (#240), as an arrangement itself does (#200)."""

from homeframe.packages import export, schema


def _doc(arrange: dict | None, has: str = schema.FORMAT_FLOOR) -> dict:
    layout = {"arrange": arrange} if arrange else {}
    return {"min_homeframe": has, "layout": layout}


def test_no_arrangement_keeps_the_formats_floor() -> None:
    assert export.floor(_doc(None))["min_homeframe"] == schema.FORMAT_FLOOR


def test_an_arrangement_asks_for_the_first_release_with_one() -> None:
    doc = export.floor(_doc({"shapes": {"phone": {"order": ["a"]}}}))
    assert doc["min_homeframe"] == schema.ARRANGE_FLOOR


def test_a_tablet_arrangement_asks_for_the_release_that_reads_it() -> None:
    doc = export.floor(_doc({"shapes": {"tablet": {"order": ["a"]}}}, has=schema.ARRANGE_FLOOR))
    assert doc["min_homeframe"] == schema.TABLET_ARRANGE_FLOOR == "0.3.5"


def test_a_newer_floor_is_left_alone() -> None:
    doc = export.floor(_doc({"shapes": {"tablet": {"order": ["a"]}}}, has="9.0.0"))
    assert doc["min_homeframe"] == "9.0.0"
