#!/usr/bin/env python3
"""A touchscreen for a machine that has none (the lab VM).

A uinput multitouch device (ABS_MT_*, BTN_TOUCH, INPUT_PROP_DIRECT) that
libinput hands to the compositor like any panel's, and that the Pi agent's
touch watcher reads from /dev/input like any panel's.

    touchscreen.py serve [WIDTH HEIGHT]     create the device, take taps from the FIFO
    touchscreen.py tap X Y [MS]             one finger down at X,Y and up (through the FIFO)

A panel that sends touches nobody made (#189), for the kiosk guard: with a
number of seconds in /etc/pilab-touch-storm, `serve` streams about twenty
touches a second, off the screen's own range, for that long from the moment
the device is created (-1: for as long as it runs), and is quiet after.

Root only (it opens /dev/uinput). Stdlib only.
"""
import fcntl
import os
import struct
import sys
import time

FIFO = "/run/pilab-touch"
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT, UI_SET_PROPBIT = 0x40045564, 0x40045565, 0x40045567, 0x4004556E
UI_DEV_SETUP, UI_ABS_SETUP, UI_DEV_CREATE = 0x405C5503, 0x401C5504, 0x5501
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH = 0x14A
ABS_X, ABS_Y, MT_SLOT, MT_X, MT_Y, MT_ID = 0x00, 0x01, 0x2F, 0x35, 0x36, 0x39
INPUT_PROP_DIRECT = 1


def create(width: int, height: int) -> int:
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    for ev in (EV_KEY, EV_ABS, EV_SYN):
        fcntl.ioctl(fd, UI_SET_EVBIT, ev)
    fcntl.ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH)
    fcntl.ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT)
    for code, top in ((ABS_X, width - 1), (ABS_Y, height - 1), (MT_X, width - 1), (MT_Y, height - 1),
                      (MT_SLOT, 4), (MT_ID, 65535)):
        fcntl.ioctl(fd, UI_SET_ABSBIT, code)
        # value, minimum, maximum, fuzz, flat, resolution
        fcntl.ioctl(fd, UI_ABS_SETUP, struct.pack("H2xiiiiii", code, 0, 0, top, 0, 0, 0))
    # A USB id of nobody's, and a name that says what it is.
    fcntl.ioctl(fd, UI_DEV_SETUP, struct.pack("HHHH80sI", 0x03, 0x1209, 0x0001, 1, b"pilab touchscreen", 0))
    fcntl.ioctl(fd, UI_DEV_CREATE)
    return fd


def emit(fd: int, kind: int, code: int, value: int) -> None:
    now = time.time()
    os.write(fd, struct.pack("qqHHi", int(now), int((now % 1) * 1_000_000), kind, code, value))


def tap(fd: int, x: int, y: int, ms: int, serial: int) -> None:
    for kind, code, value in ((EV_ABS, MT_SLOT, 0), (EV_ABS, MT_ID, serial), (EV_ABS, MT_X, x), (EV_ABS, MT_Y, y),
                              (EV_KEY, BTN_TOUCH, 1), (EV_ABS, ABS_X, x), (EV_ABS, ABS_Y, y), (EV_SYN, 0, 0)):
        emit(fd, kind, code, value)
    time.sleep(ms / 1000)
    for kind, code, value in ((EV_ABS, MT_SLOT, 0), (EV_ABS, MT_ID, -1), (EV_KEY, BTN_TOUCH, 0), (EV_SYN, 0, 0)):
        emit(fd, kind, code, value)


STORM = "/etc/pilab-touch-storm"


def storm(fd: int, seconds: float, height: int) -> None:
    """The reported panel: two slots taking turns about every 50 ms, at
    positions above the screen, until `seconds` have passed (for ever when
    negative). In a thread of its own: taps are still taken."""
    end = None if seconds < 0 else time.monotonic() + seconds
    serial = 30000
    while end is None or time.monotonic() < end:
        for slot, y in ((3, -275), (0, -34)):
            serial = 30000 + (serial - 29999) % 30000
            for kind, code, value in ((EV_ABS, MT_SLOT, slot), (EV_ABS, MT_ID, serial), (EV_ABS, MT_X, 700),
                                      (EV_ABS, MT_Y, y), (EV_KEY, BTN_TOUCH, 1), (EV_SYN, 0, 0)):
                emit(fd, kind, code, value)
        time.sleep(0.025)
        for slot in (3, 0):
            for kind, code, value in ((EV_ABS, MT_SLOT, slot), (EV_ABS, MT_ID, -1), (EV_SYN, 0, 0)):
                emit(fd, kind, code, value)
        emit(fd, EV_KEY, BTN_TOUCH, 0)
        emit(fd, EV_SYN, 0, 0)
        time.sleep(0.025)
    print("storm over", flush=True)


def serve(width: int, height: int) -> None:
    fd = create(width, height)
    if not os.path.exists(FIFO):
        os.mkfifo(FIFO, 0o600)
    print(f"pilab touchscreen {width}x{height}: taps on {FIFO}", flush=True)
    try:
        with open(STORM) as handle:
            seconds = float(handle.read().strip())
    except (OSError, ValueError):
        seconds = 0.0
    if seconds:
        import threading

        print(f"storm for {seconds:g} s", flush=True)
        threading.Thread(target=storm, args=(fd, seconds, height), daemon=True).start()
    serial = 0
    while True:
        with open(FIFO) as fifo:
            for line in fifo:
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "tap":
                    serial += 1
                    # Said before the finger lands: the journal's time for
                    # this line is when the touch began (panel_check.py, rest).
                    print(f"down {parts[1]} {parts[2]}", flush=True)
                    tap(fd, int(parts[1]), int(parts[2]), int(parts[3]) if len(parts) > 3 else 70, serial)
                    print(f"tap {parts[1]} {parts[2]}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "tap":
        with open(FIFO, "w") as fifo:
            fifo.write(" ".join(sys.argv[1:]) + "\n")
    elif len(sys.argv) >= 2 and sys.argv[1] == "serve":
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 800, int(sys.argv[3]) if len(sys.argv) > 3 else 480)
    else:
        sys.exit(__doc__)
