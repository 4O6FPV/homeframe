"""Which title spoken words mean (homeframe/overseerr/finder.py): the hints taken
off the words, the ranking, and when to ask instead of guessing."""

from __future__ import annotations

import pytest

from homeframe.overseerr import finder
from tests.doubles.fake_seerr import movie, person, show

DUNE_2021 = movie(438631, "Dune", 2021, popularity=180.0, genres=(878, 12))
DUNE_1984 = movie(841, "Dune", 1984, popularity=40.0, genres=(878,))
DUNE_SHOW = show(2000, "Dune", 2000, popularity=12.0, genres=(10765,))
DUNE_TWO = movie(693134, "Dune: Part Two", 2024, popularity=400.0, genres=(878, 12))
PIXAR_UP = movie(14160, "Up", 2009, popularity=120.0, genres=(16, 35, 10751))
UP_63 = movie(600001, "63 Up", 2019, popularity=6.0, genres=(99,))
UP_56 = movie(600002, "56 Up", 2012, popularity=5.0, genres=(99,))
TRUMAN = movie(37165, "The Truman Show", 1998, popularity=60.0, genres=(35, 18))


@pytest.mark.parametrize(("said", "title", "kind", "extra"), [
    ("Dune Part Two", "dune part two", None, {}),
    ("The Bear to the download queue", "the bear", None, {}),
    ("the Up series", "up", "tv", {"seasons": None}),
    ("Up documentary series", "up", "tv", {"documentary": True}),
    ("the new season of Severance", "severance", "tv", {"seasons": "latest"}),
    ("season 2 of The Bear", "the bear", "tv", {"seasons": [2]}),
    ("Severance season 3", "severance", "tv", {"seasons": [3]}),
    ("Dune from 1984", "dune", None, {"year": 1984}),
    ("John Wick with Keanu Reeves", "john wick", None, {"person": "keanu reeves"}),
    ("the one with Keanu Reeves about a hitman", "", None, {"person": "keanu reeves"}),
    ("Gone with the Wind", "gone with the wind", None, {"person": None}),
    ("Toy Story animated movie", "toy story", "movie", {"animated": True}),
])
def test_the_hints_come_off_the_words(said, title, kind, extra) -> None:
    hints = finder.parse(said)
    assert hints.title == title
    assert hints.media_type == kind
    for key, value in extra.items():
        assert getattr(hints, key) == value, key


def test_the_callers_own_fields_win() -> None:
    hints = finder.parse("Dune 1984 movie", media_type="tv", year=2000)
    assert (hints.title, hints.media_type, hints.year) == ("dune", "tv", 2000)


def test_norm_reads_numbers_and_punctuation_alike() -> None:
    assert finder.norm("Dune: Part 2") == finder.norm("dune part two")


def test_an_exact_title_is_picked_when_it_stands_out() -> None:
    hints = finder.parse("Dune Part Two")
    decision = finder.decide(finder.rank([DUNE_2021, DUNE_TWO, DUNE_1984], hints))
    assert decision.pick is DUNE_TWO and not decision.ambiguous


def test_the_same_title_twice_is_asked_by_year() -> None:
    hints = finder.parse("Dune")
    decision = finder.decide(finder.rank([DUNE_2021, DUNE_1984, DUNE_SHOW, DUNE_TWO], hints))
    assert decision.ambiguous and decision.pick is None
    assert [c["id"] for c in decision.candidates] == [438631, 841, 2000]
    words = finder.question("dune", decision.candidates)
    assert words.startswith("I found 3 matches for Dune; which year?")
    assert "2021" in words and "1984" in words and "the 2000 show" in words


def test_a_year_or_a_kind_settles_it() -> None:
    assert finder.decide(finder.rank([DUNE_2021, DUNE_1984], finder.parse("Dune 1984"))).pick \
        is DUNE_1984
    assert finder.decide(finder.rank([DUNE_2021, DUNE_1984, DUNE_SHOW],
                                     finder.parse("Dune", media_type="tv"))).pick is DUNE_SHOW


def test_the_up_series_is_never_pixars_up_on_its_own() -> None:
    """The 2026-12-02 case: "request the Up series" requested Pixar's Up."""
    hints = finder.parse("the Up series")
    ranked = finder.rank([PIXAR_UP], hints)
    assert finder.needs_another_search(ranked)
    assert "up series" in finder.rewordings(hints)
    ranked = finder.rank([PIXAR_UP, UP_63, UP_56], hints)
    decision = finder.decide(ranked)
    assert decision.pick is None and decision.ambiguous
    words = finder.question("up", decision.candidates)
    assert words.startswith("Did you mean ")
    assert "63 Up, the 2019 documentary" in words and "Up, the 2009 animated movie" in words


def test_a_documentary_hint_ranks_by_genre() -> None:
    decision = finder.decide(finder.rank([PIXAR_UP, UP_63], finder.parse("63 Up documentary")))
    assert decision.pick is UP_63


def test_a_kind_word_inside_a_title_stays_the_titles() -> None:
    hints = finder.parse("The Truman Show")
    decision = finder.decide(finder.rank([TRUMAN], hints))
    assert decision.pick is TRUMAN


def test_an_actor_picks_among_their_titles() -> None:
    wick = movie(245891, "John Wick", 2014, popularity=90.0, genres=(28,))
    other = movie(1, "John Wick Unrelated", 2014, popularity=95.0, genres=(28,))
    keanu = person("Keanu Reeves", [wick])
    known = finder.known_for([keanu], "keanu reeves")
    assert known == {245891}
    hints = finder.parse("the one with Keanu Reeves")
    decision = finder.decide(finder.rank([other, wick], hints, known_for=known))
    assert decision.pick is wick


def test_nothing_close_is_not_found() -> None:
    decision = finder.decide(finder.rank([DUNE_2021], finder.parse("Paddington")))
    assert decision.pick is None and not decision.ambiguous and decision.candidates == []


def test_candidates_are_data_for_an_assistant() -> None:
    data = finder.candidate_public(UP_63)
    assert data == {"media_type": "movie", "tmdb_id": 600001, "title": "63 Up", "year": 2019,
                    "kind": "documentary", "description": "63 Up, the 2019 documentary",
                    "popularity": 6.0}
