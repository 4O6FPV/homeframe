# Device health

**Screens**, then **Device health**, shows every screen in the house on one page: wall screens, tablets, phones, browsers, TVs and e-ink displays. It's the place to look when a screen seems wrong, and the one place to check that they're all fine.

![Device health in the admin: a summary line, then a card per screen with its status, last seen, board and Diagnose](../images/device-health.png)

## The summary

The line at the top says how many screens there are and how many need attention: **8 screens, 1 needs attention.** A screen that is still being set up is counted apart, as a to-do, not as a fault.

Screens that need attention come first. **Show** narrows the page to **Needs attention** or **Working**, and **Order** sorts by name or by when each screen was last seen instead.

## What each screen shows

Each screen has a card with its status in words (the same words as on **Home** and the **Screens** list), and what it reports about itself:

| Fact | What it means |
| --- | --- |
| **Last seen** | When it last checked in with Homeframe. |
| **Board** | The board it should show. |
| **Drawing** | Whether its page is actually drawing that board. **No, the picture has stopped** means the page froze. |
| **App** or **Agent** | The version of the Homeframe app (tablets, phones, TVs) or agent (Raspberry Pi and mini PC wall screens) it runs, and whether an update is available. |
| **Last updated** | When it last came back on a new version. |
| **Wi-Fi** | The signal: Excellent, Good, Fair or Weak, with the reading in dBm. **Wired** for a screen on a network cable. |
| **Battery** | A tablet's or e-ink display's charge, and whether it's charging. |
| **Temperature** | The processor's temperature, or a tablet's battery's. In the house's units. |
| **Storage** | The space left on it. |
| **Running for** | How long since it last started. A screen that keeps restarting shows a short time here. |
| **Last problem** | The last thing that went wrong: the app crashed, the picture stopped, an update failed, storage filled up. |
| **Touch** | A Raspberry Pi or mini PC screen's touchscreen: fine, **phantom touches** (it sends touches nobody made), **touches off screen**, **touch ignored** when the screen is set to ignore touch, or **touch off** when the screen's computer left a faulty touchscreen out so the screen could start (or after the screen kept stopping as it started). [What to do](raspberry-pi.md#common-problems) |
| **Restarts** | How often it restarted itself this week, and when it last did. A restart you or Homeframe asked for (an update, **Restart**, **Refresh**) is not counted. |

A fact the screen doesn't report is left out. Older screens report less: update the app or agent for the rest (see [Screen updates](screen-updates.md)).

## Diagnose

**Diagnose** checks the screen there and then, and says what it found in plain words, with what to do:

> The hallway tablet hasn't checked in for 18 minutes. It may have lost Wi-Fi or power.
> **What to do:** Check that it's plugged in and on Wi-Fi, then give it a minute. If it doesn't come back, restart the tablet.

It checks, in order:

1. **Can Homeframe reach it?** For a tablet that Homeframe set up over the network, Diagnose also asks whether the tablet still answers on the network, to tell an app that stopped from a tablet that lost its Wi-Fi.
2. **Is it drawing?** Whether its page is drawing, or has frozen.
3. **Does its board load?** Whether its board still exists and is published.
4. **Is Home Assistant connected?** On the server, and for a TV, on the TV itself.
5. **Is there room on it?** Storage is a problem under 200 MB and worth a look under 1 GB.
6. **Is an update waiting?**
7. Its **battery**, **Wi-Fi**, **temperature** and **restarts**, where it reports them.

The first problem it finds is said at the top, with the fix. **Everything it checked** lists the rest. A check that can't be answered (the screen doesn't report it, or it's offline) says so and is never counted as a problem.

## Restart, Refresh, Update

Each card offers only what that kind of screen can do:

- **Restart**: a Raspberry Pi screen restarts its browser; a tablet with the Homeframe app restarts the app (over the network connection Homeframe set it up with); a TV restarts the Homeframe app. The device itself keeps running. Homeframe asks first. A Raspberry Pi screen needs version 0.6.0 of the screen software or later to restart its browser on request: on an older one, Restart says **Update this screen first**, and **Update** brings it up to date.
- **Refresh** reloads the screen's page, as publishing a board does. On a TV it reloads its settings.
- **Update** appears when a newer version is available. A Raspberry Pi screen updates as under [Screen updates](screen-updates.md); a tablet or TV updates the next time nobody is using it. A tablet or TV with Homeframe from Google Play is kept up to date by Google Play instead.
- **Report a problem** opens **Settings**, then **System**, where you can build a report with the house taken out of it (see [Reporting a problem](report-a-problem.md)).

## TV check-in

Below the screens, with the TV app on, is the TVs' **morning check-in** and each TV's last 24 hours: reconnects, crashes and when its screen went on and off.
