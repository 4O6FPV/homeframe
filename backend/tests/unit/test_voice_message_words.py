"""Voice messages taken apart (#70, voice/message_words.py): every phrasing the
docs promise, the names speech-to-text spells its own way, and the sentences
that are not messages at all and must be left for the assistant."""

from __future__ import annotations

import pytest

from homeframe.voice.message_words import Heard, NotHeard, match_person, parse

PEOPLE = [("person.sam", "Sam"), ("person.alex_doe", "Alex Doe"), ("person.robin", "Robin")]
ROOMS = {"kitchen": "Kitchen", "living_room": "Living room"}


def heard(text: str) -> Heard:
    result = parse(text, PEOPLE, ROOMS)
    assert isinstance(result, Heard), result
    return result


@pytest.mark.parametrize(("said", "to", "text"), [
    ("tell Sam dinner's ready", "person.sam", "Dinner's ready."),
    ("Tell Sam that dinner's ready.", "person.sam", "Dinner's ready."),
    ("tell sam to come downstairs", "person.sam", "Come downstairs."),
    ("let Alex know the package is here", "person.alex_doe", "The package is here."),
    ("let Alex Doe know that I'm home", "person.alex_doe", "I'm home."),
    ("send a message to Robin saying hi there", "person.robin", "Hi there."),
    ("message Sam the car is unlocked", "person.sam", "The car is unlocked."),
    ("remind Sam to take out the trash", "person.sam", "Remember to take out the trash."),
    ("remind Robin about the dentist", "person.robin", "Reminder: the dentist."),
    ("ask Sam to feed the dog", "person.sam", "Can you feed the dog?"),
    ("ask Robin if they want pizza", "person.robin", "Can you let me know if they want pizza?"),
    ("hey, can you tell Sam hello", "person.sam", "Hello."),
    ("tell Sam the phone bill is due", "person.sam", "The phone bill is due."),
])
def test_who_and_what(said: str, to: str, text: str) -> None:
    result = heard(said)
    assert (result.kind, result.to, result.text, result.deliver) == ("person", to, text, None)


@pytest.mark.parametrize(("said", "deliver", "text"), [
    ("tell Sam on their phone that I'm running late", "phone", "I'm running late."),
    ("tell Sam I'm running late on his phone", "phone", "I'm running late."),
    ("text Sam call me back", "phone", "Call me back."),
    ("tell Sam dinner's ready on their phone too", "both", "Dinner's ready."),
    ("tell Sam and on their phone the movie starts", "both", "The movie starts."),
])
def test_on_their_phone(said: str, deliver: str, text: str) -> None:
    result = heard(said)
    assert (result.to, result.deliver, result.text) == ("person.sam", deliver, text)


def test_everyone_and_a_room() -> None:
    result = heard("tell everyone dinner's ready")
    assert (result.kind, result.name, result.text) == ("everyone", "everyone", "Dinner's ready.")
    assert heard("tell everybody on their phones the movie starts").deliver == "phone"
    room = heard("tell the kitchen dinner's ready")
    assert (room.kind, room.to, room.name) == ("room", "kitchen", "the kitchen")
    # No rooms given: a room is nobody.
    assert parse("tell the kitchen hi", PEOPLE) is None


@pytest.mark.parametrize("said", [
    "tell me a joke", "tell the time", "let the dog out", "let it snow",
    "ask how far the moon is", "turn on the lights", "what time is it", "",
])
def test_not_a_message(said: str) -> None:
    assert parse(said, PEOPLE, ROOMS) is None


def test_a_message_that_cannot_be_sent_says_why() -> None:
    assert parse("tell Bob hi", PEOPLE, ROOMS) == NotHeard("I don't know anyone called Bob.")
    assert parse("tell Sam", PEOPLE, ROOMS) == NotHeard("What should I tell Sam?")


def test_names_as_speech_to_text_spells_them() -> None:
    words = "alexa hi there".split()
    assert match_person(words, PEOPLE) == ("person.alex_doe", "Alex Doe", 1)
    assert match_person("sammie hi".split(), PEOPLE) is None
    # Two people as close as each other: no guess.
    twins = [("person.jonathan", "Jonathan"), ("person.jonathon", "Jonathon")]
    assert match_person("jonathen hi".split(), twins) is None
    # The longest name wins over its first name.
    both = [("person.sam", "Sam"), ("person.sam_lee", "Sam Lee")]
    assert match_person("sam lee hi".split(), both) == ("person.sam_lee", "Sam Lee", 2)


def test_the_message_is_cut_to_what_a_message_holds() -> None:
    assert len(heard("tell Sam " + "very " * 100 + "long").text) == 300
