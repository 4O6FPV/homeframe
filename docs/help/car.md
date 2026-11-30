# Your car

The car's battery, range, charging and lock on screens and the TV's info panel.

## Do you need it?

Only if your car has a Home Assistant integration.

## What to install, and where

Add your car's integration to Home Assistant, for example [Tesla Fleet](https://www.home-assistant.io/integrations/tesla_fleet/), Teslemetry, Kia/Hyundai, BMW, Volvo or Ford. Homeframe finds the car by itself. If you have more than one, pick which one under Screens → the TV → What the info lines read → Which car.

## How Homeframe finds it

Homeframe recognises the common car integrations. For any other integration, a device with a battery level and a range is taken to be a car (a phone is never taken for one). It picks the car's battery, range, charging and cable from the car's own entities, keeps its climate and locks out of your rooms, and fills in the TV's car when the house has one car. You can change any of them by hand.

## Common problems

- **The car's lock appears in a room**: the car integration is not one Homeframe recognises. Move the car out of the room's area in Home Assistant.
