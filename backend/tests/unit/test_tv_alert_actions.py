"""A TV alert popup answered from the remote: the remedy under OK, Back dismissing.

The household's ask: "the front door has been left unlocked" on the TV was a
thing you could only read. OK on the remote now locks it — run by the server,
from the remedy it sent — and Back puts it away with the walls' semantics.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from homeframe.alerts.house import HouseContracts
from homeframe.alerts.remedy import kind_for, remedy_for, tv_actions
from homeframe.alerts.watcher import AlertWatcher, tv_chip
from homeframe.ha.service import ServiceCallError, ServiceCallResult
from homeframe.tv import alert_actions as module
from homeframe.tv.alert_actions import AlertActions
from homeframe.tv.pubsub import Hub, chip_key

# --- one remedy, on the server ----------------------------------------------


def test_the_remedy_is_the_walls_one_obvious_fix_by_domain() -> None:
    assert remedy_for("lock.front_door") == {
        "service": "lock.lock", "label": "Lock it", "verb": "Lock", "working": "Locking…"}
    assert remedy_for("cover.garage_door")["service"] == "cover.close_cover"
    assert remedy_for("cover.garage_door")["verb"] == "Close"
    assert remedy_for("switch.heater")["service"] == "switch.turn_off"
    assert remedy_for("light.porch")["service"] == "light.turn_off"
    assert remedy_for("fan.attic")["service"] == "fan.turn_off"
    # A door *sensor* has no service that closes a door; a smoke alarm is not
    # something a screen offers to silence; a screen's health has no fix here.
    assert remedy_for("binary_sensor.back_door") is None
    assert remedy_for("binary_sensor.hall_smoke") is None
    assert remedy_for("panel.kitchen") is None
    assert remedy_for("") is None and remedy_for(None) is None


def test_the_kind_names_what_the_alert_is_about_for_its_icon() -> None:
    assert kind_for("lock.front_door") == "lock"
    assert kind_for("cover.garage_door") == "garage"
    assert kind_for("cover.big_door", "garage") == "garage"
    assert kind_for("cover.blinds") == "cover"
    assert kind_for("binary_sensor.back_door", "door") == "door"
    assert kind_for("binary_sensor.office_window", "window") == "window"
    assert kind_for("binary_sensor.hall", "smoke") == "smoke"
    assert kind_for("binary_sensor.sink", "moisture") == "leak"
    assert kind_for("switch.heater") == "power"
    assert kind_for("sensor.thing") == "info"


def test_a_remedy_becomes_a_tv_button_that_waits_for_the_alert_to_clear() -> None:
    alert = {"entity_id": "lock.front_door", "remedy": remedy_for("lock.front_door")}
    assert tv_actions(alert) == [{
        "label": "Lock", "service": "lock.lock", "data": {"entity_id": "lock.front_door"},
        "resolves": True, "working": "Locking…",
    }]
    assert tv_actions({"entity_id": "binary_sensor.back_door", "remedy": None}) == []


# --- the watcher: the walls' payload and the TVs' chips ---------------------


class Engine:
    def __init__(self) -> None:
        self.live: list[dict] = []

    def wire(self, _rules, _states) -> list[dict]:
        return [dict(a) for a in self.live]


class States:
    def __init__(self, classes: dict[str, str] | None = None) -> None:
        self.classes = classes or {}

    def get_many(self, _ids) -> dict:
        return {}

    def get(self, entity_id):
        cls = self.classes.get(entity_id)
        return {"attributes": {"device_class": cls}} if cls else None


class Directives:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_all(self, directive) -> int:
        self.sent.append(directive)
        return 1


def rule_alert(rule_id: str, entity_id: str, name: str, text: str) -> dict:
    return {"rule_id": rule_id, "entity_id": entity_id, "text": text, "name": name,
            "severity": "warning", "seconds": 700}


def make_watcher(classes=None):
    engine = Engine()
    ctx = SimpleNamespace(
        alerts=SimpleNamespace(list=lambda: []), states=States(classes),
        alert_engine=engine, directives=Directives(),
    )
    return AlertWatcher(ctx), engine, ctx


def test_the_walls_receive_each_rule_alerts_remedy_and_kind_from_the_server() -> None:
    watcher, engine, _ctx = make_watcher({"binary_sensor.back_door": "door"})
    engine.live = [
        rule_alert("doors_unlocked", "lock.front_door", "Front door", "Front door is unlocked"),
        rule_alert("doors_open", "binary_sensor.back_door", "Back door", "Back door is open"),
    ]
    lock, sensor = watcher.current()
    assert lock["remedy"]["service"] == "lock.lock" and lock["kind"] == "lock"
    assert sensor["remedy"] is None and sensor["kind"] == "door"


async def test_a_rule_alert_reaches_the_tvs_with_its_remedy_and_clears_from_them(
    monkeypatch,
) -> None:
    sent: list[dict] = []

    async def broadcast(message, rooms=None):
        sent.append(message)
        return ["living"]

    monkeypatch.setattr("homeframe.tv.pubsub.hub.broadcast", broadcast)
    watcher, engine, _ctx = make_watcher()
    engine.live = [rule_alert("garage_open", "cover.garage_door", "Garage door",
                              "Garage door has been open for 10 minutes")]
    watcher.push()
    await asyncio.sleep(0.01)
    (shown,) = sent
    assert shown["action"] == "show_alert"
    data = shown["data"]
    assert data["key"] == "screens-garage_open-cover.garage_door"
    assert (data["kind"], data["title"], data["seconds"]) == ("garage", "Garage door", 0)
    assert data["actions"] == [{
        "label": "Close", "service": "cover.close_cover",
        "data": {"entity_id": "cover.garage_door"}, "resolves": True, "working": "Closing…",
    }]
    # What a TV that connects now is sent: the same chip.
    assert watcher.tv_chips() == [{"action": "show_alert", "data": data}]

    engine.live = []
    watcher.push()
    await asyncio.sleep(0.01)
    assert sent[-1]["action"] == "clear_alert"
    assert sent[-1]["data"] == {"key": "screens-garage_open-cover.garage_door"}
    assert watcher.tv_chips() == []


def test_a_rule_alert_without_a_remedy_is_a_chip_with_no_buttons() -> None:
    chip = tv_chip("screens-x-binary_sensor.hall_smoke",
                   rule_alert("x", "binary_sensor.hall_smoke", "Hall", "Smoke in the hall"))
    assert chip["actions"] == [] and chip["message"] == "Smoke in the hall"


# --- the hub remembers what each TV was offered -------------------------------


class Socket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, message) -> None:
        self.sent.append(message)


def command(action: str, data: dict) -> dict:
    return {"type": "command", "id": "x", "action": action, "data": data}


async def test_the_hub_keeps_each_tvs_chips_as_sent_until_cleared() -> None:
    hub = Hub()
    hub.sockets["living"] = Socket()
    await hub.send("living", command("show_alert", {"key": "k", "actions": [{"label": "Done"}]}))
    await hub.send("living", command("show_alert", {"kind": "timer", "title": "Tea"}))
    assert hub.chip("living", "k")["actions"] == [{"label": "Done"}]
    assert hub.chip("living", "timer-Tea") is not None, "no key: the TV's kind-title"
    assert hub.chip("bedroom", "k") is None, "only the TV it was sent to"
    await hub.send("living", command("clear_alert", {"key": "k"}))
    assert hub.chip("living", "k") is None
    # A TV that is not connected was not sent it, so holds nothing.
    await hub.send("bedroom", command("show_alert", {"key": "k"}))
    assert hub.chip("bedroom", "k") is None
    assert chip_key({}) == "info-"


# --- the remote's answers -----------------------------------------------------


class Services:
    def __init__(self, ok: bool = True, raises: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, dict, str]] = []
        self.ok = ok
        self.raises = raises

    async def call(self, domain, service, *, service_data=None, target=None, caller="unknown", **_):
        self.calls.append((domain, service, dict(service_data or {}), caller))
        if self.raises:
            raise self.raises
        return ServiceCallResult(ok=self.ok, error=None if self.ok else "Lock jammed")


@pytest.fixture
def tvhub(monkeypatch):
    hub = Hub()
    hub.sockets["living"] = Socket()
    hub.sockets["bedroom"] = Socket()
    events: list[tuple[str, str, str]] = []
    monkeypatch.setattr(module, "hub", hub)
    monkeypatch.setattr(module, "health", SimpleNamespace(
        log_event=lambda tv, kind, detail="": events.append((tv, kind, detail))))
    hub.events = events
    return hub


LIVING = {"id": "living", "room": "living_room"}
LOCK = {"label": "Lock", "service": "lock.lock", "data": {"entity_id": "lock.front_door"},
        "resolves": True}


async def offer(hub: Hub, tv_id: str, key: str, actions: list[dict]) -> None:
    await hub.send(tv_id, command("show_alert", {"key": key, "actions": actions}))


async def test_ok_on_the_tv_runs_the_remedy_through_the_server_and_leaves_the_chip_up(
    tvhub,
) -> None:
    services = Services()
    actions = AlertActions(SimpleNamespace(services=services))
    await offer(tvhub, "living", "screens-doors-lock.front_door", [LOCK])
    reply = await actions.action(
        LIVING,
        {
            "type": "alert_action",
            "key": "screens-doors-lock.front_door",
            "index": 0,
            "service": "lock.lock",
        },
    )
    assert services.calls == [("lock", "lock", {"entity_id": "lock.front_door"}, "tv:living")]
    assert reply == {
        "type": "alert_result",
        "key": "screens-doors-lock.front_door",
        "index": 0,
        "ok": True,
    }
    assert tvhub.sockets["living"].sent[-1]["type"] == "alert_result"
    # Up until the watcher sees the door locked and clears it.
    assert tvhub.chip("living", "screens-doors-lock.front_door") is not None


async def test_a_reminder_button_means_this_tvs_room_and_the_chip_is_done(tvhub) -> None:
    services = Services()
    actions = AlertActions(SimpleNamespace(services=services))
    done = {
        "label": "Done",
        "service": "script.reminder_act_done",
        "data": {"room": "tv", "id": "r1"},
    }
    await offer(tvhub, "living", "reminder-r1", [done])
    reply = await actions.action(LIVING, {"type": "alert_action", "key": "reminder-r1", "index": 0})
    assert reply["ok"] is True
    assert services.calls == [
        ("script", "reminder_act_done", {"room": "living_room", "id": "r1"}, "tv:living")
    ]
    assert tvhub.chip("living", "reminder-r1") is None


async def test_a_tv_can_only_run_what_it_was_offered(tvhub) -> None:
    services = Services()
    actions = AlertActions(SimpleNamespace(services=services))
    await offer(tvhub, "bedroom", "screens-doors-lock.front_door", [LOCK])
    # Never sent to this TV; no such button; a different service than offered.
    for msg in (
        {"key": "screens-doors-lock.front_door", "index": 0},
        {"key": "nothing", "index": 0},
    ):
        assert (await actions.action(LIVING, {"type": "alert_action", **msg}))["ok"] is False
    await offer(tvhub, "living", "k", [LOCK])
    for msg in ({"key": "k", "index": 1}, {"key": "k", "index": "0"}, {"key": "k", "index": True},
                {"key": "k", "index": 0, "service": "lock.unlock"}):
        assert (await actions.action(LIVING, {"type": "alert_action", **msg}))["ok"] is False
    assert services.calls == []


async def test_a_refused_or_failed_call_is_said_back_to_the_tv(tvhub) -> None:
    await offer(tvhub, "living", "k", [LOCK])
    failed = await AlertActions(SimpleNamespace(services=Services(ok=False))).action(
        LIVING, {"type": "alert_action", "key": "k", "index": 0})
    assert failed == {
        "type": "alert_result",
        "key": "k",
        "index": 0,
        "ok": False,
        "error": "Lock jammed",
    }
    limited = await AlertActions(SimpleNamespace(services=Services(
        raises=ServiceCallError("Too many service calls; slow down")))).action(
        LIVING, {"type": "alert_action", "key": "k", "index": 0})
    assert limited["ok"] is False and "slow down" in limited["error"]
    nothing = await AlertActions(SimpleNamespace()).action(
        LIVING, {"type": "alert_action", "key": "k", "index": 0}
    )
    assert nothing["ok"] is False


async def test_back_on_a_house_alert_dismisses_it_everywhere_as_the_walls_do(tvhub) -> None:
    pushes: list[int] = []
    # A house that raises its alerts with its own script has it called with clear
    # (the `alert_dismissed` hook): off the phones and every TV too.
    ctx = SimpleNamespace(alert_watcher=SimpleNamespace(push=lambda: pushes.append(1)),
                          services=Services(),
                          ha_hooks=SimpleNamespace(script=lambda hook: "script.house_alert"))
    house = HouseContracts(ctx)
    house.tv_send = None
    ctx.house = house
    house.on_house_alert({"data": {"key": "washer", "title": "Washer is done"}})
    actions = AlertActions(ctx)
    assert await actions.dismiss(LIVING, {"type": "alert_dismiss", "key": "washer"}) == "house"
    assert "washer" not in house.alerts, "off the walls"
    assert ctx.services.calls == [
        ("script", "house_alert", {"key": "washer", "clear": True}, "tv:living")
    ]


async def test_a_house_alerts_own_button_on_the_tv_runs_as_the_walls_tap_does(tvhub) -> None:
    pushes: list[int] = []
    ctx = SimpleNamespace(alert_watcher=SimpleNamespace(push=lambda: pushes.append(1)),
                          services=Services())
    house = HouseContracts(ctx)
    sent: list[tuple[dict, list | None]] = []

    async def tv_send(message, rooms):
        sent.append((message, rooms))

    house.tv_send = tv_send
    ctx.house = house
    house.on_house_alert({"data": {"key": "car", "title": "Cold morning",
                                   "action_label": "Warm up", "action_script": "script.warm_up",
                                   "action_data": {"minutes": 5}}})
    await offer(tvhub, "living", "car", house.tv_actions_for("car", []))
    actions = AlertActions(ctx)
    reply = await actions.action(LIVING, {"type": "alert_action", "key": "car", "index": 0,
                                          "service": "script.warm_up"})
    assert reply["ok"] is True
    assert ctx.services.calls == [
        ("script", "turn_on", {"entity_id": "script.warm_up", "variables": {"minutes": 5}},
         "tv:living")
    ]
    assert "car" not in house.alerts, "cleared everywhere"
    await asyncio.sleep(0)
    assert ({"action": "clear_alert", "data": {"key": "car"}}, None) in sent
    # Gone: a second press is the same press, not a second run.
    await offer(tvhub, "living", "car", [
        {"label": "Warm up", "service": "script.warm_up", "house_action": True}])
    again = await actions.action(LIVING, {"type": "alert_action", "key": "car", "index": 0})
    assert again["ok"] is True and len(ctx.services.calls) == 1


async def test_back_on_a_rule_alert_puts_it_away_on_that_tv_only(tvhub) -> None:
    watcher, engine, wctx = make_watcher()
    wctx.services = Services()
    watcher._tv_chips = {"screens-doors-lock.front_door": {"key": "screens-doors-lock.front_door"}}
    ctx = SimpleNamespace(alert_watcher=watcher, house=SimpleNamespace(alerts={}),
                          services=wctx.services)
    actions = AlertActions(ctx)
    assert await actions.dismiss(LIVING, {"key": "screens-doors-lock.front_door"}) == "rule"
    assert wctx.services.calls == [], "the door is still unlocked: nothing is cleared"
    assert watcher.tv_chips(), "the other screens keep saying so"
    # A chip only the TV knows (a volume pop-up, "Continue …?") is the TV's own.
    assert await actions.dismiss(LIVING, {"key": "resume"}) == "local"
    assert ("living", "alert_dismissed", "resume (local)") in tvhub.events


def test_a_tv_that_says_hello_is_resent_the_rule_chips_without_a_pop_up() -> None:
    watcher = SimpleNamespace(tv_chips=lambda: [{"action": "show_alert", "data": {"key": "k"}}])
    chips = AlertActions(SimpleNamespace(alert_watcher=watcher)).chips_for(LIVING)
    assert chips == [{"action": "show_alert", "data": {"key": "k", "resend": True}}]
    assert AlertActions(SimpleNamespace()).chips_for(LIVING) == []


async def test_a_message_from_the_socket_is_answered_in_a_task(tvhub) -> None:
    services = Services()
    actions = AlertActions(SimpleNamespace(services=services))
    await offer(tvhub, "living", "k", [LOCK])
    actions.handle(LIVING, {"type": "alert_action", "key": "k", "index": 0})
    for _ in range(5):
        await asyncio.sleep(0)
    assert services.calls and tvhub.sockets["living"].sent[-1]["ok"] is True


# --- the doorbell's quick replies from the remote (#261) ------------------------


class Bell:
    def __init__(self, error: Exception | None = None) -> None:
        self.asked: list[tuple] = []
        self.error = error

    async def tv_reply(self, tv_id, name, key, index):
        self.asked.append((tv_id, name, key, index))
        if self.error:
            raise self.error
        return {"text": "No thanks", "by": name, "count": 1}


async def test_a_tv_says_only_a_reply_its_doorbell_chip_was_sent_with(tvhub) -> None:
    from homeframe.intercom.calls import IntercomError

    bell = Bell()
    actions = AlertActions(SimpleNamespace(_doorbell_moment=bell))
    tv = {**LIVING, "name": "Living room TV"}
    await tvhub.send("living", command("show_alert", {
        "key": "doorbell-front", "kind": "doorbell", "replies": ["Be right there", "No thanks"]}))
    await tvhub.send("living", command("show_alert", {"key": "doorbell-back", "kind": "doorbell"}))
    said = await actions.door_reply(tv, {"type": "door_reply", "key": "doorbell-front", "index": 1})
    assert said == {"type": "door_reply_result", "key": "doorbell-front", "index": 1, "ok": True}
    assert bell.asked == [("living", "Living room TV", "doorbell-front", 1)]
    assert tvhub.sockets["living"].sent[-1]["type"] == "door_reply_result"
    # Not one of that chip's replies, a chip with none, a chip another TV has: refused here.
    for who, key, index in ((tv, "doorbell-front", 2), (tv, "doorbell-front", True),
                            (tv, "doorbell-back", 0), ({"id": "bedroom"}, "doorbell-front", 0)):
        refused = await actions.door_reply(who, {"type": "door_reply", "key": key, "index": index})
        assert (refused["ok"], refused["code"]) == (False, "bad_reply")
    assert len(bell.asked) == 1
    # The house's limit comes back with its code, for the TV to say in its own words.
    bell.error = IntercomError(429, "Give the last one a moment", "too_soon")
    soon = await actions.door_reply(tv, {"type": "door_reply", "key": "doorbell-front", "index": 0})
    assert (soon["ok"], soon["code"], soon["error"]) == (
        False, "too_soon", "Give the last one a moment")
    assert tvhub.chip("living", "doorbell-front") is not None, "the chip stays up"
