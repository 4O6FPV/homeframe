#!/usr/bin/env python3
"""The lab VM as a wall panel, after boot-check.sh: pair it, use it, break it.

Each stage prints `ok` or `FAIL` lines; run one, several or all:

    panel_check.py --work DIR --server http://127.0.0.1:8080 [stage ...]

    devices    install the virtual touchscreen and the fake backlight (guest/setup-devices.sh)
    pair       read the code off the screen, adopt it through the server's API,
               and time how long until the board is on the glass
    themes     assign five themes in a row; each must be worn by the page
    touch      a finger on the virtual touchscreen: libinput, the compositor,
               Chromium, the tile (taps.py --attach --touch-cmd), and the
               agent's own touch watcher seeing the same finger
    rest       switch the screen off from the server (the backlight goes off),
               then one finger on the tile: the agent's touch watcher must
               light the backlight, that touch must press nothing, and the
               next one must do the errand; then the same after the screen
               rested by its screensaver's timer (a minute)
    backlight  make backlight writes hang 40 s and fail; the agent must keep
               reporting, and the server must be told `backlight-write-failed`
    fallback   make labwc die at every start; the agent must leave its fallback
               file and the kiosk must come up under cage
    relisten   the kiosk guard's second look (#189), under labwc and under
               cage: a touchscreen that streams for its first seconds is kept
               from the kiosk at its start, given back by the guard's own
               timer once quiet with the compositor still running, and a
               finger then reaches the tile; one that never stops stays away
               and the kiosk stays up
    offline    the saved screen policy with no server (#217): give the screen
               a night that dims and ends in a few minutes, stop the server
               answering, restart the guest; the agent must start from the
               policy on its disk, dim the backlight, and put the day level
               back at the end of the night, with the server still gone
               (not in the default list: it restarts the guest; needs
               --server-container)

The guest is reached over SSH on 127.0.0.1:$SSH_PORT (run-vm.sh) and its
browser's debugging port through an SSH tunnel. Stdlib only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "uiqa"))
import cdp  # noqa: E402
import taps  # noqa: E402

FAILS = 0
CDP_PORT = int(os.environ.get("PILAB_CDP_PORT", "19229"))


def say(ok: bool, what: str, detail: object = "") -> bool:
    global FAILS
    FAILS += 0 if ok else 1
    print(f"{'ok   ' if ok else 'FAIL '} {what}{': ' + str(detail) if detail != '' else ''}", flush=True)
    return ok


class Guest:
    def __init__(self, work: Path, port: int) -> None:
        self.base = ["ssh", "-q", "-i", str(work / "id"), "-p", str(port), "-o", "StrictHostKeyChecking=no",
                     "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=30", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=60"]
        self.work, self.port = work, port
        self.tunnel: subprocess.Popen | None = None

    def run(self, command: str, timeout: int = 600) -> str:
        r = subprocess.run([*self.base, "root@127.0.0.1", command], capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()

    def push(self, src: Path, dest: str) -> None:
        subprocess.run(["scp", "-q", "-r", "-i", str(self.work / "id"), "-P", str(self.port),
                        "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                        str(src), f"root@127.0.0.1:{dest}"], check=True, timeout=300)

    def open_tunnel(self) -> None:
        if self.tunnel and self.tunnel.poll() is None:
            return
        self.tunnel = subprocess.Popen([*self.base, "-N", "-L", f"127.0.0.1:{CDP_PORT}:127.0.0.1:9222", "root@127.0.0.1"])
        time.sleep(3)

    def page(self, match: str = "", wait: int = 240) -> cdp.Conn | None:
        """The kiosk's page, once the browser answers (it restarts on its own)."""
        self.open_tunnel()
        end = time.time() + wait
        while time.time() < end:
            try:
                tab = cdp.pick(cdp.pages("127.0.0.1", CDP_PORT, timeout=20), match)
                return cdp.Conn(tab["webSocketDebuggerUrl"], host="127.0.0.1", port=CDP_PORT, timeout=60)
            except Exception:  # noqa: BLE001 - not up yet
                time.sleep(5)
        return None

    def touch_cmd(self) -> str:
        return " ".join([*self.base, "root@127.0.0.1"]) + " /opt/pilab/touchscreen.py tap {x} {y}"


def shot(conn: cdp.Conn, path: Path) -> None:
    try:
        data = conn.call("Page.captureScreenshot", {"format": "png"}, timeout=120)["data"]
        path.write_bytes(base64.b64decode(data))
        print(f"      screenshot: {path}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"      no screenshot: {exc}", flush=True)


def _agent_paired(g: Guest) -> bool:
    return "backlight_mechanism" in g.run("journalctl -b -u hadash-agent --no-pager | grep -E 'backlight_mechanism' | tail -n 1")


def _agent_devices(g: Guest) -> None:
    """The paired agent's own words on the two devices (since its last start)."""
    last = "journalctl -b -u hadash-agent --no-pager | grep -E {} | tail -n 1"
    found = g.run(last.format("backlight_mechanism"))
    say("mechanism='bl_power'" in found or "mechanism='brightness'" in found, "the agent found the backlight",
        found[-140:] or "no backlight_mechanism line")
    found = g.run(last.format("touch_devices"))
    say("mode='capability'" in found, "the agent watches the touchscreen", found[-140:] or "no touch_devices line")


def devices(g: Guest, _a: taps.Admin, _args) -> None:
    g.run("rm -rf /root/pilab-guest")
    g.push(HERE / "guest", "/root/pilab-guest")
    out = g.run("bash /root/pilab-guest/setup-devices.sh 2>&1 | tail -n 8", timeout=1200)
    say("pilab touchscreen" in out, "virtual touchscreen is an input device", out.replace("\n", " | ")[:300])
    say("brightness" in out, "fake backlight is mounted", "")
    g.run("systemctl restart hadash-agent hadash-kiosk; sleep 45")
    if _agent_paired(g):
        _agent_devices(g)
    else:
        # An agent still showing its pairing code has not looked for a
        # backlight or a touchscreen yet: `pair` asks once it has a board.
        print("      (not paired yet: whether the agent finds them is checked after pairing)", flush=True)
    out = g.run("journalctl -b -u hadash-kiosk --no-pager | grep -iE 'pilab touchscreen|touch' | tail -n 3; "
                "systemctl show -p NRestarts --value hadash-kiosk")
    print("      kiosk on the touchscreen:", out.replace("\n", " | ")[-300:], flush=True)


def pair(g: Guest, admin: taps.Admin, args) -> None:
    conn = g.page()
    if not say(conn is not None, "the kiosk's browser answers"):
        return
    code = key = ""
    end = time.time() + 300
    while time.time() < end and not code:
        try:
            # The agent's own page (#252) draws the code in #codeText, with a
            # setup key; what follows the # in its address is the page's own
            # token, not a code. The server's code page (an older agent)
            # carries the code in its address.
            code = conn.evaluate("document.getElementById('codeText')?.textContent"
                                 " || (location.pathname.replace(/\\/$/, '') === '/agent/code'"
                                 " ? (location.hash || '').slice(1) : '') || ''") or ""
            key = conn.evaluate("document.getElementById('setupText')?.textContent || ''") or ""
        except Exception:  # noqa: BLE001
            conn = g.page() or conn
        if not code:
            time.sleep(5)
    say(bool(code), "a pairing code is on the screen", f"{len(code)} characters")
    shot(conn, g.work / "code-page.png")
    if not code:
        print("      page:", conn.evaluate("location.href + ' | ' + document.body.innerText.slice(0, 200)"))
        return
    waiting = admin.call("GET", "/api/pair/waiting").get("waiting", [])
    say(bool(waiting), "the server lists a screen waiting to be set up", len(waiting))
    body = {"code": code.strip(), "id": args.screen, "name": "Lab Pi", "room_id": args.room, "dashboard_id": args.board}
    if key.strip():
        body["setup_key"] = re.sub(r"\s", "", key)
    restarts_before = g.run("systemctl show -p NRestarts --value hadash-kiosk").strip()
    t0 = time.time()
    try:
        admin.call("POST", "/api/pair/claim", body)
        say(True, "adopted through the server's API")
    except RuntimeError as exc:
        say(False, "adopted through the server's API", exc)
        return
    board = None
    while time.time() - t0 < 600 and not board:
        try:
            c = g.page(wait=30)
            href = c.evaluate("location.href") if c else ""
            if c and ("/dashboards/" in href or "/panel" in href) and c.evaluate("!!document.querySelector('.hd-root')"):
                board, conn = href, c
        except Exception:  # noqa: BLE001 - the browser restarts with its new flags
            pass
        if not board:
            time.sleep(5)
    took = round(time.time() - t0)
    say(bool(board), "the board is on the glass after adoption", f"{took} s" if board else "not within 10 minutes")
    say(bool(board) and took < 180, "without waiting ten minutes (under 3)", f"{took} s")
    if board:
        time.sleep(15)
        shot(conn, g.work / "board.png")
    out = g.run("systemctl show -p NRestarts --value hadash-kiosk; systemctl is-active hadash-kiosk; "
                "ps -o comm= -C labwc,cage | sort -u | tr '\\n' ' '; grep -c . /etc/hadash-kiosk.env")
    print("      kiosk after pairing (restarts, state, compositor):", out.replace("\n", " | "), flush=True)
    if board:
        _second_restart(g, restarts_before)
    if board and "pilab touchscreen" in g.run("cat /proc/bus/input/devices"):
        # With the lab's devices installed (`devices`): the paired agent's view of them.
        end = time.time() + 90
        while time.time() < end and not _agent_paired(g):
            time.sleep(5)
        _agent_devices(g)


def _second_restart(g: Guest, restarts_before: str = "") -> None:
    """A just-adopted Pi restarts its browser once (#251) and owes no reboot (#248).

    In its first minute the agent changes the kiosk's env file up to three
    times: the flags its config serves, the sound server's line, and the
    flags for the hardware its first report names. Only the first got a quick
    restart of the browser; the next was a reboot on this fleet, held until
    ten minutes of uptime (agent kiosk.py, REBOOT_MIN_UPTIME_SECONDS): the Pi
    restarted itself under whoever had just paired it. Now the line rides the
    first reply and the later restart is the browser's too. Checked here,
    once the agent's first minute is over: no reboot is held, no restart is
    still waiting, and the browser that is up was started with everything in
    the env file.

    Since #251 the agent names its hardware with its config request, so the
    first flags are the machine's and the report's reply changes nothing:
    the kiosk unit is started again exactly once between adoption and the
    end of the agent's first minute, and nothing waits for the screen to
    rest. (systemd counts every start it makes after the browser is stopped:
    NRestarts, read before the claim and after the minute.)

    Should something be owed all the same, the lab restarts the agent and the
    kiosk itself, so that the reboot does not cut a later stage in two."""
    journal = "journalctl -b -u hadash-agent --no-pager | grep -cE '%s'"
    time.sleep(60)
    restarts = g.run("systemctl show -p NRestarts --value hadash-kiosk").strip()
    if restarts_before.isdigit() and restarts.isdigit():
        made = int(restarts) - int(restarts_before)
        say(made == 1, "the kiosk was restarted exactly once after pairing", f"{made} (NRestarts {restarts_before} to {restarts})")
        asked = g.run(journal % "kiosk_flags_restart_deferred|kiosk_flags_restart ").strip()
        say(asked == "0", "and no restart was put off until the screen rests", f"{asked} lines")
    else:
        say(False, "the kiosk's restart count could be read", f"{restarts_before!r} to {restarts!r}")
    held = g.run(journal % "kiosk_reboot_deferred").strip()
    waiting = g.run(journal % "kiosk_flags_restart_deferred").strip()
    done = g.run(journal % "kiosk_flags_restart .*screen resting").strip()
    owed = held != "0" or waiting != done
    say(held == "0", "no reboot is held for the ten-minute mark after pairing", f"{held} held")
    say(waiting == done, "no restart for the kiosk's env file is still waiting", f"{waiting} asked while in use, {done} done")
    env = g.run("grep -E '^(HADASH_KIOSK_FLAGS|PULSE_SERVER)=' /etc/hadash-kiosk.env")
    pid = g.run("pgrep -o -x chromium || pgrep -o -x chromium-browser || pgrep -o -x chrome").strip()
    started = g.run(f"tr '\\0' '\\n' < /proc/{pid}/environ | grep -E '^(HADASH_KIOSK_FLAGS|PULSE_SERVER)='") if pid else ""
    unquote = lambda text: sorted(line.replace('"', "") for line in text.splitlines())  # noqa: E731
    say(bool(pid) and unquote(env) == unquote(started), "the browser that is up was started with what the env file holds",
        f"{len(env.splitlines())} lines" if pid else "no browser")
    if g.run("test -S /run/hadash-audio/pulse/native && echo up").strip() == "up":
        say("PULSE_SERVER=" in started, "and with the sound server's line")
    else:
        print("      no sound server on this guest: its line is not expected", flush=True)
    if not owed:
        return
    print("      what the agent said about it:", flush=True)
    for line in g.run("journalctl -b -u hadash-agent --no-pager -o short-monotonic | "
                      "grep -E 'kiosk_|agent_adopted|zone|sound' | tail -n 25").splitlines():
        print("        " + line[:400], flush=True)
    print("      the agent owes a restart; the lab restarts the agent and the kiosk now instead", flush=True)
    g.run("systemctl restart hadash-agent hadash-kiosk")
    if g.tunnel:
        g.tunnel.terminate()
        g.tunnel = None
    time.sleep(30)
    conn = g.page(wait=240)
    say(conn is not None, "the kiosk's browser answers after the restart")


def themes(g: Guest, admin: taps.Admin, args) -> None:
    conn = g.page("/dashboards/") or g.page()
    if not say(conn is not None, "the board's page answers"):
        return
    for theme in args.themes.split(","):
        t0 = time.time()
        admin.call("PUT", "/api/themes/assignments", {"scope": "screen", "target": args.screen, "theme": theme})
        worn = None
        while time.time() - t0 < 150:
            try:
                worn = conn.evaluate("document.documentElement.getAttribute('data-th-world')")
            except Exception:  # noqa: BLE001 - mid-reload
                conn = g.page("/dashboards/", wait=60) or conn
            if worn == theme:
                break
            time.sleep(4)
        say(worn == theme, f"theme {theme} applied", f"{round(time.time() - t0)} s" if worn == theme else f"still wearing {worn}")


def touch(g: Guest, _a: taps.Admin, args) -> None:
    g.open_tunnel()
    before = g.run("journalctl -b -u hadash-agent --no-pager | grep -ciE 'touch'")
    results: list[dict] = []
    for attempt in (1, 2, 3):
        # Just after pairing the browser is started again with the flags the
        # server sends: a page that goes away under the first try is that.
        try:
            g.page(wait=120)
            panel = taps.Panel(f"127.0.0.1:{CDP_PORT}", None, args.tile, (800, 480), touch_cmd=g.touch_cmd())
            print("      window:", panel.ev("[innerWidth, innerHeight, devicePixelRatio]"), flush=True)
            results = [panel.tap(f"finger on the virtual touchscreen, errand {n}") for n in (1, 2)]
            break
        except Exception as exc:  # noqa: BLE001
            print(f"      (try {attempt}: the page went away: {exc})", flush=True)
            time.sleep(15)
    if not say(bool(results), "the board's page answers"):
        return
    for r in results:
        say(r["verdict"].startswith("ok"), r["label"], r["verdict"])
    after = g.run("journalctl -b -u hadash-agent --no-pager | grep -ciE 'touch'; "
                  "journalctl -b -u hadash-agent --no-pager | grep -iE 'touch' | tail -n 3")
    say(after.split("\n")[0] != before, "the agent's touch watcher saw the finger", after.replace("\n", " | ")[-300:])


BACKLIGHT = "/run/pilab-backlight"


def _power(g: Guest) -> str:
    """The fake backlight's bl_power: "0" is lit, anything else is off."""
    return g.run(f"cat {BACKLIGHT}/*/bl_power 2>/dev/null | head -n 1")


def _journal_time(g: Guest, since: float, unit: str, pattern: str, last: bool = False) -> float | None:
    """When (epoch seconds) a unit's journal first (or last) had a line since `since`."""
    out = g.run(f"journalctl -u {unit} --since @{int(since)} -o short-unix --no-pager | grep -E {pattern!r} "
                f"| {'tail' if last else 'head'} -n 1 | cut -d' ' -f1")
    try:
        return float(out)
    except ValueError:
        return None


# The page's resting face, read as the agent's own probe reads it (kiosk.py):
# screensaver.js names the face it follows on its mount.
SAVER = "document.querySelector('[data-saver]')?.dataset.saver || 'awake'"


def _board(g: Guest, args) -> taps.Panel:
    return taps.Panel(f"127.0.0.1:{CDP_PORT}", None, args.tile, (800, 480), touch_cmd=g.touch_cmd())


def _wait_face(panel: taps.Panel, want: str, seconds: float) -> tuple[str, float]:
    """The page's resting face (as the agent's own probe reads it), once it
    is `want` or the time is up; and how long that took."""
    t0 = time.time()
    face = ""
    while time.time() - t0 < seconds:
        face = panel.ev(SAVER)
        if face == want:
            break
        time.sleep(1)
    return face, time.time() - t0


AWAKE_FACES = ("awake", "off", "")


def _wait_resting(panel: taps.Panel, seconds: float) -> tuple[str, float]:
    """The page's face once it rests (any face), or what it was when the time ran out."""
    t0 = time.time()
    face = ""
    while time.time() - t0 < seconds:
        face = panel.ev(SAVER)
        if face not in AWAKE_FACES:
            break
        time.sleep(1)
    return face, time.time() - t0


def _wake_with_one_touch(g: Guest, panel: taps.Panel, args, label: str, x: int, y: int, lit_before: bool) -> taps.Panel:
    """One finger at the tile on a resting screen, then the errand.

    The first touch belongs to the wake: the agent's watcher lights the
    backlight (when it was off), and the page must take that touch as "someone
    is here" and no more. On a dark panel nobody can see what is under their
    finger. Returns the page to go on with (a new one when it was reloaded)."""
    t0 = float(g.run("date +%s.%N"))
    t = None
    try:
        t = panel.touch(x, y)
        face = panel.ev(SAVER)
    except Exception as exc:  # noqa: BLE001 - the page went away under the touch
        say(False, f"{label}: the page stays up through the wake (not reloaded, not closed)", exc)
    if not lit_before:
        lit = None
        end = time.time() + 20
        while time.time() < end and lit is None:
            if _power(g) == "0":
                lit = True
            else:
                time.sleep(1)
        tapped = _journal_time(g, t0, "pilab-touch", "down ", last=True)
        target = _journal_time(g, t0, "hadash-agent", "screen_target.*awake")
        took = f"{round((target - tapped) * 1000)} ms from the finger to the agent's wake" if tapped and target else "no time read"
        say(bool(lit), f"{label}: one touch lights the backlight (the agent's touch watcher)", took)
        if tapped and target:
            say(target - tapped < 2.0, f"{label}: the wake is prompt (under 2 s)", took)
    if t is None:
        time.sleep(10)
        panel = _board(g, args)
    else:
        say(face in AWAKE_FACES, f"{label}: one touch wakes the page", f"face after it: {face}")
        sheet = panel.dialog()
        say(not t["sent"] and not sheet, f"{label}: the waking touch pressed nothing",
            f"page saw {t['capture'] or 'no event'}; {len(t['sent'])} service call(s); sheet {sheet['name'] if sheet else 'none'}")
        if sheet:        # leave the board as it was for what follows
            panel.ev("document.querySelector('[role=dialog] [aria-label=Close]')?.click(); 0")
        time.sleep(3)    # past the waking gesture's tail (screensaver.js, 2 s)
    r = panel.tap(f"{label}: the next tap")
    say(r["verdict"].startswith("ok") and "woke" not in r, f"{label}: the next tap does the errand", r["verdict"])
    return panel


def _idle_log(panel: taps.Panel) -> str:
    """The page's own account of its resting (screensaver.js keeps a timeline)."""
    try:
        return panel.ev("JSON.stringify((window.__hdIdleLog || []).slice(-12))")[:1500]
    except Exception as exc:  # noqa: BLE001
        return f"not read: {exc}"


def rest(g: Guest, admin: taps.Admin, args) -> None:
    started = int(float(g.run("date +%s")))
    try:
        _rest(g, admin, args)
    finally:
        print("      agent:", g.run(f"journalctl -u hadash-agent --since @{started} --no-pager -o short-precise | cut -c8- "
                                    "| grep -E 'screen_target|glass|kiosk_|touch|backlight|WARNING|ERROR' | tail -n 40"
                                    ).replace("\n", "\n             ")[-5000:], flush=True)


def _rest(g: Guest, admin: taps.Admin, args) -> None:
    g.open_tunnel()
    try:
        panel = _board(g, args)
    except Exception as exc:  # noqa: BLE001
        say(False, "the board's page answers", exc)
        return
    first = panel.tap("awake, before any rest")
    if not say(first["verdict"].startswith("ok"), "awake: a tap does the errand", first["verdict"]):
        return
    tile = panel.ev(f"{taps.FIND_TILE}({json.dumps(args.tile)})")
    x, y = tile["x"], tile["y"]
    g.run(f"echo ok > {BACKLIGHT}/mode")

    # 1. Switched off from the server, as the admin's and Home Assistant's
    # screen switch do: the agent cuts the backlight, the page goes black.
    t0 = float(g.run("date +%s.%N"))
    try:
        admin.call("POST", f"/api/panels/{args.screen}/screen", {"on": False})
        off = None
        end = time.time() + 90
        while time.time() < end and not off:
            if _power(g) not in ("0", ""):
                off = time.time()
            else:
                time.sleep(2)
        say(bool(off), "screen off: the agent switched the backlight off",
            (g.run(f"tail -n 1 {BACKLIGHT}/writes") + " | " + g.run(
                f"journalctl -u hadash-agent --since @{int(t0)} --no-pager | grep screen_target | tail -n 1")[-60:]))
        face, took = _wait_face(panel, "black", 40)
        say(face == "black", "screen off: the page rests on its black face", f"{face} after {round(took)} s")
        if off:
            # Not at once: a person comes back later, and the agent has
            # looked at the glass a few times by then.
            time.sleep(args.rest_seconds)
            face = panel.ev(SAVER)
            say(_power(g) not in ("0", "") and face == "black", "screen off: still off and black before the touch",
                f"bl_power {_power(g)}, face {face}")
            print("      page's idle log:", _idle_log(panel), flush=True)
            panel = _wake_with_one_touch(g, panel, args, "screen off", x, y, lit_before=False)
            time.sleep(10)  # past the server's next look at the screen
            say(_power(g) == "0", "screen off: it stays lit after the wake", g.run(f"tail -n 1 {BACKLIGHT}/writes"))
    finally:
        try:
            admin.call("POST", f"/api/panels/{args.screen}/screen", {"on": True})
        except RuntimeError as exc:
            print(f"      (screen on: {str(exc)[:120]})", flush=True)

    # 2. Rested by its own idle timer. A wall's comes from its screensaver
    # (core/screensavers.py; its own `screen.idle_seconds` is overwritten), so
    # the lab gives it one that starts after a minute, the shortest there is.
    # It rests as its ambient face with the backlight lit, and the page
    # swallows the waking touch itself.
    made = admin.call("POST", "/api/screensavers", {"name": "Pi lab rest", "start_after_minutes": 1})
    try:
        admin.call("PATCH", f"/api/panels/{args.screen}", {"screensaver_id": made["id"]})
        time.sleep(3)
        panel.touch(5, 5)
        # The minute starts when the page stops saying it is in use, which it
        # does for 90 s after a touch (core/activity.js), on a heartbeat every
        # 15 s: about two and a half minutes from this touch, never under two.
        face, took = _wait_resting(panel, 240)
        say(face not in AWAKE_FACES, "idle: the page rests after its minute", f"{face} after {round(took)} s")
        if face not in AWAKE_FACES:
            time.sleep(5)
            _wake_with_one_touch(g, panel, args, "idle", x, y, lit_before=_power(g) == "0")
    finally:
        admin.call("PATCH", f"/api/panels/{args.screen}", {"screensaver_id": "default"})
        admin.call("DELETE", f"/api/screensavers/{made['id']}")


def backlight(g: Guest, admin: taps.Admin, args) -> None:
    print("      before:", g.run("cat /run/pilab-backlight/mode; tail -n 3 /run/pilab-backlight/writes").replace("\n", " | "))
    g.run("echo hang > /run/pilab-backlight/mode")
    t0 = time.time()
    # A change of screen state, which is what makes the agent write: off, then on.
    for state in ("off", "on"):
        try:
            admin.call("POST", f"/api/panels/{args.screen}/screen", {"on": state == "on"})
        except RuntimeError as exc:
            print(f"      (screen {state}: {str(exc)[:120]})", flush=True)
        time.sleep(50)
    told = ""
    while time.time() - t0 < 300 and not told:
        if args.server_container:
            logs = subprocess.run(["docker", "logs", "--since", "8m", args.server_container],
                                  capture_output=True, text=True, check=False)
            plain = re.sub(r"\x1b\[[0-9;]*m", "", logs.stdout + logs.stderr)
            told = next((line.strip()[:200] for line in plain.splitlines()
                         if "screen_not_shown" in line and "backlight-write-failed" in line), "")
        else:
            events = json.dumps(admin.call("GET", f"/api/panels/{args.screen}/events"))
            told = "backlight-write-failed" if "backlight-write-failed" in events else ""
        if not told:
            time.sleep(15)
    say(bool(told), "the server is told backlight-write-failed", told)
    log = g.run("journalctl -b -u hadash-agent --since '-6 min' --no-pager | grep -E 'backlight|report|watchdog' | tail -n 12")
    print("      agent:", log.replace("\n", "\n             ")[-1500:], flush=True)
    writes = g.run("cat /run/pilab-backlight/writes | tail -n 8")
    print("      writes:", writes.replace("\n", " | "), flush=True)
    say("ETIMEDOUT" in writes, "writes really hung and failed", "")
    # The report above reached the server while writes were still hanging:
    # that is the evidence the agent kept talking. Its journal is not (an
    # agent with nothing to say logs nothing).
    say(bool(told) and "backlight_write_slow" in log, "the agent carried on past a hung write",
        "backlight_write_slow logged, report delivered")
    say(g.run("systemctl show -p NRestarts --value hadash-agent") == "0", "the agent was not restarted by its watchdog")
    g.run("echo ok > /run/pilab-backlight/mode")


def fallback(g: Guest, _a: taps.Admin, _args) -> None:
    comp = g.run("ps -o comm= -C labwc,cage | sort -u | tr '\\n' ' '")
    print("      compositor before:", comp, flush=True)
    # labwc that dies of SIGSEGV at every start, as on the reporter's Pi.
    g.run("cp -p /usr/bin/labwc /usr/bin/labwc.real && printf '#!/bin/sh\\nsleep 0.5\\nkill -SEGV $$\\n' > /usr/bin/labwc.stub "
          "&& chmod 755 /usr/bin/labwc.stub && mv -f /usr/bin/labwc.stub /usr/bin/labwc && rm -f /var/lib/hadash-agent/display/compositor-fallback /var/lib/hadash-agent/display/labwc-worked "
          "&& systemctl restart hadash-agent hadash-kiosk")
    t0 = time.time()
    marker = ""
    while time.time() - t0 < 600 and not marker:
        time.sleep(15)
        marker = g.run("cat /var/lib/hadash-agent/display/compositor-fallback 2>/dev/null")
    say(bool(marker), "the agent left its fallback file", f"after {round(time.time() - t0)} s: {marker[:160]}")
    time.sleep(60)
    out = g.run("ps -o comm= -C cage | sort -u; systemctl is-active hadash-kiosk; "
                "curl -fs -m 20 http://127.0.0.1:9222/json/version | grep -c Browser")
    say(out.split("\n")[0] == "cage" and out.endswith("1"), "the kiosk runs under cage and its browser answers", out.replace("\n", " | "))
    print("     ", g.run("journalctl -b -u hadash-kiosk --no-pager | grep -cE 'SEGV|dumped'") + " labwc deaths in the journal;",
          g.run("journalctl -b -u hadash-agent --no-pager | grep -iE 'compositor|fallback' | tail -n 2")[-300:], flush=True)
    g.run("mv /usr/bin/labwc.real /usr/bin/labwc")
    print("      (labwc put back; the fallback file stays until the agent or labwc changes, or it is deleted)", flush=True)


GUARD_STATE = "/run/hadash-kiosk-guard/state.json"


def _guard_state(g: Guest) -> dict:
    try:
        return json.loads(g.run(f"cat {GUARD_STATE}"))
    except ValueError:
        return {}


def _compositor(g: Guest) -> tuple[str, str]:
    """(name, pid) of the kiosk's compositor."""
    out = g.run("for c in labwc cage; do p=$(pgrep -o -u hadash -x $c) && echo $c $p && break; done").split()
    return (out[0], out[1]) if len(out) == 2 else ("", "")


def _storm_start(g: Guest, seconds: float) -> None:
    """A new touchscreen that streams for `seconds` from its creation, and a
    start of the kiosk three seconds into it."""
    g.run(f"echo {seconds} > /etc/pilab-touch-storm; systemctl stop hadash-kiosk; "
          "systemctl restart pilab-touch; sleep 3; systemctl start hadash-kiosk")


def _relisten_under(g: Guest, args, want: str) -> None:
    label = f"[{want}]"
    fails_before = FAILS
    # Under cage: the agent's own fallback file, as after labwc kept dying.
    g.run("mkdir -p /var/lib/hadash-agent/display; "
          + ("echo '{\"compositor\": \"cage\", \"signal\": \"SIGSEGV\"}' > /var/lib/hadash-agent/display/compositor-fallback; "
             "chown hadash: /var/lib/hadash-agent/display/compositor-fallback" if want == "cage"
             else "rm -f /var/lib/hadash-agent/display/compositor-fallback"))
    # The guard gives a touchscreen back three times in one boot and no more
    # (one that keeps coming back noisy). Each half here starts from none, so
    # the stage can be run again without a restart of the guest.
    g.run("python3 - <<'EOF'\nimport json\np = '" + GUARD_STATE + "'\ntry:\n    s = json.load(open(p))\n"
          "    s.get('relisten', {}).update(given_back=0, live=0)\n    json.dump(s, open(p, 'w'))\n"
          "except (OSError, ValueError):\n    pass\nEOF")
    # 1. A burst: streams for 9 s from creation; the kiosk starts 3 s in.
    _storm_start(g, 9)
    t0 = time.time()
    time.sleep(4)
    state = _guard_state(g)
    name, pid = _compositor(g)
    say(name == want, f"{label} the kiosk runs under {want}", f"{name} pid {pid}")
    blocked = state.get("blocked") or []
    say(state.get("reasons") == ["stream"] and bool(blocked), f"{label} burst: blocked at the kiosk's start",
        f"{blocked} relisten={state.get('relisten')}")
    hidden = g.run("udevadm info --query=property --name=$(grep -A4 'pilab touchscreen' /proc/bus/input/devices "
                   "| grep -o 'event[0-9]*' | head -1 | sed 's,^,/dev/input/,') | grep -c LIBINPUT_IGNORE_DEVICE")
    say(hidden == "1", f"{label} burst: udev hides the touchscreen from libinput", hidden)
    given = None
    while time.time() - t0 < 60:
        state = _guard_state(g)
        if not state.get("blocked") and (state.get("relisten") or {}).get("given_back"):
            given = time.time() - t0
            break
        time.sleep(1)
    say(given is not None, f"{label} burst: given back by the guard's timer",
        f"{round(given)} s after the kiosk's start" if given is not None else f"still {state.get('blocked')}")
    after = _compositor(g)
    restarts = g.run("systemctl show -p NRestarts --value hadash-kiosk")
    say(after == (name, pid) and restarts == "0", f"{label} burst: the compositor was not restarted",
        f"{after[0]} pid {after[1]}, NRestarts={restarts}")
    print("      guard:", g.run("journalctl -b -u hadash-kiosk -t hadash-helper --no-pager | tail -n 3; "
                               "journalctl -b --no-pager -g 'given back|still kept' | tail -n 2").replace("\n", " | ")[-500:], flush=True)
    print("      compositor on the device:", g.run(
        "journalctl -b -u hadash-kiosk --no-pager | grep -iE 'pilab touchscreen|new.*(input|touch)|libinput' | tail -n 4"
    ).replace("\n", " | ")[-400:], flush=True)
    # 2. A finger reaches the tile through the compositor that was running all along.
    held = g.run(f"ls -l /proc/{pid}/fd 2>/dev/null | grep -o '/dev/input/event[0-9]*' | sort -u | tr '\\n' ' '; echo; "
                 "grep -A4 'pilab touchscreen' /proc/bus/input/devices | grep -o 'event[0-9]*' | head -1")
    node = held.split("\n")[-1].strip()
    say(bool(node) and f"/dev/input/{node} " in held + " ", f"{label} the running compositor has the touchscreen open",
        held.replace("\n", " | "))
    g.open_tunnel()
    verdict: object = "not tried"
    for _attempt in range(4):
        # The browser has only just started: its first answers can be cut off.
        try:
            g.page(wait=120)
            panel = taps.Panel(f"127.0.0.1:{CDP_PORT}", None, args.tile, (800, 480), touch_cmd=g.touch_cmd())
            verdict = panel.tap(f"{label} a finger after the give-back")["verdict"]
        except Exception as exc:  # noqa: BLE001
            verdict = exc
        if str(verdict).startswith("ok"):
            break
        time.sleep(10)
    say(str(verdict).startswith("ok"), f"{label} a finger after the give-back reaches the tile", verdict)
    say(_compositor(g) == (name, pid), f"{label} still the same compositor after the tap", "")
    # 3. A touchscreen that never stops: stays away, the kiosk stays up.
    _storm_start(g, -1)
    time.sleep(50)
    state = _guard_state(g)
    relisten = state.get("relisten") or {}
    say(state.get("reasons") == ["stream"] and relisten.get("tries", 0) >= 2,
        f"{label} endless storm: still blocked after the 10 s and 30 s looks", f"relisten={relisten}")
    out = g.run("systemctl is-active hadash-kiosk; systemctl show -p NRestarts --value hadash-kiosk; "
                "curl -fs -m 20 http://127.0.0.1:9222/json/version | grep -c Browser")
    say(out.split("\n") == ["active", "0", "1"], f"{label} endless storm: the kiosk is up and was not restarted",
        out.replace("\n", " | "))
    print(f"RESULT relisten {want}: {'ok' if FAILS == fails_before else 'FAIL'}", flush=True)


def relisten(g: Guest, _a: taps.Admin, args) -> None:
    helper = HERE.parent.parent.parent / "agent" / "systemd" / "hadash-helper"
    if helper.is_file():
        # This tree's helper, whatever the lab server's bundle carried.
        g.push(helper, "/usr/lib/hadash-agent/hadash-helper")
        g.run("chown root:root /usr/lib/hadash-agent/hadash-helper; chmod 755 /usr/lib/hadash-agent/hadash-helper")
    dropin = g.run("ls /etc/systemd/system/hadash-kiosk.service.d/ | tr '\n' ' '")
    say("25-hadash-kiosk-guard.conf" in dropin, "the kiosk has the guard's drop-in", dropin)
    try:
        for want in ("labwc", "cage"):
            if want == "labwc" and "20-hadash-kiosk-labwc.conf" not in dropin:
                print("      (no labwc drop-in on this install: labwc skipped)", flush=True)
                continue
            _relisten_under(g, args, want)
    finally:
        g.run("rm -f /etc/pilab-touch-storm /var/lib/hadash-agent/display/compositor-fallback; "
              "systemctl restart pilab-touch hadash-kiosk")


def _level(g: Guest) -> tuple[str, str]:
    """The fake backlight: (bl_power, brightness). "0" is lit; 255 is full."""
    out = g.run(f"cat {BACKLIGHT}/*/bl_power {BACKLIGHT}/*/brightness 2>/dev/null").split()
    return (out[0], out[1]) if len(out) >= 2 else ("", "")


def _wait_level(g: Guest, want: tuple[str, str], seconds: int) -> tuple[bool, tuple[str, str], float]:
    t0 = time.time()
    got = ("", "")
    while time.time() - t0 < seconds:
        got = _level(g)
        if got == want:
            return True, got, time.time() - t0
        time.sleep(3)
    return False, got, time.time() - t0


NIGHT_PERCENT = 12
NIGHT_RAW = str(max(1, round(255 * NIGHT_PERCENT / 100)))
#: The day's level, served with the night: not full, so that a screen back at
#: "the day level" is seen to wear the one in its saved policy (#217).
DAY_PERCENT = 60
DAY_RAW = str(max(1, round(255 * DAY_PERCENT / 100)))


def offline(g: Guest, admin: taps.Admin, args) -> None:
    """The saved screen policy, with no server, across a restart (#217)."""
    if not say(bool(args.server_container), "the lab server's container is named (--server-container)"):
        return
    panels = admin.call("GET", "/api/panels")
    panels = panels if isinstance(panels, list) else panels.get("panels", [])
    before = next(p for p in panels if p["id"] == args.screen)["screen"]
    g.run(f"echo ok > {BACKLIGHT}/mode")
    # A night by the screen's own clock: begun an hour ago, over in six to
    # seven minutes (the restart takes one or two of them).
    now = int(float(g.run("date +%s")))
    end = (now // 60 + 7) * 60

    def hhmm(at: int) -> str:
        return g.run(f"date -d @{at} +%H:%M").strip()

    night = {"night_start": hhmm(now - 3600), "night_end": hhmm(end), "night_mode": "dim",
             "night_brightness": NIGHT_PERCENT, "night_idle_seconds": 0, "day_brightness": DAY_PERCENT}
    paused = False
    try:
        admin.call("PATCH", f"/api/panels/{args.screen}", {"screen": {**before, **night}})
        kept = ""
        t0 = time.time()
        while time.time() - t0 < 120 and night["night_end"] not in kept:
            time.sleep(4)
            kept = g.run("cat /var/lib/hadash-agent/policy.json 2>/dev/null")
        if not say(night["night_end"] in kept and '"dim"' in kept and f'"day_brightness": {DAY_PERCENT}' in kept,
                   "the agent saved the policy on its disk, the day's brightness with it",
                   kept[:260] or "no policy.json"):
            return
        # The server stops answering (frozen: requests hang, then time out),
        # and the screen is restarted: what is on its disk is all it has.
        subprocess.run(["docker", "pause", args.server_container], check=True, capture_output=True)
        paused = True
        g.run("systemctl reboot", timeout=60)
        time.sleep(25)
        up = ""
        t0 = time.time()
        while time.time() - t0 < 600 and up != "up":
            try:
                up = g.run("echo up", timeout=40)
            except subprocess.TimeoutExpired:
                up = ""
            if up != "up":
                time.sleep(5)
        if not say(up == "up", "the guest came back from its restart", f"{round(time.time() - t0) + 25} s"):
            return
        left = end - int(float(g.run("date +%s")))
        say(left > 45, "the restart left some of the night to see", f"{left} s to its end")
        line = ""
        t0 = time.time()
        while time.time() - t0 < 150 and not line:
            line = g.run("journalctl -b -u hadash-agent --no-pager | grep -m1 starting_without_server")
            if not line:
                time.sleep(4)
        say(bool(line), "the agent started without its server", line[-150:] or "no starting_without_server line")
        ok, got, took = _wait_level(g, ("0", NIGHT_RAW), max(20, left - 10))
        say(ok, f"night, no server, after a restart: the backlight is lit at {NIGHT_PERCENT}%",
            f"bl_power {got[0]}, brightness {got[1]} of 255, {round(took)} s after the guest answered")
        # The end of the night, by the screen's own clock.
        wait = end - int(float(g.run("date +%s")))
        time.sleep(max(0, wait))
        ok, got, took = _wait_level(g, ("0", DAY_RAW), 60)
        say(ok, f"the night ended, still no server: the backlight is at the day's {DAY_PERCENT}%, not full",
            f"bl_power {got[0]}, brightness {got[1]} of 255, {round(took)} s after {night['night_end']}")
        state = subprocess.run(["docker", "inspect", "-f", "{{.State.Paused}}", args.server_container],
                               capture_output=True, text=True, check=False).stdout.strip()
        heard = g.run("journalctl -b -u hadash-agent --no-pager | grep -c policy_updated")
        say(state == "true" and heard.strip() in ("0", ""), "the server never answered in that time",
            f"container paused: {state}; policy lines from a server this boot: {heard.strip() or 0}")
        print("      agent:", g.run("journalctl -b -u hadash-agent --no-pager -o short-precise | cut -c8- | grep -E "
                                    "'screen_target|starting_without|policy|backlight_mechanism|WARNING' | tail -n 14"
                                    ).replace("\n", "\n             ")[-2600:], flush=True)
        print("      writes:", g.run(f"tail -n 8 {BACKLIGHT}/writes").replace("\n", " | "), flush=True)
    finally:
        if paused:
            subprocess.run(["docker", "unpause", args.server_container], check=False, capture_output=True)
        why = ""
        for _ in range(12):  # a server just thawed takes a moment to answer
            try:
                taps.Admin(args.server, args.user, args.password).call(
                    "PATCH", f"/api/panels/{args.screen}", {"screen": before})
                why = ""
                break
            except Exception as exc:  # noqa: BLE001
                why = str(exc)[:160]
                time.sleep(5)
        if why:
            print(f"      (the screen's policy was not put back: {why})", flush=True)


STAGES = {"devices": devices, "pair": pair, "themes": themes, "touch": touch, "rest": rest, "backlight": backlight,
          "fallback": fallback, "relisten": relisten, "offline": offline}
#: `offline` restarts the guest: named, never run by default.
DEFAULT_STAGES = [name for name in STAGES if name != "offline"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--server", required=True, help="the lab server as this host reaches it")
    ap.add_argument("--ssh-port", type=int, default=int(os.environ.get("SSH_PORT", "12222")))
    ap.add_argument("--screen", default="lab-pi")
    ap.add_argument("--room", default="living_room")
    ap.add_argument("--board", default="livingroom-window")
    ap.add_argument("--tile", default="lights")
    ap.add_argument("--themes", default="bloom,mono,paper,cinema,artifact")
    ap.add_argument("--rest-seconds", type=int, default=45, help="how long the screen stays off before the waking touch")
    ap.add_argument("--server-container", help="the lab server's Docker container, to read its log")
    ap.add_argument("--user", default="demo")
    ap.add_argument("--password", default="homeframe-demo")
    ap.add_argument("stages", nargs="*", default=DEFAULT_STAGES)
    args = ap.parse_args()
    guest = Guest(args.work, args.ssh_port)
    admin = taps.Admin(args.server, args.user, args.password)
    try:
        for name in args.stages:
            print(f"== {name}", flush=True)
            STAGES[name](guest, admin, args)
    finally:
        if guest.tunnel:
            guest.tunnel.terminate()
    print(f"== {'PASS' if not FAILS else f'FAIL ({FAILS})'}")
    return FAILS


if __name__ == "__main__":
    sys.exit(main())
