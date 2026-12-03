# Turning a screen: rotation and flip

A screen hung on its side, upside down, or seen in a mirror is turned from the admin, at any time: no SSH and no reinstall.

## Where

**Screens**, the screen, **Overview**, the **Rotation** row:

- **0°, 90°, 180° or 270°** turn the picture clockwise.
- **Flip (mirror)** mirrors it left to right as well, for a screen seen in a mirror or through glass from behind.
- The small picture beside them shows where the top of the picture ends up, and the line under them says it in words.

The change is saved at once, and **Undo** puts it back.

## How each kind of screen turns

| Screen | What turns it |
|---|---|
| Raspberry Pi (or mini PC) with the Homeframe agent | The screen itself, at once. It stays turned after a restart, after the screen sleeps and wakes, and after the monitor is switched off and on. Touch turns with the picture, so a tap lands under your finger. |
| Homeframe tablet app | Android's own orientation: turns with the tablet, landscape, portrait, or either one upside down. Android cannot mirror the picture, so there is no Flip. |
| A plain browser, Fully Kiosk, or another kiosk app | The page turns itself in the browser. This is a fallback, and the admin says so. |
| TVs | No Rotation row: a TV's picture is the TV's own. |

### The browser fallback's limits

Only the page turns. The browser's or app's own bars, its dialogs and the system keyboard stay as they are, and a slow device can draw a turned page more slowly. If the kiosk app has its own rotation setting (Fully Kiosk does), use that instead.

## A Pi set up before this

A Pi turned when it was installed keeps that turn until you pick one in the Rotation row; the row shows the turn the screen reports, with "Not set here yet". Its agent updates itself to a version that can turn the screen. Until you reinstall the agent (the screen's **Device** tab), a monitor that is switched off and on can come back at the old turn for up to half a minute before the agent turns it again, and taps on a touchscreen do not turn with the picture. The row says when that applies.

## Common problems

- **The picture is the wrong way after picking a quarter turn.** Pick the other quarter (90° and 270° are opposite ways).
- **"The agent cannot turn this screen right now."** Its kiosk is not running, or the Pi runs its own desktop, whose own display settings decide. It is turned when the kiosk is back.
- **"Missing wlr-randr."** Reinstall the agent from the Device tab; it adds the tool that turns the display.
- **Taps land in the wrong place on a Pi touchscreen.** Reinstall the agent from the Device tab, so touch turns with the picture.

More on Pi screens: [Raspberry Pi wall screens](raspberry-pi.md).
