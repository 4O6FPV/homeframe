"""The cook-mode endpoints, end to end through the app.

The service has its own tests (unit/test_cook_service.py); these protect the
wiring: the routes answer the whole state, refuse the unauthenticated, and the
"start fresh after" hours are the admin's meal setting.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session


def test_steps_and_start_over(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/cook").json()["progress"] == {}
    body = admin_client.post("/api/cook/progress/zuppa-toscana/step",
                             json={"step": 1, "done": True}).json()
    assert body["progress"]["zuppa-toscana"]["done"] == [1]
    assert admin_client.get("/api/cook").json()["progress"]["zuppa-toscana"]["done"] == [1]
    body = admin_client.post("/api/cook/progress/zuppa-toscana/reset").json()
    assert body["progress"] == {}


def test_a_timer_through_its_controls(admin_client: AdminClient) -> None:
    body = admin_client.post("/api/cook/timers", json={
        "slug": "zuppa-toscana", "recipe": "Zuppa", "step": 2, "key": "2:0",
        "label": "25–30 min", "seconds": 1800}).json()
    timer = body["timers"][0]
    assert timer["state"] == "running"
    assert timer["label"] == "25–30 min"
    paused = admin_client.post(f"/api/cook/timers/{timer['id']}/pause").json()
    assert paused["timers"][0]["state"] == "paused"
    resumed = admin_client.post(f"/api/cook/timers/{timer['id']}/resume").json()
    assert resumed["timers"][0]["state"] == "running"
    assert admin_client.post(f"/api/cook/timers/{timer['id']}/explode").status_code == 404
    gone = admin_client.post(f"/api/cook/timers/{timer['id']}/cancel").json()
    assert gone["timers"] == []
    assert admin_client.post(f"/api/cook/timers/{timer['id']}/pause").status_code == 404


def test_nonsense_is_refused(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/cook/timers", json={
        "slug": "x", "step": 0, "seconds": 0}).status_code == 422
    assert admin_client.post("/api/cook/timers", json={
        "slug": "x", "step": 0, "seconds": 2 * 86400}).status_code == 422
    assert admin_client.post("/api/cook/progress/a%20b/step",
                             json={"step": 0}).status_code == 422


def test_cook_needs_a_screen_or_a_person(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/api/cook").status_code == 401


def test_stale_hours_are_a_meal_setting(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/cook").json()["stale_hours"] == 12
    assert admin_client.put("/api/mealie/meal-settings", json={
        "target": "home_assistant", "cook_stale_hours": 4}).status_code == 200
    assert admin_client.get("/api/cook").json()["stale_hours"] == 4
    # Saving the shopping list alone keeps it.
    admin_client.put("/api/mealie/meal-settings", json={"target": "home_assistant"})
    assert admin_client.get("/api/mealie/meal-settings").json()["cook_stale_hours"] == 4
    assert admin_client.put("/api/mealie/meal-settings", json={
        "target": "home_assistant", "cook_stale_hours": 0}).status_code == 422


def test_the_hook_is_offered_in_the_admin(admin_client: AdminClient) -> None:
    hooks = admin_client.get("/api/setup/ha-hooks").json()["hooks"]
    cook = [h for h in hooks if h["id"] == "cook_timer_done"]
    assert cook and cook[0]["was"] == ""
