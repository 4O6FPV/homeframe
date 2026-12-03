"""The facts a probe reads, one shell command each.

Kept apart from `probe.py`, which decides what the answers mean: these are the
part that has to be right on a real Pi, and each carries the story of how it
was once wrong.
"""

from __future__ import annotations

# One shell per fact, run in a single session. Keyed so a failure leaves that
# one field empty rather than failing the probe: a Pi that cannot answer about
# its display is still a Pi we can describe.
FACTS: dict[str, str] = {
    "model": "tr -d '\\0' < /proc/device-tree/model 2>/dev/null",
    # A PC has no device tree: it names itself in DMI, often with its BIOS
    # vendor's placeholders, which provision/hardware.py skips.
    "dmi": (
        "for f in sys_vendor product_name board_vendor board_name; do "
        "  printf '%s=%s\\n' $f \"$(cat /sys/class/dmi/id/$f 2>/dev/null)\"; "
        "done"
    ),
    # A PC's CPU (an ARM cpuinfo has no model name) and every card's DRM
    # driver (amdgpu, i915, xe, v3d...), which tier a mini PC.
    "cpu": "sed -n 's/^model name[[:space:]]*: //p' /proc/cpuinfo 2>/dev/null | head -1",
    "gpu": (
        "for c in /sys/class/drm/card[0-9]*; do "
        "  case ${c##*/} in *-*) continue ;; esac; "
        "  d=$(readlink $c/device/driver) && basename \"$d\"; "
        "done 2>/dev/null | sort -u | paste -sd, -"
    ),
    "os_name": ". /etc/os-release 2>/dev/null && echo \"$PRETTY_NAME\"",
    "arch": "uname -m",
    "memory_kb": "awk '/MemTotal/ {print $2}' /proc/meminfo",
    # The mode line of the first connected output. `modetest` is not installed
    # by default, so this reads the kernel's own view.
    "resolution": (
        "for m in /sys/class/drm/*/modes; do "
        "  s=$(dirname $m)/status; "
        "  [ \"$(cat $s 2>/dev/null)\" = connected ] && head -1 $m && break; "
        "done 2>/dev/null"
    ),
    # Who owns a *graphical* session, if anyone: a session on a seat whose
    # Type is x11, wayland or mir. A seat alone is not enough. Console
    # autologin (raspi-config's "B2", and two of the house's walls) puts a
    # tty session on seat0 and tty1, and reading that as a desktop made the
    # admin's reinstall run the agent as that user, skip our own kiosk and
    # record a user kiosk unit that does not exist (2026-11-29, desk Pi 3B,
    # caught by the probe before anything was written). The earlier `||
    # pgrep` fallback never ran either: awk exits 0 on empty input.
    #
    # Or an X server started by `startx` from that console autologin (an old
    # kiosk or photo frame project: getty autologin, `startx` in the login
    # script, a browser in openbox's autostart). Its session stays Type tty, so
    # the loop above finds nothing, yet a desktop starts at every boot and would
    # fight our own kiosk for the screen (the photo frame CM4, 2026-12-02): the
    # user who owns the running `xinit` is that desktop's user.
    "desktop_user": (
        "u=$(loginctl list-sessions --no-legend 2>/dev/null | while read -r id _rest; do "
        "  t=$(loginctl show-session \"$id\" -p Type --value 2>/dev/null); "
        "  s=$(loginctl show-session \"$id\" -p Seat --value 2>/dev/null); "
        "  case \"$t\" in x11|wayland|mir) "
        "    [ -n \"$s\" ] && { loginctl show-session \"$id\" -p Name --value; break; } ;; "
        "  esac; "
        "done); "
        "if [ -n \"$u\" ]; then echo \"$u\"; "
        "else x=$(pgrep -xo xinit 2>/dev/null); [ -n \"$x\" ] && stat -c %U /proc/\"$x\"; fi"
    ),
    # Whom an installed agent runs as. `hadash` means this Pi already runs our
    # own kiosk, and a panel on a wall keeps the topology it was proven on
    # (install.sh keeps its compositor for the same reason).
    "agent_user": "systemctl show -p User --value hadash-agent.service 2>/dev/null",
    # `pgrep -x ... >/dev/null`, not `pgrep -q`. There is no `-q` on pgrep —
    # that is grep's — so the original silently errored and every machine
    # reported "none", including one with Xorg plainly running on it. Caught by
    # probing a Pi whose answer I already knew, which is the only way a wrong
    # answer that looks plausible ever gets caught.
    "display_server": (
        "if pgrep -x wayfire >/dev/null 2>&1 || pgrep -x labwc >/dev/null 2>&1 "
        "   || pgrep -x weston >/dev/null 2>&1 || pgrep -x cage >/dev/null 2>&1; "
        "then echo wayland; "
        "elif pgrep -x Xorg >/dev/null 2>&1 || pgrep -x X >/dev/null 2>&1; "
        "then echo x11; else echo none; fi"
    ),
    # Whether the agent is *installed*, asked directly.
    #
    # This used to be inferred from whether a version string could be read, and
    # those are different questions. On a Pi running the agent right now the
    # probe said `has_agent: false`, which would make an upgrade look like a
    # fresh install — and a fresh install is the one that rewrites the kiosk
    # unit on a working panel.
    #
    # `list-unit-files` rather than `is-active`, because an agent that is
    # installed and currently crashed is still installed, and treating it as
    # absent is how you end up installing over it.
    "agent_installed": (
        "systemctl list-unit-files hadash-agent.service >/dev/null 2>&1 "
        "&& echo yes || echo no"
    ),
    # Best-effort, and genuinely optional — the install layout puts the module
    # under the venv's site-packages, which the original two globs did not
    # cover. The `|| echo unknown` they ended with could never fire either: the
    # exit status of `grep | head | cut` is `cut`'s, and `cut` succeeds on
    # empty input. So the fallback that existed to say "installed, version
    # unknown" returned an empty string instead, and the empty string was read
    # as "not installed".
    "agent_version": (
        "grep -hoE '__version__ *= *\"[^\"]+\"' "
        "  /opt/hadash-agent/venv/lib/python*/site-packages/hadash_agent/__init__.py "
        "  /home/*/hadash-agent/hadash_agent/__init__.py "
        "  /opt/hadash-agent/hadash_agent/__init__.py "
        "  2>/dev/null | head -1 | cut -d'\"' -f2"
    ),
    # `-n` so it never blocks on a password prompt. A probe that hangs waiting
    # for stdin is a probe that times out for no reason a person can see.
    "can_sudo": "sudo -n true 2>/dev/null && echo yes || echo no",
    # Whether a browser is already running with its DevTools port open.
    #
    # Worth asking because a machine in `desktop` mode usually has a kiosk
    # somebody else set up, and that launcher decides this. The bedroom Pi's
    # did not pass `--remote-debugging-port`, so navigate, reload and the
    # on-screen keyboard had never worked on it — and nothing said so, because
    # each one fails on its own and looks like a separate small bug.
    #
    # Read from `/proc` for processes whose *name* is a browser, rather than
    # `pgrep -af chrom | grep -- --remote-debugging-port`. That earlier version
    # matched the shell running it: the `sh -c` command line contains both
    # "chrom" and the flag being searched for, so it answered `yes` on every
    # machine it was ever pointed at — a check that could not fail, hiding the
    # exact fault it exists to find. Caught on a desk Pi whose kiosk plainly
    # had no such flag.
    #
    # `pgrep -x` matches the process name exactly, so no shell can satisfy it,
    # and it takes one alternation rather than a list of patterns — passing
    # three names found nothing at all, which would have failed the other way.
    "kiosk_devtools": (
        "for p in $(pgrep -x 'chromium|chromium-browser|chrome' 2>/dev/null); do "
        "  tr '\\0' ' ' < /proc/$p/cmdline 2>/dev/null "
        "    | grep -q -- --remote-debugging-port && { echo yes; exit 0; }; "
        "done; echo no"
    ),
    # --- what the admin's guide says out loud -----------------------------
    #
    # A touchscreen, by name: one that says "touch", or failing that any input
    # device the kernel marks INPUT_PROP_DIRECT (bit 1 of PROP: input that lands
    # where it is touched) — a USB panel often never says the word. PROP and
    # not the ABS bitmap, because that one is printed in machine words and a
    # 32-bit Pi OS on a 64-bit kernel reads the words at the wrong width.
    "touch": (
        "python3 -c '"
        "import re\n"
        "for b in open(\"/proc/bus/input/devices\").read().split(\"\\n\\n\"):\n"
        "  n=re.search(r\"N: Name=.(.*).\",b)\n"
        "  p=re.search(r\"B: PROP=([0-9a-f ]+)\",b)\n"
        "  direct=int(p.group(1).split()[-1],16)&2 if p else 0\n"
        "  if n and (\"touch\" in n.group(1).lower() or direct):\n"
        "    print(n.group(1)); break\n"
        "' 2>/dev/null"
    ),
    # Whether the graphics driver the kiosk draws through is loaded at all. A
    # card that was not Raspberry Pi OS (or had the KMS overlay taken out of
    # its boot config) has no /dev/dri, and the kiosk would start onto nothing.
    "kms": "ls /dev/dri/card* >/dev/null 2>&1 && echo yes || echo no",
    # The clock the wall will show. Imager sets it; the guide offers this
    # browser's when the two differ.
    "timezone": (
        "timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null"
    ),
}
