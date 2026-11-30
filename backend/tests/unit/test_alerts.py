"""The alert engine.

The delay is the whole reason this exists on the server, so most of these are
about time: that it means *continuously*, that clearing forgets, and that a
rule which stops watching something does not keep its stopwatch running.

The other half is noise. An alert area that is always full is an alert area
people stop reading, and every rule here is one line closer to that.
"""

from __future__ import annotations

import pytest

from homeframe.alerts.engine import AlertEngine
from homeframe.models.alert import AlertRule, default_rules


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def engine() -> tuple[AlertEngine, Clock]:
    clock = Clock()
    return AlertEngine(monotonic=clock), clock


def state(value: str, *, name: str = "Front Door", device_class: str | None = None) -> dict:
    attributes: dict = {"friendly_name": name}
    if device_class:
        attributes["device_class"] = device_class
    return {"state": value, "attributes": attributes}


LOCK = AlertRule(id="unlocked", name="Unlocked", domain="lock",
                 states=["unlocked"], delay_seconds=300, text="{name} is unlocked")


# --- the delay --------------------------------------------------------------


def test_nothing_is_said_before_the_delay_has_passed() -> None:
    # "The garage is open" is not news. Without this the panel spends its life
    # announcing that somebody is walking through a door.
    alerts, clock = engine()
    states = {"lock.front": state("unlocked")}

    assert alerts.evaluate([LOCK], states) == []
    clock.advance(299)
    assert alerts.evaluate([LOCK], states) == []
    clock.advance(2)
    assert len(alerts.evaluate([LOCK], states)) == 1


def test_the_delay_means_continuously_not_cumulatively() -> None:
    # A door opened and closed five times for a minute each is not a door left
    # open for five minutes, and saying so would be a lie a person can check.
    alerts, clock = engine()
    for _ in range(5):
        alerts.evaluate([LOCK], {"lock.front": state("unlocked")})
        clock.advance(60)
        alerts.evaluate([LOCK], {"lock.front": state("locked")})

    clock.advance(60)
    assert alerts.evaluate([LOCK], {"lock.front": state("unlocked")}) == []


def test_an_alert_counting_down_says_when_it_is_due() -> None:
    # An e-ink display asleep cannot be told when one goes live; it asks when
    # to look. "Front door unlocked for 10 minutes" is a rule like any other.
    front = AlertRule(id="front_unlocked", name="Front door unlocked", severity="critical",
                      entity_ids=["lock.front"], states=["unlocked"], delay_seconds=600,
                      text="{name} has been unlocked 10 min")
    alerts, clock = engine()
    states = {"lock.front": state("unlocked")}
    alerts.evaluate([front, LOCK], states)
    clock.advance(100.5)
    alerts.evaluate([front, LOCK], states)
    assert [(rule.id, entity, left) for rule, entity, left in alerts.upcoming([front, LOCK])] == [
        ("unlocked", "lock.front", 200), ("front_unlocked", "lock.front", 500)]
    clock.advance(500)
    alerts.evaluate([front, LOCK], states)
    assert alerts.upcoming([front, LOCK]) == []
    # A disabled rule is not due.
    alerts.forget()
    alerts.evaluate([front], states)
    assert alerts.upcoming([front.model_copy(update={"enabled": False})]) == []


def test_a_zero_delay_fires_at_once() -> None:
    # Right for a smoke alarm, and the reason delay is per-rule.
    smoke = AlertRule(id="smoke", name="Smoke", domain="binary_sensor",
                      device_classes=["smoke"], states=["on"], delay_seconds=0)
    alerts, _clock = engine()
    live = alerts.evaluate([smoke], {"binary_sensor.hall": state("on", device_class="smoke")})
    assert len(live) == 1


def test_it_reports_how_long_not_how_long_past_the_delay() -> None:
    # The panel says "open for 20 minutes". Subtracting the delay would make it
    # say ten, and the number would disagree with Home Assistant's own history.
    alerts, clock = engine()
    states = {"lock.front": state("unlocked")}
    alerts.evaluate([LOCK], states)
    clock.advance(1200)

    wire = alerts.wire([LOCK], states)
    assert wire[0]["seconds"] == pytest.approx(1200, abs=2)


def test_the_wire_carries_the_friendly_name_beside_the_sentence() -> None:
    # The sentence is editable data (`AlertRule.text`), so a panel that needs
    # the subject — "which room is dark?" — must be handed it rather than made
    # to parse it back out of prose somebody is allowed to rewrite.
    alerts, clock = engine()
    states = {"lock.front": state("unlocked", name="Front Door")}
    alerts.evaluate([LOCK], states)
    clock.advance(400)

    wire = alerts.wire([LOCK], states)
    assert wire[0]["text"] == "Front Door is unlocked"
    assert wire[0]["name"] == "Front Door"


def test_the_name_falls_back_to_the_entity_id() -> None:
    # Mirrors the engine's own `friendly_name or entity_id`: a state with no
    # friendly name still names its subject, and never blank.
    alerts, clock = engine()
    states = {"lock.front": {"state": "unlocked", "attributes": {}}}
    alerts.evaluate([LOCK], states)
    clock.advance(400)

    wire = alerts.wire([LOCK], states)
    assert wire[0]["name"] == "lock.front"


def test_a_panel_pseudo_entity_carries_the_panels_registered_name() -> None:
    """`panel.<id>` is synthesised by the panel watcher with the panel's own
    name as `friendly_name`, so the wire's `name` is the room the operator
    typed — which is what a chip saying "Kitchen panel offline" is composed
    from."""
    rule = AlertRule(id="panel_offline", name="Panel offline", domain="panel",
                     states=["offline"], delay_seconds=600,
                     text="{name} has stopped reporting", severity="warning")
    alerts, clock = engine()
    states = {"panel.kitchen": {"state": "offline",
                                "attributes": {"friendly_name": "Kitchen"}}}
    alerts.evaluate([rule], states)
    clock.advance(700)

    wire = alerts.wire([rule], states)
    assert wire[0]["entity_id"] == "panel.kitchen"
    assert wire[0]["name"] == "Kitchen"
    assert wire[0]["text"] == "Kitchen has stopped reporting"


# --- forgetting -------------------------------------------------------------


def test_clearing_forgets_so_the_next_one_waits_again() -> None:
    alerts, clock = engine()
    alerts.evaluate([LOCK], {"lock.front": state("unlocked")})
    clock.advance(400)
    assert alerts.evaluate([LOCK], {"lock.front": state("unlocked")})

    alerts.evaluate([LOCK], {"lock.front": state("locked")})
    assert alerts.evaluate([LOCK], {"lock.front": state("unlocked")}) == []


def test_a_disabled_rule_does_not_keep_its_stopwatch_running() -> None:
    # Otherwise re-enabling it fires instantly on a start time from an hour
    # ago, which reads as the alert having been suppressed rather than off.
    alerts, clock = engine()
    alerts.evaluate([LOCK], {"lock.front": state("unlocked")})

    off = LOCK.model_copy(update={"enabled": False})
    clock.advance(600)
    assert alerts.evaluate([off], {"lock.front": state("unlocked")}) == []

    assert alerts.evaluate([LOCK], {"lock.front": state("unlocked")}) == []


def test_an_entity_that_vanishes_does_not_keep_its_timer() -> None:
    alerts, clock = engine()
    alerts.evaluate([LOCK], {"lock.front": state("unlocked")})
    clock.advance(600)
    alerts.evaluate([LOCK], {})

    assert alerts.evaluate([LOCK], {"lock.front": state("unlocked")}) == []


# --- what it refuses to say -------------------------------------------------


def test_an_unavailable_sensor_is_not_an_open_door() -> None:
    # A door sensor whose battery died reports `unavailable`. Treating that as
    # open puts a permanent line on the wall for a sensor nobody can see.
    alerts, clock = engine()
    for dead in ("unavailable", "unknown"):
        clock.advance(600)
        assert alerts.evaluate([LOCK], {"lock.front": state(dead)}) == []


def test_a_rule_can_finally_be_written_for_a_sensor_that_went_dark() -> None:
    """The other half of "by accident", which was missing entirely.

    Long unavailability could never reach a panel from this side: dead states
    were skipped before rule matching, so no rule could be written for them at
    all. That made "a door sensor whose battery died" the one thing the alert
    system was structurally incapable of saying — and it is exactly the shape
    this component is best at, because "unavailable for ten minutes" is a state
    plus a duration and the duration is what makes it worth saying.

    A rule now gets a dead state if it names one, and only then.
    """
    dead_lock = AlertRule(
        id="lock_gone", name="Lock not answering", domain="lock",
        states=["unavailable"], delay_seconds=600,
        text="{name} has stopped answering",
    )
    alerts, clock = engine()

    # Not immediately — a reloading integration is not a broken lock.
    assert alerts.evaluate([dead_lock], {"lock.front": state("unavailable")}) == []
    clock.advance(601)
    live = alerts.evaluate([dead_lock], {"lock.front": state("unavailable")})
    assert [alert.text for alert in live] == ["Front Door has stopped answering"]


def test_a_rule_that_names_no_dead_state_still_never_sees_one() -> None:
    # The protection every existing rule relies on, unchanged: none of them
    # names a dead state, so none of them changes behaviour.
    alerts, clock = engine()
    clock.advance(600)
    assert alerts.evaluate([LOCK], {"lock.front": state("unavailable")}) == []


def test_an_excluded_entity_is_left_alone() -> None:
    # This house's door and window sensors are mostly a *car*. A default set
    # that matched every `door` would have the resting screen permanently
    # announcing that a car door is open, which teaches people to ignore it.
    rule = AlertRule(id="doors", name="Doors", domain="binary_sensor",
                     device_classes=["door"], states=["on"], exclude=["car"])
    alerts, _clock = engine()
    live = alerts.evaluate([rule], {
        "binary_sensor.car_front_driver_door": state("on", device_class="door"),
        "binary_sensor.back_door": state("on", name="Back Door", device_class="door"),
    })
    assert [alert.entity_id for alert in live] == ["binary_sensor.back_door"]


def test_a_rule_with_no_alerting_state_is_refused_at_the_boundary() -> None:
    # It would match nothing and sit in the admin looking configured.
    with pytest.raises(ValueError, match="at least one state"):
        AlertRule(id="x", name="X", domain="lock", states=[])


# --- matching ---------------------------------------------------------------


def test_a_kind_match_picks_up_an_entity_added_later() -> None:
    # A rule that named six ids would go stale the day a seventh arrives, and
    # silently — nothing is on screen to be missing.
    rule = AlertRule(id="locks", name="Locks", domain="lock", states=["unlocked"])
    alerts, _clock = engine()
    live = alerts.evaluate([rule], {
        "lock.front": state("unlocked"),
        "lock.newly_installed": state("unlocked", name="Side Door"),
    })
    assert len(live) == 2


def test_an_explicit_entity_is_watched_whatever_its_kind() -> None:
    rule = AlertRule(id="one", name="One", entity_ids=["sensor.odd"], states=["bad"])
    alerts, _clock = engine()
    assert len(alerts.evaluate([rule], {"sensor.odd": state("bad")})) == 1


def test_a_device_class_narrows_a_domain() -> None:
    rule = AlertRule(id="garage", name="Garage", domain="cover",
                     device_classes=["garage"], states=["open"])
    alerts, _clock = engine()
    live = alerts.evaluate([rule], {
        "cover.garage": state("open", name="Garage", device_class="garage"),
        "cover.blind": state("open", name="Blind", device_class="shade"),
    })
    assert [alert.entity_id for alert in live] == ["cover.garage"]


def test_the_name_is_the_friendly_one() -> None:
    alerts, clock = engine()
    alerts.evaluate([LOCK], {"lock.front": state("unlocked", name="Front Door")})
    clock.advance(400)
    assert alerts.evaluate([LOCK], {"lock.front": state("unlocked", name="Front Door")})[0].text \
        == "Front Door is unlocked"


# --- ordering ---------------------------------------------------------------


def test_the_worst_thing_is_first() -> None:
    # A wall shows two lines before it runs out of room. Sorting by severity is
    # what decides whether the two are the smoke alarm or two open blinds.
    smoke = AlertRule(id="smoke", name="Smoke", severity="critical",
                      domain="binary_sensor", device_classes=["smoke"], states=["on"])
    alerts, clock = engine()
    alerts.evaluate([LOCK, smoke], {"lock.front": state("unlocked")})
    clock.advance(400)

    live = alerts.evaluate([LOCK, smoke], {
        "lock.front": state("unlocked"),
        "binary_sensor.hall": state("on", name="Hall Smoke", device_class="smoke"),
    })
    assert live[0].severity == "critical"


def test_the_oldest_of_equal_severity_comes_first() -> None:
    alerts, clock = engine()
    rule = AlertRule(id="locks", name="Locks", domain="lock", states=["unlocked"],
                     delay_seconds=0)
    alerts.evaluate([rule], {"lock.a": state("unlocked", name="A")})
    clock.advance(100)
    live = alerts.evaluate([rule], {
        "lock.a": state("unlocked", name="A"),
        "lock.b": state("unlocked", name="B"),
    })
    assert [alert.entity_id for alert in live] == ["lock.a", "lock.b"]


# --- the defaults -----------------------------------------------------------


def test_the_seeded_rules_leave_a_named_car_alone(monkeypatch) -> None:
    # The mistake a house with a car in HA hits on day one, once its name is a hint.
    from homeframe.models import alert as alert_model

    monkeypatch.setattr(alert_model, "DEFAULT_EXCLUDE_HINTS", ("car",))
    alerts, clock = engine()
    states = {
        "lock.car_lock": state("unlocked", name="Car Lock"),
        "binary_sensor.car_frunk": state("on", name="Frunk", device_class="door"),
    }
    clock.advance(3600)
    assert alerts.evaluate(default_rules(), states) == []


def test_the_seeded_rules_do_fire_for_the_house() -> None:
    # And the other half: defaults that are safe but useless are not defaults.
    alerts, clock = engine()
    states = {"lock.front_door_lock": state("unlocked", name="Front Door")}
    alerts.evaluate(default_rules(), states)
    clock.advance(400)
    assert len(alerts.evaluate(default_rules(), states)) == 1


def test_the_seeded_set_is_small() -> None:
    # An alert area that starts full is one people learn to ignore.
    assert len(default_rules()) <= 6


# --- the store --------------------------------------------------------------


def test_deleting_every_rule_leaves_it_empty(tmp_path) -> None:
    """"Never configured" and "configured to nothing" are different.

    Seeding on read is what gives an already-installed house the starting set.
    Without a marker to tell the two apart, an admin who deletes every rule
    gets them all back on the next page load — which reads as the delete
    silently failing.
    """
    from homeframe.storage.alerts import AlertStore
    from homeframe.storage.json_store import JsonStore

    store = AlertStore(JsonStore(tmp_path))
    assert store.list(), "a fresh store should seed"

    for rule in store.list():
        store.delete(rule.id)

    assert store.list() == []


def test_a_rule_saved_by_hand_counts_as_configured(tmp_path) -> None:
    # Otherwise the first hand-written rule arrives alongside five seeded ones
    # nobody asked for.
    from homeframe.storage.alerts import AlertStore
    from homeframe.storage.json_store import JsonStore

    store = AlertStore(JsonStore(tmp_path))
    for rule in store.list():
        store.delete(rule.id)

    store.save(AlertRule(id="mine", name="Mine", domain="lock", states=["unlocked"]))
    assert [rule.id for rule in store.list()] == ["mine"]


def test_an_already_seeded_house_is_offered_the_panel_rule_once(tmp_path) -> None:
    """Every real install predates panels being alertable.

    The main marker means "somebody has been here", so those stores never
    re-seed — which would have left the one alert two week-long outages
    proved necessary as a fresh-installs-only feature. The offer is its own
    marker: made once, and a deletion afterwards stays deleted.
    """
    from homeframe.storage.alerts import SEEDED_MARKER, AlertStore
    from homeframe.storage.json_store import JsonStore

    json_store = JsonStore(tmp_path)
    # A store seeded before the panel rule existed: the old rules and the old
    # marker, nothing else.
    col = json_store.collection("alerts")
    for rule in default_rules():
        if rule.id != "panel_offline":
            col.put(rule.id, rule.model_dump())
    col.put(SEEDED_MARKER, {"id": SEEDED_MARKER, "schema_version": 1})

    store = AlertStore(json_store)
    assert "panel_offline" in {rule.id for rule in store.list()}

    store.delete("panel_offline")
    assert "panel_offline" not in {rule.id for rule in store.list()}, \
        "the offer is made once; a deletion is an answer"


def test_one_unreadable_record_does_not_blank_the_list(tmp_path) -> None:
    # A rule written by a future version, or corrupted. Losing every alert
    # because one is unreadable is the worst possible response.
    from homeframe.storage.alerts import AlertStore
    from homeframe.storage.json_store import JsonStore

    json_store = JsonStore(tmp_path)
    store = AlertStore(json_store)
    store.list()
    json_store.collection("alerts").put("broken", {"id": "broken", "nonsense": True})

    assert len(store.list()) >= 4
