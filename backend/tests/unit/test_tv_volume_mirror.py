"""music/tv_volume_mirror.py: a TV's IR volume keys as its room's music in music mode."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.music import tv_volume_mirror as m
from homeframe.music.tv_volume_mirror import TvVolumeMirror, steps_between

LG = "media_player.office_tv"


class States:
    def __init__(self) -> None:
        attributes = {"volume_level": 0.09, "is_volume_muted": False}
        self.values: dict[str, dict] = {LG: {"state": "on", "attributes": attributes}}
        self.listeners: list = []

    def get(self, entity):
        return self.values.get(entity)

    def listen(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    async def acquire(self, entities):
        pass

    async def release(self, entities):
        pass

    def set(self, volume=None, muted=None, state="on"):
        attrs = dict(self.values[LG]["attributes"])
        if volume is not None:
            attrs["volume_level"] = volume
        if muted is not None:
            attrs["is_volume_muted"] = muted
        self.values[LG] = {"state": state, "attributes": attrs}
        for listener in list(self.listeners):
            listener({LG: self.values[LG]})


class HA:
    def __init__(self, states: States) -> None:
        self.calls: list[tuple] = []
        self.states = states

    async def send_command(self, command, **payload):
        data = payload["service_data"]
        self.calls.append((payload["service"], data))
        # the TV reads back what it was set to
        if payload["service"] == "volume_set":
            self.states.set(volume=data["volume_level"])
        if payload["service"] == "volume_mute":
            self.states.set(muted=data["is_volume_muted"])


class Mode:
    def __init__(self) -> None:
        self.active = True
        self.inside = True
        self.office_volume = 20
        self.office_muted = False
        self.volumes: list[tuple] = []
        self.mutes: list[tuple] = []

    def rooms(self):
        return [SimpleNamespace(id="office", tv_volume_entity=LG),
                SimpleNamespace(id="den", tv_volume_entity=None)]

    def state(self):
        office = {"id": "office", "name": "Office", "in": self.inside, "tv": None,
                  "volume": self.office_volume, "muted": self.office_muted}
        return {"active": self.active, "rooms": [office]}

    async def volume(self, level, room=None):
        self.volumes.append((level, room))
        self.office_volume = level

    async def mute(self, muted, room=None):
        self.mutes.append((muted, room))
        self.office_muted = muted


@pytest.fixture
def house(monkeypatch):
    monkeypatch.setattr(m, "OWN_FOR", 0.5)
    states = States()
    ha = HA(states)
    mode = Mode()
    mirror = TvVolumeMirror(SimpleNamespace(states=states, ha=ha), mode, settle=0.05)
    return mirror, states, ha, mode


def test_steps_are_whole_percent_moves() -> None:
    assert steps_between(0.09, 0.10) == 1
    assert steps_between(0.09, 0.06) == -3
    assert steps_between(0.09, 0.09) == 0


@pytest.mark.asyncio
async def test_a_tv_volume_press_moves_the_rooms_music_and_puts_the_tv_back(house) -> None:
    mirror, states, ha, mode = house
    await mirror.start()
    states.set(volume=0.10)            # one VOL+ on the TV
    await asyncio.sleep(0.2)
    assert mode.volumes == [(22, "office")]
    assert ha.calls == [("volume_set", {"entity_id": LG, "volume_level": 0.09})]
    await asyncio.sleep(0.6)
    # the put-back read back is ours, not a press
    assert mode.volumes == [(22, "office")]


@pytest.mark.asyncio
async def test_a_held_key_is_one_move(house) -> None:
    mirror, states, ha, mode = house
    await mirror.start()
    for v in (0.08, 0.07, 0.06):       # three VOL- reports in a burst
        states.set(volume=v)
    await asyncio.sleep(0.2)
    assert mode.volumes == [(14, "office")]


@pytest.mark.asyncio
async def test_mute_flips_the_rooms_music_and_the_tvs_mute_is_put_back(house) -> None:
    mirror, states, ha, mode = house
    await mirror.start()
    states.set(muted=True)
    await asyncio.sleep(0.2)
    assert mode.mutes == [(True, "office")]
    assert ("volume_mute", {"entity_id": LG, "is_volume_muted": False}) in ha.calls


@pytest.mark.asyncio
async def test_outside_music_mode_or_the_room_out_the_tv_keeps_its_keys(house) -> None:
    mirror, states, ha, mode = house
    await mirror.start()
    mode.active = False
    states.set(volume=0.12)
    await asyncio.sleep(0.2)
    mode.active, mode.inside = True, False
    states.set(volume=0.15)
    await asyncio.sleep(0.2)
    assert mode.volumes == [] and ha.calls == []
    # and the TV's new level is its normal now: music mode back on, no jump from the old one
    mode.inside = True
    states.set(volume=0.16)
    await asyncio.sleep(0.2)
    assert mode.volumes == [(22, "office")]
    assert ha.calls == [("volume_set", {"entity_id": LG, "volume_level": 0.15})]


@pytest.mark.asyncio
async def test_a_tv_switched_off_is_not_a_press(house) -> None:
    mirror, states, ha, mode = house
    await mirror.start()
    states.set(volume=0.0, state="off")
    await asyncio.sleep(0.2)
    assert mode.volumes == [] and ha.calls == []
