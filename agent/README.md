# Homeframe agent

The Pi-side half of **FR-P-1..6**. A small Python service that gives Home
Assistant real control of a wall panel: backlight, brightness, screensaver,
tap-to-wake, and a watchdog for the kiosk browser.

It replaces `wallpanel` and `kiosk_mode`. The difference is not cosmetic —
`wallpanel` paints a black `<div>`, which leaves the backlight on, the panel
warm, and the room faintly glowing. FR-P-2 rules that out in as many words:
*"Measured: panel backlight off (not a black div)."*

## What appears in Home Assistant

| Entity | What it does |
| --- | --- |
| `switch.<panel>_screen` | real backlight power — FR-P-2 |
| `number.<panel>_brightness` | backlight level, 1–100 |
| `switch.<panel>_screensaver` | enter/exit photo-slideshow mode |
| `binary_sensor.<panel>_touch` | fires on a tap, auto-clears after 30 s |
| `button.<panel>_reload` | reload the kiosk page |
| `sensor.<panel>_status` | diagnostic: mechanism, version, brightness |

All six share one MQTT device and one availability topic, so a Pi that loses
power shows every entity as unavailable rather than leaving `switch.*_screen`
reading "on" forever. Night blackout is then just

```yaml
service: switch.turn_off
target: { entity_id: switch.bedroom_screen }
```

driven by the `sleep_state` + sun automations that already exist (FR-P-3).

## Install

```bash
sudo ./install.sh --panel bedroom --url https://homeframe.lan \
  --kiosk-url 'https://homeframe.lan/dashboards/bedroom?token=...'
```

Then edit `/etc/hadash-agent.toml` (device token, discovery secret — a
provisioned install writes both) and `systemctl start hadash-agent`.

## Deploying a change

Two paths, for two different kinds of change:

- **Admin → Provision → Install** re-runs `install.sh` on the panel. It
  rotates the device token, rewrites the kiosk URL, runs apt, and renders
  every unit and drop-in — printing a diff of, and keeping a copy under
  `/var/backups/hadash/` of, anything it replaces. Use it for unit files,
  drop-ins and fresh panels.
- **scp hot-fix**, for agent *code* only: copy the package in and restart
  the unit. No token rotation, no apt, no reboot.

  ```bash
  scp -i ~/.ssh/hadash_pi hadash_agent/*.py <user>@<panel>:/tmp/hadash-agent/
  ssh -i ~/.ssh/hadash_pi <user>@<panel> '
    sp=$(ls -d /opt/hadash-agent/venv/lib/python3.*/site-packages/hadash_agent)
    sudo -n cp -a "$sp" /tmp/hadash-agent.bak &&
    sudo -n cp /tmp/hadash-agent/*.py "$sp"/ &&
    sudo -n rm -rf "$sp"/__pycache__ &&
    sudo -n systemctl restart hadash-agent'
  journalctl -u hadash-agent -n 20      # agent_starting version='…'
  ```

  Restart at uptime > 600 s. The agent's first sync applies whatever
  browser flags the server serves; a changed set asks for a reboot, which
  the uptime floor defers inside the first ten minutes (and re-touches once
  the floor passes). Roll back with `sudo cp /tmp/hadash-agent.bak/*.py
  "$sp"/` and another restart.

## How the screen actually goes dark

Three mechanisms, picked at startup and logged, because *"which one is this
panel using"* is the first question when someone says the screen did not go off:

1. `bl_power` in `/sys/class/backlight/*` — true panel power. DSI/DPI panels.
2. `brightness = 0` — panels whose driver has no `bl_power`.
3. A DPMS command — HDMI panels have no backlight node at all. The agent probes
   for `vcgencmd`, then `wlopm`, then `xset`, and logs which it chose.

**On HDMI, be clear about what this buys you.** DPMS cuts the video signal.
Whether the monitor's backlight then turns off is the *monitor's* decision —
most enter standby and go genuinely dark, some just display black. That is
precisely the distinction FR-P-2 draws, so it is logged as a caveat rather than
claimed as a pass. The way to settle it is to measure: if the panel is on a
smart plug with power monitoring, watch the wattage.

If the log says `mechanism='none'`, nothing will happen when HA turns the switch
off — install one of the three tools above, or set `screen.dpms_command`.

## Why touch is read from evdev and not the browser

With the backlight off, the first tap has to wake the screen **and go no
further**. If the browser were the wake source, that tap would also land on
whatever widget was under the finger — you would walk up to a dark bedroom panel
at 2am, touch it to see the time, and unlock the front door.

## The watchdog

FR-P-5 covers two different failures, and treating them as one is how watchdogs
turn into boot loops:

- **Crashed** — the process is gone. `Restart=always` in the unit handles it,
  and the agent deliberately does *not* also restart the unit; two supervisors
  racing produces a loop that looks exactly like the crash it was meant to fix.
- **Hung** — alive, systemd is satisfied, page frozen or WebSocket dead. Nothing
  below the agent can see this. A DevTools port that answers is not enough — it
  lives in the browser process, which outlives a frozen page by days — so the
  agent probes the page itself over CDP: a one-line evaluate that must answer
  (a frozen renderer cannot run it), carrying the runtime's own declaration of
  which resting face is up and a count of the animations still running beneath
  it — the rest sentinel — with a grace window so one slow page load is not
  treated as a hang. The probe installs nothing in the page.

Recovery is a ladder: a kiosk restart first, and when two of those change
nothing — or the server has said this board's GPU wedges on a bare restart —
the agent asks the host for a full reboot via the same request file, floored so
it can never fire inside the first ten minutes of uptime. The agent itself is
watched too: the unit is `Type=notify` with `WatchdogSec`, petted only after a
completed pass, so an agent wedged mid-tick is killed and restarted instead of
sitting `active (running)` for days.

## Testing

```bash
python -m pytest        # no hardware needed
```

Everything here runs against a fake sysfs tree, a fake broker, and a fake input
device. What that **cannot** prove is FR-P-2's measured criterion — that a real
backlight actually goes dark and draws less power. That needs the Pi, and it is
the one item still open on this milestone.
