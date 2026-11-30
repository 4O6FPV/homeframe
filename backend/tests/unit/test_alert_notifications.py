"""A `notify` rule reaches Home Assistant — once per transition, and retried.

Two panels sat dark for five and seven days with the chip on every wall and
nobody acting on it. The chip's rule now also raises a Home Assistant
notification when it goes live and takes it down when it clears, from the
same evaluation the panels are pushed, so the rule's enable/delay/exclude
govern the phone exactly as they govern the wall.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from homeframe.alerts.watcher import AlertWatcher
from homeframe.ha.service import ServiceCallResult
from homeframe.models.alert import AlertRule, default_rules, panel_offline_rule
from tests.doubles.recording_log import RecordingLog


class FakeServices:
    """The service caller, answering ok or `not_connected` on demand."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, str]] = []
        self.ok = True

    async def call(self, domain, service, *, service_data=None, target=None, caller="unknown", **_):
        self.calls.append((domain, service, dict(service_data or {}), caller))
        if self.ok:
            return ServiceCallResult(ok=True)
        return ServiceCallResult(ok=False, error="HA is down", code="not_connected")


class FakeEngine:
    def __init__(self) -> None:
        self.live: list[dict] = []

    def wire(self, _rules, _states) -> list[dict]:
        return list(self.live)


class FakeStates:
    def get_many(self, _entity_ids) -> dict:
        return {}

    def get(self, _entity_id):
        return None


class FakeDirectives:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_all(self, directive) -> int:
        self.sent.append(directive)
        return 1


def rule(rule_id: str, *, notify: bool, service: str = "persistent_notification") -> AlertRule:
    return AlertRule(
        id=rule_id,
        name=rule_id.replace("_", " ").capitalize(),
        domain="panel",
        states=["offline"],
        text="{name} has stopped reporting",
        notify=notify,
        notify_service=service,
    )


def alert(rule_id: str, entity_id: str, text: str = "Bedroom has stopped reporting") -> dict:
    return {
        "rule_id": rule_id,
        "entity_id": entity_id,
        "text": text,
        "severity": "warning",
        "seconds": 700,
    }


def watcher(*rules: AlertRule, services=None) -> tuple[AlertWatcher, FakeEngine, FakeDirectives]:
    engine = FakeEngine()
    directives = FakeDirectives()
    ctx = SimpleNamespace(
        alerts=SimpleNamespace(list=lambda: list(rules)),
        states=FakeStates(),
        alert_engine=engine,
        directives=directives,
    )
    if services is not None:
        ctx.services = services
    return AlertWatcher(ctx), engine, directives


async def settle() -> None:
    for _ in range(4):
        await asyncio.sleep(0)


CARD = "hadash_panel_offline_panel_bedroom"


async def test_an_alert_entering_the_live_set_raises_one_card(monkeypatch) -> None:
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.alerts.watcher.log", recorder)
    services = FakeServices()
    live, engine, _directives = watcher(rule("panel_offline", notify=True), services=services)

    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()
    assert services.calls == [
        (
            "persistent_notification",
            "create",
            {"notification_id": CARD, "title": "Panel offline",
             "message": "Bedroom has stopped reporting"},
            "alerts",
        )
    ]
    assert recorder.events("alert_notified") == [
        {"rule": "panel_offline", "entity": "panel.bedroom", "action": "create",
         "service": "persistent_notification"}
    ]

    # The same set again — the ordinary re-evaluation — says nothing more.
    live.push()
    await settle()
    assert len(services.calls) == 1

    # And the card goes when the alert does.
    engine.live = []
    live.push()
    await settle()
    assert services.calls[-1] == (
        "persistent_notification", "dismiss", {"notification_id": CARD}, "alerts"
    )
    assert len(services.calls) == 2


async def test_a_refused_create_is_owed_until_it_lands(monkeypatch) -> None:
    """HA down at the moment the alert went live: the create is kept pending
    and the next push — the reconnect's refresh, with an unchanged set —
    carries it. Exactly one card results."""
    recorder = RecordingLog()
    monkeypatch.setattr("homeframe.alerts.watcher.log", recorder)
    services = FakeServices()
    services.ok = False
    live, engine, _directives = watcher(rule("panel_offline", notify=True), services=services)

    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()
    assert len(services.calls) == 1
    assert recorder.events("alert_notify_failed") == [
        {"rule": "panel_offline", "entity": "panel.bedroom", "action": "create",
         "code": "not_connected"}
    ]

    services.ok = True
    live.push()  # the same set: the unchanged-early-return must not skip this
    await settle()
    assert [c[1] for c in services.calls] == ["create", "create"]
    assert recorder.count("alert_notified") == 1

    live.push()
    await settle()
    assert len(services.calls) == 2, "landed once; not raised again"


async def test_an_alert_that_clears_before_the_create_lands_is_not_raised() -> None:
    services = FakeServices()
    services.ok = False
    live, engine, _directives = watcher(rule("panel_offline", notify=True), services=services)
    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()

    engine.live = []
    services.ok = True
    live.push()
    await settle()
    assert [c[1] for c in services.calls] == ["create"], "the owed create was dropped"
    assert services.calls[0][3] == "alerts"


async def test_a_rule_without_notify_stays_on_the_wall() -> None:
    services = FakeServices()
    live, engine, directives = watcher(rule("panel_offline", notify=False), services=services)
    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()
    assert services.calls == []
    assert directives.sent[-1]["alerts"] == engine.live


async def test_a_context_without_a_service_caller_is_not_an_error() -> None:
    live, engine, directives = watcher(rule("panel_offline", notify=True))
    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()
    assert directives.sent[-1]["alerts"] == engine.live


async def test_a_notify_target_gets_a_message_on_entry_only() -> None:
    """A phone notification cannot be taken back, so a `notify.<target>` rule
    is told once when the alert goes live and nothing when it clears — and
    told again if it comes back."""
    services = FakeServices()
    live, engine, _directives = watcher(
        rule("panel_offline", notify=True, service="notify.mobile_app_phone"),
        services=services,
    )
    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()
    assert services.calls == [
        ("notify", "mobile_app_phone",
         {"title": "Panel offline", "message": "Bedroom has stopped reporting"}, "alerts")
    ]

    engine.live = []
    live.push()
    await settle()
    assert len(services.calls) == 1, "nothing to dismiss on a phone"

    engine.live = [alert("panel_offline", "panel.bedroom")]
    live.push()
    await settle()
    assert len(services.calls) == 2


def test_the_notify_service_is_the_tray_or_a_notify_target() -> None:
    with pytest.raises(ValidationError):
        rule("panel_offline", notify=True, service="shell_command.reboot")
    with pytest.raises(ValidationError):
        rule("panel_offline", notify=True, service="notify")
    assert rule("panel_offline", notify=True, service="notify.mobile_app_phone").notify


def test_a_fresh_install_seeds_the_panel_rule_with_notify() -> None:
    # Fresh seeds only: the rule offered to a store seeded before it existed
    # is quiet, and a house that already has its record keeps it as it is.
    seeded = {r.id: r for r in default_rules()}
    assert seeded["panel_offline"].notify is True
    assert panel_offline_rule().notify is False
    assert all(not r.notify for r in default_rules() if r.id != "panel_offline")
