# Bluetooth proxies

Small boards that listen for Bluetooth in each room and pass it to Home Assistant. [Bermuda](bermuda.md) needs one per room to tell rooms apart.

## Do you need it?

Only for room presence with Bermuda.

## What to install, and where

An ESP32 board flashed as an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) (the ready-made web installer takes a few minutes), or a Shelly Gen2 or later device with its Bluetooth gateway on. Place one in each room, add it to Home Assistant, and set its area.

An Android tablet running the Homeframe app can be one too: open the tablet's page under **Screens**, find **Bluetooth proxy**, and turn on **Use as a Bluetooth proxy**. Home Assistant finds the tablet under the ESPHome integration (the same device as its voice assistant and media player, if those are on) and adds it as a Bluetooth adapter in the tablet's area. It only listens and never connects to a device, so it does not replace an ESP32 for locks or sensors that need a connection.

This is new and **not yet seen on a real tablet**. Android listens in its low-power mode, so the tablet hears fewer announcements than an ESP32 does, and it hears nothing while its screen is really off. If Bermuda places people worse with the tablet than without it, turn it off and tell us on GitHub which tablet it is.

## How Homeframe finds it

Through Bermuda; Homeframe checks that Bluetooth receivers are in at least two areas.

## Common problems

- **Rooms are confused**: proxies near a shared wall hear both rooms. Move them to the far side of each room.
- **The tablet says it is not allowed to scan**: grant the permissions again from the tablet's setup steps, or on the tablet allow **Nearby devices** for Homeframe (on Android 11 and older, **Location**, with Location turned on).
- **The tablet says it is waiting for Home Assistant**: add the tablet under the ESPHome integration. Home Assistant only asks for Bluetooth once the device is added.
