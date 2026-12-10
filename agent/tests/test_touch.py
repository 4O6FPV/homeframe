"""FR-P-2: touch as a wake source."""

from __future__ import annotations

import pytest

from hadash_agent.touch import (
    ABS_MT_TRACKING_ID,
    BTN_TOUCH,
    EV_ABS,
    EV_KEY,
    TouchWatcher,
    is_touch_down,
)


def test_single_touch_panels_report_btn_touch() -> None:
    assert is_touch_down(EV_KEY, BTN_TOUCH, 1) is True
    assert is_touch_down(EV_KEY, BTN_TOUCH, 0) is False


def test_multitouch_protocol_b_reports_a_tracking_id() -> None:
    """Matching only BTN_TOUCH is why a panel wakes on one Pi and not on
    another with hardware that looks identical."""
    assert is_touch_down(EV_ABS, ABS_MT_TRACKING_ID, 7) is True
    # -1 is the finger *leaving*.
    assert is_touch_down(EV_ABS, ABS_MT_TRACKING_ID, -1) is False


def test_unrelated_events_are_not_touches() -> None:
    assert is_touch_down(EV_ABS, 0x00, 512) is False
    assert is_touch_down(0x00, 0x00, 0) is False


# --- the watcher ------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def watcher_over(events, *, clock=None, debounce=0.25):
    """A watcher over one pass of `events`.

    `run` reconnects for as long as it is not stopped, so a test that wants a
    single pass has to end it — the sleep between attempts is where that
    happens, which is also the only place the loop can be interrupted without a
    thread.
    """
    fired = []
    clock = clock or Clock()
    watcher = TouchWatcher(
        "/dev/null",
        lambda: fired.append(clock()),
        debounce_seconds=debounce,
        clock=clock,
        source=lambda _path: iter(events),
        sleep=lambda _seconds: watcher.stop(),
    )
    return watcher, fired, clock


def test_a_tap_fires_the_callback() -> None:
    watcher, fired, _clock = watcher_over([(EV_KEY, BTN_TOUCH, 1)])
    watcher.run()
    assert len(fired) == 1


def test_one_tap_is_one_event_not_five() -> None:
    """A real tap emits several events; without debounce the binary_sensor
    would flap on every touch."""
    events = [(EV_KEY, BTN_TOUCH, 1)] * 5
    watcher, fired, _clock = watcher_over(events)
    watcher.run()
    assert len(fired) == 1


def test_a_second_tap_after_the_debounce_window_does_fire() -> None:
    clock = Clock()
    fired = []

    def source(_path):
        yield (EV_KEY, BTN_TOUCH, 1)
        clock.now = 1.0
        yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/null",
        lambda: fired.append(clock()),
        clock=clock,
        source=source,
        # One pass: `run` reconnects until stopped, and the wait between
        # attempts is where a test can end it.
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()
    assert fired == [0.0, 1.0]


@pytest.mark.adversarial
def test_a_disconnected_touchscreen_does_not_take_the_agent_down() -> None:
    """The screen switch still has to work from HA after the panel is unplugged."""

    def source(_path):
        yield (EV_KEY, BTN_TOUCH, 1)
        raise OSError("device removed")

    fired = []
    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: fired.append(1),
        source=source,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()  # must not raise
    assert fired == [1]


# --- reconnecting (observed on the kitchen panel) ---------------------------


def test_it_reopens_a_device_that_went_away() -> None:
    """The USB touchscreen re-enumerated and the read failed with ENODEV.

    The watcher used to log that and return, which ended the thread — so
    wake-on-touch was dead until someone restarted the agent. On a panel whose
    only input is touch, that shows up as walking to a dark screen and tapping
    it to no effect.
    """
    attempts = []

    def source(_path):
        attempts.append(len(attempts))
        if len(attempts) < 3:
            raise OSError("[Errno 19] No such device")
        yield (EV_KEY, BTN_TOUCH, 1)

    fired = []
    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: fired.append(1),
        source=source,
        sleep=lambda _seconds: watcher.stop() if len(attempts) >= 3 else None,
    )
    watcher.run()

    assert len(attempts) == 3
    assert fired == [1]


def test_a_device_that_ends_cleanly_is_reopened_too() -> None:
    # A device disappearing without an error is the same event as one
    # disappearing with one, and it used to exit even more quietly: no
    # exception, no log, just a thread that stopped existing.
    attempts = []

    def source(_path):
        attempts.append(len(attempts))
        return iter(())

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        sleep=lambda _seconds: watcher.stop() if len(attempts) >= 2 else None,
    )
    watcher.run()

    assert len(attempts) == 2


def test_the_retry_backs_off_and_is_capped() -> None:
    # A screen unplugged for the evening should not produce one failed open per
    # second in the journal all night.
    delays = []

    def source(_path):
        raise OSError("gone")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        reconnect_seconds=1.0,
        max_reconnect_seconds=8.0,
        sleep=lambda seconds: (delays.append(seconds), watcher.stop() if len(delays) >= 6 else None),
    )
    watcher.run()

    assert delays == [1.0, 2.0, 4.0, 8.0, 8.0, 8.0]


def test_a_healthy_read_resets_the_backoff() -> None:
    """Otherwise a panel that drops out once an hour ends the day retrying every
    thirty seconds, and the tap that matters waits half a minute."""
    delays = []
    attempts = []

    def source(_path):
        attempts.append(len(attempts))
        if len(attempts) in (1, 2):
            raise OSError("gone")
        if len(attempts) == 3:
            yield (EV_KEY, BTN_TOUCH, 1)
            return
        raise OSError("gone again")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        reconnect_seconds=1.0,
        sleep=lambda seconds: (delays.append(seconds), watcher.stop() if len(delays) >= 4 else None),
    )
    watcher.run()

    # 1, 2 while failing; back to 1 after the read that worked, then climbing
    # again from there. Without the reset the third wait would have been 4.
    assert delays == [1.0, 2.0, 1.0, 2.0]


def test_stopping_between_attempts_ends_the_loop() -> None:
    attempts = []

    def source(_path):
        attempts.append(len(attempts))
        raise OSError("gone")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()

    assert len(attempts) == 1


@pytest.mark.adversarial
def test_stopping_mid_stream_halts_promptly() -> None:
    fired = []

    def source(_path):
        yield from [(EV_KEY, BTN_TOUCH, 1)] * 1000

    clock = Clock()
    watcher = TouchWatcher("/dev/null", lambda: fired.append(1), clock=clock, source=source)
    watcher.stop()
    watcher.run()
    assert fired == []


# --- device discovery -------------------------------------------------------
#
# The fixture is a verbatim copy of /proc/bus/input/devices from the kitchen
# panel: a Raspberry Pi 5 with an ILITEK USB touchscreen on HDMI. It is here
# rather than invented because an invented one would have had "Touchscreen" in
# the name, and the entire bug this replaced was that the real one does not.

KITCHEN_PANEL = """N: Name="vc4-hdmi-0"
H: Handlers=event0 
B: PROP=0
B: EV=21

N: Name="ILITEK ILITEK-TP Mouse"
H: Handlers=mouse1 event6 js0 
B: PROP=0
B: EV=1f
B: KEY=1f0000 0 0 0 0
B: REL=900
B: ABS=3
B: MSC=10

N: Name="ILITEK ILITEK-TP Keyboard"
H: Handlers=sysrq kbd leds event7 
B: PROP=0
B: EV=120013
B: KEY=e080ffdf01cfffff fffffffffffffffe
B: MSC=10
B: LED=1f

N: Name="ILITEK ILITEK-TP"
H: Handlers=mouse0 event5 
B: PROP=2
B: EV=1b
B: KEY=400 0 0 0 0 0
B: ABS=260800000000003
B: MSC=20
"""


def test_it_finds_the_real_touchscreen_and_not_its_siblings() -> None:
    """One USB touchscreen exposes three interfaces. Matching on the name takes
    all three — "ILITEK-TP" appears in every one — and every tap then fires
    three times."""
    from hadash_agent.touch import is_touchscreen, parse_input_devices

    devices = {
        device["name"]: is_touchscreen(device)
        for device in parse_input_devices(KITCHEN_PANEL)
    }
    assert devices == {
        "vc4-hdmi-0": False,
        "ILITEK ILITEK-TP Mouse": False,
        "ILITEK ILITEK-TP Keyboard": False,
        "ILITEK ILITEK-TP": True,
    }


def test_the_touchscreen_is_identified_by_prop_direct() -> None:
    """PROP=2 is INPUT_PROP_DIRECT — the kernel saying "this is a touchscreen"
    outright, which is the only signal that survives real hardware."""
    from hadash_agent.touch import INPUT_PROP_DIRECT, _bitmap_has

    assert _bitmap_has("2", INPUT_PROP_DIRECT) is True
    assert _bitmap_has("0", INPUT_PROP_DIRECT) is False


def test_btn_touch_is_read_from_the_right_word() -> None:
    """BTN_TOUCH is bit 330, which lands in the sixth word counting from the
    right — and the kernel prints words most-significant first. Getting the
    direction wrong reads a different capability entirely."""
    from hadash_agent.touch import BTN_TOUCH, _bitmap_has

    # The real panel's key bitmap: 0x400 in word 5 == bit 330.
    assert _bitmap_has("400 0 0 0 0 0", BTN_TOUCH) is True
    # The mouse sibling's, which has BTN_LEFT and friends but no BTN_TOUCH.
    assert _bitmap_has("1f0000 0 0 0 0", BTN_TOUCH) is False


def test_multitouch_position_is_detected() -> None:
    from hadash_agent.touch import ABS_MT_POSITION_X, _bitmap_has

    # The real panel: bits 0,1 (ABS_X/Y) plus the ABS_MT_* cluster.
    assert _bitmap_has("260800000000003", ABS_MT_POSITION_X) is True
    assert _bitmap_has("3", ABS_MT_POSITION_X) is False


def test_a_short_bitmap_does_not_index_out_of_range() -> None:
    from hadash_agent.touch import BTN_TOUCH, _bitmap_has

    assert _bitmap_has("", BTN_TOUCH) is False
    assert _bitmap_has("3", BTN_TOUCH) is False
    assert _bitmap_has("nonsense", BTN_TOUCH) is False


def test_discovery_prefers_the_stable_by_path_name(monkeypatch, tmp_path) -> None:
    """/dev/input/eventN numbering is assignment order and moves the first time
    a USB device is added."""
    from hadash_agent import touch as touch_module

    proc = tmp_path / "devices"
    proc.write_text(KITCHEN_PANEL)
    link = "/dev/input/by-path/platform-xhci-hcd.0-usb-0:1.2:1.0-event"

    monkeypatch.setattr(touch_module, "can_read", lambda _path: True)
    monkeypatch.setattr(touch_module.glob, "glob", lambda _pattern: [link])
    monkeypatch.setattr(
        touch_module.os.path, "realpath",
        lambda path: "/dev/input/event5" if "usb-0:1.2:1.0" in path else path,
    )

    assert touch_module.find_touch_devices(proc_devices=str(proc)) == [link]


@pytest.mark.adversarial
def test_an_unreadable_proc_table_falls_back_to_watching_everything(
    monkeypatch, tmp_path
) -> None:
    """Over-inclusion costs an idle thread; under-inclusion means the panel
    never wakes."""
    from hadash_agent import touch as touch_module

    nodes = ["/dev/input/event0", "/dev/input/event1"]
    monkeypatch.setattr(touch_module, "can_read", lambda _path: True)
    monkeypatch.setattr(
        touch_module.glob, "glob",
        lambda pattern: [] if "by-path" in pattern else nodes,
    )
    assert touch_module.find_touch_devices(
        proc_devices=str(tmp_path / "absent")
    ) == nodes


@pytest.mark.adversarial
def test_a_touchscreen_we_cannot_open_is_not_reported_as_found(
    monkeypatch, tmp_path
) -> None:
    """Running unprivileged without the `input` group: claiming to have found
    it and then silently reading nothing is the worst of both."""
    from hadash_agent import touch as touch_module

    proc = tmp_path / "devices"
    proc.write_text(KITCHEN_PANEL)
    monkeypatch.setattr(touch_module, "can_read", lambda _path: False)
    monkeypatch.setattr(touch_module.glob, "glob", lambda _pattern: [])
    assert touch_module.find_touch_devices(proc_devices=str(proc)) == []


def test_no_input_devices_at_all_returns_empty(monkeypatch, tmp_path) -> None:
    from hadash_agent import touch as touch_module

    monkeypatch.setattr(touch_module.glob, "glob", lambda _pattern: [])
    assert touch_module.find_touch_devices(proc_devices=str(tmp_path / "x")) == []


# --- reporting whether a tap can still wake the panel ------------------------
#
# The kitchen touchscreen disconnected and never came back. The panel slept on
# schedule with nothing left that could wake it, and had to be unplugged.


def test_a_watcher_reports_connected_once_it_is_reading() -> None:
    # Asserted from inside the read, because the flag is about *now*: a stream
    # that has ended is a device that is gone, and the state after `run`
    # returns is correctly "disconnected".
    seen = []

    def source(_path):
        yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: seen.append(watcher.connected),
        source=source,
        sleep=lambda _seconds: watcher.stop(),
    )
    assert watcher.connected is False
    watcher.run()
    assert seen == [True]


def test_a_watcher_reports_disconnected_when_the_device_goes() -> None:
    attempts = []

    def source(_path):
        attempts.append(1)
        if len(attempts) == 1:
            yield (EV_KEY, BTN_TOUCH, 1)
            return
        raise OSError("[Errno 19] No such device")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        sleep=lambda _seconds: watcher.stop() if len(attempts) >= 2 else None,
    )
    watcher.run()

    # It read once, then lost the device. Reporting "connected" from that first
    # success onwards is what let the panel sleep with nothing to wake it.
    assert watcher.connected is False


def test_a_watcher_that_never_opens_is_never_connected() -> None:
    def source(_path):
        raise OSError("gone")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()
    assert watcher.connected is False


def test_a_watcher_looks_again_when_its_device_disappears() -> None:
    """A USB touchscreen that re-enumerates can come back on a different port.

    Retrying only the original path is how the kitchen panel spent hours
    logging ENOENT against a node that was never coming back.
    """
    attempts = []

    def source(path):
        attempts.append(str(path))
        raise OSError("gone")

    watcher = TouchWatcher(
        "/dev/input/by-path/old-event",
        lambda: None,
        source=source,
        rescan=lambda: ["/dev/input/by-path/new-event"],
        sleep=lambda _seconds: watcher.stop() if len(attempts) >= 2 else None,
    )
    watcher.run()

    assert attempts == ["/dev/input/by-path/old-event", "/dev/input/by-path/new-event"]


def test_a_rescan_that_still_names_the_same_device_changes_nothing() -> None:
    attempts = []

    def source(path):
        attempts.append(str(path))
        raise OSError("gone")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        rescan=lambda: ["/dev/input/event9"],
        sleep=lambda _seconds: watcher.stop() if len(attempts) >= 2 else None,
    )
    watcher.run()
    assert set(attempts) == {"/dev/input/event9"}


def test_a_rescan_that_finds_nothing_keeps_waiting_on_what_it_had() -> None:
    attempts = []

    def source(path):
        attempts.append(str(path))
        raise OSError("gone")

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        source=source,
        rescan=list,
        sleep=lambda _seconds: watcher.stop() if len(attempts) >= 2 else None,
    )
    watcher.run()
    assert set(attempts) == {"/dev/input/event9"}


# --- finding the touchscreen again without an OSError (the desk latch) ------
#
# Verified live on the desk Pi 3B: the touchscreen's USB controller reset, the
# watcher fell back to the HDMI-CEC and audio-jack nodes, and when the real
# touchscreen re-enumerated three minutes later nothing ever re-subscribed —
# /proc/<pid>/fd still held only event0 hours on. A blocking read on a device
# that is open, healthy, and silent never raises, so every fix hung on an
# OSError was a fix that could not run.


def test_a_silent_fallback_device_cannot_latch_the_watcher_forever() -> None:
    from hadash_agent.touch import TICK

    clock = Clock()
    opened = []
    capability: list[str] = []
    fired = []

    def source(path):
        opened.append(str(path))
        if len(opened) == 1:
            # The HDMI-CEC node: open, healthy, and it says nothing but time.
            for _ in range(3):
                clock.now += 60.0
                yield TICK
            # Three minutes in, the touchscreen re-enumerates as a new node.
            capability.append("/dev/input/event2")
            clock.now += 60.0
            yield TICK
            raise AssertionError("still reading the silent device after the "
                                 "touchscreen came back")
        yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/input/event0",
        lambda: fired.append(1),
        clock=clock,
        source=source,
        rescan_capability=lambda: list(capability),
        rescan_seconds=60.0,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()

    assert opened == ["/dev/input/event0", "/dev/input/event2"]
    assert fired == [1], "the tap on the re-found touchscreen must land"


def test_the_capability_scan_is_paced_by_the_clock_not_by_events() -> None:
    # A touchscreen mid-swipe yields hundreds of events a second; each one
    # must not become a /proc scan.
    clock = Clock()
    scans = []

    def source(_path):
        for _ in range(200):
            clock.now += 1.0
            yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/input/event5",
        lambda: None,
        clock=clock,
        source=source,
        rescan_capability=lambda: scans.append(clock.now) or [],
        rescan_seconds=60.0,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()

    assert scans == [60.0, 120.0, 180.0]


def test_a_watcher_confirmed_on_a_touchscreen_stops_scanning() -> None:
    # A healthy panel should not grep /proc once a minute forever. Once the
    # scan finds the current path in the capability set there is nothing
    # better to move to, and it goes quiet until the device is next lost.
    from hadash_agent.touch import TICK

    clock = Clock()
    scans = []

    def source(_path):
        for _ in range(300):
            clock.now += 1.0
            yield TICK

    watcher = TouchWatcher(
        "/dev/input/event5",
        lambda: None,
        clock=clock,
        source=source,
        rescan_capability=lambda: (scans.append(clock.now), ["/dev/input/event5"])[1],
        rescan_seconds=60.0,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()

    assert scans == [60.0]


def test_the_capability_scan_rearms_when_the_device_is_lost() -> None:
    # The quiet earned by confirmation must not survive a disconnect: after a
    # USB reset the topology is new information, whoever we were before.
    from hadash_agent.touch import TICK

    clock = Clock()
    scans = []
    passes = []

    def source(path):
        passes.append(str(path))
        if len(passes) == 1:
            clock.now += 61.0
            yield TICK
            raise OSError("usb controller reset")
        clock.now += 61.0
        yield TICK

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: None,
        clock=clock,
        source=source,
        rescan_capability=lambda: (scans.append(clock.now), ["/dev/input/event9"])[1],
        rescan_seconds=60.0,
        sleep=lambda _seconds: watcher.stop() if len(passes) >= 2 else None,
    )
    watcher.run()

    assert scans == [61.0, 122.0]


def test_a_scan_that_finds_nothing_keeps_the_fallback_watch() -> None:
    # Fallback is still better than nothing — the move only happens when a
    # capability device actually exists to move to.
    from hadash_agent.touch import TICK

    clock = Clock()
    opened = []

    def source(path):
        opened.append(str(path))
        for _ in range(5):
            clock.now += 60.0
            yield TICK

    watcher = TouchWatcher(
        "/dev/input/event0",
        lambda: None,
        clock=clock,
        source=source,
        rescan_capability=list,
        rescan_seconds=60.0,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()

    assert opened == ["/dev/input/event0"]


def test_a_reenumerated_touchscreen_is_found_without_an_oserror(
    monkeypatch, tmp_path
) -> None:
    """End to end over a fake /proc: the strict rescan the service wires in
    really does pick up a touchscreen that enumerates after the fall back."""
    from hadash_agent import touch as touch_module
    from hadash_agent.touch import TICK, find_touch_devices

    proc = tmp_path / "devices"
    # The moment after the USB reset: the kernel's table names nothing
    # touch-capable, which is exactly what pushed the watcher into fallback.
    proc.write_text("")
    monkeypatch.setattr(touch_module, "can_read", lambda _path: True)
    monkeypatch.setattr(touch_module.glob, "glob", lambda _pattern: [])

    clock = Clock()
    opened = []
    fired = []

    def source(path):
        opened.append(str(path))
        if len(opened) == 1:
            clock.now += 61.0
            yield TICK  # scanned, found nothing, stayed put
            proc.write_text(KITCHEN_PANEL)  # the touchscreen re-enumerates
            clock.now += 61.0
            yield TICK
            raise AssertionError("still on the CEC node after the touchscreen "
                                 "returned")
        yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/input/event0",
        lambda: fired.append(1),
        clock=clock,
        source=source,
        rescan_capability=lambda: find_touch_devices(
            proc_devices=str(proc), allow_fallback=False
        ),
        rescan_seconds=60.0,
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()

    assert opened == ["/dev/input/event0", "/dev/input/event5"]
    assert fired == [1]


def test_the_default_source_ticks_while_the_device_is_silent(tmp_path) -> None:
    """A real device node, no events: the read must still hand control back.

    A fifo stands in for the CEC node — open, healthy, silent — because that
    is the shape that held the desk watcher captive. `select` with a timeout
    is what makes every fix above reachable at all.
    """
    import os
    import struct

    from hadash_agent.touch import _EVENT_FORMAT, TICK, read_events

    path = tmp_path / "event0"
    os.mkfifo(path)
    # O_RDWR so the open never blocks and the fifo stays writable.
    writer = os.open(path, os.O_RDWR)
    try:
        events = read_events(path, tick_seconds=0.01)
        assert next(events) == TICK, "silence must yield a tick, not a hang"

        os.write(writer, struct.pack(_EVENT_FORMAT, 0, 0, EV_KEY, BTN_TOUCH, 1))
        got = next(events)
        while got == TICK:
            got = next(events)
        assert got == (EV_KEY, BTN_TOUCH, 1)
        events.close()
    finally:
        os.close(writer)


def test_watching_a_power_button_is_not_a_way_to_wake_the_panel() -> None:
    """The fallback watches every readable input device, which is right for
    *trying* to wake a panel and wrong for *promising* that one can be woken.

    Those watchers open perfectly against an HDMI jack and a power button. It
    was that promise which let the kitchen panel sleep with nothing to wake it.
    """
    seen = []

    def source(_path):
        yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/input/event2",
        lambda: seen.append(watcher.connected),
        source=source,
        is_touchscreen_path=lambda path: str(path) == "/dev/input/event9",
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()
    assert seen == [False]


def test_a_real_touchscreen_does_count() -> None:
    seen = []

    def source(_path):
        yield (EV_KEY, BTN_TOUCH, 1)

    watcher = TouchWatcher(
        "/dev/input/event9",
        lambda: seen.append(watcher.connected),
        source=source,
        is_touchscreen_path=lambda path: str(path) == "/dev/input/event9",
        sleep=lambda _seconds: watcher.stop(),
    )
    watcher.run()
    assert seen == [True]


# --- the list for the admin's Device page (#233) ------------------------------

DSI_AND_USB = """N: Name="10-0038 generic ft5x06 (79)"
S: Sysfs=/devices/platform/soc/3f205000.i2c/i2c-11/i2c-10/10-0038/input/input2
H: Handlers=mouse0 event2 
B: PROP=2
B: EV=b
B: KEY=400 0 0 0 0 0
B: ABS=260800000000003

N: Name="Some USB Touch"
S: Sysfs=/devices/platform/xhci-hcd.0/usb1/1-1/1-1.2/input/input5
H: Handlers=mouse1 event5 
B: PROP=2
B: EV=b
B: KEY=400 0 0 0 0 0
B: ABS=260800000000003

N: Name="Keyboard"
S: Sysfs=/devices/platform/xhci-hcd.0/usb1/1-1/1-1.3/input/input6
H: Handlers=kbd event6 
B: PROP=0
B: EV=120013
"""


def test_the_touchscreen_list_names_link_listening_and_guard(tmp_path) -> None:
    from hadash_agent import touch as touch_module

    proc = tmp_path / "devices"
    proc.write_text(DSI_AND_USB)
    found = touch_module.list_touchscreens({"event2"}, {"Some USB Touch": "stream"}, str(proc))
    assert found == [
        {"name": "10-0038 generic ft5x06 (79)", "link": "i2c", "watched": True, "blocked": None},
        {"name": "Some USB Touch", "link": "usb", "watched": False, "blocked": "stream"},
    ]


def test_no_touchscreen_or_no_table_is_an_empty_list(tmp_path) -> None:
    from hadash_agent import touch as touch_module

    proc = tmp_path / "devices"
    proc.write_text('N: Name="Keyboard"\nH: Handlers=kbd event6 \nB: PROP=0\n')
    assert touch_module.list_touchscreens(set(), None, str(proc)) == []
    assert touch_module.list_touchscreens(set(), None, str(tmp_path / "absent")) == []
