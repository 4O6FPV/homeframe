# Timers and helpers

The TV's one-press buttons use small helpers in Home Assistant: a timer for "10-minute timer", a date for "pets fed", a timer for the Goodnight countdown.

## Do you need it?

Only for the buttons that use one. The others (room lights, lock up, close the garage, a scene) use your devices directly.

## What to set up, and where

In Home Assistant: Settings → Devices & services → **Helpers** → Create helper. Make a **Timer** for each countdown, or a **Date and/or time** for "pets fed". [Helpers in Home Assistant](https://www.home-assistant.io/docs/configuration/helpers/).

Then in Homeframe: Screens → the TV → Buttons, and pick the helper for each button.

The Goodnight button starts your timer. What happens when it finishes is your own automation, triggered by the timer finishing.

## Common problems

- **"This TV has no timer set"**: pick a timer for that button.
