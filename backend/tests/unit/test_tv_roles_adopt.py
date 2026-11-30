"""The end of role guessing changes nothing on an existing TV (tv/roles.py)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from homeframe.storage.json_store import JsonStore
from homeframe.tv import actions, roles
from homeframe.tv import store as db


class Registry:
    is_synced = True

    def __init__(self, entities):
        self._entities = entities

    def search(self, domains):
        return [e for e in self._entities if e.entity_id.split(".")[0] in domains]


def entity(entity_id, name="", device_class=None):
    return SimpleNamespace(entity_id=entity_id, name=name, device_class=device_class)


HOUSE = Registry([
    entity("person.alex"),
    entity("lock.back"), entity("lock.front_door"),
    entity("cover.garage_door"), entity("input_datetime.pets_fed"),
    entity("timer.kitchen"), entity("timer.laundry"),
])


@pytest.fixture
def settings(tmp_path):
    return JsonStore(tmp_path / "store").collection("config")


def tv(tv_id, room, entities):
    db.x("insert into tvs (id, room, name, token_hash, config, created) values (?,?,?,?,?,?)",
         tv_id, room, tv_id, "h", json.dumps({"entities": entities}), 1.0)


def stored(tv_id):
    return json.loads(db.q("select config from tvs where id = ?", tv_id)[0]["config"])["entities"]


def test_each_tv_keeps_the_guesses_it_was_sent_and_its_own_choices(settings):
    tv("den", "den", {"timers": ["timer.laundry", "timer.kitchen"]})
    tv("office", "office", {"front_lock": "", "timers": ["timer.laundry"]})
    assert sorted(roles.adopt_guesses(HOUSE, settings)) == ["den", "office"]
    den = stored("den")
    assert den["front_lock"] == "lock.front_door"
    assert den["garage_door"] == "cover.garage_door"
    assert den["pets_fed"] == "input_datetime.pets_fed"
    assert den["quick_timer"] == "timer.kitchen", "the kitchen's, as it was"
    assert "people" not in den, "the household still follows Home Assistant"
    office = stored("office")
    assert office["front_lock"] == "", "a role the TV cleared stays cleared"
    assert office["quick_timer"] == "timer.laundry", "its own timers' first, as it was"
    # Once only.
    tv("attic", "attic", {})
    assert roles.adopt_guesses(HOUSE, settings) == []
    assert "front_lock" not in stored("attic")


def test_it_waits_for_home_assistant(settings):
    tv("den", "den", {})
    unsynced = Registry([])
    unsynced.is_synced = False
    assert roles.adopt_guesses(unsynced, settings) == []
    assert roles.adopt_guesses(HOUSE, settings) == ["den"]


def test_the_presets_say_what_they_need():
    listed = {b["button"]: b for b in actions.button_catalogue({"pets_fed": "input_datetime.x"})}
    assert listed["dogs_fed"]["preset"] is True and listed["dogs_fed"]["missing"] == []
    assert listed["laundry_ack"]["missing"] == ["laundry"]
    assert listed["bedroom_lights_off_30"]["missing"] == ["bedtime.lights_off_timer"]
    assert listed["lights_toggle"]["preset"] is False
