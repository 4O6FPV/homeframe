"""House-wide appearance, and the clock format in particular.

Every clock in the runtime formatted with an empty locale — "whatever the browser
thinks" — so the desk panel showed 16:32 while a browser on the same page showed
3:17 PM, and both were correct by that rule. Nobody had chosen either.
"""

from __future__ import annotations

import pytest

from tests.conftest import AdminClient
from tests.doubles.boards import window_pages


def test_defaults_to_us_english_and_its_twelve_hour_clock(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/appearance").json()
    # None: as the language writes it, and the language is US English.
    assert body["hour12"] is None
    assert body["locale"] == "en-US"
    assert (body["temperature_unit"], body["distance_unit"]) == ("auto", "auto")


def test_the_design_languages_own_colours_are_the_defaults(
    admin_client: AdminClient,
) -> None:
    """If these drift from DESIGN-LANGUAGE.md, one of the two is wrong."""
    body = admin_client.get("/api/appearance").json()
    assert body["accent_light"] == "#c97a10"
    assert body["accent_dark"] == "#eda63f"
    # The "nothing brighter than 70%" rule as a color: a warm gray, not white.
    assert body["night_ink"] == "#b9ab95"


def test_saving_survives_a_round_trip(admin_client: AdminClient) -> None:
    current = admin_client.get("/api/appearance").json()
    saved = admin_client.put(
        "/api/appearance", json={**current, "hour12": False, "show_seconds": True}
    )

    assert saved.status_code == 200, saved.text
    again = admin_client.get("/api/appearance").json()
    assert again["hour12"] is False
    assert again["show_seconds"] is True


def test_null_means_follow_the_device(admin_client: AdminClient) -> None:
    """The old behavior stays reachable for anyone who wants it."""
    current = admin_client.get("/api/appearance").json()
    admin_client.put("/api/appearance", json={**current, "hour12": None})

    assert admin_client.get("/api/appearance").json()["hour12"] is None


def test_saving_reports_how_many_panels_it_reached(admin_client: AdminClient) -> None:
    """A change that reached no panel is something the user needs told, rather
    than left to discover at a wall. The runtime reads this once per boot."""
    current = admin_client.get("/api/appearance").json()
    body = admin_client.put("/api/appearance", json=current).json()

    assert "panels_reloaded" in body


@pytest.mark.adversarial
def test_a_colour_that_is_not_a_colour_is_refused(admin_client: AdminClient) -> None:
    """Rather than reaching a stylesheet and rendering as nothing."""
    current = admin_client.get("/api/appearance").json()
    for bad in ("red", "#fff", "c97a10", "#gggggg", ""):
        response = admin_client.put("/api/appearance", json={**current, "accent_light": bad})
        assert response.status_code == 422, f"{bad!r} was accepted"


@pytest.mark.adversarial
def test_a_panel_can_read_it_but_not_write_it(admin_client: AdminClient) -> None:
    """A panel styles itself, so it must be able to ask — with a device token, not
    a session. It must not be able to restyle the house."""
    admin_client.put("/api/dashboards/k", json={
        "id": "k", "name": "K", "profile_id": "pi-15in-1080p",
        "pages": window_pages(),
    })
    admin_client.post("/api/dashboards/k/publish")
    created = admin_client.post("/api/panels", json={"id": "p", "name": "P", "dashboard_id": "k"})
    token = created.json()["token"]

    read = admin_client.raw.get("/api/appearance", headers={"X-Panel-Token": token})
    assert read.status_code == 200

    write = admin_client.raw.put(
        "/api/appearance",
        json=read.json(),
        headers={"X-Panel-Token": token},
    )
    assert write.status_code in (401, 403)


def test_the_house_has_no_sleep_entity_until_one_is_chosen(admin_client: AdminClient) -> None:
    """No helper name is assumed: the windows, faces and TVs go by their clocks until set."""
    current = admin_client.get("/api/appearance").json()
    assert current["sleep_entity"] is None
    saved = admin_client.put(
        "/api/appearance", json={**current, "sleep_entity": " input_select.house_sleep "}
    )
    assert saved.json()["sleep_entity"] == "input_select.house_sleep"
    again = admin_client.get("/api/appearance").json()
    bad = admin_client.put("/api/appearance", json={**again, "sleep_entity": "not an entity"})
    assert bad.status_code == 422
    cleared = admin_client.put("/api/appearance", json={**again, "sleep_entity": ""})
    assert cleared.json()["sleep_entity"] is None


def test_high_contrast_follows_the_device_unless_turned_off(admin_client: AdminClient) -> None:
    current = admin_client.get("/api/appearance").json()
    assert current["auto_high_contrast"] is True
    saved = admin_client.put("/api/appearance", json={**current, "auto_high_contrast": False})
    assert saved.status_code == 200, saved.text
    assert admin_client.get("/api/appearance").json()["auto_high_contrast"] is False
