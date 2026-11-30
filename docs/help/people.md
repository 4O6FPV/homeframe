# People

Homeframe's household comes from Home Assistant's people. Each person can have a phone sign-in, their own calendars and morning brief, chores, and alarms.

## Do you need it?

Recommended. Without people, phones always show the home board, alarms ring even when nobody is home, and the morning brief is the house's.

## What to set up, and where

In Home Assistant: Settings → People. Give each person a device that tracks home and away, usually their phone with the [Home Assistant app](phone-notifications.md). [Home Assistant's person docs](https://www.home-assistant.io/integrations/person/).

Children who do not use Home Assistant can be added in Homeframe as kids' profiles (Household → Chores).

## How Homeframe finds it

Every `person` in Home Assistant appears under People. Homeframe reads each one's home or away state. "Unknown" counts as home.

## Common problems

- **Someone always shows as away**: their phone's location is off, or the Home Assistant app's background location is not allowed.

## Larger text

Each screen has a **Text size** (Screens → the screen → Standard, Large or Larger). The words get bigger, and on the window board the spacing around them grows with them. A card that runs out of room leaves out its extras and never cuts a word off. Clocks and big readings keep their size.

A person can have their own text size for their phone (People → **Text on their phone**). It wins over the screen's own on a phone they are signed in to. A phone also follows its browser's text size (on an iPhone, Settings → Display & Brightness → Text Size), so someone who already made their phone's text bigger does not have to ask twice.

Names in right-to-left scripts (Arabic, Hebrew) keep their own direction wherever a screen shows them, so "שירה (אורחת)" or "غرفة المعيشة 2" never reorders the words around it.
