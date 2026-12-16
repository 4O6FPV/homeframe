"""The household report's API (#239; api/household_report.py).

Pinned:

- off by default, on a new house and after an upgrade; while off, nothing is
  recorded whatever happens in the house;
- the switch is the `household_report` feature (one switch, here and under
  Features), and it is audited;
- with it on: a screen's day, an update's result and a feature's use reach the
  7 and 30 day summaries;
- the tablet and phone app's own updates (a new version checking in) are
  counted for a room's app, never a person's own or a Pi's; e-ink displays
  are screens, online while they check in on time, and a TRMNL's new firmware
  is an update;
- "delete the report data" removes every day; the download names no screen;
- every route is an admin's; the demo's sample exists only on a demo.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

from homeframe.eink.store import EinkStore
from homeframe.system import household_report as hr
from tests.conftest import AdminClient, without_session

URL = "/api/household-report"


def _wall(admin: AdminClient, panel_id: str = "kitchen", name: str = "Kitchen wall") -> str:
    assert admin.post("/api/panels", json={"id": panel_id, "name": name}).status_code == 201
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def _beat(admin: AdminClient, token: str, **body) -> None:
    body = {"screen_state": "on", "agent_version": "0.7.1", **body}
    with without_session(admin) as anon:
        response = anon.post("/api/agent/report", json=body, headers={"X-Panel-Token": token})
    assert response.status_code == 200, response.text


def _files(app: FastAPI) -> list[str]:
    return app.state.ctx.household_report.days_kept()


def _sample(app: FastAPI) -> None:
    ctx = app.state.ctx
    ctx.household_report.sample(hr.screens_now(ctx))


def test_off_by_default_and_nothing_is_recorded(app: FastAPI, admin_client: AdminClient) -> None:
    token = _wall(admin_client)
    _beat(admin_client, token, restarts={"app": 1})
    found = admin_client.get(URL).json()
    assert found["enabled"] is False
    assert found["stays_local"] is True
    assert found["days_kept"] == 0 and found["since"] is None

    # A day in the life of the house, with the report off.
    _sample(app)
    _beat(admin_client, token, restarts={"app": 2})
    _sample(app)
    hr.used("music_mode")
    hr.used_service("light")
    hr.update_result("panel", "kitchen", ok=True)
    app.state.ctx.household_report.flush()

    assert _files(app) == []
    store = app.state.ctx.settings.store_dir / hr.COLLECTION
    assert not store.exists() or list(store.iterdir()) == []
    found = admin_client.get(URL).json()
    assert found["days_kept"] == 0
    assert found["periods"]["7"]["days_recorded"] == 0
    # The screen is listed (it exists), with no numbers.
    (row,) = found["periods"]["7"]["screens"]
    assert row["name"] == "Kitchen wall" and row["uptime_percent"] is None


def test_features_lists_it_switched_off(app: FastAPI, admin_client: AdminClient) -> None:
    # Opt-in in the registry: no migration or setup guide switches it on
    # (tests/unit/test_feature_gates.py holds that for every opt-in feature).
    _wall(admin_client)
    features = admin_client.get("/api/features").json()["features"]
    mine = next(f for f in features if f["id"] == hr.FEATURE_ID)
    assert mine["enabled"] is False
    assert admin_client.get(URL).json()["enabled"] is False


def test_switched_on_it_fills_in_and_the_summary_says_so(
    app: FastAPI, admin_client: AdminClient
) -> None:
    token = _wall(admin_client)
    _wall(admin_client, "hall", "Hall tablet")
    _beat(admin_client, token, restarts={"app": 1, "reboot": 0})
    switched = admin_client.put(URL, json={"enabled": True})
    assert switched.status_code == 200 and switched.json()["enabled"] is True
    assert "feature.switched" in [r.get("action") for r in app.state.ctx.audit.tail()]
    # One switch: Features says the same.
    features = admin_client.get("/api/features").json()["features"]
    assert next(f for f in features if f["id"] == hr.FEATURE_ID)["enabled"] is True

    _sample(app)  # the baseline
    _beat(admin_client, token, restarts={"app": 2, "reboot": 1})
    _sample(app)
    hr.used("music_mode")
    hr.used_service("light")
    hr.update_result("panel", "kitchen", ok=True)
    hr.update_result("panel", "kitchen", ok=False)

    found = admin_client.get(URL).json()
    assert found["days_kept"] == 1 and found["since"]
    for length in ("7", "30"):
        period = found["periods"][length]
        assert period["days_recorded"] == 1
        assert (period["screens_active"], period["screens_total"]) == (1, 2)
        by = {row["id"]: row for row in period["screens"]}
        assert by["kitchen"]["name"] == "Kitchen wall"
        assert by["kitchen"]["uptime_percent"] == 100.0
        assert by["kitchen"]["self_restarts"] == 1
        assert by["kitchen"]["watchdog_recoveries"] == 1
        assert by["kitchen"]["updates"] == {"tried": 2, "ok": 1}
        assert by["hall"]["uptime_percent"] == 0.0 and by["hall"]["active_days"] == 0
        features = {f["id"]: f for f in period["features"]}
        assert features["music_mode"]["uses"] == "few"
        assert features["boards"]["uses"] == "few" and features["boards"]["enabled"] is True
        assert features["intercom"]["uses"] == "none"
        assert features["weather"]["counted"] is False
        assert features["music_mode"]["help_article"]
        assert hr.FEATURE_ID not in features

    # Off again: what was kept stays, nothing more is counted.
    off = admin_client.put(URL, json={"enabled": False}).json()
    assert off["enabled"] is False and off["days_kept"] == 1
    hr.used("music_mode")
    _sample(app)
    again = admin_client.get(URL).json()
    assert again["periods"]["7"] == off["periods"]["7"]


def test_a_personal_phone_is_not_in_the_report(app: FastAPI, admin_client: AdminClient) -> None:
    _wall(admin_client)
    _wall(admin_client, "phone", "A phone")
    ctx = app.state.ctx
    phone = ctx.panels.get("phone")
    phone.use = "personal"
    ctx.panels.save(phone)
    assert [s.id for s in hr.screens_now(ctx)] == ["kitchen"]


def _on(admin: AdminClient) -> None:
    assert admin.put(URL, json={"enabled": True}).status_code == 200


def _updates(admin: AdminClient) -> dict[str, dict[str, int]]:
    rows = admin.get(URL).json()["periods"]["7"]["screens"]
    return {row["key"]: row["updates"] for row in rows}


def test_a_tablet_or_phone_app_update_is_counted_when_it_checks_in(
    app: FastAPI, admin_client: AdminClient
) -> None:
    tablet = _wall(admin_client, "hall", "Hall tablet")
    phone = _wall(admin_client, "door", "Door phone")
    pi = _wall(admin_client)
    _on(admin_client)
    _beat(admin_client, tablet, platform="android", agent_version="1.4.0")
    _beat(admin_client, phone, platform="ios", agent_version="1.0.0")
    _beat(admin_client, pi, agent_version="0.7.1")
    assert all(u == {"tried": 0, "ok": 0} for u in _updates(admin_client).values())

    _beat(admin_client, tablet, platform="android", agent_version="1.5.0")
    _beat(admin_client, phone, platform="ios", agent_version="1.1.0")
    _beat(admin_client, phone, platform="ios", agent_version="1.1.0")  # the same: no update
    # A Pi's update is counted where it ends (provision/updates.py), not twice.
    _beat(admin_client, pi, agent_version="0.7.2")
    found = _updates(admin_client)
    assert found["panel:hall"] == {"tried": 1, "ok": 1}
    assert found["panel:door"] == {"tried": 1, "ok": 1}
    assert found["panel:kitchen"] == {"tried": 0, "ok": 0}


def test_a_personal_phones_app_update_is_not_counted(
    app: FastAPI, admin_client: AdminClient
) -> None:
    token = _wall(admin_client, "phone", "A phone")
    ctx = app.state.ctx
    _on(admin_client)
    _beat(admin_client, token, platform="ios", agent_version="1.0.0")
    phone = ctx.panels.get("phone")
    phone.use = "personal"
    ctx.panels.save(phone)
    _beat(admin_client, token, platform="ios", agent_version="1.1.0")
    ctx.household_report.flush()
    assert all("panel:phone" not in day["screens"] for day in ctx.household_report.days(7))


def test_an_eink_display_is_a_screen_online_while_it_checks_in_on_time(
    app: FastAPI, admin_client: AdminClient
) -> None:
    ctx = app.state.ctx
    store = EinkStore(ctx.store)
    display, _key = store.create_esphome(name="Hall e-ink", model="waveshare_75_esp32")
    _on(admin_client)
    (screen,) = hr.screens_now(ctx)
    assert (screen.source, screen.name, screen.online) == ("eink", "Hall e-ink", False)

    display = store.touch(display, last_refresh_seconds=900)
    _sample(app)
    late = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    store.save(display.model_copy(update={"last_seen": late}))
    _sample(app)
    store.touch(store.get(display.id))
    _sample(app)

    (row,) = admin_client.get(URL).json()["periods"]["7"]["screens"]
    assert row["key"] == f"eink:{display.id}" and row["name"] == "Hall e-ink"
    assert row["active_days"] == 1 and row["uptime_percent"] == 66.7
    assert row["reconnects"] == 1 and row["self_restarts"] == 0


def test_a_trmnl_with_new_firmware_is_an_update(
    app: FastAPI, admin_client: AdminClient
) -> None:
    store = EinkStore(app.state.ctx.store)
    display, _key = store.create_esphome(name="Desk", model="waveshare_75_esp32")
    _on(admin_client)
    display = store.touch(display, firmware="1.8.17")  # the first one heard: not an update
    display = store.touch(display, firmware="1.8.17")
    display = store.touch(display, firmware="1.8.18")
    assert _updates(admin_client)[f"eink:{display.id}"] == {"tried": 1, "ok": 1}


def test_delete_removes_every_day(app: FastAPI, admin_client: AdminClient) -> None:
    _wall(admin_client)
    admin_client.put(URL, json={"enabled": True})
    report = app.state.ctx.household_report
    for day in hr.sample_days(hr._today(), ["panel:kitchen"], count=5):  # noqa: SLF001
        report.put_day(day)
    assert admin_client.get(URL).json()["days_kept"] == 5

    gone = admin_client.delete(f"{URL}/data")
    assert gone.status_code == 200
    assert gone.json()["days_kept"] == 0 and gone.json()["enabled"] is True
    assert _files(app) == []
    assert list((app.state.ctx.settings.store_dir / hr.COLLECTION).iterdir()) == []
    assert "household_report.delete" in [r.get("action") for r in app.state.ctx.audit.tail()]


def test_the_download_is_the_summary_with_no_screen_named(
    app: FastAPI, admin_client: AdminClient
) -> None:
    _wall(admin_client)
    admin_client.put(URL, json={"enabled": True})
    for day in hr.sample_days(hr._today(), ["panel:kitchen"], count=10):  # noqa: SLF001
        app.state.ctx.household_report.put_day(day)

    as_json = admin_client.get(f"{URL}/download").json()
    assert as_json["file_name"] == "homeframe-household-report.json"
    data = json.loads(as_json["file_text"])
    assert data["stays_local"] is True
    assert data["periods"]["30"]["screens"][0]["name"] == "screen-1"
    assert "Kitchen" not in as_json["file_text"] and "kitchen" not in as_json["file_text"]

    as_csv = admin_client.get(f"{URL}/download?format=csv").json()
    assert as_csv["file_name"] == "homeframe-household-report.csv"
    rows = list(csv.DictReader(io.StringIO(as_csv["file_text"])))
    assert rows[0]["section"] == "screen" and rows[0]["name"] == "screen-1"
    assert "itchen" not in as_csv["file_text"]
    assert admin_client.get(f"{URL}/download?format=xml").status_code == 422


def test_every_route_is_an_admins(app: FastAPI, admin_client: AdminClient) -> None:
    with without_session(admin_client) as anon:
        assert anon.get(URL).status_code in (401, 403)
        assert anon.get(f"{URL}/download").status_code in (401, 403)
        assert anon.put(URL, json={"enabled": True}).status_code in (401, 403)
        assert anon.delete(f"{URL}/data").status_code in (401, 403)
        assert anon.post(f"{URL}/demo-sample").status_code in (401, 403)
    assert admin_client.get(URL).json()["enabled"] is False


def test_the_demo_sample_exists_only_on_a_demo(
    app: FastAPI, admin_client: AdminClient, monkeypatch
) -> None:
    _wall(admin_client, "hall", "Hall tablet")
    assert admin_client.post(f"{URL}/demo-sample").status_code == 404
    assert _files(app) == []

    monkeypatch.setattr(app.state.ctx.settings, "demo_seed_key", "a-seed-key")
    assert admin_client.post(f"{URL}/demo-sample").json() == {"days": 30}
    found = admin_client.get(URL).json()
    assert found["days_kept"] == 30
    assert found["periods"]["30"]["screens_active"] == 1


def test_a_real_request_on_a_counted_route_is_counted(
    app: FastAPI, admin_client: AdminClient
) -> None:
    _wall(admin_client, "bedroom", "Bedroom")
    alarm = {"time": "07:00", "panels": ["bedroom"]}
    # Off: the alarm is made, and nothing is counted.
    assert admin_client.post("/api/alarms", json=alarm).status_code < 400
    assert _files(app) == []

    admin_client.put(URL, json={"enabled": True})
    assert admin_client.post("/api/alarms", json=alarm).status_code < 400
    assert admin_client.get("/api/alarms").status_code == 200  # looking is not a use
    app.state.ctx.household_report.flush()
    (day,) = app.state.ctx.household_report.days(1)
    assert day["features"] == {"alarms": 1}
