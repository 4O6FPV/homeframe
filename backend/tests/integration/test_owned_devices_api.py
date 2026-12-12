"""Devices people already own (#148), through the admin's API: the guide's
catalog, and a screen linked to its device and its own relays."""

from __future__ import annotations

from tests.conftest import AdminClient, without_session


def test_the_guide_lists_every_device_with_its_limits_for_an_admin_only(
    admin_client: AdminClient,
) -> None:
    body = admin_client.get("/api/owned-devices")
    assert body.status_code == 200, body.text
    data = body.json()
    ids = [d["id"] for d in data["devices"]]
    assert {"nspanel_pro", "shelly_wall_display_xl", "frameo_11"} <= set(ids)
    assert all(d["level"] == "beta" and d["limits"] and d["sources"] for d in data["devices"])
    assert [r["client"] for r in data["readers"]] == ["kindle", "kobo", "koreader"]
    assert all(r["models"] and r["url"].startswith("https://") for r in data["readers"])
    assert data["min_android"] == "Android 11" and data["min_webview"] == 93
    with without_session(admin_client) as raw:
        assert raw.get("/api/owned-devices").status_code == 401


def test_a_screen_is_linked_to_its_device_and_its_own_relays(admin_client: AdminClient) -> None:
    made = admin_client.post("/api/panels", json={"id": "hall", "name": "Hall"})
    assert made.status_code == 201, made.text
    assert made.json()["panel"]["device_model"] is None
    assert made.json()["panel"]["own_entities"] == []

    def patch(**body):
        return admin_client.patch("/api/panels/hall", json=body)

    saved = patch(device_model="shelly_wall_display_xl",
                  own_entities=["switch.hall_display", "event.hall_display_button_1"])
    assert saved.status_code == 200, saved.text
    assert saved.json()["device_model"] == "shelly_wall_display_xl"
    assert saved.json()["own_entities"] == ["switch.hall_display", "event.hall_display_button_1"]

    assert patch(device_model="a_toaster").status_code == 422
    refused = patch(own_entities=["lock.front_door"])
    assert refused.status_code == 422 and "relay, button or sensor" in refused.text
    # Cleared again: null for the device, an empty list for the relays.
    cleared = patch(device_model=None, own_entities=[])
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["device_model"] is None and cleared.json()["own_entities"] == []


def test_a_device_that_must_keep_its_home_app_is_never_made_homeframes(
    admin_client: AdminClient, monkeypatch
) -> None:
    """A Shelly Wall Display: another home app "effectively bricks the device"
    (Shelly's changelog). Refused before a single ADB command is sent."""
    from homeframe.tv import adb

    sent: list[str] = []

    async def record(*args, **kwargs):
        sent.append(str(args))
        raise AssertionError("nothing may be sent to the display")

    for name in ("shell", "set_home_activity"):
        monkeypatch.setattr(adb, name, record)
    assert admin_client.post("/api/panels", json={"id": "hall", "name": "Hall"}).status_code == 201
    assert admin_client.patch(
        "/api/panels/hall", json={"device_model": "shelly_wall_display_xl"}).status_code == 200
    target = {"ip": "192.0.2.44", "port": 5555}
    for route in ("home", "device-owner"):
        refused = admin_client.post(f"/api/panels/hall/android/{route}", json=target)
        assert refused.status_code == 409, refused.text
        assert "must keep its maker's own home screen" in refused.text
    assert sent == []
