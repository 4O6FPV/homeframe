"""Where a message for a person or a room shows (messages/route.py).

The router is a pure function of a `World`, so each case is a house in a few
lines: who is where, which screens have their page open, which are in their
night, and which phones are linked to whom.
"""

from __future__ import annotations

from homeframe.messages.route import (
    AWAY,
    Addressed,
    PersonView,
    Screen,
    Tv,
    World,
    route,
)

ROOMS = {"kitchen": "Kitchen", "office": "Office", "bedroom": "Bedroom"}
KITCHEN = Screen("kitchen-wall", "Kitchen wall", "kitchen")
OFFICE = Screen("office-tab", "Office tablet", "office")
BEDROOM = Screen("bed-wall", "Bedside", "bedroom", quiet=True)
SAM_PHONE = "viewer:sam"


def sam(room=None, home=None, phones=()) -> PersonView:
    return PersonView("person.sam", "Sam", room, home, tuple(phones))


def world(
    person: PersonView, *, screens=(KITCHEN, OFFICE, BEDROOM), tvs=(), privacy="away"
) -> World:
    return World(tuple(screens), tuple(tvs), ROOMS, {"person.sam": person}, privacy)


def to_sam(urgent: bool = False) -> Addressed:
    return Addressed("person", "person.sam", "Sam", urgent)


def keys(found) -> list[tuple[str, bool]]:
    return [(d.key, d.masked) for d in found.deliveries]


def test_a_message_goes_to_the_screens_in_the_room_the_person_is_in() -> None:
    found = route(to_sam(), world(sam("kitchen", True)))
    assert keys(found) == [("kitchen-wall", False)]
    assert found.reason == "On the screens in Kitchen, where Sam is"


def test_it_follows_them_to_another_room() -> None:
    assert keys(route(to_sam(), world(sam("office", True)))) == [("office-tab", False)]


def test_their_room_shows_it_on_its_tvs_too() -> None:
    tv = Tv("lounge-tv", "Kitchen TV", "kitchen")
    found = route(to_sam(), world(sam("kitchen", True), tvs=(tv,)))
    assert [(d.key, d.kind) for d in found.deliveries] == [
        ("kitchen-wall", "screen"),
        ("lounge-tv", "tv"),
    ]
    # A TV is never a screen the person can answer from by key.
    assert found.keys() == {"kitchen-wall"}


def test_out_with_a_phone_it_goes_to_the_phone_with_its_words() -> None:
    found = route(to_sam(), world(sam(AWAY, False, [SAM_PHONE])))
    assert keys(found) == [(SAM_PHONE, False)]
    assert found.reason == "On Sam's phone"


def test_out_with_no_phone_it_waits_until_they_are_home() -> None:
    found = route(to_sam(), world(sam(AWAY, False)))
    assert not found.showing
    assert found.reason == "Waiting until Sam is home"


def test_a_room_with_no_screen_falls_to_the_phone() -> None:
    found = route(to_sam(), world(sam("kitchen", True, [SAM_PHONE]), screens=(OFFICE,)))
    assert keys(found) == [(SAM_PHONE, False)]


def test_home_in_no_known_room_and_no_phone_is_every_screen_privately() -> None:
    found = route(to_sam(), world(sam(None, True)))
    # The bedside is in its night: not for a message that is not urgent.
    assert keys(found) == [("kitchen-wall", True), ("office-tab", True)]
    assert "privately" in found.reason


def test_unknown_presence_and_no_room_waits() -> None:
    assert not route(to_sam(), world(sam(None, None))).showing


def test_asleep_in_their_room_it_waits_for_morning_not_the_phone() -> None:
    found = route(to_sam(), world(sam("bedroom", True, [SAM_PHONE])))
    assert not found.showing
    assert found.reason == "Waiting for morning: Bedroom is quiet"


def test_urgent_shows_even_on_a_screen_in_its_night() -> None:
    assert keys(route(to_sam(urgent=True), world(sam("bedroom", True)))) == [("bed-wall", False)]


def test_privacy_always_hides_the_words_even_in_their_room_and_keeps_tvs_out() -> None:
    tv = Tv("kitchen-tv", "Kitchen TV", "kitchen")
    found = route(to_sam(), world(sam("kitchen", True), tvs=(tv,), privacy="always"))
    assert keys(found) == [("kitchen-wall", True)]


def test_privacy_never_shows_the_words_on_every_screen() -> None:
    found = route(to_sam(), world(sam(None, True), privacy="never"))
    assert keys(found) == [("kitchen-wall", False), ("office-tab", False)]


def test_a_person_gone_from_the_house_waits_and_says_so() -> None:
    found = route(Addressed("person", "person.robin", "Robin"), world(sam("kitchen", True)))
    assert not found.showing and "Robin" in found.reason


def test_a_message_to_a_room_shows_on_every_screen_there_for_everyone() -> None:
    other = Screen("kitchen-tab", "Kitchen tablet", "kitchen")
    found = route(
        Addressed("room", "kitchen", "Kitchen"),
        world(sam("office", True), screens=(KITCHEN, other, OFFICE)),
    )
    assert keys(found) == [("kitchen-wall", False), ("kitchen-tab", False)]


def test_a_room_whose_screens_are_closed_or_asleep_waits() -> None:
    closed = route(Addressed("room", "kitchen", "Kitchen"), world(sam(), screens=(OFFICE,)))
    assert closed.reason == "Waiting for a screen in Kitchen"
    asleep = route(Addressed("room", "bedroom", "Bedroom"), world(sam()))
    assert asleep.reason == "Waiting for morning: Bedroom is quiet"
    assert keys(route(Addressed("room", "bedroom", "Bedroom", urgent=True), world(sam()))) == [
        ("bed-wall", False)
    ]


# --- deliver: auto (the default), phone, both ---------------------------------------


def to_sam_by(deliver, urgent: bool = False) -> Addressed:
    return Addressed("person", "person.sam", "Sam", urgent, deliver)


def sam_with(room=None, home=None, phones=(), deliver="auto", online=()) -> PersonView:
    return PersonView("person.sam", "Sam", room, home, tuple(phones), deliver, tuple(online))


def test_phone_goes_only_to_the_phone_even_in_a_room_with_a_screen() -> None:
    sam_online = sam_with("office", True, [SAM_PHONE], online=[SAM_PHONE])
    found = route(to_sam_by("phone"), world(sam_online))
    assert keys(found) == [(SAM_PHONE, False)]
    assert found.reason == "On Sam's phone"


def test_phone_with_the_app_closed_still_goes_and_says_when_it_shows() -> None:
    found = route(to_sam_by("phone"), world(sam_with(AWAY, False, [SAM_PHONE])))
    assert keys(found) == [(SAM_PHONE, False)]
    assert found.reason == "On Sam's phone, when the app next opens or checks for messages"


def test_phone_ignores_quiet_hours_on_the_room_screens() -> None:
    # Asleep in the bedroom: the phone is theirs, and a phone-only message is for it.
    found = route(to_sam_by("phone"), world(sam_with("bedroom", True, [SAM_PHONE])))
    assert keys(found) == [(SAM_PHONE, False)]


def test_phone_with_no_phone_waits_and_never_lands_on_a_room_screen() -> None:
    found = route(to_sam_by("phone"), world(sam_with("kitchen", True)))
    assert not found.showing
    assert found.reason == "Waiting for Sam's phone: no Homeframe app is paired to them"


def test_both_shows_in_their_room_and_on_their_phone() -> None:
    found = route(to_sam_by("both"), world(sam_with("kitchen", True, [SAM_PHONE])))
    assert keys(found) == [("kitchen-wall", False), (SAM_PHONE, False)]
    assert found.reason == "On the screens in Kitchen, where Sam is, and on Sam's phone"


def test_both_while_out_is_the_phone() -> None:
    found = route(to_sam_by("both"), world(sam_with(AWAY, False, [SAM_PHONE])))
    assert keys(found) == [(SAM_PHONE, False)]


def test_both_with_their_room_asleep_is_the_phone_alone() -> None:
    found = route(to_sam_by("both"), world(sam_with("bedroom", True, [SAM_PHONE])))
    assert keys(found) == [(SAM_PHONE, False)]


def test_both_with_no_phone_is_their_room_or_the_usual_rule() -> None:
    found = route(to_sam_by("both"), world(sam_with("kitchen", True)))
    assert keys(found) == [("kitchen-wall", False)]
    found = route(to_sam_by("both"), world(sam_with(AWAY, False)))
    assert found.reason == "Waiting until Sam is home"


def test_both_keeps_the_privacy_setting_on_room_screens_and_never_on_the_phone() -> None:
    found = route(
        to_sam_by("both"), world(sam_with("kitchen", True, [SAM_PHONE]), privacy="always")
    )
    assert keys(found) == [("kitchen-wall", True), (SAM_PHONE, False)]


def test_the_persons_default_applies_when_the_message_does_not_say() -> None:
    found = route(to_sam_by(None), world(sam_with("office", True, [SAM_PHONE], deliver="phone")))
    assert keys(found) == [(SAM_PHONE, False)]
    found = route(to_sam_by(None), world(sam_with("office", True, [SAM_PHONE], deliver="both")))
    assert keys(found) == [("office-tab", False), (SAM_PHONE, False)]


def test_the_message_overrides_the_persons_default() -> None:
    found = route(to_sam_by("auto"), world(sam_with("office", True, [SAM_PHONE], deliver="phone")))
    assert keys(found) == [("office-tab", False)]


def test_a_phone_default_with_no_phone_is_the_usual_rule() -> None:
    found = route(to_sam_by(None), world(sam_with("office", True, deliver="phone")))
    assert keys(found) == [("office-tab", False)]


def test_auto_is_unchanged_in_a_room_with_a_phone_online() -> None:
    sam_online = sam_with("office", True, [SAM_PHONE], online=[SAM_PHONE])
    found = route(to_sam_by("auto"), world(sam_online))
    assert keys(found) == [("office-tab", False)]
