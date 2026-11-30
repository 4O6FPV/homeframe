# Energy use

Today's electricity use and cost on a screen.

## Do you need it?

Only if you want an energy tile. It needs a meter Home Assistant can read.

## What to set up, and where

Set up Home Assistant's energy dashboard: Settings → Dashboards → Energy, and add your grid consumption (and solar, gas or a price, if you have them). [Home Assistant energy docs](https://www.home-assistant.io/docs/energy/). Then add an Energy tile to a board.

## How Homeframe finds it

Homeframe reads the energy settings and statistics from Home Assistant.

## Common problems

- **"Energy data unavailable"**: the energy dashboard has no grid source yet.
- **"No price data"**: add a price or a cost sensor in the energy settings.
