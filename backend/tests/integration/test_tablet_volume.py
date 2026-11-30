"""A tablet's sound levels (api/android.py, panels/android.py, models/panel.py
`TabletVolume`): replies, announcements, calls and alarms, each 0..100, saved
on the panel, set by the screen itself or the admin, sent to the app as a
`volume` directive and in its agent config.

Pinned:

- the reported media stream is still `percent`, and the levels open at what is
  saved, else at what the tablet reports, else (alarms) the house's default;
- a change is kept, merged, pushed with the media stream an older app follows,
  and served in `GET /api/agent/config` after a restart;
- the old one-level body is replies and announcements together;
- a screen sets only its own, and a Pi has none;
- a new alarm set without a volume rings at its screen's alarm level.
"""

from __future__ import annotations

from tests.conftest import AdminClient, without_session
from tests.integration.test_alarms_api import as_panel
from tests.integration.test_tablet_display import ANDROID, _config, _report, _tablet

UNSET = {"replies": None, "announcements": None, "calls": None, "alarms": None}


def test_the_reported_volume_is_kept_and_a_change_reaches_the_app(
    app, admin_client: AdminClient
) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID, media_volume=35, call_volume=70)
    answer = admin_client.get("/api/panels/hall/android/volume").json()
    assert answer["percent"] == 35
    # Nothing saved yet: the tablet's own streams, the house's alarm default.
    assert answer["levels"] == {"replies": 35, "announcements": 35, "calls": 70, "alarms": 80}
    assert _config(admin_client, token)["volume"] == UNSET
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    # The older sheet's one level: replies and announcements together.
    put = admin_client.put("/api/panels/hall/android/volume", json={"percent": 60})
    assert put.status_code == 200, put.text
    levels = {"replies": 60, "announcements": 60, "calls": 70, "alarms": None}
    assert put.json() == {"percent": 60, "levels": levels}
    assert sent == [{"type": "volume", "percent": 60, "levels": levels}]
    assert (
        admin_client.put("/api/panels/hall/android/volume", json={"percent": 101}).status_code
        == 422
    )
    assert admin_client.put("/api/panels/hall/android/volume", json={}).status_code == 422


def test_each_level_is_kept_merged_pushed_and_served_after_a_restart(
    app, admin_client: AdminClient
) -> None:
    token = _tablet(admin_client)
    _report(admin_client, token, **ANDROID, media_volume=40)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    put = admin_client.put("/api/panels/hall/android/volume", json={"replies": 25})
    assert put.status_code == 200, put.text
    # The rest saved as they sounded; the stream is the louder of the two.
    first = {"replies": 25, "announcements": 40, "calls": None, "alarms": None}
    assert put.json() == {"percent": 40, "levels": first}
    put = admin_client.put(
        "/api/panels/hall/android/volume", json={"announcements": 15, "calls": 90, "alarms": 30}
    )
    levels = {"replies": 25, "announcements": 15, "calls": 90, "alarms": 30}
    assert put.json() == {"percent": 25, "levels": levels}
    assert sent[-1] == {"type": "volume", "percent": 25, "levels": levels}
    # Kept on the panel: the listing, the sheet, and the app's config.
    assert admin_client.get("/api/panels/hall").json()["tablet_volume"] == levels
    assert admin_client.get("/api/panels/hall/android/volume").json()["levels"] == levels
    assert _config(admin_client, token)["volume"] == levels
    # A later report of the stream does not move what is saved.
    _report(admin_client, token, **ANDROID, media_volume=100)
    assert admin_client.get("/api/panels/hall/android/volume").json()["levels"] == levels
    # Each one checked.
    assert (
        admin_client.put("/api/panels/hall/android/volume", json={"calls": -1}).status_code
        == 422
    )


def test_a_level_alone_with_nothing_reported_sends_no_stream(
    app, admin_client: AdminClient
) -> None:
    token = _tablet(admin_client)
    sent = []
    app.state.ctx.directives.subscribe("hall", sent.append, kind="agent")
    put = admin_client.put("/api/panels/hall/android/volume", json={"calls": 50})
    assert put.json() == {"percent": None, "levels": {**UNSET, "calls": 50}}
    # No `percent`: an older app ignores it rather than going silent.
    assert sent == [{"type": "volume", "levels": {**UNSET, "calls": 50}}]
    assert _config(admin_client, token)["volume"] == {**UNSET, "calls": 50}


def test_a_screen_sets_only_its_own_and_a_pi_has_none(admin_client: AdminClient) -> None:
    token = _tablet(admin_client)
    _tablet(admin_client, "kitchen", android=False)
    with without_session(admin_client) as anon:
        mine = as_panel(anon, token)
        own = anon.put("/api/panels/hall/android/volume", json={"replies": 20}, headers=mine)
        assert own.status_code == 200
        assert anon.get("/api/panels/hall/android/volume", headers=mine).json()["levels"][
            "replies"] == 20
        assert (
            anon.put(
                "/api/panels/kitchen/android/volume", json={"percent": 20}, headers=mine
            ).status_code
            == 403
        )
    assert admin_client.get("/api/panels/kitchen/android/volume").status_code == 409
    assert admin_client.put(
        "/api/panels/kitchen/android/volume", json={"alarms": 20}
    ).status_code == 409
    assert "volume" not in _config(admin_client, _token(admin_client, "kitchen"))


def _token(admin: AdminClient, panel_id: str) -> str:
    return admin.post(f"/api/panels/{panel_id}/token").json()["token"]


def test_a_new_alarm_without_a_volume_rings_at_its_screens_level(
    admin_client: AdminClient,
) -> None:
    token = _tablet(admin_client)
    assert admin_client.put(
        "/api/panels/hall/android/volume", json={"alarms": 35}
    ).status_code == 200
    with without_session(admin_client) as anon:
        made = anon.post("/api/alarms", json={"time": "06:45", "panels": ["hall"]},
                         headers=as_panel(anon, token))
        assert made.status_code == 200, made.text
        assert made.json()["alarms"][-1]["volume"] == 35
    # Its own volume wins, and the house default stays under the screen's.
    assert admin_client.put("/api/alarms/defaults", json={"volume": 90}).status_code == 200
    own = admin_client.post(
        "/api/alarms", json={"time": "07:00", "panels": ["hall"], "volume": 60}
    ).json()["alarms"][-1]
    assert own["volume"] == 60
    plain = admin_client.post(
        "/api/alarms", json={"time": "07:15", "panels": ["hall"]}
    ).json()["alarms"][-1]
    assert plain["volume"] == 35
    # A level under an alarm's quietest is that quietest.
    admin_client.put("/api/panels/hall/android/volume", json={"alarms": 0})
    quiet = admin_client.post(
        "/api/alarms", json={"time": "07:30", "panels": ["hall"]}
    ).json()["alarms"][-1]
    assert quiet["volume"] == 10
