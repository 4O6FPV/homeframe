"""Touch targets are physical, not pixel (#100).

The approved design language, verbatim: "44px on a 15in 1080p panel and 44px on a
5in 800x480 are wildly different objects. The unit is millimetres of glass: ~9mm
minimum, resolved per panel from its declared physical size."

DeviceProfile carried resolution, orientation, grid and tier — and no physical
size — so that rule could not be computed and `scale` stood in for it. On this
house's desk panel that meant a 2.2 picked by eye.
"""

from __future__ import annotations

import pytest

from homeframe.models.profile import TOUCH_MIN_MM, DeviceProfile


def profile(**kwargs) -> DeviceProfile:
    # `pi-hdmi` because the rule is about touch: see `_TOUCH_CLASSES`.
    base = {
        "id": "p", "name": "P", "width": 1920, "height": 1080,
        "device_class": "pi-hdmi",
    }
    return DeviceProfile(**{**base, **kwargs})


def test_the_same_resolution_at_two_sizes_gets_two_touch_minimums() -> None:
    """The assertion this whole change exists for.

    A 7in and a 15in panel can both be 1920x1080. One 44px constant cannot serve
    both, and nothing before this could tell them apart.
    """
    desk = profile(diagonal_inches=7)
    wall = profile(diagonal_inches=15.6)

    # Roughly 315 PPI against 141 PPI, so better than a factor of two.
    assert desk.touch_min_px > wall.touch_min_px * 1.9


def test_nine_millimetres_is_nine_millimetres() -> None:
    p = profile(diagonal_inches=7)

    millimetres = p.touch_min_px / p.ppi * 25.4
    assert millimetres == pytest.approx(TOUCH_MIN_MM, abs=0.01)


def test_ppi_comes_from_the_diagonal_and_the_pixels() -> None:
    # 1920x1080 has a 2202px diagonal; over 7 inches that is ~315 PPI.
    assert profile(diagonal_inches=7).ppi == pytest.approx(314.6, abs=0.5)


def test_a_profile_with_no_diagonal_behaves_exactly_as_before() -> None:
    """Nothing regresses on a panel nobody has measured: `44px * scale` stands."""
    assert profile(scale=2.2).touch_min_px == pytest.approx(96.8)
    assert profile(scale=1.0).touch_min_px == pytest.approx(44.0)
    assert profile().ppi is None


@pytest.mark.adversarial
def test_the_desk_panels_hand_tuned_scale_was_in_the_right_area_but_wrong() -> None:
    """Why this is worth doing rather than leaving `scale` alone.

    The desk's 2.2 gives 96.8px controls. On a 7in 1080p screen that is 7.8mm —
    close enough to look fine, and 13% under the minimum. Arrived at by eye, and
    wrong by a different amount on every panel.
    """
    guessed = profile(scale=2.2).touch_min_px
    measured = profile(diagonal_inches=7, scale=2.2).touch_min_px

    assert guessed < measured
    assert guessed / profile(diagonal_inches=7).ppi * 25.4 == pytest.approx(7.8, abs=0.1)


@pytest.mark.adversarial
def test_a_nonsense_diagonal_is_refused_rather_than_producing_nonsense_pixels() -> None:
    with pytest.raises(ValueError):
        profile(diagonal_inches=0)
    with pytest.raises(ValueError):
        profile(diagonal_inches=-7)


# --- the rule is about touch, not about glass ---------------------------------


def test_a_television_keeps_its_scale_derived_size() -> None:
    """The case that nearly went in wrong.

    A 35in 4K panel is about 126 PPI, so 9mm computes to 45px — roughly half what
    the same profile reaches through `scale`, on the one screen that is read from
    across a room rather than touched. A television is operated by remote and by
    voice; its sizes follow viewing distance, not fingertips.
    """
    tv = DeviceProfile(
        id="tv", name="TV", width=3840, height=2160,
        diagonal_inches=35, scale=2.0, device_class="tv",
    )

    assert tv.touch_min_px == pytest.approx(88.0)
    # The physical figure is still available — it is just not what sizes controls.
    assert tv.ppi == pytest.approx(125.9, abs=0.5)


def test_an_unclassified_screen_is_left_alone() -> None:
    """`other` means nobody has said what this is. Shrinking its controls on the
    strength of an assumption is the wrong way to be wrong."""
    unknown = DeviceProfile(
        id="u", name="U", width=1920, height=1080,
        diagonal_inches=7, scale=2.2, device_class="other",
    )

    assert unknown.touch_min_px == pytest.approx(96.8)


def test_every_touch_class_uses_the_physical_rule() -> None:
    for device_class in ("pi-hdmi", "phone", "tablet"):
        p = DeviceProfile(
            id="p", name="P", width=1920, height=1080,
            diagonal_inches=7, scale=1.0, device_class=device_class,
        )
        assert p.touch_min_px > 100, device_class
