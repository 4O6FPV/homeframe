"""Grants by voice (#239, voice/grant.py, docs/PERMISSIONS.md "Grants by
voice"): "let Mia use the lights for an hour" from a grown-up the house's voice
ID recognizes gives Mia exactly what an admin's temporary grant would, and
nothing else.

Security first, so the refusals come first: nobody recognized, a kid's voice
(or a kid's voice in the mix), a Kid or Guest screen's voice, anything
sensitive, too long, somebody who isn't a kid or a guest, a "Never allowed".
Then what is given: to the person, or to a TV asked for by name or as "the
TV", audited as any grant is.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from homeframe.automation import targets
from homeframe.models.panel import Room
from tests.conftest import without_session
from tests.integration import test_permissions_unknown_voice as unknown_voice
from tests.integration import test_scoped_voice_api as scoped_api
from tests.integration.test_permissions_unknown_voice import SPEAKER, heard, put

house = scoped_api.house
people = unknown_voice.people

SATELLITE = {"device": "kitchen-speaker", "area": "kitchen"}
TV = {"id": "lounge-tv", "name": "Living Room TV", "room": "living_room", "state": "{}"}


@pytest.fixture
def guest_mia(admin_client, house, people):
    put(admin_client, people={"person_mia": {"profile": "guest"}},
        voice_speaker_entity=SPEAKER)
    return people


def grant(admin, bearer, who: str = "Mia", access: str = "the lights",
          duration: str = "an hour", **where) -> dict:
    with without_session(admin) as anon:
        response = anon.post("/api/integration/v1/voice/action", headers=bearer, json={
            "action": "grant", "who": who, "access": access, "duration": duration,
            "text": f"let {who} use {access} for {duration}", **(where or SATELLITE)})
    assert response.status_code == 200, response.text
    return response.json()


def live(app) -> list:
    now = datetime.now().astimezone()
    return [g for g in app.state.ctx.permissions.grants() if g.live(now)]


# --- refused --------------------------------------------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize("speaker", ["stranger", "tot", "mia", None])
def test_only_a_recognized_grown_up_gives_access(app, admin_client, house, guest_mia,
                                                 speaker) -> None:
    """Nobody known, a household kid, the guest herself, or no voice ID word."""
    if speaker:
        heard(guest_mia, speaker)
    else:
        guest_mia.value = "@1"
    answer = grant(admin_client, house)
    assert answer["ok"] is False
    assert answer["speech"] == "Only a grown-up I recognize can give access by voice."
    assert live(app) == []
    refused = [e for e in app.state.ctx.audit.tail(50) if e["action"] == "voice.grant"]
    assert refused and refused[0]["detail"]["why"] == "speaker"


@pytest.mark.adversarial
def test_an_old_word_from_the_voice_id_is_nobody(app, admin_client, house, guest_mia) -> None:
    import time

    guest_mia.value = f"alex@{time.time() - 600:.0f}"
    assert grant(admin_client, house)["ok"] is False
    assert live(app) == []


@pytest.mark.adversarial
def test_a_kids_voice_in_the_mix_is_nobody(app, admin_client, house, guest_mia) -> None:
    """The conversation's user says Alex; the voice ID heard the household kid."""
    heard(guest_mia, "tot")
    assert grant(admin_client, house, person="person.alex", **SATELLITE)["ok"] is False
    assert live(app) == []


@pytest.mark.adversarial
@pytest.mark.parametrize("profile", ["kid", "guest"])
def test_a_kid_or_guest_screens_voice_never_grants(app, admin_client, house, guest_mia,
                                                   profile) -> None:
    put(admin_client, screens={"panel:playroom": {"profile": profile}})
    heard(guest_mia, "alex")
    answer = grant(admin_client, house, esphome="homeframe-playroom")
    assert answer["ok"] is False and answer["why"] == "never"
    assert live(app) == []


@pytest.mark.adversarial
@pytest.mark.parametrize(("asked", "said"), [
    ("the front door", "the doors"), ("the locks", "the locks"),
    ("the garage", "the garage"), ("the garage door", "the garage"),
    ("the alarm", "the alarm"), ("the cameras", "the cameras"),
    ("the gate", "the gate"), ("the admin settings", "the admin pages"),
    ("the front door light", "the doors"),
])
def test_nothing_sensitive_is_given_by_voice_and_it_says_why(
        app, admin_client, house, guest_mia, asked, said) -> None:
    heard(guest_mia, "alex")
    answer = grant(admin_client, house, access=asked)
    assert answer["ok"] is False
    assert answer["speech"].startswith(f"I can't give {said} by voice."), answer
    assert "Permissions" in answer["speech"]
    assert live(app) == []


@pytest.mark.parametrize(("access", "duration", "speech"), [
    ("the lights", "", "For how long?"),
    ("the lights", "for a while", "For how long?"),
    ("the lights", "2 days", "By voice, access can last up to a day."),
    ("the lights", "25 hours", "By voice, access can last up to a day."),
    ("the hot tub", "an hour", "I can give the lights"),
    ("the scene movie night", "an hour", "I can give the lights"),
])
def test_what_and_how_long_must_be_clear(app, admin_client, house, guest_mia,
                                         access, duration, speech) -> None:
    heard(guest_mia, "alex")
    answer = grant(admin_client, house, access=access, duration=duration)
    assert answer["ok"] is False and answer["speech"].startswith(speech), answer
    assert live(app) == []


def test_only_a_kid_or_a_guest_and_never_past_a_never(app, admin_client, house,
                                                      guest_mia) -> None:
    heard(guest_mia, "alex")
    assert grant(admin_client, house, who="Nobody")["speech"] == "I don't know who Nobody is."
    assert grant(admin_client, house, who="Alex")["speech"] == "You can already do that."
    put(admin_client, people={"person_mia": {"profile": "guest"},
                              "person_tot": {"profile": "simple"}})
    assert "only a kid or a guest" in grant(admin_client, house, who="Tot")["speech"]
    put(admin_client, people={"person_mia": {"profile": "guest"}},
        overrides={"person_mia": {"lights": "deny"}})
    assert "may never" in grant(admin_client, house)["speech"]
    yesterday = (datetime.now().astimezone() - timedelta(days=1)).date().isoformat()
    put(admin_client, overrides={}, people={
        "person_mia": {"profile": "guest", "expires": yesterday}})
    assert "stay has ended" in grant(admin_client, house)["speech"]
    assert live(app) == []


# --- given ----------------------------------------------------------------------


def test_a_grown_up_gives_a_guest_the_lists_for_an_hour(app, admin_client, house,
                                                        guest_mia) -> None:
    heard(guest_mia, "alex")
    [policy] = app.state.ctx.permissions.person_policies("person_mia")
    assert "todo" not in policy.domains  # a Guest has no lists
    before = datetime.now().astimezone()
    answer = grant(admin_client, house, access="the lists")
    assert answer["ok"] is True, answer
    assert answer["speech"].startswith("Okay, Mia can change the lists for 1 hour, until ")
    [given] = live(app)
    assert (given.to, given.capability, given.entities, given.sensitive) == (
        "person:person_mia", "lists", [], False)
    assert timedelta(minutes=59) < given.until - before < timedelta(minutes=61)
    assert given.created_by == "person:person_alex"
    assert given.note == "By voice, for Mia"
    # It holds exactly as an admin's grant does: on Mia's own policy.
    [policy] = app.state.ctx.permissions.person_policies("person_mia")
    assert "todo" in policy.domains
    # Written down as every grant is, by the grown-up who gave it.
    entry = next(e for e in app.state.ctx.audit.tail(50) if e["action"] == "permissions.grant")
    assert app.state.ctx.permissions.grant_sentence(entry).startswith(
        "Alex let Mia change the lists until ")
    # The admin page lists it, and an admin can end it.
    page = admin_client.get("/api/permissions").json()
    assert [g["id"] for g in page["grants"]] == [given.id]
    assert admin_client.delete(f"/api/permissions/grants/{given.id}").status_code == 200
    assert live(app) == []


@pytest.mark.parametrize(("duration", "minutes"), [
    ("30 minutes", 30), ("half an hour", 30), ("an hour and a half", 90),
    ("two hours", 2 * 60), ("a day", 24 * 60), ("90 minutes", 90)])
def test_how_long_as_said(app, admin_client, house, guest_mia, duration, minutes) -> None:
    heard(guest_mia, "alex")
    before = datetime.now().astimezone()
    assert grant(admin_client, house, duration=duration)["ok"] is True
    [given] = live(app)
    assert abs((given.until - before).total_seconds() - minutes * 60) < 60


def test_the_tv_asked_for_gets_it_itself(app, admin_client, house, guest_mia,
                                         monkeypatch) -> None:
    """A TV doesn't know who is watching: "use the TV" in the room with a Guest
    TV gives that TV the TV and music, and the TV shows the time left."""
    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="living_room", name="Living Room"))
    monkeypatch.setattr(targets, "tv_rows", lambda: [dict(TV)])
    put(admin_client, screens={"tv:lounge-tv": {"profile": "guest"}})
    heard(guest_mia, "alex")
    answer = grant(admin_client, house, access="the TV", duration="45 minutes",
                   device="lounge-speaker", area="living_room")
    assert answer["ok"] is True, answer
    assert answer["to"] == "tv:lounge-tv"
    assert answer["speech"].startswith("Okay, Mia can use Living Room TV for 45 minutes")
    [given] = live(app)
    assert (given.to, given.capability) == ("tv:lounge-tv", "media")
    # Named from another room, the same.
    assert grant(admin_client, house, access="the living room TV")["to"] == "tv:lounge-tv"
    # A TV nobody limits has nothing to be given.
    put(admin_client, screens={})
    assert "isn't limited" in grant(admin_client, house, access="the living room TV")["speech"]
    # And one that isn't there is asked about, never given to somebody else.
    assert grant(admin_client, house, access="the attic TV")["ok"] is False
