# Bluetooth proxies

Small boards that listen for Bluetooth in each room and pass it to Home Assistant. [Bermuda](bermuda.md) needs one per room to tell rooms apart.

## Do you need it?

Only for room presence with Bermuda.

## What to install, and where

An ESP32 board flashed as an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) (the ready-made web installer takes a few minutes), or a Shelly Gen2 or later device with its Bluetooth gateway on. Place one in each room, add it to Home Assistant, and set its area.

## How Homeframe finds it

Through Bermuda; Homeframe checks that Bluetooth receivers are in at least two areas.

## Common problems

- **Rooms are confused**: proxies near a shared wall hear both rooms. Move them to the far side of each room.
