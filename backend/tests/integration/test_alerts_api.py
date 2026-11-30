"""The alerts endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeframe.auth.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from tests.conftest import AdminClient, without_session


def test_a_fresh_install_already_has_alerts(admin_client: AdminClient) -> None:
    # An alerts screen that starts empty asks somebody to imagine what could go
    # wrong in their house, which is not a question anybody answers well from a
    # blank form.
    body = admin_client.get("/api/alerts").json()
    assert len(body["alerts"]) >= 4
    assert {"doors_unlocked", "safety", "panel_offline"} <= {
        rule["id"] for rule in body["alerts"]
    }


def test_an_offline_panel_reaches_the_live_list(admin_client: AdminClient, app) -> None:
    """The alert two week-long outages proved was missing, at the surface the
    admin actually reads. A panel whose keeper has been silent past the rule's
    delay shows up in `/api/alerts/live` beside the unlocked doors."""
    ctx = app.state.ctx
    admin_client.post("/api/panels", json={"id": "bedroom", "name": "Bedroom Panel"})
    stale = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    ctx.panels.save(
        ctx.panels.get("bedroom").model_copy(
            update={"last_seen": stale, "agent_last_seen": stale}
        )
    )

    # The engine's ten-minute delay measures from when it first *saw* the
    # panel offline, so wind its stopwatch the way the scan loop would.
    ctx.alert_watcher.current()
    ctx.alert_engine._since = {
        key: started - 601 for key, started in ctx.alert_engine._since.items()
    }

    live = admin_client.get("/api/alerts/live").json()["alerts"]
    assert [alert["text"] for alert in live] == ["Bedroom Panel has stopped reporting"]
    assert live[0]["entity_id"] == "panel.bedroom"

    # And it clears the moment the keeper reports again.
    ctx.panels.record_heartbeat("bedroom", source="agent")
    assert admin_client.get("/api/alerts/live").json()["alerts"] == []


def test_a_rule_can_be_turned_off_and_stays_off(admin_client: AdminClient) -> None:
    rules = admin_client.get("/api/alerts").json()["alerts"]
    rule = next(r for r in rules if r["id"] == "lock_jammed")

    saved = admin_client.put("/api/alerts/lock_jammed", json={**rule, "enabled": False})
    assert saved.status_code == 200

    after = admin_client.get("/api/alerts").json()["alerts"]
    assert next(r for r in after if r["id"] == "lock_jammed")["enabled"] is False


def test_a_rule_with_no_state_is_refused(admin_client: AdminClient) -> None:
    response = admin_client.put("/api/alerts/x", json={"name": "X", "states": []})
    assert response.status_code == 422


def test_the_live_list_is_readable_by_a_panel(admin_client: AdminClient) -> None:
    # Panels are viewers, and a panel that cannot read alerts is a panel that
    # cannot show them.
    assert admin_client.get("/api/alerts/live").status_code == 200


def test_editing_rules_needs_an_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/alerts").status_code in (401, 403)


def test_a_house_alert_dismissed_on_a_screen_is_gone_and_unknown_keys_are_404(
    admin_client: AdminClient, app
) -> None:
    ctx = app.state.ctx
    ctx.house.on_house_alert({"data": {"key": "garage", "title": "Garage open"}})
    assert admin_client.post("/api/alerts/house/garage/dismiss").status_code == 200
    assert "garage" not in ctx.house.alerts
    assert admin_client.post("/api/alerts/house/garage/dismiss").status_code == 404


class _Scripts:
    def __init__(self, ok: bool = True) -> None:
        self.calls: list[tuple] = []
        self.ok = ok

    async def call(self, domain, service, *, service_data=None, caller="unknown", **_kw):
        from homeframe.ha.service import ServiceCallResult

        self.calls.append((domain, service, service_data, caller))
        return ServiceCallResult(ok=self.ok, error=None if self.ok else "Script not found")


def _raise_with_action(ctx, key: str = "car") -> None:
    ctx.house.on_house_alert({"data": {
        "key": key, "title": "Cold morning", "action_label": "Warm up the car",
        "action_script": "script.warm_up_car", "action_data": {"minutes": 10},
    }})


def test_a_house_alerts_action_runs_its_script_once_and_clears_it(
    admin_client: AdminClient, app, monkeypatch
) -> None:
    ctx = app.state.ctx
    scripts = _Scripts()
    monkeypatch.setattr(ctx, "services", scripts)
    _raise_with_action(ctx)
    live = next(a for a in admin_client.get("/api/alerts/live").json()["alerts"]
                if a.get("key") == "car")
    assert live["action"] == {"label": "Warm up the car", "script": "script.warm_up_car",
                              "confirm": True}
    first = admin_client.post("/api/alerts/house/car/action")
    assert first.status_code == 200 and first.json() == {"ok": True, "already": False}
    assert [c[:3] for c in scripts.calls] == [("script", "turn_on", {
        "entity_id": "script.warm_up_car", "variables": {"minutes": 10}})]
    assert scripts.calls[0][3].startswith("user:")
    assert "car" not in ctx.house.alerts
    again = admin_client.post("/api/alerts/house/car/action")
    assert again.status_code == 200 and again.json()["already"] is True
    assert len(scripts.calls) == 1


def test_a_house_alert_action_refusals(admin_client: AdminClient, app, monkeypatch) -> None:
    ctx = app.state.ctx
    monkeypatch.setattr(ctx, "services", _Scripts(ok=False))
    assert admin_client.post("/api/alerts/house/nope/action").status_code == 404
    ctx.house.on_house_alert({"data": {"key": "washer", "title": "Washer is done"}})
    assert admin_client.post("/api/alerts/house/washer/action").status_code == 409
    _raise_with_action(ctx)
    failed = admin_client.post("/api/alerts/house/car/action")
    assert failed.status_code == 502
    assert "Warm up the car" in failed.json()["detail"]
    assert "car" in ctx.house.alerts, "kept up when Home Assistant did not run it"
    with without_session(admin_client) as anon:
        assert anon.post("/api/alerts/house/car/action").status_code in (401, 403)
    assert "car" in ctx.house.alerts


def test_a_panel_can_run_a_house_alerts_action(admin_client: AdminClient, app, monkeypatch) -> None:
    ctx = app.state.ctx
    scripts = _Scripts()
    monkeypatch.setattr(ctx, "services", scripts)
    admin_client.post("/api/panels", json={"id": "kitchen", "name": "Kitchen",
                                           "room_id": "kitchen"})
    token = admin_client.post("/api/panels/kitchen/token").json()["token"]
    _raise_with_action(ctx)
    with without_session(admin_client) as anon:
        # No session: the device token, and the double-submit pair a panel's page carries.
        anon.cookies.set(CSRF_COOKIE_NAME, admin_client.csrf_token)
        reply = anon.post("/api/alerts/house/car/action", headers={
            "X-Panel-Token": token, CSRF_HEADER_NAME: admin_client.csrf_token})
    assert reply.status_code == 200, reply.text
    assert scripts.calls[0][3] == "panel:kitchen"
