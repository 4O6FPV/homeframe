"""GET /api/integrations and Test (api/integrations.py, #132): every service,
set up or not, with no secret in any answer."""

from __future__ import annotations

import json

from tests.conftest import without_session

# Made up, to prove a key never leaves the server.
KEY = "immich-secret-key-0123456789abcdef"  # gitleaks:allow


def _by_id(body: dict) -> dict[str, dict]:
    return {entry["id"]: entry for entry in body["integrations"]}


def test_a_fresh_house_lists_every_service_not_set_up(admin_client):
    body = admin_client.get("/api/integrations").json()
    found = _by_id(body)
    for wanted in ("home_assistant", "immich", "music_assistant", "plex", "frigate", "overseerr",
                   "mealie", "calendar_google", "calendar_microsoft", "calendar_links", "weather",
                   "mqtt", "icloud", "nextcloud", "caldav", "todoist", "microsoft_todo",
                   "paperless"):
        assert wanted in found, wanted
        assert found[wanted]["set_up"] is False and found[wanted]["state"] == "off"
        assert found[wanted]["fix"].startswith("#/")
    assert body["broken_on_screens"] == []


def test_a_set_up_immich_says_its_state_and_its_tested_range_never_its_key(admin_client, app):
    # Saved straight to the store: the form's Save would ask Immich itself.
    app.state.ctx.immich_config.save("http://immich.example.com:2283", api_key=KEY, verified=False)
    app.state.ctx.status.report("immich", "degraded", "Immich refused the API key")
    body = admin_client.get("/api/integrations").json()
    immich = _by_id(body)["immich"]
    assert immich["set_up"] is True and immich["state"] == "problem"
    assert immich["problem"] == {"code": "refused"}
    assert immich["host"] == "immich.example.com:2283"
    assert immich["since"] is not None
    assert immich["compat"]["newest"]  # the table's newest tested release
    assert immich["powers"] == [{"what": "photos_none"}]  # no screen rests on Immich yet
    assert KEY not in json.dumps(body)


def test_test_asks_the_service_now(admin_client, app, monkeypatch):
    config = app.state.ctx.immich_config
    config.save("http://immich.example.com:2283", api_key=KEY, verified=False)

    async def refused():
        return {"ok": False, "error": "Immich refused the API key"}

    monkeypatch.setattr(config, "test", refused)
    answer = admin_client.post("/api/integrations/immich/test")
    assert answer.status_code == 200, answer.text
    immich = answer.json()["integration"]
    assert immich["state"] == "problem" and immich["problem"]["code"] == "refused"
    assert immich["checked_at"] is not None
    assert KEY not in answer.text
    # The re-probe's board follows, so Home and the features agree.
    assert app.state.ctx.status.get("immich").state == "degraded"


def test_unknown_and_signed_out(admin_client):
    assert admin_client.post("/api/integrations/nothing/test").status_code == 404
    with without_session(admin_client) as anonymous:
        assert anonymous.get("/api/integrations").status_code == 401
