"""The morning briefs API (api/briefs.py): briefs as objects, in shadow mode only,
the words they would say and their shadow log. Made-up people throughout.
"""

from __future__ import annotations

from homeframe.brief.shadow import shadow_of


def _create(admin_client, **body):
    response = admin_client.post(
        "/api/briefs", json={"name": "Alex's mornings", "people": ["person.alex"], **body}
    )
    assert response.status_code == 201, response.text
    return response.json()["brief"]


def test_briefs_are_admin_only(admin_client) -> None:
    admin_client.raw.cookies.clear()
    assert admin_client.raw.get("/api/briefs").status_code == 401


def test_create_list_edit_delete(admin_client) -> None:
    brief = _create(admin_client)
    assert brief["id"] == "alex-s-mornings" and brief["mode"] == "shadow"
    listed = admin_client.get("/api/briefs").json()["briefs"]
    assert [b["id"] for b in listed] == [brief["id"]]

    brief["speaks"]["on"] = True
    saved = admin_client.put(f"/api/briefs/{brief['id']}", json=brief)
    assert saved.status_code == 200, saved.text
    assert saved.json()["brief"]["speaks"]["on"] is True
    assert saved.json()["brief"]["revision"] == brief["revision"] + 1

    stale = admin_client.put(f"/api/briefs/{brief['id']}", json=brief)
    assert stale.status_code == 409

    assert admin_client.delete(f"/api/briefs/{brief['id']}").status_code == 204
    assert admin_client.get(f"/api/briefs/{brief['id']}").status_code == 404


def test_a_second_brief_with_the_same_name_gets_its_own_id(admin_client) -> None:
    first, second = _create(admin_client), _create(admin_client)
    assert first["id"] != second["id"]


def test_live_mode_is_refused_until_the_shadow_week_matches(admin_client) -> None:
    brief = _create(admin_client)
    response = admin_client.put(f"/api/briefs/{brief['id']}", json={**brief, "mode": "live"})
    assert response.status_code == 409
    assert "shadow" in response.json()["detail"].lower()


def test_a_bad_brief_is_refused_with_a_sentence(admin_client) -> None:
    brief = _create(admin_client)
    brief["when"]["start"], brief["when"]["end"] = "10:00", "06:00"
    response = admin_client.put(f"/api/briefs/{brief['id']}", json=brief)
    assert response.status_code == 422


def test_the_preview_says_the_words_and_what_would_happen_now(admin_client) -> None:
    brief = _create(admin_client)
    preview = admin_client.get(f"/api/briefs/{brief['id']}/preview").json()
    assert preview["person"] == "person.alex"
    assert preview["words"]["full"].startswith("Good morning, Alex")
    assert preview["words"]["short"].startswith("Good morning, Alex")
    assert isinstance(preview["now"]["would"], bool) and preview["now"]["sentence"]


def test_the_shadow_log_reads_newest_first(admin_client, app) -> None:
    brief = _create(admin_client)
    runner = shadow_of(app.state.ctx)
    runner._append(
        brief["id"],
        {
            "kind": "homeframe",
            "at": "2026-11-02T06:42:00-05:00",
            "date": "2026-11-02",
            "would": True,
            "person": "person.alex",
            "sentence": "Would brief Alex at 6:42.",
        },
    )
    runner._append(
        brief["id"],
        {
            "kind": "home_assistant",
            "at": "2026-11-02T06:44:00-05:00",
            "date": "2026-11-02",
            "person": "person.alex",
            "sentence": "Home Assistant briefed Alex at 6:44.",
        },
    )
    shadow = admin_client.get(f"/api/briefs/{brief['id']}/shadow").json()
    assert [e["kind"] for e in shadow["entries"]] == ["home_assistant", "homeframe"]
    assert shadow["summary"] == {"mornings": 1, "matched": 1}


def test_import_with_no_home_assistant_finds_nothing(admin_client) -> None:
    found = admin_client.get("/api/briefs/import").json()
    assert found == {"found": [], "people": {}}
    added = admin_client.post("/api/briefs/import")
    assert added.status_code == 200
    assert added.json() == {"added": [], "kept": [], "people": []}


def test_the_summary_reads_the_last_week_and_a_brief_for_everyone(admin_client, app) -> None:
    brief = _create(admin_client)
    runner = shadow_of(app.state.ctx)
    for day in range(1, 10):
        date = f"2026-11-{day:02d}"
        runner._append(
            brief["id"],
            {
                "kind": "homeframe",
                "at": f"{date}T06:42:00-05:00",
                "date": date,
                "would": True,
                "person": "person.alex",
                "sentence": "x",
            },
        )
        runner._append(
            brief["id"],
            {
                "kind": "home_assistant",
                "at": f"{date}T06:50:00-05:00",
                "date": date,
                "person": None,
                "sentence": "y",
            },
        )
    shadow = admin_client.get(f"/api/briefs/{brief['id']}/shadow").json()
    assert shadow["summary"] == {"mornings": 7, "matched": 7}


def test_mode_left_out_is_shadow(admin_client) -> None:
    brief = _create(admin_client)
    del brief["mode"]
    assert admin_client.put(f"/api/briefs/{brief['id']}", json=brief).status_code == 200


def test_a_start_with_no_sensor_is_refused_in_words(admin_client) -> None:
    brief = _create(admin_client)
    brief["when"]["triggers"] = [{"kind": "awake"}]
    response = admin_client.put(f"/api/briefs/{brief['id']}", json=brief)
    assert response.status_code == 422
    assert response.json()["detail"] == "Pick a sensor for each start."
