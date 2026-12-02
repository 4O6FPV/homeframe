# Recorded kiosk app messages

What each kiosk app Homeframe can adopt (backend/homeframe/kiosk) says on the
wire, as its own documentation and source show it, for the adapter tests in
tests/unit/test_kiosk_adapters.py. No test talks to a live device.

- `freekiosk.json`: the retained `availability` and the `state` JSON of a
  FreeKiosk tablet named `lobby` (FreeKiosk docs/MQTT.md, "Topic Structure"
  and "State").
- `touchkio.json`: the retained `…/state` topics of a TouchKio Pi
  (TouchKio js/integration.js: `kiosk`, `display`, `page_url`, `battery_level`,
  `app/version`).
- `wallpanel.json`: WallPanel's `connection`, `state` and `sensor/battery`
  (WallPanel website/docs/remote-control and WallPanelService.kt).
- `panel_assistant.json`: the Home Assistant registry entries and states the
  Panel Assistant integration makes for one panel (its strings.json entity
  names: Screen, Reload dashboard, Panel Assistant version, Status).

Addresses are from the documentation range (192.0.2.0/24) and example.com.
