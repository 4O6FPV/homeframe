"""Themes (§16.4): the schema, the color math, the gates every shipped theme
passes in every stage and season, Fix contrast, and what a screen is sent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from homeframe.themes import color as C
from homeframe.themes.contrast import check, fix
from homeframe.themes.derive import compile_theme, with_season
from homeframe.themes.schema import SEASONS, STAGES, Theme, json_schema
from homeframe.themes.store import ORDER, shipped

REPO = Path(__file__).resolve().parents[3]
LAUNCH = {
    "artifact",
    "bloom",
    "paper",
    "cinema",
    "clear",
    "mono",
    "linen",
    "playroom",
    "seasons",
    "instrument",
    "night-hotel",
}


def _theme(theme_id: str) -> Theme:
    return shipped()[theme_id][0]


def test_the_launch_catalog_is_the_eleven_approved_themes() -> None:
    assert set(shipped()) == LAUNCH
    assert set(ORDER) == LAUNCH


def test_the_published_json_schema_is_the_models() -> None:
    published = json.loads((REPO / "docs/schema/homeframe-theme-v1.json").read_text())
    assert published == json.loads(json.dumps(json_schema(), sort_keys=True))


@pytest.mark.parametrize("theme_id", sorted(LAUNCH))
@pytest.mark.parametrize("season", [None, *SEASONS])
def test_every_theme_passes_contrast_in_every_stage(theme_id: str, season: str | None) -> None:
    theme = _theme(theme_id)
    if season:
        if not theme.tokens.seasons:
            pytest.skip("not a seasonal theme")
        theme = with_season(theme, season)
    report = check(theme)
    assert report.ok, [p.as_dict() for p in report.failures]


def test_seasons_has_all_four_seasons_and_they_differ() -> None:
    theme = _theme("seasons")
    accents = {with_season(theme, s).tokens.stages.day.accent for s in SEASONS}
    assert len(accents) == 4


@pytest.mark.parametrize(
    "bad",
    [
        {"tokens": {"stages": "x"}},
        {"name": "<script>x</script>"},
        {"name": "see https://example.com"},
        {"extra": 1},
        {"variants": {"chrome": "neon"}},
        {"tokens": {"type": {"body": "comic-sans"}}},
    ],
)
def test_schema_refuses_anything_outside_it(bad: dict) -> None:
    data = _theme("artifact").dump()
    for k, v in bad.items():
        if isinstance(v, dict) and isinstance(data.get(k), dict):
            data[k] = {**data[k], **v}
        else:
            data[k] = v
    with pytest.raises(ValidationError):
        Theme.model_validate(data)


@pytest.mark.parametrize(
    "colour",
    [
        "red",
        "#ff0000",
        "rgb(1,2,3)",
        "oklch(50% 0.1 30); background:url(x)",
        "oklch(150% 0.1 30)",
        "var(--x)",
        "oklch(50% 0.1 30) !important",
    ],
)
def test_colours_are_oklch_and_nothing_else(colour: str) -> None:
    data = _theme("artifact").dump()
    data["tokens"]["stages"]["day"]["paper"] = colour
    with pytest.raises(ValidationError):
        Theme.model_validate(data)


@pytest.mark.parametrize(
    "hexcolor", ["#eceef1", "#0d070e", "#ee95d1", "#ffffff", "#000000", "#b4402c", "#2f6feb"]
)
def test_hex_round_trips_exactly(hexcolor: str) -> None:
    assert C.hex_of(C.from_hex(hexcolor)) == hexcolor


def test_wcag_ratio_matches_the_reference() -> None:
    assert round(C.ratio(C.from_hex("#ffffff"), C.from_hex("#000000")), 2) == 21.0
    assert round(C.ratio(C.from_hex("#767676"), C.from_hex("#ffffff")), 2) == 4.54


def test_today_s_looks_are_kept_exactly() -> None:
    """Migration (lead decision): Artifact and Bloom are today's token values."""
    art = compile_theme(_theme("artifact"))["stages"]
    assert art["day"]["--hd-bg"] == "#eceef1"
    assert art["day"]["--hd-surface"] == "#fbfcfd"
    assert art["day"]["--hd-text"] == "#11161c"
    assert art["day"]["--hd-accent"] == "#c97a10"
    assert art["evening"]["--hd-bg"] == "#0b0e13"
    bloom = compile_theme(_theme("bloom"))
    for stage in ("day", "evening", "resting"):
        s = bloom["stages"][stage]
        assert (s["--hd-bg"], s["--hd-surface"], s["--hd-text"], s["--hd-accent"]) == (
            "#0d070e",
            "#19101b",
            "#f2ecf3",
            "#ee95d1",
        )
    assert bloom["base"]["--hd-radius"] == "calc(20px * var(--hd-scale))"
    assert bloom["base"]["--hd-font-family"].startswith("'Geist'")


def test_fix_contrast_moves_a_failing_token_until_it_passes() -> None:
    data = _theme("paper").dump()
    data["tokens"]["stages"]["day"]["dim"] = "oklch(80% 0.01 60)"  # far too light on paper
    broken = Theme.model_validate(data)
    assert not check(broken).ok
    fixed, moves = fix(broken)
    assert check(fixed).ok
    assert any(m["token"] == "dim" and m["stage"] == "day" for m in moves)


def test_night_ink_is_capped_at_seventy_percent() -> None:
    data = _theme("cinema").dump()
    data["tokens"]["stages"]["night"]["ink"] = "oklch(92% 0.01 265)"
    fixed, moves = fix(Theme.model_validate(data))
    assert C.lightness(fixed.tokens.stages.night.ink) <= 70
    assert check(fixed).ok


@pytest.mark.parametrize("theme_id", sorted(LAUNCH))
def test_every_theme_has_a_light_ink_on_photos_in_every_stage(theme_id: str) -> None:
    """#100: the words over a photograph sit on a dark scrim in every stage of
    every theme, so their ink is light in all of them, never the paper's ink."""
    c = compile_theme(_theme(theme_id))
    for stage in STAGES:
        ink = c["stages"][stage]["--hd-ink-on-photo"]
        assert C.lum(C.from_hex(ink)) > 0.8, (stage, ink)
        assert c["stages"][stage]["--hd-ink-on-photo-dim"].startswith(ink)


def test_a_dark_ink_on_photos_fails_contrast_and_fix_lightens_it() -> None:
    data = _theme("clear").dump()
    data["tokens"]["stages"]["day"]["on_photo"] = "oklch(30% 0.02 250)"  # the paper's ink
    broken = Theme.model_validate(data)
    names = {p.name for p in check(broken).failures}
    assert {"Ink on a white photo", "Ink on a black photo"} <= names
    fixed, moves = fix(broken)
    assert check(fixed).ok
    assert any(m["token"] == "on_photo" and m["stage"] == "day" for m in moves)


@pytest.mark.parametrize("theme_id", sorted(LAUNCH))
def test_compiled_values_are_safe_css(theme_id: str) -> None:
    """Every value a screen is sent is a hex color, a length, a time, a
    curve or a font stack: nothing that could close a rule."""
    c = compile_theme(_theme(theme_id))
    maps = [c["base"], *c["stages"].values()]
    if c["seasons"]:
        maps += [m for s in c["seasons"].values() for m in s["stages"].values()]
    for m in maps:
        for k, v in m.items():
            assert k.startswith(("--hd-", "--hue-", "--th-")), k
            assert not any(ch in v for ch in ";{}<>\\"), (k, v)
    assert set(c["stages"]) == set(STAGES)
    assert c["attrs"]["world"] == theme_id


def test_the_harness_catalog_is_in_step_with_the_themes() -> None:
    """frontend/src/harness/themes.json: `python -m homeframe.themes.derive`."""
    from homeframe.themes.derive import catalog_fixture

    on_disk = json.loads((REPO / "frontend/src/harness/themes.json").read_text())
    assert on_disk == json.loads(json.dumps(catalog_fixture()))


@pytest.mark.parametrize("theme_id", ORDER)
def test_a_theme_draws_in_its_two_faces_and_no_third(theme_id: str) -> None:
    """One type system per theme (#53): the code stack is one of the theme's
    faces, and the faces it loads are its display and text faces."""
    from homeframe.themes.derive import FONT_STACKS

    theme = shipped()[theme_id][0]
    ty = theme.tokens.type
    c = compile_theme(theme)
    two = {FONT_STACKS[ty.body], FONT_STACKS[ty.display]}
    for name in ("--hd-font-family", "--hd-font-display", "--hd-mono"):
        assert c["base"][name] in two, (theme_id, name)
    assert set(c["fonts"]) == {ty.body, ty.display}
