"""Cover travel limits.

The Big Main Window sits at 83 and calls itself open. The whole point of this is
that nothing the panel sends can drive it past that — including the "open all"
button, which is the part a slider-only clamp would miss, because `open_cover`
takes no argument and means *fully*.
"""

from __future__ import annotations

from homeframe.models.limits import CoverLimits, PositionRange
from tests.conftest import AdminClient, without_session


def body(minimum: int, maximum: int, per_entity: dict | None = None) -> dict:
    return {
        "default": {"min": minimum, "max": maximum},
        "per_entity": per_entity or {},
    }


# --- the range itself ------------------------------------------------------


def test_a_range_clamps_both_ends() -> None:
    span = PositionRange(min=20, max=83)
    assert span.clamp(100) == 83
    assert span.clamp(0) == 20
    assert span.clamp(50) == 50


def test_the_range_is_also_the_scale() -> None:
    # A blind limited to 20-83 is not one showing 20-83% of a full track:
    # dragging the card to the top should mean *its* top, so the number on the
    # card is the number you set.
    span = PositionRange(min=20, max=83)
    assert span.from_visible(100) == 83
    assert span.from_visible(0) == 20
    assert span.from_visible(50) == 52  # halfway between 20 and 83

    assert span.to_visible(83) == 100
    assert span.to_visible(20) == 0
    assert span.to_visible(52) == 51


def test_an_unlimited_range_is_the_identity() -> None:
    # The overwhelmingly common case has to cost nothing and change nothing.
    span = PositionRange()
    assert span.limited is False
    for value in (0, 37, 100):
        assert span.from_visible(value) == value
        assert span.to_visible(value) == value


def test_a_backwards_range_is_swapped_rather_than_refused() -> None:
    # A typo with an obvious intent. Rejecting it means an error message where
    # a working blind would do.
    span = PositionRange(min=90, max=10)
    assert (span.min, span.max) == (10, 90)


def test_a_pinned_cover_does_not_divide_by_zero() -> None:
    span = PositionRange(min=50, max=50)
    assert span.from_visible(70) == 50
    assert span.to_visible(50) == 100
    assert span.to_visible(10) == 0


def test_a_position_that_is_not_there_stays_that_way() -> None:
    assert PositionRange(min=20, max=80).to_visible(None) is None


# --- storage ----------------------------------------------------------------


def test_an_unconfigured_install_reports_no_limits(admin_client: AdminClient) -> None:
    # The same shape as "limits of 0-100", which saves every caller a null check.
    limits = admin_client.get("/api/cover-limits").json()
    assert limits["default"] == {"min": 0, "max": 100}
    assert limits["per_entity"] == {}


def test_a_default_applies_to_every_cover(admin_client: AdminClient) -> None:
    admin_client.put("/api/cover-limits", json=body(0, 83))
    stored = CoverLimits.model_validate(admin_client.get("/api/cover-limits").json())
    assert stored.for_entity("cover.anything").max == 83


def test_one_cover_may_disagree_with_the_default(admin_client: AdminClient) -> None:
    # Most houses have one answer for every blind and one blind that does not
    # agree with it.
    admin_client.put(
        "/api/cover-limits",
        json=body(0, 83, {"cover.skylight": {"min": 0, "max": 40}}),
    )
    stored = CoverLimits.model_validate(admin_client.get("/api/cover-limits").json())
    assert stored.for_entity("cover.skylight").max == 40
    assert stored.for_entity("cover.big_main_window").max == 83


def test_limits_survive_a_round_trip(admin_client: AdminClient) -> None:
    admin_client.put("/api/cover-limits", json=body(15, 83, {"cover.a": {"min": 5, "max": 50}}))
    again = admin_client.get("/api/cover-limits").json()
    assert again["default"] == {"min": 15, "max": 83}
    assert again["per_entity"]["cover.a"] == {"min": 5, "max": 50}


def test_a_limit_can_be_removed(admin_client: AdminClient) -> None:
    admin_client.put("/api/cover-limits", json=body(0, 83, {"cover.a": {"min": 0, "max": 40}}))
    admin_client.put("/api/cover-limits", json=body(0, 100))
    stored = admin_client.get("/api/cover-limits").json()
    assert stored["per_entity"] == {}
    assert stored["default"] == {"min": 0, "max": 100}


# --- what it refuses --------------------------------------------------------


def test_only_covers_may_be_limited(admin_client: AdminClient) -> None:
    response = admin_client.put(
        "/api/cover-limits", json=body(0, 83, {"light.kitchen": {"min": 0, "max": 50}})
    )
    assert response.status_code == 422
    assert "not a cover" in response.json()["detail"]


def test_a_position_outside_the_scale_is_refused(admin_client: AdminClient) -> None:
    assert admin_client.put("/api/cover-limits", json=body(0, 140)).status_code == 422
    assert admin_client.put("/api/cover-limits", json=body(-5, 80)).status_code == 422


# --- who may do what --------------------------------------------------------


def test_a_panel_can_read_limits_but_not_set_them(admin_client: AdminClient) -> None:
    # The clamp happens where the service call is made, so a panel needs these.
    admin_client.put("/api/cover-limits", json=body(0, 83))
    created = admin_client.post("/api/panels", json={"id": "k", "name": "K"}).json()
    headers = {"X-Panel-Token": created["token"]}

    with without_session(admin_client) as anon:
        read = anon.get("/api/cover-limits", headers=headers)
        write = anon.put("/api/cover-limits", headers=headers, json=body(0, 10))

    assert read.status_code == 200
    assert read.json()["default"]["max"] == 83
    assert write.status_code in (401, 403)
