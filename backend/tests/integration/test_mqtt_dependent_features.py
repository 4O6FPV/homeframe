"""Features that hear Frigate or Home Assistant over MQTT say so when there is no broker."""

from __future__ import annotations

RULE = {
    "id": "visitors", "name": "Visitors", "trigger": {"type": "frigate"},
    "action": {"type": "camera_alert"}, "scope": {"kind": "occupied-room"},
    "camera": {"cameras": ["path_cam"]},
}


def _features(client) -> dict[str, dict]:
    body = client.get("/api/status/dependencies").json()
    return {s["key"]: s for s in body["features"]}


def test_a_camera_rule_without_a_broker_reads_needs_mqtt(admin_client, app):
    app.state.ctx.frigate_config.save("http://127.0.0.1:9")
    assert admin_client.put("/api/rules/visitors", json=RULE).status_code == 200
    listed = admin_client.get("/api/rules").json()
    assert listed["statuses"]["visitors"]["message"].startswith("Needs MQTT (Frigate events)")
    feature = _features(admin_client)["feature.camera_popups"]
    assert feature["state"] == "needs" and feature["help"] == "mqtt"
    tested = admin_client.post("/api/rules/visitors/test").json()
    assert tested["ok"] is False and tested["missing"] == "mqtt"


def test_no_camera_rule_no_camera_status(admin_client):
    assert "feature.camera_popups" not in _features(admin_client)
    body = admin_client.get("/api/status/dependencies").json()
    deps = {s["key"]: s for s in body["dependencies"]}
    assert deps["mqtt"]["state"] == "off"


def test_a_household_face_without_a_broker_says_nobody_is_greeted(admin_client, app):
    from homeframe.models.person import Person

    app.state.ctx.people.save(Person(id="alex", entity_id="person.alex", frigate_face="alex"))
    feature = _features(admin_client)["feature.greeting_by_name"]
    assert feature["state"] == "needs" and "greeted by name" in feature["message"]
