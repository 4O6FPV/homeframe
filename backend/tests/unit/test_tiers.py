"""The tier ladder — one table, on the server.

The point of a tier is that one dashboard renders as well as each panel can
manage, so a change is made once and every screen follows. Which means the ladder
cannot live on the endpoints: a table copied onto three Pis is three places to edit
and two to forget. See ENDPOINT-CONTRACT.md.
"""

from __future__ import annotations

import pytest

from homeframe.models.tiers import TIERS, capabilities_for


def test_every_rung_exists() -> None:
    assert set(TIERS) == {"max", "high", "standard", "low"}


def test_the_ladder_actually_descends() -> None:
    """Not a nominal ladder: each rung must ask less of the hardware than the one
    above, or the tier is decoration."""
    high, standard, low = TIERS["high"], TIERS["standard"], TIERS["low"]

    assert high.max_live_streams > standard.max_live_streams > low.max_live_streams
    assert high.blur and not low.blur
    assert high.transitions and not low.transitions
    assert high.ambient_field and not low.ambient_field
    # And it works less hard, because a 1GB board has better uses for the cycles.
    assert low.poll_seconds > high.poll_seconds


def test_low_is_deliberate_rather_than_broken() -> None:
    """The design language: "No transitions, no field, no translucency, no tweened
    numbers. Solid cards, instant state, one camera at a time as MJPEG. It should
    look deliberate at this tier, not broken."

    "Not broken" is the part with teeth — a rung that cannot show a camera at all,
    or cannot render a band, is a broken panel rather than a plain one.
    """
    low = TIERS["low"]

    assert low.transitions is False
    assert low.tweened_numbers is False
    assert low.staggered_arrival is False
    assert low.stream_transports == ["mjpeg"]
    assert low.max_live_streams == 1

    # Still a working panel.
    assert low.live_streams is True
    assert low.max_priority_band == 3


def test_unknown_hardware_gets_the_middle_rung() -> None:
    """Guessing `high` on something never seen is how a slow panel stutters. The
    runtime measures its own frame rate and steps down anyway, so the middle is a
    safe place to start."""
    for unknown in (None, "", "turbo", "Raspberry Pi 17", "HIGHEST"):
        assert capabilities_for(unknown).tier == "standard"


def test_the_rung_name_is_case_insensitive() -> None:
    assert capabilities_for("LOW").tier == "low"
    assert capabilities_for("High").tier == "high"


def test_low_turns_the_gpu_off_and_the_others_do_not() -> None:
    """Measured on the desk: the Pi 3's GPU path is slower than its CPU path for
    this content, so enabling it cost frames rather than winning them. That is the
    opposite of the intuition, which is why it is asserted."""
    assert "--disable-gpu" in TIERS["low"].browser_flags
    assert "--disable-gpu" not in TIERS["high"].browser_flags
    assert "--disable-dev-shm-usage" in TIERS["low"].browser_flags


def test_every_rung_gets_the_flags_a_kiosk_cannot_work_without() -> None:
    """A missing `--kiosk` is a panel showing browser chrome on a wall, and a
    missing crash-bubble flag is an unclosable dialog nobody can dismiss without a
    keyboard."""
    for tier in TIERS.values():
        assert "--kiosk" in tier.browser_flags, tier.tier
        assert "--noerrdialogs" in tier.browser_flags, tier.tier
        assert any("crash" in flag for flag in tier.browser_flags), tier.tier


@pytest.mark.adversarial
def test_no_rung_can_be_configured_into_showing_nothing() -> None:
    """A cap of zero with streams enabled, or a priority band of zero, would be a
    blank panel that looks like a fault. The model refuses both."""
    from pydantic import ValidationError

    from homeframe.models.tiers import TierCapabilities

    base = TIERS["low"].model_dump()
    with pytest.raises(ValidationError):
        TierCapabilities(**{**base, "max_priority_band": 0})
    with pytest.raises(ValidationError):
        TierCapabilities(**{**base, "poll_seconds": 0})


def test_no_rung_carries_a_flag_that_wedges_the_gpu() -> None:
    """2026-08-03: `--use-angle=vulkan` sent the Pi 5s into a GPU hang-reset
    storm — 5,890 resets in 50 minutes, a frozen panel off the network, and
    only a power cut recovers it. These flags self-heal onto every panel's
    kiosk env from this table, so re-adding one (as c3a2339 once did) wedges
    the fleet on its next flag sync. A comment stood guard before; this test
    does now.

    Vulkan, and only Vulkan: this used to forbid any `--use-angle`, but the
    kitchen has run the distro wrapper's `--use-angle=gles` since install with
    zero v3d errors, so the GLES backend is the baseline rather than a hazard.
    """
    for tier in TIERS.values():
        for flag in tier.browser_flags:
            assert "vulkan" not in flag.lower(), (tier.tier, flag)


def test_every_rung_logs_at_info() -> None:
    """The desk ran at WARNING, so the one panel most likely to misbehave was
    the one whose journal could not say what it had been told — no
    `screen_target` lines, no directive trail. Volume is bounded by the agent's
    own once-per-transition discipline, not by muting the rung."""
    for tier in TIERS.values():
        assert tier.log_level == "INFO", tier.tier


def test_the_gles_backend_is_not_mistaken_for_the_vulkan_one(monkeypatch) -> None:
    """The gate strips what wedges the GPU and nothing else. `--use-angle=gles`
    is what every Pi 5 already runs via the Pi OS wrapper; a gate that also
    stripped it could never serve the backend the fleet is measured on."""
    widened = TIERS["standard"].model_copy(
        update={"browser_flags": [*TIERS["standard"].browser_flags, "--use-angle=gles"]}
    )
    monkeypatch.setitem(TIERS, "standard", widened)

    assert "--use-angle=gles" in capabilities_for("standard").browser_flags


@pytest.mark.adversarial
def test_a_wedging_flag_cannot_reach_a_panel_even_if_the_table_grows_one(
    monkeypatch,
) -> None:
    """Serving is the last gate before the agent rewrites the kiosk env. Even
    a bad table edit must not be able to hand a panel the flag that melts it."""
    poisoned = TIERS["standard"].model_copy(
        update={
            "browser_flags": [
                *TIERS["standard"].browser_flags,
                "--use-angle=vulkan",
                "--enable-features=Vulkan",
            ]
        }
    )
    monkeypatch.setitem(TIERS, "standard", poisoned)

    served = capabilities_for("standard")
    for flag in served.browser_flags:
        assert "vulkan" not in flag.lower(), flag
    # Only the poison is stripped; the kiosk still gets its essentials.
    assert "--kiosk" in served.browser_flags
    # And the table itself is untouched — the strip is on the way out.
    assert "--use-angle=vulkan" in TIERS["standard"].browser_flags


@pytest.mark.adversarial
def test_a_transport_list_is_ordered_cheapest_last() -> None:
    """A panel tries them left to right, so the first it can negotiate wins. MJPEG
    is the most expensive per frame and must never be attempted first on hardware
    that could manage WebRTC — the kitchen once fell all the way to MJPEG and
    looked fine while using the dearest path on the list."""
    for name in ("high", "standard"):
        transports = TIERS[name].stream_transports
        assert transports[0] == "webrtc", name
        assert transports[-1] == "mjpeg", name


def test_every_rung_cancels_the_forced_accessibility_tree():
    """Pi OS's chromium wrapper forces an AX tree on; on the kitchen wall it cost
    ~10 ms of every frame. Every rung serves the switch that turns it off."""
    for tier in TIERS.values():
        assert "--disable-renderer-accessibility" in tier.browser_flags, tier.tier


def test_no_rung_caps_the_browser_at_one_renderer():
    """Under --renderer-process-limit=1 Chromium 156's omnibox WebUI took the one
    renderer, and the board's page could never get a new one (the desk,
    2026-11-02): every reload or crash left it on "Aw, Snap"."""
    for tier in TIERS.values():
        capped = [f for f in tier.browser_flags if f.startswith("--renderer-process-limit")]
        assert not capped, tier.tier


# --- the top tier and a mini PC's video flags (#234) -------------------------


def test_the_top_tier_adds_capabilities_and_changes_no_look() -> None:
    top, high = TIERS["max"], TIERS["high"]
    assert top.onscreen_video and not high.onscreen_video
    assert top.camera_full_stream and not high.camera_full_stream
    assert (top.max_live_streams, high.max_live_streams) == (12, 6)
    for look in ("blur", "ambient_field", "transitions", "tweened_numbers", "staggered_arrival"):
        assert getattr(top, look) is getattr(high, look) is True
    # Nothing below the top may play video on its own screen.
    assert not any(TIERS[name].onscreen_video for name in ("high", "standard", "low"))


def test_a_pi_keeps_its_flags_line_byte_for_byte() -> None:
    from homeframe.models.tiers import browser_flags_for

    for name in TIERS:
        assert browser_flags_for(name) == capabilities_for(name).browser_flags


def test_a_pc_gets_hardware_video_decoding_in_one_features_token() -> None:
    from homeframe.models.tiers import PC_VIDEO_FEATURES, browser_flags_for

    for name in ("max", "high", "standard"):
        flags = browser_flags_for(name, pc=True)
        enable = [flag for flag in flags if flag.startswith("--enable-features=")]
        # Chromium honors only the last --enable-features it is given.
        assert len(enable) == 1
        features = enable[0].split("=", 1)[1].split(",")
        assert len(features) == len(set(features))
        for feature in PC_VIDEO_FEATURES:
            assert feature in features
        assert "AcceleratedVideoDecodeLinuxGL" in features
        assert "VaapiIgnoreDriverChecks" in features  # AMD's Mesa decoder
        assert not any("vulkan" in flag.lower() for flag in flags)
        assert "--kiosk" in flags
        # A film's audio tracks switched by the browser itself (#242).
        assert flags.count("--enable-blink-features=AudioVideoTracks") == 1


def test_a_pc_drawing_in_software_gets_no_video_flags() -> None:
    from homeframe.models.tiers import browser_flags_for

    assert browser_flags_for("low", pc=True) == capabilities_for("low").browser_flags
