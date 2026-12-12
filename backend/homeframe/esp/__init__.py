"""Small ESP32 touchscreens as room screens (#58): a "room remote" for a cheap
LVGL panel, as an ESPHome config Homeframe writes.

  boards.py    the boards with a ready hardware definition, and where each
               pin came from
  config.py    the ESPHome config: one fixed layout, sized for the board
  controls.py  the room's controls, picked from what its wall shows
  models.py    the screen's record
  store.py     the records and their keys
  state.py     what the screen asks the server for every minute: the date,
               the weather line, the alert of the moment, whether it is night

The routes are api/esp_screens.py; docs/ESP32-SCREENS.md says how to add one.
Nothing here pushes a config to a device: the admin shows it, a person
installs it from ESPHome.
"""
