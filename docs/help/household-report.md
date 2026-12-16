# Household report

**Settings**, then **System**, then **Household report** shows how your house's Homeframe has been doing over the last 7 and 30 days: which screens were on, how often each one recovered by itself, whether updates worked, what the house did (the doorbell answered, announcements, camera popups, morning briefs), and which features the house uses.

It is for you. It stays on this server: Homeframe never sends it anywhere, there is no telemetry, and nobody else can see it.

## It is off until you turn it on

An upgrade never turns it on, and neither does the setup guide. While it is off, nothing is counted and nothing is kept.

Turn it on with the switch at the top of the section (or under **Features**). The report starts empty and fills in from that moment; it cannot look back at days before it was on.

## What it shows

- **Screens active:** how many of your screens, TVs and e-ink displays were online on at least one day of the period. An e-ink display sleeps between refreshes, so it counts as online while it checks in on time (the same check that tells you when one is late).
- **For each screen:** the days it was on (an e-ink display has no restarts to count, only reconnects), the share of the time it was online, and how many times it recovered by itself:
  - **Restarted itself:** its app, browser or agent stopped and came back on its own.
  - **Watchdog:** the screen's watchdog stepped in (restarted the computer, or reset its Wi-Fi).
  - **Reconnected:** it was offline and came back.
  - A restart that you or an update asked for is listed apart, and is not a fault.
- **Updates:** how many updates of a screen's software ended in the period, and how many worked.
  - A Raspberry Pi's or a TV's update is counted when it ends, whether it worked or not.
  - The Homeframe app on a tablet or phone updates itself (from an app store, or when you install a new version from the admin). It is counted when the app checks in on its new version, so it always worked. One that never came back is not counted: look at the screen in **Device health**.
  - A TRMNL e-ink display is counted when it checks in with new firmware. ESPHome displays do not say their firmware, so theirs are not counted.
- **Around the house:** how many times, and on how many days, the house did four things:
  - **Doorbell answered:** someone pressed Answer on a screen or phone when the doorbell rang.
  - **Announcements:** an announcement went out (from Home Assistant, the admin or the automation API).
  - **Camera popups:** a "Person at a camera" rule put a camera on the screens.
  - **Morning briefs shown:** a person's own morning brief came up on a screen or phone in the morning (5:00 to 10:30 AM), counted once per screen or phone a day. The house's brief does not count.
- **Features:** which features the house used, roughly how much ("a few times", "often"), and which ones are on but were never used. Each has a link to its page, where you can turn it off or read its help.

Some features cannot be counted, because nobody "uses" them by doing something: the weather, a photo frame, night mode. Those say **Not counted**, never "never used".

A few minutes are missing whenever the server itself restarts, so a screen that was on all day may show slightly less than 100%.

## What it keeps

One small record a day, for 90 days. A day older than that is deleted on its own.

Each day holds, for every shared screen, how many of that day's checks (one every five minutes) found it online, how many times it recovered, and how its updates ended; for each feature, a count of that day's uses that stops at 20; and for each of the four things around the house, a count of that day's that stops at 200.

It never keeps:

- who did something, or on which screen;
- when in the day something happened;
- what was played, said, shown, added or searched for (an announcement's words, which camera popped up, whose brief it was, who rang);
- the name of a screen, a room or a person (a screen's name is looked up only when you open the page);
- anything about a phone that is one person's own.

A screen you have removed stays in the past days as "A removed screen" until those days are 90 days old, or until you delete the report data.

## Turning it off and deleting it

- **The switch** stops the counting at once. What was already kept stays until you delete it or it is 90 days old.
- **Delete the report data** removes every day that was kept, at once. It cannot be undone. If the switch is still on, the report starts again from empty.

## Downloading it

**Download as JSON** and **Download as CSV** save the same numbers as a file on your own device. In the file your screens are "screen-1", "screen-2", never their names, so it is safe to attach to a bug report if you choose to. Nothing is sent unless you send it.

See also [Device health](device-health.md) for how each screen is doing right now, and [Reporting a problem](report-a-problem.md).
