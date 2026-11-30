"""Where is everyone, over the API: the settings where they live (a room's
floor and cameras, a person's devices, the house's numbers) and the answer.
Made-up rooms, people and entities throughout.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session


def test_a_room_keeps_its_floor_and_cameras_across_a_rename(admin_client: AdminClient) -> None:
    saved = admin_client.put("/api/rooms/den", json={
        "id": "den", "name": "Den", "occupancy_sources": ["binary_sensor.den_radar"],
        "floor": 1, "cameras": ["den_cam"],
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["floor"] == "1"
    assert saved.json()["cameras"] == ["den_cam"]
    renamed = admin_client.put("/api/rooms/den", json={
        "id": "den", "name": "Snug", "occupancy_sources": ["binary_sensor.den_radar"],
    }).json()
    assert (renamed["floor"], renamed["cameras"]) == ("1", ["den_cam"])
    cleared = admin_client.put("/api/rooms/den", json={
        "id": "den", "name": "Snug", "occupancy_sources": [], "floor": None, "cameras": [],
    }).json()
    assert (cleared["floor"], cleared["cameras"]) == (None, [])


def test_a_room_refuses_a_camera_frigate_could_not_have(admin_client: AdminClient) -> None:
    response = admin_client.put("/api/rooms/den", json={
        "id": "den", "name": "Den", "occupancy_sources": [], "cameras": ["den cam/1"],
    })
    assert response.status_code == 422


def test_a_persons_devices_are_set_on_the_person(admin_client: AdminClient) -> None:
    response = admin_client.patch("/api/people/person_alex", json={
        "entity_id": "person.alex",
        "where": {"watch": "sensor.alex_watch_area", "sleep": "sensor.alex_sleep",
                  "bedroom": "bedroom", "sleep_states": ["asleep"]},
    })
    assert response.status_code == 200, response.text
    where = response.json()["where"]
    assert where["watch"] == "sensor.alex_watch_area"
    assert where["phone"] is None
    assert where["sleep_states"] == ["asleep"]
    bad = admin_client.patch("/api/people/person_alex", json={"where": {"watch": "not an id"}})
    assert bad.status_code == 422


def test_the_house_settings_round_trip(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/where").json()
    assert body["people"] == [] and body["settings"]["dwell_seconds"] == 30
    saved = admin_client.put("/api/where/settings", json={
        **body["settings"], "transition_sources": ["binary_sensor.stairs_person"],
        "floor_dwell_seconds": 240,
    })
    assert saved.status_code == 200, saved.text
    again = admin_client.get("/api/where").json()["settings"]
    assert again["transition_sources"] == ["binary_sensor.stairs_person"]
    assert again["floor_dwell_seconds"] == 240
    assert admin_client.put("/api/where/settings", json={"dwell_seconds": -1}).status_code == 422


def test_the_timeline_and_the_answer(admin_client: AdminClient) -> None:
    timeline = admin_client.get("/api/where/timeline?hours=2").json()
    assert timeline["end"] - timeline["start"] == 7200
    assert admin_client.get("/api/where/timeline?hours=48").status_code == 422
    assert admin_client.get("/api/where/people").json() == {"people": []}


def test_the_admin_parts_are_for_the_admin(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/where").status_code in (401, 403)
        assert anonymous.get("/api/where/timeline").status_code in (401, 403)
        assert anonymous.get("/api/where/people").status_code in (401, 403)
