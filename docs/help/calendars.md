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
- lets anyone tap a name in the legend to hide or show that person's events on that screen. This is only for a while: when the screen next rests, it goes back to the board's choice. To hide a calendar from the start (a work calendar on the kitchen wall), add it under Boards → the board → This room → **Calendars hidden at first**.

## How Homeframe finds it

Every `calendar` entity in Home Assistant. Editing is offered only where Home Assistant can change that calendar: Google, CalDAV and Local can; iCal links cannot. Walls edit only when the board allows it (Boards → Allow calendar edits).

## Common problems

- **"No calendars selected"**: pick at least one on the tile.
- **No edit buttons**: the calendar is read-only in Home Assistant, or the board does not allow edits.
- **Private events showing**: add words to hide under Look → Calendar.
