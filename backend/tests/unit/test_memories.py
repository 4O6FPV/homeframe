"""Photos from around this date in past years: which, in what order, and how they are captioned."""

import datetime

from homeframe.pictures import captions
from homeframe.pictures.library import memory_caption, pick_memories
from homeframe.tv.tv_api import mix_memories

TODAY = datetime.date(2026, 10, 30)


def asset(asset_id: str, when: str, name: str = "IMG_0001.HEIC") -> dict:
    return {"id": asset_id, "localDateTime": when, "type": "IMAGE", "originalFileName": name}


def test_captions_say_when():
    assert memory_caption(datetime.datetime(2021, 10, 30, 9, 0), TODAY) == "On this day · 2021"
    assert (
        memory_caption(datetime.datetime(2024, 10, 26, 19, 40), TODAY)
        == "Oct 26, 2024 · 2 years ago"
    )
    assert memory_caption(datetime.datetime(2025, 11, 2, 8, 0), TODAY) == "Nov 2, 2025 · last year"
    assert memory_caption(datetime.datetime(2024, 9, 3, 8, 0), TODAY) == "Sep 3, 2024 · 2 years ago"


def test_a_tv_is_sent_the_facts_it_words_in_its_own_language():
    """#240: the TV app says the line in its language; the English stays for an old app."""
    assert captions.memory(datetime.datetime(2021, 10, 30, 9, 0), TODAY) == {
        "kind": "this_day", "year": 2021}
    assert captions.memory(datetime.datetime(2024, 10, 26, 19, 40), TODAY) == {
        "kind": "near", "date": "2024-10-26", "years": 2}
    assert captions.rule_memory({"kind": "birthday", "name": "Sam"}) == {
        "kind": "birthday", "name": "Sam"}
    assert captions.rule_memory({"kind": "near", "year": 2021}) == {"kind": "week", "year": 2021}
    assert captions.words({"kind": "week", "year": 2021}) == "This week in 2021"
    assert captions.words({"kind": "birthday", "name": "Sam"}) == "Sam’s birthday"
    assert captions.words(captions.drawing("Mia", "2024-03")) == "Mia · March 2024"
    assert captions.words(captions.drawing("Mia", "")) == "Mia"
    assert captions.words({"kind": "something new"}) == ""
    picked = pick_memories({2024: [asset("near", "2024-10-30T12:00:00.000Z")]}, TODAY)
    assert picked == [("i/near", {"kind": "this_day", "year": 2024})]


def test_nearest_days_first_one_per_burst_no_screenshots():
    picked = pick_memories({2024: [
        asset("far", "2024-10-24T12:00:00.000Z"),
        asset("near", "2024-10-30T12:00:00.000Z"),
        asset("burst", "2024-10-30T12:03:00.000Z"),   # three minutes after "near": the same moment
        asset("shot", "2024-10-30T15:00:00.000Z", "IMG_0002.PNG"),  # a screenshot
    ]}, TODAY)
    assert [ref for ref, _ in picked] == ["i/near", "i/far"]


def test_years_take_turns_newest_first():
    picked = pick_memories({
        2021: [asset("a21", "2021-10-30T10:00:00.000Z"), asset("b21", "2021-10-31T10:00:00.000Z")],
        2024: [asset("a24", "2024-10-29T10:00:00.000Z"), asset("b24", "2024-11-01T10:00:00.000Z")],
    }, TODAY)
    assert [ref for ref, _ in picked] == ["i/a24", "i/a21", "i/b24", "i/b21"]


def test_enough_memories_lead_the_show():
    memories = [f"i/{n}" for n in range(6)]
    assert mix_memories(memories, ["b/1", "b/2"]) == [
        "i/0",
        "i/1",
        "b/1",
        "i/2",
        "i/3",
        "b/2",
        "i/4",
        "i/5",
        "b/1",
    ]


def test_a_few_memories_are_mixed_into_the_albums():
    assert mix_memories(["i/0"], ["b/1", "b/2", "b/3", "b/4"]) == [
        "b/1",
        "b/2",
        "i/0",
        "b/3",
        "b/4",
        "i/0",
    ]
    assert mix_memories([], ["b/1"]) == ["b/1"]
    assert mix_memories(["i/0"], []) == ["i/0"]
