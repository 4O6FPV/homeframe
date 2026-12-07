# Calendars

Today's and the week's events on screens and phones, each person's first events in their morning brief, trip countdowns, and adding events from a screen.

## Do you need it?

Recommended. Homeframe reads calendars through Home Assistant, so any calendar Home Assistant supports works.

## What to install, and where

In Home Assistant, add your calendars:
- [Google Calendar](https://www.home-assistant.io/integrations/google/)
- [CalDAV](https://www.home-assistant.io/integrations/caldav/) for iCloud, Nextcloud, Fastmail and others
- [Local Calendar](https://www.home-assistant.io/integrations/local_calendar/) for a calendar that lives in Home Assistant
- [Remote Calendar](https://www.home-assistant.io/integrations/remote_calendar/) for a read-only iCal link

Then in Homeframe: pick calendars on a board's calendar tile, and each person's calendars under People.

## A family calendar

Give each person their calendars and a color under People. The calendar then:

- shows a legend: each person's color beside their name. Calendars nobody owns, or that two people share, are under **Family**. With nobody set up, the legend names each calendar instead.
- has **Side by side** in the full calendar: one column per person for today and tomorrow, and an event two people share drawn once across both columns. A phone keeps the list. A calendar tile can show it too (its view **people**).
- has **Month** in the full calendar (with one calendar too): a week per row, each event a bar in its person's color, an event of several days one bar across them, and an event people share one bar with each of their colors and initials. Tap a day to see all of it; the arrows go to the months either side, and **This month** comes back. A calendar tile's view **month** shows the same bars.
- shows an event that is on several people's calendars once, in the list and on e-ink displays too, naming everyone it belongs to. Homeframe treats two events as the same when they have the same title, start and end (and the same ID, when both calendars give one).
- lets anyone tap a name in the legend to show only that person's events on that screen; tap more names to add them, and **Everyone** shows everyone again. Each screen remembers its choice, through the night and a restart. To hide a calendar from the start (a work calendar on the kitchen wall), add it under Boards → the board → This room → **Calendars hidden at first**; a screen that has its own choice starts again from this when you change it.
- shows **all-day events** as a band at the top of each day, in the list, side by side and a month's day, before the day's timed events.
- shows **the day's dinner** under each day (from [Mealie's meal plan](mealie.md)), in the list and side by side, where the board offers Meals.
- shows a person's **shift rotation** ("4 on, 4 off", "2 days, 2 nights, 4 off") as a light band in their column side by side, and a line under each day of the list. Set it under People → the person → **Shift rotation**: pick a pattern or make your own (up to 8 parts of 1 to 28 days each), and the first day of its first part. Homeframe counts whole days from there, so a clock change never moves a shift.
- shows a school's or team's calendar in **its own name and color** instead of under Family: add it by its link and choose **Its own (a school or team calendar)** under **Whose calendar** ([Calendar links](calendar-links.md)).

## Repeating events

**Add event** has **Repeats**: **Daily**, **Weekly** (pick the days), **Monthly** (on the date, on "the second Tuesday", or on the last one of its weekday) or **Yearly**; **Every** sets every 2 weeks, every 3 months and so on; **Ends** is never, on a date, or after a number of times.

A repeating event says how it repeats ("Every week on Monday and Wednesday, until June 12") and has a repeat mark in the list and side by side. To change one, tap it, then choose **This event** (only this one) or **This and following** (this one and every later one; the repeat itself can change here too). **Delete every one** deletes the whole series.

Which calendars can do this is Home Assistant's to say:
- **Local Calendar** and **Google Calendar**: adding, and changing or deleting one, this and following, or all.
- **CalDAV**: Home Assistant can add events to some CalDAV calendars, but not change them from Homeframe.
- **Links** (iCal feeds, Remote Calendar) are read-only: their repeats are shown, not changed.

Repeats keep their time across daylight saving: a 9:00 AM event stays at 9:00 AM. Home Assistant stores the event in its own time zone, so set that to your home's (Home Assistant → Settings → System → General).

## How Homeframe finds it

Every `calendar` entity in Home Assistant. Editing is offered only where Home Assistant can change that calendar: Google, CalDAV and Local can; iCal links cannot. Calendars Homeframe reads itself sit beside them: an iCloud, Nextcloud or other CalDAV account's calendars can be changed from Homeframe too ([Apple iCloud calendars](icloud-calendar.md), [Nextcloud](nextcloud.md), [CalDAV accounts](caldav.md)); calendars from a link or a Google or Microsoft sign-in are read-only. Walls edit only when the board allows it (Boards → Allow calendar edits).

## Common problems with repeats

- **"One occurrence cannot repeat on its own"**: choose **This and following** to change how the rest of the series repeats.
- **A repeat Homeframe cannot show** (set up in another app, such as "the last weekday of every other month") is described in words and kept as it is; pick another repeat to replace it.
- **Home Assistant refused the change**: some calendars do not take "this and following" or a new repeat; change it in the calendar's own app.

## Common problems

- **"No calendars selected"**: pick at least one on the tile.
- **No edit buttons**: the calendar is read-only in Home Assistant, or the board does not allow edits.
- **Private events showing**: add words to hide under Look → Calendar.
