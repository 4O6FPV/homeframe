"""Alerts — the yellow line that says the back door is unlocked.

Three things make this more than a state filter.

**A delay, not a state.** "The garage is open" is not news; "the garage has
been open for ten minutes" is. Almost every useful alert in a house is a state
*plus* a duration, and without the duration the panel spends its life
announcing that somebody is walking through a door. The delay is why this is
evaluated server-side rather than in each panel: it is state-with-time, and
four panels each running their own timer would disagree after any one of them
reconnected — the newest panel would think every open door had just opened.

**It has to be editable.** The seeded set is right for this house today and
wrong the moment somebody adds a sensor. Every rule is a record, and the
defaults are a starting point rather than a built-in.

**Matching by kind, not by list.** A rule that names six entity ids goes stale
the day a seventh is added, silently — the alert simply never fires for the new
door and nobody notices, because nothing is on screen to be missing. So a rule
matches a domain and a device class, and carries an *exclusion* list for the
things that are technically doors and not interesting.

That exclusion list is not a corner case here. This house's door and window
sensors are mostly a *car*: `binary_sensor.car_front_driver_door`, the frunk,
the trunk, the charge port. A default set that matched every `door` would have
the resting screen permanently announcing that a car door is open, which is
exactly the kind of noise that teaches people to ignore the alert area.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from homeframe.ha.entity_ids import validate_entity_ids

ALERT_COLLECTION = "alerts"
ALERT_SCHEMA_VERSION = 1

ALERT_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"

# Where a `notify` rule is told beyond the wall: the Home Assistant tray
# (`persistent_notification`, created while the alert is live and dismissed
# when it clears) or a `notify.<target>` service (a message on entry only —
# a phone notification cannot be taken back). Nothing else: an alert rule is
# not a place to name an arbitrary service.
NOTIFY_SERVICE_PATTERN = r"^(persistent_notification|notify\.[a-z0-9_]+)$"
PERSISTENT_NOTIFICATION = "persistent_notification"

# How loud. Severity drives colour and ordering, never whether it is shown —
# a rule that exists is a rule somebody wanted to see.
Severity = Literal["info", "warning", "critical"]

SEVERITY_ORDER: dict[str, int] = {"critical": 0, "warning": 1, "info": 2}

# Substrings of an entity id the seeded default rules leave out — for a house
# whose car's entities read as doors and locks (no device class separates "car
# door" from "front door"), its name goes here. Empty out of the box; each rule
# the admin edits says exactly what it excludes, so this never silently removes
# something they added.
DEFAULT_EXCLUDE_HINTS: tuple[str, ...] = ()


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


class AlertRule(BaseModel):
    """One thing worth saying on a panel."""

    id: str = Field(pattern=ALERT_ID_PATTERN)
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    severity: Severity = "warning"

    # --- what it watches ---------------------------------------------------
    # Either an explicit list, or a domain plus optional device classes. Both
    # may be set: the list is added to whatever the kind-match finds.
    entity_ids: list[str] = Field(default_factory=list, max_length=200)
    domain: str = Field(default="", max_length=32)
    device_classes: list[str] = Field(default_factory=list, max_length=16)
    # Substrings of an entity id to leave out. See DEFAULT_EXCLUDE_HINTS.
    exclude: list[str] = Field(default_factory=list, max_length=32)

    # --- when it fires -----------------------------------------------------
    # The states that count as "needs attention". A list rather than one value
    # because `open` and `opening` are both open as far as a person is
    # concerned, and a lock reports `unlocked` and `jammed`.
    states: list[str] = Field(default_factory=list, max_length=8)
    # How long it has to hold before it is worth saying. Zero means "at once",
    # which is right for a smoke alarm and wrong for a door.
    delay_seconds: int = Field(default=0, ge=0, le=86_400)

    # --- what it says ------------------------------------------------------
    # `{name}` is the entity's friendly name. Kept as a template rather than a
    # fixed string so one rule covers six doors without six rules.
    text: str = Field(default="{name} is open", max_length=120)

    # --- who else is told ---------------------------------------------------
    # Two panels sat dark for five and seven days with the chip on every
    # wall and nobody acting on it. A rule that is also raised in Home
    # Assistant reaches a phone. Governed by the same enable/delay/exclude
    # as the chip, so there is one source of truth about what is wrong.
    notify: bool = False
    notify_service: str = Field(
        default=PERSISTENT_NOTIFICATION, pattern=NOTIFY_SERVICE_PATTERN, max_length=64
    )

    schema_version: int = ALERT_SCHEMA_VERSION

    @field_validator("entity_ids")
    @classmethod
    def _entities_are_real_ids(cls, entity_ids: list[str]) -> list[str]:
        # The explicit list goes straight into the shared subscription, where
        # one malformed id used to take every panel's stream down with it.
        # (`panel.<id>` pseudo-entities pass for every panel id this fleet
        # uses; the kind-match by `domain` never comes through here.)
        return validate_entity_ids(entity_ids)

    @field_validator("states")
    @classmethod
    def _needs_a_state(cls, states: list[str]) -> list[str]:
        # A rule with no alerting state matches nothing and would sit in the
        # admin looking configured. Better to refuse it at the boundary.
        if not states:
            raise ValueError("An alert needs at least one state to watch for")
        return states

    def matches(self, entity_id: str, device_class: str | None) -> bool:
        """Whether this rule watches that entity."""
        if any(hint and hint in entity_id for hint in self.exclude):
            return False
        if entity_id in self.entity_ids:
            return True
        if not self.domain:
            return False
        if entity_id.split(".", 1)[0] != self.domain:
            return False
        if not self.device_classes:
            return True
        return device_class in self.device_classes

    def render(self, friendly_name: str) -> str:
        return self.text.replace("{name}", friendly_name)


def panel_offline_rule(*, notify: bool = False) -> AlertRule:
    """The alert the fleet lacked: a wall panel that has stopped reporting.

    Two panels sat dark for five and seven days and nothing said so — panel
    offline state existed only as the admin pill, which is an answer to a
    question nobody was asking. This rule watches the `panel.` pseudo-entities
    the liveness watcher synthesizes (one per registered panel, state
    `online`/`offline`), through the same engine as every Home Assistant rule,
    so it is editable, excludable and delayed like any other.

    Ten minutes rather than the 90-second offline threshold, because the delay
    is the flap filter: the desk's connection churns daily, and an alert that
    fires on every blip is an alert people learn to ignore. Sustained silence
    is the incident.

    `notify` is on for a fresh install's seed and off for the rule offered
    to a store seeded before it existed: an existing house keeps its record
    as it is, and the operator ticks the box in the admin.
    """
    return AlertRule(
        id="panel_offline",
        name="Screen offline",
        severity="warning",
        domain="panel",
        states=["offline"],
        delay_seconds=600,
        exclude=[],
        text="{name} has stopped reporting",
        notify=notify,
    )


def panel_battery_rule() -> AlertRule:
    """A wall tablet's battery that needs a person (panels/battery.py).

    Watches the `panel_battery.` pseudo-entities battery care synthesizes for
    each tablet whose app reports a battery: `hot`, `not_charging` (for ten
    minutes: the plug on and the tablet unplugged, or, with the tablet's own
    charge limit, plugged in and stopped well under it) or `poor_health`. The
    entity's name is the sentence, so `{name}` says which tablet and what.
    Offered once to every store, beside the set rather than in it
    (storage/alerts.py), like the panel-offline rule before it.
    """
    return AlertRule(
        id="panel_battery",
        name="Tablet battery",
        severity="warning",
        domain="panel_battery",
        states=["hot", "not_charging", "poor_health"],
        delay_seconds=0,
        exclude=[],
        text="{name}",
    )


def default_rules() -> list[AlertRule]:
    """A set worth having on day one, for a house like this one.

    Deliberately small. An alert area that starts full is an alert area people
    learn to ignore, and every one of these is something you would actually get
    up for. Doors and windows are absent on purpose — this house's are almost
    entirely a car, and the ones that are not are shades that live open.
    """
    exclude = list(DEFAULT_EXCLUDE_HINTS)
    return [
        AlertRule(
            id="doors_unlocked",
            name="Door unlocked",
            severity="warning",
            domain="lock",
            states=["unlocked"],
            # Five minutes: long enough that letting the dog out does not put a
            # line on the wall, short enough to catch a door left after dark.
            delay_seconds=300,
            exclude=exclude,
            text="{name} is unlocked",
        ),
        AlertRule(
            id="lock_jammed",
            name="Lock jammed",
            severity="critical",
            domain="lock",
            states=["jammed"],
            # No delay. A lock that failed to throw is not a state that
            # resolves itself, and waiting five minutes to say so helps nobody.
            delay_seconds=0,
            exclude=exclude,
            text="{name} is jammed",
        ),
        AlertRule(
            id="garage_open",
            name="Garage left open",
            severity="warning",
            domain="cover",
            device_classes=["garage"],
            states=["open", "opening"],
            delay_seconds=600,
            exclude=exclude,
            text="{name} has been open a while",
        ),
        AlertRule(
            id="problem_sensors",
            name="Something reporting a problem",
            severity="warning",
            domain="binary_sensor",
            device_classes=["problem", "tamper"],
            states=["on"],
            delay_seconds=60,
            exclude=exclude,
            text="{name}",
        ),
        AlertRule(
            id="safety",
            name="Smoke, gas or water",
            severity="critical",
            domain="binary_sensor",
            device_classes=["smoke", "gas", "moisture", "carbon_monoxide"],
            states=["on"],
            delay_seconds=0,
            # No exclusion: a car reporting smoke is still worth knowing about.
            exclude=[],
            text="{name}",
        ),
        panel_offline_rule(notify=True),
    ]
