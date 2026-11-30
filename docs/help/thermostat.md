# Heating and cooling

See and set the temperature from a screen.

## Do you need it?

Only if you have a thermostat or air conditioner in Home Assistant, such as Ecobee, Nest, Honeywell, Tado or a smart AC.

## What to set up, and where

Add it with its integration in Home Assistant ([climate entities](https://www.home-assistant.io/integrations/climate/)), put it in an area, then add a Climate tile to a board.

## How Homeframe finds it

Any `climate` entity. A car's climate control is left out of rooms.

## Common problems

- **The temperature cannot be set in heat/cool (auto) mode**: Homeframe sets a single target temperature. Thermostats with two setpoints in auto mode (Ecobee's Auto, for example) are not supported yet. Switch the thermostat to Heat or Cool to set it from a screen.
