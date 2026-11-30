"""The admin's test triggers (api/admin_test.py): admin only, labelled TEST, never the TVs."""

from __future__ import annotations

from types import SimpleNamespace

from homeframe.models.panel import Room
from tests.conftest import AdminClient, without_session


def test_only_an_admin_can_pull_them(admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        for path in (
            "/api/admin/test/alert",
            "/api/admin/test/camera",
            "/api/admin/test/night",
            "/api/admin/test/presence",
            "/api/admin/test/alert/clear",
            "/api/admin/test/tv",
            "/api/admin/test/tv/clear",
        ):
            assert anon.post(path, json={}).status_code in (401, 403), path


def test_a_test_alert_reaches_the_screens_and_not_the_tvs(admin_client: AdminClient, app) -> None:
    ctx = app.state.ctx
    sent_to_tvs = []
    ctx.house.send_tvs = lambda *a, **k: sent_to_tvs.append(a)
    reply = admin_client.post("/api/admin/test/alert", json={"severity": "critical"})
    assert reply.status_code == 200, reply.text
    alert = ctx.house.alerts["test-alert-critical"]
    assert alert.severity == "critical"
    assert alert.title.startswith("Test critical alert")
    assert sent_to_tvs == []
    cleared = admin_client.post("/api/admin/test/alert/clear")
    assert cleared.json()["cleared"] == ["test-alert-critical"]
    assert "test-alert-critical" not in ctx.house.alerts


def test_a_camera_popup_and_a_night_face_go_to_the_named_screen_only(
    admin_client: AdminClient, app
) -> None:
    ctx = app.state.ctx
    ctx.panels.save_room(Room(id="kitchen", name="Kitchen"))
    heard: dict[str, list] = {}
    for panel_id in ("wall", "other"):
        made = admin_client.post(
            "/api/panels", json={"id": panel_id, "name": panel_id, "room_id": "kitchen"}
        )
        assert made.status_code == 201, made.text
        ctx.directives.subscribe(
            panel_id, lambda d, p=panel_id: heard.setdefault(p, []).append(d), kind="agent"
        )
    popped = admin_client.post(
        "/api/admin/test/camera", json={"camera": "front", "screens": ["wall"]}
    )
    assert popped.status_code == 200, popped.text
    night = admin_client.post("/api/admin/test/night", json={"screen": "wall", "seconds": 60})
    assert night.status_code == 200, night.text
    kinds = [d.get("type") for d in heard.get("wall", [])]
    assert "popup_widget" in kinds
    assert {"type": "preview", "what": "night", "seconds": 60} in heard["wall"]
    assert not any(d.get("type") in ("popup_widget", "preview") for d in heard.get("other", []))
    assert admin_client.post("/api/admin/test/night", json={"screen": "nope"}).status_code == 404


def test_presence_is_forced_for_one_account_for_a_while(app) -> None:
    resolver = app.state.ctx.presence
    resolver._dashboards = SimpleNamespace(is_published=lambda _b: True)
    clock = [100.0]
    resolver._monotonic = lambda: clock[0]
    tester = SimpleNamespace(
        id="tester", dashboard_id="phone", away_dashboard_id="phone-away", person_entity_id=None
    )
    other = SimpleNamespace(
        id="other", dashboard_id="phone", away_dashboard_id="phone-away", person_entity_id=None
    )
    assert resolver.away_board_for(tester) is None
    resolver.force_away("tester", True, 60)
    assert resolver.away_board_for(tester) == "phone-away"
    assert resolver.away_board_for(other) is None
    clock[0] += 61
    assert resolver.away_board_for(tester) is None


def test_presence_for_an_unknown_account_is_refused(admin_client: AdminClient) -> None:
    assert admin_client.post("/api/admin/test/presence", json={"user": "nobody"}).status_code == 404


def test_a_tv_test_chip_reaches_that_tv_only(admin_client: AdminClient, monkeypatch) -> None:
    from homeframe.tv import pubsub, tvs

    sent: list[tuple[str, dict]] = []

    async def send(tv_id, message):
        sent.append((tv_id, message))
        return True

    monkeypatch.setattr(pubsub.hub, "send", send)
    monkeypatch.setattr(tvs, "get", lambda tv_id: {"id": tv_id})
    camera = {"tv": "office", "kind": "camera", "camera": "front"}
    reply = admin_client.post("/api/admin/test/tv", json=camera)
    assert reply.status_code == 200, reply.text
    assert reply.json() == {"key": "test-tv-camera", "tvs": ["office"]}
    (tv_id, msg), = sent
    assert tv_id == "office" and msg["type"] == "command" and msg["action"] == "show_alert"
    assert msg["data"]["title"].startswith("Test camera") and msg["data"]["camera"] == "front"
    assert msg["data"]["actions"] == []
    nameless = {"tv": "office", "kind": "camera"}
    assert admin_client.post("/api/admin/test/tv", json=nameless).status_code == 400
    cleared = admin_client.post("/api/admin/test/tv/clear", json={"tv": "office"})
    assert cleared.status_code == 200
    kinds = ("info", "warn", "camera", "timer", "reminder")
    assert {m["data"]["key"] for _, m in sent[1:]} == {f"test-tv-{k}" for k in kinds}


def test_a_tv_test_chip_for_an_unknown_tv_is_a_404(admin_client: AdminClient) -> None:
    reply = admin_client.post("/api/admin/test/tv", json={"tv": "nowhere", "kind": "info"})
    assert reply.status_code == 404
