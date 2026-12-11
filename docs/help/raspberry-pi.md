# Raspberry Pi wall screens

A Raspberry Pi behind a monitor or touchscreen makes the best wall screen: it really turns off, wakes on a touch, recovers by itself if the browser hangs, and is managed from the admin.

## Which Pi

| Pi | What you get |
|---|---|
| Pi 5 (4 GB or more) | Everything: smooth live cameras (several at once), blur and motion effects |
| Pi 4 (2 GB or more) | Everything, with fewer live cameras (two) and lighter effects |
| Pi 3, Zero 2 W | Works in the light tier: no live camera video, simpler motion |

See the [Hardware guide](hardware-guide.md) for screens.

## How to set one up

In Homeframe: **Screens**, then **Add a screen**, then **Raspberry Pi**.

**Download the Homeframe Imager file** and double-click it: Raspberry Pi Imager opens with Homeframe in its list. Write the card with your Wi-Fi and a name, and switch the Pi on. It finds your Homeframe server by itself and shows a code and a setup key; adopt it under **Waiting to be set up** and type both. [Step by step](raspberry-pi-imager.md)

Under **Other ways: the official Raspberry Pi OS**:

1. **New Pi: Raspberry Pi Imager.** Write **Raspberry Pi OS Lite (64-bit)**, add two first-boot lines to the card, and switch the Pi on. It installs the screen software and shows a code, as above.
2. **It already has Raspberry Pi OS.** Paste one line in a terminal on the Pi. It installs the screen software and shows a code, as above.
3. **Adopt over SSH.** Homeframe finds the Pi, signs in once with its password (it is not kept), and installs the screen software with a progress bar. [Turning on SSH and finding the address](raspberry-pi-ssh.md)

Every way, the screen updates from Homeframe afterwards; you never write the card again. [Screen updates](screen-updates.md)

A mini PC works too, often for less than a Pi 5. [Use a mini PC as a screen](mini-pc.md)

## What you see when it starts

A Pi from the Homeframe image starts with the Homeframe name on a dark screen and no scrolling text. A Pi set up the other ways (Raspberry Pi OS, then the one line or the install over SSH) gets the same: the installer says so at the end, and it shows from the next restart.

- **What it changes:** a few words on the Pi's kernel line (`/boot/firmware/cmdline.txt`), one line in `/boot/firmware/config.txt` (no rainbow square), and the Homeframe splash in place of the one Raspberry Pi OS came with. Copies of both files as they were are kept in `/var/backups/hadash-boot`. The login prompt is also taken off the screen itself, so it does not flash between the splash and your screen. To log in with a keyboard plugged into the Pi, press Ctrl+Alt+F2. SSH works as before.
- **To get the boot text back:** on the Pi, run `sudo hadash-quiet-boot off`, then restart. `sudo hadash-quiet-boot on` sets it again. `sudo hadash-restore-desktop` also puts the boot back as it was.
- **To never have it:** add `--no-quiet-boot` to the end of the install line (with the one line from **Add a screen**, before the semicolon: `... --pair --no-quiet-boot; rm -f "$f"`). The Pi remembers, so later installs and updates leave the boot alone.
- **If the installer says the splash was not set up:** it could not download what the splash needs, or the Pi's `cmdline.txt` is not the usual single line. Nothing was changed and the screen works as before, with its boot text. With the network back, run `sudo hadash-quiet-boot on`.
- A Pi that keeps its own desktop (`--desktop-user`) is not changed, and a mini PC has its own start-up screen.

## What is not supported

- **32-bit Raspberry Pi OS.** Write the card again with the Homeframe image, or the 64-bit Raspberry Pi OS.
- **Raspberry Pi OS Bullseye or older.** Write the card again with the Homeframe image, or the current release.

## How Homeframe finds it

On your network by its name, then by address. After installing, the Pi reports to Homeframe by itself.

A Pi from the Homeframe image looks for Homeframe the other way round: it listens for Homeframe's announcement, for one passed on by a screen that is already set up, and asks your network for the name `homeframe`. If it finds nothing, press **Type the address instead** on its screen and type the address **Screens** → **Add a screen** shows. See [If the screen can't find your Homeframe](network-discovery.md#if-the-screen-cant-find-your-homeframe).

## Common problems

- **The screen shows only `_` (or a login prompt) and no code**: the screen software is running, but the Pi also starts the Raspberry Pi OS desktop, and the desktop has the display. A desktop and a Homeframe screen cannot share one display. **Add a screen** says so next to the Pi under **Waiting to be set up**, and a screen that is already set up says it on its page.
  - Paste the line from **Add a screen** again. It now sees the desktop, turns it off at boot (nothing is removed), says so, and restarts the Pi; then the code appears. `sudo hadash-restore-desktop` puts the desktop back.
  - If the installer stops and asks, add `--replace-desktop <user>` to make the Pi a Homeframe screen only, or `--desktop-user <user>` to keep the desktop.
  - Still no code? On the Pi, run `sudo hadash-doctor`. It prints what it finds, with your addresses, names and keys left out, and says what stands out. Paste it into an issue.
- **The screen says "Can't reach Homeframe" and shows no code**: the Pi is running, but it gets no answer from your Homeframe server at the address on the screen. Check the Pi's network (a weak Wi-Fi signal is the usual cause; a network cable settles it) and that the server is running. The screen keeps trying, and the code appears by itself when the server answers. Nothing has to be restarted.
- **The screen shows "Connect to Wi-Fi" and no code**: the Pi has no network at all (the Wi-Fi it was installed over is gone, or its password changed). Touch your network on the screen, type its password on the keys the screen shows, and touch **Connect**; or plug in a network cable. The code appears by itself once the Pi is on your network.
- **You need to see what the Pi detected (USB devices, sound, touch, displays)**: Screens → the screen → Device → **Look inside this screen** has a device report, and remote access (SSH) you can turn on for a while. No keyboard on the Pi needed. [Look inside a screen](look-inside-a-screen.md)
- **"No graphics driver"**: the card was flashed with a non-standard image. Write the card again with the Homeframe image.
- **The screen goes black but stays lit**: some HDMI monitors keep their backlight on. A USB-C portable touch monitor, or the official touch display, turns fully off.
- **Night dim does nothing on an HDMI monitor**: Homeframe sets a monitor's own brightness over its cable (DDC/CI) when the monitor answers. Screens → the screen → Device → **Backlight** says whether it does. If it does not, look for a DDC/CI switch in the monitor's own menu and restart the screen. Full brightness is the level the monitor was set to with its own buttons, so set that first.
- **The monitor stays lit, or shows "no signal", while the screen is off**: turn on **Monitor standby** (Screens → the screen → Device). Homeframe then also asks the monitor itself to sleep and to wake over its cable, using only the power modes the monitor says it has. It is off by default because some monitors need their own power button to wake from standby: try it once while you are near the screen. A screen with several monitors has each one dimmed and listed there (screen software 0.7.27).
- **The screen's Device page says "This screen's backlight is left alone"**: on some clone ribbon-cable (DSI) displays the backlight does not answer when Homeframe dims it or switches it off, and asking can upset the touchscreen. Homeframe notices the first time, and from then on leaves that backlight alone: the screen stays lit and rests on a black page. Unplug the screen from power once after the first time it happened, wait a few seconds, and plug it back in; a restart is not enough to bring touch back. If the display is fine after all, choose **Control it** (next item).
- **Touch misbehaves, or the picture stays dark, after the screen dims or switches off**: Screens → the screen → Device → **Backlight** has three choices. No reinstall needed; the screen follows within a minute.
  - **Automatic** (the default): Homeframe dims the screen and switches it off, and stops by itself if the backlight does not answer.
  - **Leave it alone**: Homeframe never switches or dims this screen's backlight. The screen stays lit and rests on a black page. Homeframe also writes nothing to a backlight that is already on at the right level when the screen starts.
  - **Control it**: Homeframe dims and switches the screen off even if the backlight once did not answer, and forgets that it did.
  - If touch had already stopped working, unplug the screen from power once after changing the setting. The setting needs screen software 0.7.15 or newer; the row says so while the screen has not confirmed it.
- **The picture is sideways or upside down**: Screens → the screen → Rotation. No reinstall needed. [Turning a screen](screen-rotation.md)
- **Touch stops working**: Screens → the screen → Restart screen power-cycles a USB-powered monitor (needs a Pi 4 or 5 and the monitor on a USB port).
- **Taps do nothing, or things open by themselves**: the display's touch panel may be sending touches nobody made, or touches at positions off the screen. It happens with clone displays after a Raspberry Pi OS or kernel update, and it comes from the panel or its driver, not from Homeframe. The screen's Device page says so when it sees it (the **touch** reading turns to "phantom touches" or "touches off screen").
  - To see it yourself, on the Pi with your hands off the screen: `sudo timeout 5 libinput debug-events | grep -c TOUCH_DOWN`. Anything above 0 is a touch nobody made.
  - Then tap once while `sudo libinput debug-events` runs. A healthy panel prints a position between 0 and 100 for each touch (`TOUCH_DOWN ... 44.00/52.10`); a negative number or one far above 100 is off the screen.
  - Reseat the display's ribbon cable, look up the lines the display's maker gives for `/boot/firmware/config.txt`, or try the previous Raspberry Pi OS release.
  - Until it is fixed: Screens → the screen → Device → **Ignore touch**. The screen takes no touch and is still a display; a mouse and a keyboard still work.
- **The screen flashes a login prompt or goes black for a moment, or keeps restarting, and has a touchscreen**: a touch panel that sends touches nobody made can stop the screen's display program as it starts, again and again. Homeframe checks for this before each start: it listens to the touchscreen for a second, and one that is sending such touches is left out for that start, so the screen comes up as a display. The same happens to all touch when the screen stopped three times in a row as it started, whatever the cause.
  - The screen's Device page says **Touch is off on this screen** with the reason, and the **touch** reading says "touch off". A mouse and a keyboard still work.
  - Touch comes back by itself: Homeframe listens to that touchscreen again after ten seconds, then after 30 seconds, two minutes, and every five minutes, and gives it back to the running screen as soon as it is quiet. A panel that only chatters for a few seconds as it powers up has touch again within seconds. It is also checked every time the screen starts. When all touch is off because the screen kept stopping, Homeframe restarts the screen's browser once to try again after ten minutes without a fault; restarting the Pi checks from scratch.
  - To fix the cause: reseat the display's ribbon cable at both ends, or try the other Raspberry Pi OS release (the newer one or the one before it). The same panel can misbehave on one and work on the other.
  - **Ignore touch** now also switches touch off on the Pi itself, not only in the page, so it works for a panel like this too. The Device page says when that has taken effect.
  - On the Pi, `sudo hadash-doctor` has a "touch guard" line saying which touchscreen is left out and why, and `journalctl -u hadash-kiosk | grep "kiosk guard"` shows each decision.
