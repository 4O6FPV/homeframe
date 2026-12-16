"""What each class of hardware may do — one table, on the server.

The point of a tier is that one dashboard definition renders as well as each panel
can manage, so a change is made once and every screen follows. Which means the
ladder itself cannot live on the endpoints: a table copied onto three Pis is three
places to edit and two to forget. ENDPOINT-CONTRACT.md states the rule; this is
where the tier half of it lives.

From the design language: "Every tier is a deliberate design, not a degraded one",
and the low rung is "No transitions, no field, no translucency, no tweened
numbers. Solid cards, instant state, one camera at a time as MJPEG. It should look
deliberate at this tier, not broken."

The numbers below are measured on this house, not guessed:

- A Pi 5 runs the full dashboard at 4.6% CPU of 400% available holding 61fps, and
  5.8% with six live camera streams. There is room to spend, so `high` spends it.
- The desk is a Pi 3B with 1GB driving 1920x1080. It cannot composite blur across
  twenty tiles, and a dropped frame on a wall reads as a broken screen rather than
  a cheap one. So `low` is still, solid and single-stream.
- A mini PC with a recent integrated GPU, four or more processors and 8 GB, whose
  browser measurably decodes video on the GPU, has several times a Pi 5's room.
  `max` is for that machine only (provision/hardware.py decides, from what the
  agent measured): it may play video on its own screen and show a wall of live
  cameras at their full-quality stream.
- Unknown hardware gets the middle rung. Guessing `high` on something never seen
  is how a slow panel stutters; the runtime measures its own frame rate after
  mounting and steps down anyway, so the middle is a safe place to start.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from homeframe.core.logging import get_logger

log = get_logger(__name__)

Tier = Literal["max", "high", "standard", "low"]


class TierCapabilities(BaseModel):
    """What a panel on this rung is allowed to attempt."""

    tier: Tier

    # --- cameras ---------------------------------------------------------
    #
    # The expensive thing on a wall panel, and the one the user asked about
    # directly ("can we see a live feed?"). A Pi 3 can decode one MJPEG stream
    # while staying responsive; it cannot negotiate WebRTC for six tiles.
    max_live_streams: int = Field(ge=0, le=12)
    # Transports in preference order. A panel tries them left to right, so the
    # first it can negotiate is the cheapest one that works (NFR-3).
    stream_transports: list[str]
    # Whether a tile may go live at all, or only ever show refreshing stills.
    # `False` does not mean no cameras — it means no *streams*, which is a very
    # different and much cheaper thing.
    live_streams: bool
    # An enlarged camera tile plays the camera's full-quality stream instead of
    # its substream. Only where the GPU decodes it: on a Pi 5 the full stream
    # is software-decoded and ran at 1.8fps (widgets/camera/video.js), so
    # there it stays a board's own opt-in (`full_stream_on_expand`).
    camera_full_stream: bool = False

    # --- video on its own screen ------------------------------------------
    #
    # Whether this machine may play a film or a video on the wall screen
    # itself (docs/help/watch-on-a-wall-screen.md). The hardware half only:
    # the screen's own "Watch on this screen" setting is the other, and it is
    # off until somebody turns it on (models/panel.py `WallWatch`).
    onscreen_video: bool = False

    # --- how rich it looks -----------------------------------------------
    blur: bool
    ambient_field: bool
    transitions: bool
    tweened_numbers: bool
    staggered_arrival: bool

    # --- how hard it works ------------------------------------------------
    #
    # Policy, not hardware, which is why it is served rather than configured on
    # the device. A Pi 3 reporting as often as a Pi 5 spends its budget on
    # heartbeats.
    poll_seconds: int = Field(ge=5, le=600)
    log_level: str

    # --- chromium ---------------------------------------------------------
    #
    # Applied when the browser is launched, so the agent has to write them
    # somewhere the launcher reads and restart it when they change. Served for
    # the same reason as everything else: a flag ladder edited on three machines
    # is a ladder that drifts.
    #
    # This table is the served half of the command line, not the whole of it.
    # The kiosk unit execs `/usr/bin/chromium`, which on Pi OS is a wrapper
    # that reads /etc/chromium.d/ and adds four flags of its own before ours
    # (read off the kitchen's /proc/<pid>/cmdline, 2026-09-15):
    #
    #   --use-angle=gles               the GPU backend every Pi 5 has run since
    #                                  install, with zero v3d errors — the
    #                                  working baseline, kept on purpose
    #   --enable-gpu-rasterization     same: the distro's V3D tuning
    #   --force-renderer-accessibility harmful on a wall (a full AX tree for a
    #                                  page nobody reads with a screen reader);
    #                                  canceled by the served
    #                                  --disable-renderer-accessibility
    #                                  (_COMMON_FLAGS), measured on glass
    #   --enable-remote-extensions     inert under --kiosk
    #
    # So `sync()` reporting "flags match" means *our* flags match; an operator
    # reading the process must expect these four as well. Do not exec the raw
    # binary to shed them: that would drop the GPU flags too, and a GPU-backend
    # change on this fleet is a supervised per-panel soak (see the Vulkan note).
    browser_flags: list[str]

    # --- the board itself -------------------------------------------------
    #
    # The artifact's ladder caps what a small screen renders. Enforced so a
    # band-3 card cannot be authored invisibly.
    max_priority_band: int = Field(ge=1, le=3)


_COMMON_FLAGS = [
    "--kiosk",
    "--noerrdialogs",
    "--disable-infobars",
    "--disable-session-crashed-bubble",
    "--hide-crash-restore-bubble",
    "--disable-features=Translate,TranslateUI",
    "--check-for-update-interval=31536000",
    "--autoplay-policy=no-user-gesture-required",
    # Cancels the Pi OS wrapper's --force-renderer-accessibility (see the note
    # in TierCapabilities): the forced AX tree cost ~10 ms of every 16.7 ms
    # frame that changed anything on the kitchen wall (CDP trace,
    # Blink.Accessibility.UpdateTime). Canaried there 2026-11-02: AX time to
    # 0 ms, dropped frames opening a sheet 2-4 -> 0-2.
    "--disable-renderer-accessibility",
]

# `--use-angle=vulkan` is deliberately absent, and must stay absent.
#
# It was here (c3a2339) because ANGLE's GLES backend on the Pi's V3D driver
# presents a stale buffer for about half a second after a full-page repaint —
# tap a tab and the previous page flashes back until the swapchain cycles
# (29/28/11 flash events across three measured runs, 0/0/0 under Vulkan). The
# flicker diagnosis was right. The cure was worse: V3DV under sustained kiosk
# load sends the Pi 5 into a GPU hang-reset storm — the bedroom panel logged
# 5,890 `v3d Resetting GPU for hang` in 50 minutes (2026-08-03), froze, then
# took the whole board off the network; only a power cut recovers it, and it
# had already died twice the same way the evening the flag landed. A dashboard
# that occasionally flashes the previous page beats one that is off.
#
# These flags self-heal: the panel agent rewrites /etc/hadash-kiosk.env from
# whatever this table serves and restarts the kiosk, so re-adding Vulkan here
# re-wedges every standard/high panel on its next flag sync. If the flicker is
# ever re-fought, do it on a supervised panel via a per-panel override, and
# soak it for days — it takes ~a day of runtime to melt down.

TIERS: dict[str, TierCapabilities] = {
    "max": TierCapabilities(
        tier="max",
        # A camera wall: every tile of a 3x4 grid live at once.
        max_live_streams=12,
        # The player's own ladder names (core/player.js): webrtc, then mse, then
        # mjpeg. This said "hls", which no player attempts, so a failed WebRTC
        # dropped straight to MJPEG's few frames a second and MSE never ran.
        stream_transports=["webrtc", "mse", "mjpeg"],
        live_streams=True,
        camera_full_stream=True,
        onscreen_video=True,
        blur=True,
        ambient_field=True,
        transitions=True,
        tweened_numbers=True,
        staggered_arrival=True,
        poll_seconds=30,
        log_level="INFO",
        browser_flags=[
            *_COMMON_FLAGS,
            "--enable-features=VaapiVideoDecoder",
        ],
        max_priority_band=3,
    ),
    "high": TierCapabilities(
        tier="high",
        max_live_streams=6,
        # The player's own ladder names (core/player.js): webrtc, then mse, then
        # mjpeg. This said "hls", which no player attempts, so a failed WebRTC
        # dropped straight to MJPEG's few frames a second and MSE never ran.
        stream_transports=["webrtc", "mse", "mjpeg"],
        live_streams=True,
        blur=True,
        ambient_field=True,
        transitions=True,
        tweened_numbers=True,
        staggered_arrival=True,
        poll_seconds=30,
        log_level="INFO",
        browser_flags=[
            *_COMMON_FLAGS,
            "--enable-features=VaapiVideoDecoder",
        ],
        max_priority_band=3,
    ),
    "standard": TierCapabilities(
        tier="standard",
        max_live_streams=2,
        stream_transports=["webrtc", "mse", "mjpeg"],
        live_streams=True,
        blur=False,
        ambient_field=True,
        transitions=True,
        tweened_numbers=True,
        staggered_arrival=True,
        poll_seconds=30,
        log_level="INFO",
        browser_flags=[
            *_COMMON_FLAGS,
            "--enable-features=VaapiVideoDecoder",
        ],
        max_priority_band=3,
    ),
    "low": TierCapabilities(
        tier="low",
        # One at a time, as MJPEG, and only where a tile has earned it by being
        # enlarged. Six WebRTC negotiations on a Pi 3 is how a panel stops
        # answering touches.
        max_live_streams=1,
        stream_transports=["mjpeg"],
        live_streams=True,
        blur=False,
        ambient_field=False,
        transitions=False,
        tweened_numbers=False,
        staggered_arrival=False,
        # Half as often: a 1GB board has better uses for the cycles, and nothing
        # on a heartbeat needs 30-second resolution.
        poll_seconds=60,
        # INFO like the other rungs. WARNING hid every `screen_target` line on
        # the desk, so the one panel most likely to misbehave was the one whose
        # journal could not say what it had been told. Log volume is bounded
        # by the agent's own once-per-transition discipline, not by the level.
        log_level="INFO",
        browser_flags=[
            *_COMMON_FLAGS,
            # Measured on the desk: the Pi 3's GPU path is slower than its CPU
            # path for this content, and enabling it cost frames rather than
            # winning them.
            "--disable-gpu",
            "--disable-software-rasterizer",
            # No `--renderer-process-limit=1` (it was here to save memory).
            # Chromium 156 spends a renderer on its omnibox WebUI at boot
            # (chrome://omnibox-popup.top-chrome), so under a limit of one a
            # page that needs a new process — the idle-gated reload after a
            # deploy, a navigate, a crash — never got one: "Aw, Snap" or a
            # blank glass, and the desk looped through the watchdog's reboots
            # all evening (2026-11-02). One more renderer is ~100 MB.
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--disable-smooth-scrolling",
            "--disable-gpu-vsync",
            # 1GB total, and chromium will happily use a 64MB /dev/shm as if it
            # were larger.
            "--disable-dev-shm-usage",
        ],
        max_priority_band=3,
    ),
}


# Hardware video decoding on a mini PC (x86-64, Debian 13's Chromium under
# Wayland, AMD or Intel graphics through VA-API). Served only to a PC: a Pi
# has no VA-API, and a changed flags line restarts a kiosk, so the Pis' line
# stays byte for byte what it was.
#
# - AcceleratedVideoDecodeLinuxGL: the switch since Chromium 131 (it was
#   VaapiVideoDecodeLinuxGL before that, and VaapiVideoDecoder before 112;
#   the older names are kept for a browser that still knows them, and an
#   unknown feature name is ignored).
# - AcceleratedVideoDecodeLinuxZeroCopyGL: the decoded frame goes to the
#   compositor without a copy through system memory.
# - VaapiIgnoreDriverChecks: Chromium only trusts Intel's driver by name;
#   this lets Mesa's radeonsi (AMD) decoder be used.
#
# The decoder runs on ANGLE's GL backend, which is the default here. Vulkan is
# the other route to it and stays out (the note above; the gate below).
# One token: Chromium honors only the last `--enable-features=` it is given.
PC_VIDEO_FEATURES = (
    "AcceleratedVideoDecodeLinuxGL",
    "AcceleratedVideoDecodeLinuxZeroCopyGL",
    "VaapiVideoDecodeLinuxGL",
    "VaapiVideoDecoder",
    "VaapiIgnoreDriverChecks",
)
_ENABLE = "--enable-features="

# A film's audio tracks switched by the browser itself (#242): with this Blink
# feature on, a <video> lists the file's tracks (`audioTracks`) and plays the
# one switched on, at once and with the film playing on, so the wall player
# needs no Plex conversion for a track the browser decodes (measured in Chrome
# 159: a WebM and an MKV with two Opus tracks, the sound changed in place).
# A Blink runtime feature, so its own switch, not `--enable-features`. Served
# with the video features: only a PC drawing on its GPU plays video here.
PC_BLINK_FEATURES = "--enable-blink-features=AudioVideoTracks"


def browser_flags_for(tier: str | None, *, pc: bool = False) -> list[str]:
    """The tier's browser flags for this kind of machine.

    A Pi gets the table's line as it is. A PC that draws through its GPU (any
    rung but `low`, which runs `--disable-gpu`) gets the table's features and
    the VA-API ones merged into a single `--enable-features=` token, and the
    Blink feature that lets a film's audio tracks be switched in the browser.
    """
    flags = list(capabilities_for(tier).browser_flags)
    if not pc or "--disable-gpu" in flags:
        return flags
    features: list[str] = []
    for flag in flags:
        if flag.startswith(_ENABLE):
            features += [name for name in flag[len(_ENABLE):].split(",") if name]
    for name in PC_VIDEO_FEATURES:
        if name not in features:
            features.append(name)
    kept = [flag for flag in flags if not flag.startswith(_ENABLE)]
    return [*kept, PC_BLINK_FEATURES, _ENABLE + ",".join(features)]


# Flags that have physically wedged fleet hardware: the Vulkan backend, and
# only that. The incident above was `--use-angle=vulkan` — 5,890 GPU hang-resets
# in 50 minutes and a panel only a power cut recovers. This used to strip any
# `--use-angle*`, which over-reached: the kitchen has run the distro's
# `--use-angle=gles` since install (see the chromium section) with zero v3d
# errors, so the GLES backend is the working baseline, not a hazard, and a
# gate that forbids it cannot ever serve the flag the wrapper already applies.
# Matched by substring rather than exact value because the table self-heals
# onto every panel's kiosk env: serving is the last gate, and it must hold even
# against a table edit that spells the flag differently (`--enable-features=
# Vulkan` is the same GPU path by another name).
def _wedges(flag: str) -> bool:
    return "vulkan" in flag.lower()


# Warned once per tier per process, not once per heartbeat — the strip runs on
# every config/hello serve.
_stripped_warned: set[str] = set()


def capabilities_for(tier: str | None) -> TierCapabilities:
    """The rung, defaulting to the middle for anything unrecognized.

    Known-wedging browser flags are stripped before serving, whatever the
    table says: a comment was the only thing keeping Vulkan out of the ladder,
    and re-adding it (as c3a2339 once did) would re-wedge every standard/high
    Pi 5 on its next flag sync.
    """
    capabilities = TIERS.get(str(tier or "").lower()) or TIERS["standard"]
    dangerous = [flag for flag in capabilities.browser_flags if _wedges(flag)]
    if not dangerous:
        return capabilities
    if capabilities.tier not in _stripped_warned:
        _stripped_warned.add(capabilities.tier)
        log.warning(
            "wedging_browser_flags_stripped",
            tier=capabilities.tier,
            flags=dangerous,
            hint=(
                "these flags GPU-wedge the Pi 5s (see the Vulkan note in "
                "models/tiers.py); remove them from the TIERS table"
            ),
        )
    return capabilities.model_copy(
        update={
            "browser_flags": [
                flag for flag in capabilities.browser_flags if not _wedges(flag)
            ]
        }
    )
