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

## How Homeframe finds it

Every `calendar` entity in Home Assistant. Editing is offered only where Home Assistant can change that calendar: Google, CalDAV and Local can; iCal links cannot. Walls edit only when the board allows it (Boards → Allow calendar edits).

## Common problems

- **"No calendars selected"**: pick at least one on the tile.
- **No edit buttons**: the calendar is read-only in Home Assistant, or the board does not allow edits.
- **Private events showing**: add words to hide under Look → Calendar.
