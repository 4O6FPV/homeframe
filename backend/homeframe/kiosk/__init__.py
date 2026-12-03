"""Screens that already run a kiosk app, adopted as they are (#51).

Most Home Assistant households with a wall tablet already run a kiosk app on
it. Rather than asking them to reinstall, Homeframe drives that app through
its own documented interface and treats the screen like any other:

- **FreeKiosk**, **TouchKio** and **WallPanel** over MQTT, on the broker
  Homeframe already uses for Home Assistant (kiosk/mqtt.py);
- **Panel Assistant** through the Home Assistant entities its integration
  makes (kiosk/panel_assistant.py);
- **Kiosk Satellite** through its ESPHome entities in Home Assistant, and its
  page through its remote admin's documented API (kiosk/kiosk_satellite.py, #84);
- **Fully Kiosk Browser** keeps its own REST bridge (fully/), unchanged, and
  speaks the same adapter interface for the admin's test (kiosk/fully.py).

Every app sits behind one interface (kiosk/adapter.py): set the page, screen
on and off, brightness, reload, and a status. What an app cannot do is said in
its catalog entry (kiosk/apps.py), and the admin says it in the same words.
The driver (kiosk/bridge.py) stands in as the screen's agent on the directive
bus, so schedules, presence wake and Home Assistant's commands reach an
adopted screen with no caller changing. docs/ADOPT-KIOSKS.md is the design.
"""
