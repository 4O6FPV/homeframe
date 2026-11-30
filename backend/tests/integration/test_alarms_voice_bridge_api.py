"""The voice bridge's admin config and a mirrored alarm through the app.

The bridge itself has its own tests (unit/test_alarms_voice_bridge.py); these
protect the wiring: the config is admin-only, checked, kept, and a mirror
shows in the whole state with `source: "voice"` and answers PATCH with 409.
"""

from __future__ import annotations

import time

from homeframe.alarms import schedule
from tests.conftest import without_session
from tests.integration.test_alarms_api import as_panel, house  # noqa: F401 - the fixture

ALEX = "input_datetime.alarm_alex"
CONFIG = {
    "enabled": True,
    "slots": [{"slot": "alex", "datetime_entity": ALEX,
               "room_entity": "input_text.alarm_alex_room", "person": "person_alex"}],
    "ringing_entity": "input_boolean.alarm_ringing",
    "panels_by_room": {"bedroom": ["bedroom"]},
    "snooze_minutes": 9,
}


def test_config_is_admin_only_checked_and_kept(house) -> None:  # noqa: F811
    admin, token, _service, _clock = house
    first = admin.get("/api/alarms/voice-bridge")
    assert first.status_code == 200 and first.json()["enabled"] is False
    put = admin.put("/api/alarms/voice-bridge", json=CONFIG)
    assert put.status_code == 200, put.text
    assert put.json()["slots"][0]["datetime_entity"] == ALEX
    assert admin.get("/api/alarms/voice-bridge").json()["enabled"] is True
    bad = admin.put("/api/alarms/voice-bridge",
                    json={**CONFIG, "panels_by_room": {"bedroom": ["nowhere"]}})
    assert bad.status_code == 422
    bad = admin.put("/api/alarms/voice-bridge", json={**CONFIG, "ringing_entity": "light.x"})
    assert bad.status_code == 422
    with without_session(admin) as anon:
        assert anon.get("/api/alarms/voice-bridge").status_code == 401
        headers = as_panel(anon, token)
        assert anon.get("/api/alarms/voice-bridge", headers=headers).status_code == 401
        assert anon.put("/api/alarms/voice-bridge", json=CONFIG,
                        headers=headers).status_code in (401, 403)


def test_a_mirror_shows_and_refuses_edits(house, app) -> None:  # noqa: F811
    admin, _token, service, clock = house
    at = (int(clock.t) + 3 * 3600) * 1000
    moment = schedule.from_ms(at, schedule.house_zone())
    states = app.state.ctx.states
    states._states[ALEX] = {  # noqa: SLF001 - as if Home Assistant had sent it
        "entity_id": ALEX, "state": moment.strftime("%Y-%m-%d %H:%M:%S"),
        "attributes": {"has_date": True, "has_time": True, "timestamp": at / 1000}}
    states._states["input_text.alarm_alex_room"] = {  # noqa: SLF001
        "entity_id": "input_text.alarm_alex_room", "state": "bedroom", "attributes": {}}
    assert admin.put("/api/alarms/voice-bridge", json=CONFIG).status_code == 200
    mirror = None
    for _ in range(30):
        mirror = next((a for a in admin.get("/api/alarms").json()["alarms"]
                       if a["id"] == "voice-alex"), None)
        if mirror:
            break
        time.sleep(0.1)
    assert mirror is not None
    assert mirror["source"] == "voice" and mirror["label"] == "Voice alarm"
    assert mirror["date"] == moment.date().isoformat() and mirror["days"] == []
    refused = admin.patch("/api/alarms/voice-alex", json={"time": "07:00"})
    assert refused.status_code == 409 and "voice" in refused.json()["detail"]
    assert admin.post("/api/alarms/voice-alex/skip-next").status_code == 409
    # A screen's own alarm still edits, and says where it came from.
    own = admin.post("/api/alarms", json={"time": "06:00", "panels": ["bedroom"]}).json()
    own_id = next(a["id"] for a in own["alarms"] if a["id"] != "voice-alex")
    assert next(a for a in own["alarms"] if a["id"] == own_id)["source"] == "homeframe"
    assert admin.patch(f"/api/alarms/{own_id}", json={"label": "Gym"}).status_code == 200
    # Deleting the mirror is allowed (it clears the helper in HA).
    assert admin.delete("/api/alarms/voice-alex").status_code == 200
