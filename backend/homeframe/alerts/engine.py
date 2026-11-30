"""Deciding which alerts are actually live, and since when.

The whole reason this is a server-side component rather than a filter in each
panel is the delay. "The garage is open" is not news; "the garage has been open
for ten minutes" is — and a duration is state plus time, which means somebody
has to remember when it started.

If each panel remembered that for itself, four panels would give four answers.
The one that reconnected most recently would think every open door had just
opened, and would stay silent for ten minutes about a garage that had been open
since lunchtime. Worse, it would look right: nothing on screen says an alert is
missing. So the clock lives here, once, and panels are told what is live.

**Nothing is remembered across a restart.** A restart resets every timer, so a
door open for an hour is re-armed and announces itself ten minutes later rather
than immediately. That is a real gap and the alternative is worse: persisting
timers means writing on every state change of every watched entity, and a
crash-restart loop would then hold stale timers that never clear. Announcing
late after a restart is a smaller wrong than announcing something that ended.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from homeframe.core.logging import get_logger
from homeframe.models.alert import SEVERITY_ORDER, AlertRule

log = get_logger(__name__)

# States that mean "this entity is not telling us anything", never "alerting"
# *by accident*. A door sensor whose battery died reports `unavailable`, and
# treating that as open would put a permanent line on the wall for a sensor
# nobody can see.
#
# But "by accident" is the whole of it, and the skip used to be unconditional —
# which made a sensor that has stopped answering the one thing the alert system
# could never say. A dead door sensor is not a quiet house; it is a door nobody
# is watching, and the delay machinery here is *exactly* the right shape for it:
# "unavailable for ten minutes" is a state plus a duration, which is what this
# component exists to hold. So a rule that names one of these states explicitly
# now gets it, and a rule that does not is protected as before. Nothing changes
# for any existing rule — none of them name a dead state — and for the first
# time a rule *can* be written for the sensor that went dark.
DEAD_STATES = frozenset({"unavailable", "unknown", "", None})


@dataclass(frozen=True)
class Alert:
    """One live alert, as a panel receives it."""

    rule_id: str
    entity_id: str
    text: str
    # The entity's friendly name, kept beside the rendered sentence rather than
    # inside it. A panel reading the fleet's health needs the room — "Kitchen" —
    # and the sentence is editable data (`AlertRule.text`, `{name}`), so parsing
    # it back out would break the first time somebody edited a rule the rule was
    # designed to let them edit.
    name: str
    severity: str
    # When the underlying state started, not when the alert became visible —
    # the panel says "open for 20 minutes", and the delay should not be
    # subtracted from that.
    since: float

    def to_wire(self, now: float) -> dict:
        return {
            "rule_id": self.rule_id,
            "entity_id": self.entity_id,
            "text": self.text,
            "name": self.name,
            "severity": self.severity,
            "seconds": max(0, int(now - self.since)),
        }


@dataclass
class AlertEngine:
    """Evaluates the rules against the current states, with memory of when."""

    monotonic: callable = time.monotonic
    # entity_id + rule_id -> when this pairing first went bad.
    _since: dict[tuple[str, str], float] = field(default_factory=dict)

    def evaluate(self, rules: list[AlertRule], states: dict) -> list[Alert]:
        """Which alerts are live right now, worst first."""
        now = self.monotonic()
        live: list[Alert] = []
        seen: set[tuple[str, str]] = set()

        for rule in rules:
            if not rule.enabled:
                continue
            for entity_id, state in (states or {}).items():
                if not isinstance(state, dict):
                    continue
                value = state.get("state")
                # Asked for by name, or not at all. See DEAD_STATES.
                if value in DEAD_STATES and value not in rule.states:
                    continue
                attributes = state.get("attributes") or {}
                if not rule.matches(entity_id, attributes.get("device_class")):
                    continue

                key = (entity_id, rule.id)
                if value not in rule.states:
                    # Cleared. Forgetting is what makes the delay mean
                    # "continuously", rather than "at some point in the past".
                    self._since.pop(key, None)
                    continue

                seen.add(key)
                started = self._since.setdefault(key, now)
                if now - started < rule.delay_seconds:
                    continue

                name = attributes.get("friendly_name") or entity_id
                live.append(Alert(
                    rule_id=rule.id,
                    entity_id=entity_id,
                    text=rule.render(name),
                    name=name,
                    severity=rule.severity,
                    since=started,
                ))

        # Anything we stopped watching — a rule disabled, an entity that
        # vanished — must not keep its timer, or re-enabling the rule would
        # fire instantly on a stale start time.
        for key in [k for k in self._since if k not in seen]:
            self._since.pop(key, None)

        live.sort(key=lambda alert: (SEVERITY_ORDER.get(alert.severity, 9), alert.since))
        return live

    def upcoming(self, rules: list[AlertRule]) -> list[tuple[AlertRule, str, int]]:
        """The alerts counting down their delay, as of the last `evaluate`:
        (rule, entity id, whole seconds until it goes live), soonest first.

        For a screen that cannot be told when one goes live — an e-ink panel
        asleep (eink/refresh.py) — and so has to know when to look.
        """
        now = self.monotonic()
        by_id = {rule.id: rule for rule in rules if rule.enabled}
        out = []
        for (entity_id, rule_id), started in self._since.items():
            rule = by_id.get(rule_id)
            if rule is None:
                continue
            left = rule.delay_seconds - (now - started)
            if left > 0:
                out.append((rule, entity_id, math.ceil(left)))
        out.sort(key=lambda row: row[2])
        return out

    def wire(self, rules: list[AlertRule], states: dict) -> list[dict]:
        now = self.monotonic()
        return [alert.to_wire(now) for alert in self.evaluate(rules, states)]

    def forget(self) -> None:
        """Drop every timer. For a rule set that has just been rewritten."""
        self._since.clear()
