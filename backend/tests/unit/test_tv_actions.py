"""A TV's buttons, music card and sleep timer, done by the server (tv/actions.py),
and the house's optional scripts for them (ha/hooks.py).

The release bar: a house with a stock Home Assistant and nothing else gets
every one of these that its own entities allow; a house with its own scripts
keeps them.
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from homeframe.ha.hooks import HaHooks, HaHookStore, legacy_renames
from homeframe.ha.service import ServiceCallResult
from homeframe.storage.json_store import JsonStore
from homeframe.tv import actions as module
from homeframe.tv import activity
from homeframe.tv.actions import ActionError, TvActions, allowed_buttons, room_timer
from homeframe.tv.pubsub import Hub

# --- the hooks ------------------------------------------------------------------


def _hooks(tmp_path) -> HaHookStore:
    return HaHookStore(JsonStore(tmp_path).collection("config", current_version=1))


def test_a_new_install_has_no_hooks(tmp_path) -> None:
    store = _hooks(tmp_path)
    assert store.get().scripts == {}
    assert store.script("tv_action") == ""


def test_a_hook_must_be_a_script_and_a_known_hook() -> None:
    with pytest.raises(ValueError):
        HaHooks(scripts={"tv_action": "light.kitchen"})
    with pytest.raises(ValueError):
        HaHooks(scripts={"not_a_hook": "script.x"})
    assert HaHooks(scripts={"tv_action": "  ", "tv_sleep": "script.nap"}).scripts == {
        "tv_sleep": "script.nap"
    }


def test_the_old_script_names_are_adopted_once_where_the_house_has_them(tmp_path) -> None:
    store = _hooks(tmp_path)
    has = {"script.homeframe_action", "script.house_alert", "script.goodnight"}
    assert store.adopt_legacy(has) is True
    assert store.get().scripts == {
        "tv_action": "script.homeframe_action",
        "alert_dismissed": "script.house_alert",
    }
    # Once: an admin who clears a hook keeps it cleared.
    store.save(HaHooks())
    assert store.adopt_legacy(has) is False
    assert store.get().scripts == {}


def test_a_house_without_the_old_scripts_starts_with_none(tmp_path) -> None:
    store = _hooks(tmp_path)
    assert store.adopt_legacy({"script.goodnight"}) is True
    assert store.get().scripts == {}


def test_a_tvs_rename_of_an_old_script_is_adopted(tmp_path) -> None:
    renames = legacy_renames(
        [
            {
                "entities": {
                    "scripts": {"homeframe_action": "script.tv_do", "homeframe_plex": "plex_do"}
                }
            },
            {"entities": {}},
        ]
    )
    assert renames == {"homeframe_action": "script.tv_do", "homeframe_plex": "script.plex_do"}
    store = _hooks(tmp_path)
    store.adopt_legacy({"script.tv_do"}, renames)
    assert store.get().scripts == {"tv_action": "script.tv_do"}


# --- the actions ----------------------------------------------------------------


class Services:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, dict | None, str]] = []

    async def call(self, domain, service, *, service_data=None, target=None, caller="?"):
        self.calls.append((domain, service, service_data or {}, target, caller))
        return ServiceCallResult(ok=True)


class Socket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, message):
        self.sent.append(message)


class States:
    def __init__(self, held: dict[str, dict]) -> None:
        self.held = held

    def get(self, entity_id):
        return self.held.get(entity_id)


CONFIG = {
    "quick_actions": [
        {"action": "lights_toggle"},
        {"action": "timer_10"},
        {"action": "dogs_fed"},
        {"action": "bedtime"},
        {"action": "lock_up"},
        {"action": "scene:movie"},
        {"action": "script:wind_down"},
        {"action": "dogs_walked"},
        {"action": "music_pause_all"},
    ],
    "room_lights": ["light.den_lamp", "light.den_ceiling"],
    "music_player": "media_player.den",
    "music_players": ["media_player.den", "media_player.kitchen"],
    "entities": {
        "timers": ["timer.kitchen", "timer.den"],
        "pets_fed": "input_datetime.fed",
        "pets_fed_by": "input_text.fed_by",
        "front_lock": "lock.porch",
        "bedtime": {"timer": "timer.goodnight", "room": "input_text.goodnight_room"},
    },
}
TV = {
    "id": "den-tv",
    "room": "den",
    "name": "Den TV",
    "config": json.dumps(CONFIG),
    "last_ip": "192.0.2.20",
    "adb_port": 5555,
}


@pytest.fixture
def tvhub(monkeypatch):
    hub = Hub()
    hub.sockets["den-tv"] = Socket()
    events: list[tuple[str, str, str]] = []
    monkeypatch.setattr(module, "hub", hub)
    monkeypatch.setattr(
        module,
        "health",
        SimpleNamespace(log_event=lambda tv, kind, detail="": events.append((tv, kind, detail))),
    )
    # No Home Assistant registry in a unit test: the TV's own config is all there is.
    monkeypatch.setattr(module.defaults, "_registry", None)
    hub.events = events
    return hub


def make(hooks: dict[str, str] | None = None, states: dict[str, dict] | None = None):
    services = Services()
    store = SimpleNamespace(script=lambda hook: (hooks or {}).get(hook, ""))
    ctx = SimpleNamespace(services=services, ha_hooks=store, states=States(states or {}))
    return TvActions(ctx), services


def test_a_tv_may_press_only_its_own_buttons() -> None:
    allowed = allowed_buttons(CONFIG)
    assert {"lights_toggle", "bedtime", "bedtime_cancel", "tv_off", "scene:movie"} <= allowed
    assert "garage_close" not in allowed
    assert "lights_off_cancel" not in allowed, "only the cancel of a button it has"


def test_the_room_timer_is_the_one_the_tv_shows() -> None:
    assert room_timer(["timer.kitchen", "timer.den"], "den") == "timer.den"
    # No timer named for the room: the one the TV picked, else none to guess.
    assert room_timer(["timer.kitchen", "timer.den"], "garage") is None
    assert room_timer(["timer.kitchen", "timer.den"], "garage", "timer.kitchen") == "timer.kitchen"
    assert room_timer(["timer.only"], "garage") == "timer.only"
    assert room_timer([], "den") is None


async def test_the_built_in_buttons_use_the_tvs_own_entities(tvhub) -> None:
    actions, services = make(states={"light.den_lamp": {"state": "on"}})
    for button in (
        "lights_toggle",
        "timer_10",
        "dogs_fed",
        "lock_up",
        "scene:movie",
        "script:wind_down",
        "music_pause_all",
    ):
        await actions.run(TV, "button", {"action": button})
    calls = [(d, s, t["entity_id"] if t else None) for d, s, _data, t, _c in services.calls]
    assert calls == [
        ("light", "turn_off", ["light.den_lamp", "light.den_ceiling"]),
        ("timer", "start", "timer.den"),
        ("input_datetime", "set_datetime", "input_datetime.fed"),
        ("input_text", "set_value", "input_text.fed_by"),
        ("lock", "lock", "lock.porch"),
        ("scene", "turn_on", "scene.movie"),
        ("script", "turn_on", "script.wind_down"),
        ("media_player", "media_pause", ["media_player.den", "media_player.kitchen"]),
    ]
    assert services.calls[1][2] == {"duration": "00:10:00"}
    assert services.calls[3][2] == {"value": "TV (den)"}
    assert {c[4] for c in services.calls} == {"tv:den-tv"}


async def test_goodnight_counts_down_or_finishes_now(tvhub) -> None:
    actions, services = make()
    await actions.run(TV, "button", {"action": "bedtime"})
    assert [(d, s) for d, s, *_ in services.calls] == [
        ("input_text", "set_value"),
        ("timer", "start"),
    ]
    now_tv = {**TV, "config": json.dumps({**CONFIG, "goodnight_now": True})}
    actions, services = make()
    await actions.run(now_tv, "button", {"action": "bedtime"})
    assert [(d, s) for d, s, *_ in services.calls][-1] == ("timer", "finish"), (
        "the house's automation on timer.finished runs at once"
    )


async def test_a_button_the_tv_was_not_given_or_without_its_entity_is_refused(tvhub) -> None:
    actions, services = make()
    with pytest.raises(ActionError):
        await actions.run(TV, "button", {"action": "garage_close"})
    with pytest.raises(ActionError, match="script"):
        await actions.run(TV, "button", {"action": "dogs_walked"})
    assert services.calls == []


async def test_with_the_houses_script_every_button_goes_to_it(tvhub) -> None:
    actions, services = make({"tv_action": "script.homeframe_action"})
    await actions.run(TV, "button", {"action": "dogs_walked"})
    await actions.run(TV, "button", {"action": "lights_toggle"})
    assert [(d, s, data) for d, s, data, *_ in services.calls] == [
        ("script", "homeframe_action", {"room": "den", "action": "dogs_walked"}),
        ("script", "homeframe_action", {"room": "den", "action": "lights_toggle"}),
    ]


async def _no_wait(_seconds):
    return None


async def test_music_groups_and_moves_only_the_tvs_speakers(tvhub, monkeypatch) -> None:
    actions, services = make(
        states={
            "media_player.kitchen": {
                "state": "playing",
                "attributes": {"group_members": ["media_player.kitchen"]},
            }
        }
    )
    await actions.run(
        TV,
        "music_group",
        {"action": "join", "leader": "media_player.kitchen", "speaker": "media_player.den"},
    )
    assert services.calls[-1][:4] == (
        "media_player",
        "join",
        {"group_members": ["media_player.den"]},
        {"entity_id": "media_player.kitchen"},
    )
    with pytest.raises(ActionError):
        await actions.run(
            TV,
            "music_group",
            {"action": "join", "leader": "media_player.garage", "speaker": "media_player.den"},
        )
    monkeypatch.setattr(module.asyncio, "sleep", _no_wait)
    await actions.run(
        TV, "music_here", {"source": "media_player.kitchen", "target": "media_player.den"}
    )
    assert [c[:2] for c in services.calls[-3:]] == [
        ("music_assistant", "transfer_queue"),
        ("media_player", "media_stop"),
        ("media_player", "unjoin"),
    ]
    assert services.calls[-3][2] == {
        "entity_id": "media_player.den",
        "source_player": "media_player.kitchen",
        "auto_play": True,
    }
    assert services.calls[-2][3] == {"entity_id": "media_player.kitchen"}, "the old speaker stops"


async def test_listen_and_plex_need_the_houses_script(tvhub) -> None:
    actions, services = make()
    for action in ("listen", "plex_search", "plex_action"):
        with pytest.raises(ActionError, match="script"):
            await actions.run(TV, action, {})
    actions, services = make({"tv_listen": "script.ask", "tv_plex_search": "script.find"})
    await actions.run(TV, "listen", {})
    await actions.run(TV, "plex_search", {"query": "dune", "id": "abc"})
    assert [(s, data) for _d, s, data, *_ in services.calls] == [
        ("ask", {"room": "den"}),
        ("find", {"query": "dune", "id": "abc"}),
    ]


async def test_the_sleep_timer_is_kept_here_and_turns_the_tv_off(
    tvhub, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(module.db, "path", lambda *parts: str(tmp_path.joinpath(*parts)))
    monkeypatch.setattr(module.db, "q", lambda *_a: [TV])
    actions, services = make()
    offs: list[str] = []

    async def tv_off(tv):
        offs.append(tv["id"])

    monkeypatch.setattr(actions, "tv_off", tv_off)
    await actions.run(TV, "sleep", {"minutes": 30})
    ends = actions.sleep_ends("den-tv")
    assert 29 * 60 < ends - time.time() <= 30 * 60
    assert tvhub.sockets["den-tv"].sent[-1]["type"] == "sleep_timer"
    assert json.loads((tmp_path / "sleep-timers.json").read_text())["den-tv"] == ends
    # Run it out.
    actions._sleep["den-tv"] = time.time()
    actions._sleep_tasks.pop("den-tv").cancel()
    actions._start_sleep("den-tv", owned_by_house=False)
    await asyncio.sleep(0.05)
    assert offs == ["den-tv"]
    assert actions.sleep_ends("den-tv") == 0
    assert tvhub.sockets["den-tv"].sent[-1] == {
        "type": "sleep_timer",
        "ends_at": 0,
        "sent": tvhub.sockets["den-tv"].sent[-1]["sent"],
    }
    assert services.calls == []


async def test_with_the_houses_sleep_script_the_house_turns_it_off(
    tvhub, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(module.db, "path", lambda *parts: str(tmp_path.joinpath(*parts)))
    actions, services = make({"tv_sleep": "script.homeframe_sleep"})
    await actions.run(TV, "sleep", {"minutes": 20})
    assert services.calls[-1][:3] == ("script", "homeframe_sleep", {"room": "den", "minutes": "20"})
    assert actions.sleep_ends("den-tv") > 0, "the countdown on the TV still comes from here"
    await actions.run(TV, "sleep", {"minutes": 0})
    assert actions.sleep_ends("den-tv") == 0
    await actions.stop()


async def test_the_tv_hears_how_its_action_went(tvhub) -> None:
    actions, _services = make()
    reply = await actions._answer(
        TV,
        {"type": "tv_action", "id": "a1", "action": "button", "data": {"action": "garage_close"}},
    )
    assert (reply["id"], reply["ok"]) == ("a1", False)
    assert tvhub.sockets["den-tv"].sent[-1]["type"] == "action_result"
    assert tvhub.events[-1][1] == "action"


# --- what each TV is doing --------------------------------------------------------


class Ha:
    is_connected = True

    def __init__(self) -> None:
        self.fired: list[dict] = []

    async def send_command(self, command, **payload):
        self.fired.append(payload)


async def test_a_tvs_activity_goes_to_home_assistant_and_the_other_tvs(monkeypatch) -> None:
    hub = Hub()
    hub.sockets["den-tv"] = Socket()
    hub.sockets["office"] = Socket()
    monkeypatch.setattr(activity, "hub", hub)
    monkeypatch.setattr(activity, "latest", {})
    ha = Ha()
    activity.bind(SimpleNamespace(ha=ha, api_tokens=SimpleNamespace(server_id=lambda: "srv1")))
    report = {
        "state": "playing",
        "app": "com.plexapp.android",
        "app_name": "Plex",
        "title": "Severance",
        "awake": True,
        "bogus": "x",
    }
    payload = activity.note(TV, report)
    await asyncio.sleep(0.01)
    assert payload["state"] == "playing" and "bogus" not in payload
    assert ha.fired == [
        {"event_type": "homeframe_tv_activity", "event_data": {**payload, "server": "srv1"}}
    ]
    assert hub.sockets["office"].sent[-1]["type"] == "tv_activity"
    assert hub.sockets["office"].sent[-1]["title"] == "Severance"
    assert hub.sockets["den-tv"].sent == [], "not back to itself"
    # The same again is not news.
    assert activity.note(TV, report) is None
    assert activity.for_tv("den-tv")["title"] == "Severance"
    assert activity.clean({"state": "dancing"})["state"] == "idle"
    activity.bind(None)
