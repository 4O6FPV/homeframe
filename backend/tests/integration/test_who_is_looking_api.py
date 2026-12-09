"""Who's looking, as the admin sets it: a screen's face camera, and a person's
face name and calendar (rules/looking.py)."""

from __future__ import annotations

from tests.conftest import AdminClient


def _panel(client: AdminClient) -> None:
    response = client.post("/api/panels", json={"id": "hall", "name": "Hall"})
    assert response.status_code == 201, response.text


def test_a_screen_starts_with_nobody_looked_for(admin_client: AdminClient) -> None:
    _panel(admin_client)
    looking = admin_client.get("/api/panels/hall").json()["looking"]
    assert looking == {"enabled": False, "face_camera": None, "min_score": 0.85,
                       "cooldown_minutes": 10, "own_camera": False}


def test_the_face_camera_is_editable_and_checked(admin_client: AdminClient) -> None:
    _panel(admin_client)
    ok = admin_client.patch("/api/panels/hall", json={"looking": {
        "enabled": True, "face_camera": "hall_tablet", "min_score": 0.9, "cooldown_minutes": 15}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["looking"] == {"enabled": True, "face_camera": "hall_tablet",
                                    "min_score": 0.9, "cooldown_minutes": 15,
                                    "own_camera": False}
    for bad in ({"face_camera": "hall/#"}, {"min_score": 0.2}, {"cooldown_minutes": 0}):
        response = admin_client.patch("/api/panels/hall", json={"looking": bad})
        assert response.status_code == 422, bad
    off = admin_client.patch("/api/panels/hall", json={"looking": {"enabled": False,
                                                                   "face_camera": "hall_tablet"}})
    assert off.json()["looking"]["enabled"] is False


def test_a_persons_face_name_and_calendar(admin_client: AdminClient) -> None:
    # No record yet (no photo): the entity says whose it is.
    response = admin_client.patch("/api/people/person_alex", json={
        "entity_id": "person.alex", "frigate_face": " Lexi ", "calendar": "calendar.alex"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["frigate_face"], body["frigate_face_default"], body["calendar"]) == (
        "Lexi", "alex", "calendar.alex")
    cleared = admin_client.patch("/api/people/person_alex",
                                 json={"frigate_face": "", "calendar": ""})
    assert (cleared.json()["frigate_face"], cleared.json()["calendar"]) == (None, None)
    assert admin_client.patch("/api/people/person_alex",
                              json={"calendar": "todo.alex"}).status_code == 422
    # Not somebody else's record by way of a mismatched entity.
    mismatched = {"entity_id": "person.alex", "frigate_face": "x"}
    assert admin_client.patch("/api/people/person_sam", json=mismatched).status_code == 404
