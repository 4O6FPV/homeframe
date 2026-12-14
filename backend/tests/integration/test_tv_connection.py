"""The TVs' setup settings live in the admin, not the environment (Phase 5, 2026-10-30).

What a TV is told when it is deployed — this server's address on the TVs'
network, Home Assistant's address and the token for its direct fallback — is
stored like every other connection; the token never comes back over the API.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from homeframe.tv.connection import TvConnectionStore


@pytest.fixture(autouse=True)
def tv_data(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMEFRAME_TV_DATA", str(tmp_path / "tv"))


def test_the_address_and_token_are_stored_and_the_token_never_returned(admin_client) -> None:
    saved = admin_client.put(
        "/api/tv-hub/connection",
        json={"lan_url": "http://192.0.2.120:8520/", "ha_token": "secret-ha"},
    )

    assert saved.status_code == 200, saved.text
    body = admin_client.get("/api/tv-hub/connection").json()
    assert body["lan_url"] == "http://192.0.2.120:8520"
    assert body["has_ha_token"] is True
    assert "secret-ha" not in admin_client.get("/api/tv-hub/connection").text


def test_saving_without_a_token_keeps_it_and_empty_removes_it(admin_client) -> None:
    admin_client.put("/api/tv-hub/connection", json={"lan_url": "http://a:8520", "ha_token": "t"})

    admin_client.put("/api/tv-hub/connection", json={"lan_url": "http://b:8520"})
    assert admin_client.get("/api/tv-hub/connection").json()["has_ha_token"] is True

    admin_client.put("/api/tv-hub/connection", json={"lan_url": "http://b:8520", "ha_token": ""})
    assert admin_client.get("/api/tv-hub/connection").json()["has_ha_token"] is False


def test_an_address_without_a_scheme_is_refused(admin_client) -> None:
    out = admin_client.put("/api/tv-hub/connection", json={"lan_url": "192.0.2.120:8520"})

    assert out.status_code == 422
    assert "http://" in out.json()["detail"]


def test_the_environment_is_adopted_once(app, tmp_path, monkeypatch) -> None:
    connection: TvConnectionStore = app.state.ctx.tv_connection
    token = tmp_path / "ha-tv-token"
    token.write_text("from-file\n")
    monkeypatch.setenv("HUB_LAN_URL", "http://192.0.2.10:8520")

    assert connection.adopt_environment(str(token)) is True
    assert (connection.lan_url(), connection.ha_token()) == (
        "http://192.0.2.10:8520",
        "from-file",
    )

    monkeypatch.setenv("HUB_LAN_URL", "http://elsewhere:8520")
    assert connection.adopt_environment(str(token)) is False
    assert connection.lan_url() == "http://192.0.2.10:8520"


def test_the_bridge_token_and_activity_webhook_are_set_in_the_admin(admin_client, app) -> None:
    """They were hand-made files in the TVs' data folder; now Setup → TVs."""
    saved = admin_client.put(
        "/api/tv-hub/connection",
        json={"lan_url": "http://a:8520", "bridge_token": "bridge-secret",
              "activity_webhook": "abc123"},
    )
    assert saved.status_code == 200, saved.text
    body = admin_client.get("/api/tv-hub/connection")
    assert body.json()["has_bridge_token"] is True
    assert body.json()["has_activity_webhook"] is True
    assert "bridge-secret" not in body.text and "abc123" not in body.text

    from homeframe.tv import tv_api

    tv_api.connection = app.state.ctx.tv_connection
    try:
        tv_api._bridge_ok("bridge-secret")  # noqa: SLF001 - the check itself
        with pytest.raises(HTTPException):
            tv_api._bridge_ok("guess")  # noqa: SLF001
    finally:
        tv_api.connection = None

    admin_client.put(
        "/api/tv-hub/connection", json={"lan_url": "http://a:8520", "bridge_token": ""}
    )
    assert admin_client.get("/api/tv-hub/connection").json()["has_bridge_token"] is False


def test_a_webhook_id_that_is_not_one_is_refused(admin_client) -> None:
    out = admin_client.put(
        "/api/tv-hub/connection", json={"lan_url": "http://a:8520", "activity_webhook": "a/b"}
    )
    assert out.status_code == 422


def test_the_old_files_are_adopted_once(app, tmp_path) -> None:
    connection: TvConnectionStore = app.state.ctx.tv_connection
    bridge, webhook = tmp_path / "bridge-token", tmp_path / "activity-webhook"
    bridge.write_text("from-file\n")
    webhook.write_text("hook\n")

    assert connection.adopt_files(str(bridge), str(webhook)) == [
        "tv.bridge_token", "tv.activity_webhook",
    ]
    assert (connection.bridge_token(), connection.activity_webhook()) == ("from-file", "hook")
    bridge.write_text("changed\n")
    assert connection.adopt_files(str(bridge), str(webhook)) == []
    assert connection.bridge_token() == "from-file"


def test_the_tvs_calendar_words_become_the_houses_once(app) -> None:
    appearance = app.state.ctx.appearance

    assert appearance.adopt_calendar_hide(["Sam working", "sam working", " "]) is True
    assert appearance.get().calendar_hide == ["sam working"]

    assert appearance.adopt_calendar_hide(["something else"]) is False
    assert appearance.get().calendar_hide == ["sam working"]


def test_a_tv_is_sent_the_houses_words_on_top_of_its_own(app, monkeypatch) -> None:
    import asyncio
    import json

    from homeframe.tv import tv_api

    appearance = app.state.ctx.appearance
    saved = appearance.get()
    saved.calendar_hide = ["sam working"]
    appearance.save(saved)
    monkeypatch.setattr(tv_api, "appearance", appearance)
    monkeypatch.setattr(tv_api, "screensavers", app.state.ctx.screensavers)
    tv = {
        "id": "office",
        "room": "office",
        "name": "Office",
        "config": json.dumps({"calendar_hide": ["dentist"], "notes": False}),
    }

    bundle = asyncio.run(tv_api.bundle_for(tv))

    assert bundle["config"]["calendar_hide"] == ["sam working", "dentist"]


def test_a_tv_is_sent_the_houses_trip_and_nothing_without_one(app, monkeypatch) -> None:
    import asyncio
    import json

    from homeframe.tv import tv_api

    monkeypatch.setattr(tv_api, "appearance", app.state.ctx.appearance)
    monkeypatch.setattr(tv_api, "screensavers", app.state.ctx.screensavers)
    tv = {"id": "office", "room": "office", "name": "Office",
          "config": json.dumps({"notes": False})}
    assert "trip" not in asyncio.run(tv_api.bundle_for(tv))

    async def trip():
        return {"text": "Vietnam in 4 days", "name": "Vietnam", "phase": "before"}

    monkeypatch.setattr(tv_api, "trip_countdown", trip)
    assert asyncio.run(tv_api.bundle_for(tv))["trip"]["text"] == "Vietnam in 4 days"


def test_a_tv_is_sent_official_weather_alerts_only_when_it_shows_them(app, monkeypatch) -> None:
    """#240: off for every TV until its editor turns it on, and absent with no alert."""
    import asyncio
    import json
    from types import SimpleNamespace

    from homeframe.tv import tv_api
    from homeframe.tv.weather_alerts import TvWeatherAlerts

    alerts: list[dict] = []
    local = SimpleNamespace(official_alerts=lambda: alerts)
    service = TvWeatherAlerts(SimpleNamespace(local=local))
    monkeypatch.setattr(tv_api, "appearance", app.state.ctx.appearance)
    monkeypatch.setattr(tv_api, "screensavers", app.state.ctx.screensavers)
    monkeypatch.setattr(tv_api, "weather_alerts", service.for_tv)

    def tv(**cfg) -> dict:
        return {"id": "office", "room": "office", "name": "Office",
                "config": json.dumps({"notes": False, **cfg})}

    assert "weather_alerts" not in asyncio.run(tv_api.bundle_for(tv(weather_alerts=True)))
    alerts.append({"event": "Winter Storm Warning", "severity": "severe", "headline": "Snow",
                   "until": "2026-12-11T20:00:00+00:00", "description": "Heavy snow."})
    assert "weather_alerts" not in asyncio.run(tv_api.bundle_for(tv()))
    sent = asyncio.run(tv_api.bundle_for(tv(weather_alerts=True)))["weather_alerts"]
    assert sent == [{"event": "Winter Storm Warning", "severity": "severe", "headline": "Snow",
                     "until": "2026-12-11T20:00:00+00:00", "sender": "",
                     "description": "Heavy snow.", "instruction": ""}]
