"""A tile is never called by its raw entity id (core/window_plan.py `_display_name`)."""

from types import SimpleNamespace

from homeframe.core.window_plan import _display_name


def _e(entity_id, name=None):
    return SimpleNamespace(entity_id=entity_id, name=name)


def test_the_registry_name_then_the_friendly_name_then_the_id_as_words() -> None:
    states = {"fan.bedroom_fan": {"attributes": {"friendly_name": "Ceiling fan"}}}

    assert _display_name(_e("fan.bedroom_fan", "Big fan"), states, "Fan") == "Big fan"
    assert _display_name(_e("fan.bedroom_fan", "fan.bedroom_fan"), states, "Fan") == "Ceiling fan"
    assert _display_name(_e("fan.master_bedroom_fan"), {}, "Fan") == "Master bedroom fan"
    assert _display_name(_e("fan."), {}, "Fan") == "Fan"
