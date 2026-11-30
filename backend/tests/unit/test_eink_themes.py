"""E-ink faces in a theme (eink/style.py): the house's own face is unchanged,
Artifact draws it to the pixel, and two themes that differ on every axis a
panel can wear have golden images of their own.

Redraw the goldens with HOMEFRAME_EINK_GOLDEN=write, as test_eink_render.py.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from homeframe.eink.face import Face, State, sample_face
from homeframe.eink.render import Spec, render
from homeframe.eink.style import DEFAULT, Style, style_for
from homeframe.themes.derive import catalog_fixture

GOLDEN = Path(__file__).resolve().parent.parent / "eink_golden"
DRAWN_AT = datetime(2026, 10, 31, 14, 5)
TOLERANCE = 0.004
CATALOG = catalog_fixture()
SPECS = [
    Spec(800, 480, 2),
    Spec(800, 480, 4),
    Spec(1872, 1404, 16),
    Spec(296, 128, 2),
    Spec(480, 800, 2),
]


def _differing(a: Image.Image, b: Image.Image) -> float:
    diff = ImageChops.difference(a.convert("L"), b.convert("L")).point(lambda v: 255 if v else 0)
    return sum(1 for v in diff.getdata() if v) / (a.width * a.height)


def test_no_theme_is_the_house_face() -> None:
    assert style_for(None) == DEFAULT
    assert style_for({}) == DEFAULT


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: f"{s.width}x{s.height}-{s.levels}")
def test_artifact_draws_the_house_face_to_the_pixel(spec: Spec) -> None:
    face = sample_face(DRAWN_AT)
    assert style_for(CATALOG["artifact"]) == Style(greys=4)
    plain = render(face, spec)
    themed = render(face, spec, style_for(CATALOG["artifact"]))
    assert ImageChops.difference(plain.convert("L"), themed.convert("L")).getbbox() is None


@pytest.mark.parametrize("theme_id", sorted(CATALOG))
def test_every_shipped_theme_maps_and_draws(theme_id: str) -> None:
    st = style_for(CATALOG[theme_id])
    assert st.greys == CATALOG[theme_id]["devices"]["eink"]["greys"]
    # Secondary ink stays ink: never paper, never as loud as the text.
    assert 85 <= st.dark <= 170
    for spec in (Spec(800, 480, 4), Spec(296, 128, 2)):
        image = render(sample_face(DRAWN_AT), spec, st)
        assert image.size == (spec.width, spec.height)


def test_the_axes_reach_the_style() -> None:
    paper = style_for(CATALOG["paper"])
    assert paper.display == "newsreader-latin.woff2"
    assert paper.header == "editorial"
    assert paper.corner == 0
    assert paper.status == "underline"
    instrument = style_for(CATALOG["instrument"])
    assert instrument.status == "dot"
    # Playroom keeps the house's figures, so the house's heading face.
    assert style_for(CATALOG["playroom"]).display is None


def test_an_open_door_still_says_so_in_every_status_language() -> None:
    face = Face(
        title="Hall", drawn_at=DRAWN_AT, states=[State("Front door", "Open", attention=True)]
    )
    spec = Spec(800, 480, 2)
    drawn = {
        status: render(face, spec, Style(status=status)) for status in ("pill", "dot", "underline")
    }
    # Three different marks for the same word.
    assert len({img.tobytes() for img in drawn.values()}) == 3


@pytest.mark.parametrize(
    ("name", "theme_id", "spec"),
    [
        ("theme-paper-800x480-4grey", "paper", Spec(800, 480, 4)),
        ("theme-instrument-800x480-1bit", "instrument", Spec(800, 480, 2)),
    ],
)
def test_a_themed_face_matches_its_golden_image(name: str, theme_id: str, spec: Spec) -> None:
    image = render(sample_face(DRAWN_AT), spec, style_for(CATALOG[theme_id]))
    path = GOLDEN / f"{name}.png"
    if os.environ.get("HOMEFRAME_EINK_GOLDEN") == "write":
        image.save(path)
    golden = Image.open(path)
    assert golden.size == image.size
    assert _differing(image, golden) <= TOLERANCE, f"{name} drifted from its golden image"
