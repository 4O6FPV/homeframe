# Bermuda

Bermuda is a Home Assistant integration that works out which room a phone, watch or tag is in from its Bluetooth signal.

## Do you need it?

For [room presence](room-presence.md), yes: it is the main way Homeframe knows which room each person is in.

## What to install, and where

1. Put a [Bluetooth proxy](bluetooth-proxies.md) in each room you want to tell apart.
2. Install [Bermuda](https://github.com/agittins/bermuda) from HACS and add it.
3. For iPhones and Apple Watches, which change their Bluetooth address, add them with Home Assistant's [Private BLE Device](https://www.home-assistant.io/integrations/private_ble_device/) integration first. Android phones can run the Home Assistant app's BLE transmitter.
4. In Bermuda, choose each person's devices. Bermuda makes an area sensor for each.
5. In Homeframe: People → the person → watch or phone room sensor.

## How Homeframe finds it

Homeframe sees Bermuda in Home Assistant and offers its area sensors.

## Common problems

- **Always the same room**: there is only one proxy, or the proxies are not in areas.
- **The room lags**: lower Bermuda's update interval, and add presence sensors to confirm.
