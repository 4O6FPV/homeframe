"""Which calendar events the screens show (core/calendar_filter.py)."""

from homeframe.core.calendar_filter import shown

HIDE = ["sam working"]


def test_the_houses_words_hide_an_event_whatever_the_case_or_wrapping() -> None:
    for summary in ("Sam working", "sam working", "  Sam Working (7-3:30)", "Shift: SAM WORKING"):
        assert not shown({"summary": summary}, HIDE)


def test_everything_else_is_shown() -> None:
    for summary in ("Sam's birthday", "Working lunch", "Trash out", ""):
        assert shown({"summary": summary}, HIDE)
    assert shown({}, HIDE)


def test_with_no_words_everything_is_shown() -> None:
    assert shown({"summary": "Sam working"}, [])
    assert shown({"summary": "Sam working"}, ["  "])
