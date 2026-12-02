# Panel Assistant

[Panel Assistant](https://panel-assistant.io/) runs Home Assistant dashboards on Android wall panels and looks after them from Home Assistant. A panel that runs it can appear on Homeframe's Screens page, with its screen run on the same schedule as every other screen.

## What Homeframe can do through it

Homeframe reaches the panel through the entities Panel Assistant makes in Home Assistant:

- Turn the screen off and on: at night, when the room is empty, and when someone comes in.
- Brightness and dimming at night.
- Reload the dashboard.
- Whether the panel is online, and its Panel Assistant version.

What it cannot do: show a Homeframe board. Panel Assistant shows Home Assistant dashboards only. For a Homeframe board on the panel, switch it to the [Homeframe tablet app](android-tablet.md) (below). Panel Assistant reports no battery either.

## What to set up, and where

1. Homeframe connected to Home Assistant ([Connecting Home Assistant](home-assistant.md)).
2. In Panel Assistant's settings for the panel, keep **Screen** on, so the panel's screen is a light entity in Home Assistant.
3. In Homeframe: Screens → Add a screen → Another screen app, choose Panel Assistant and the screen, then **Test** and **Add screen**.

## Switching to the Homeframe app

Install the Homeframe app on the panel (Android 11 or later), open it, and pair it onto this screen with **Replace a screen** under Screens → Add a screen → Enter the code. The screen keeps its room and schedule, and then shows its Homeframe board.

## Common problems

- **"Home Assistant has no Panel Assistant screen for this panel"**: the panel's Screen setting is off in Panel Assistant, so there is no light entity to drive.
- **"Home Assistant says the panel is unavailable"**: the panel is off or off the network; Panel Assistant's own Repairs in Home Assistant say why.
