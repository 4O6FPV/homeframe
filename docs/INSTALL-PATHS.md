# Install paths

Start small: Home Assistant and one screen. Then add one piece at a time for what you want. Each goal below lists its chain of dependencies in the order to set them up, what each adds, and the help article for each step. Feature ids match [FEATURES.md](FEATURES.md) and the registry.

## The minimal install

**Home Assistant + Homeframe + one screen.** About fifteen minutes.

1. [Home Assistant](help/home-assistant.md), 2024.4 or later, with devices sorted into [areas](help/rooms-and-areas.md).
2. Homeframe: the Home Assistant add-on, or `docker compose up -d` on any always-on machine ([INSTALL.md](INSTALL.md)).
3. One screen: any tablet or phone in a browser, a spare monitor with a [Raspberry Pi](help/raspberry-pi.md), or an [Android TV](help/android-tv.md).

You get boards for each room, alerts (locks, garage, leaks, smoke, offline screens), photos on resting screens (sample photos), notes, night mode, the PIN for locks and backups (`boards`, `rooms`, `alerts`, `photos`, `notes`, `night_mode`, `security_pin`, `backup`, `phone_view`, `send_photo`).

## Without Home Assistant

**Homeframe + one screen**, no Home Assistant at all ([Without Home Assistant](STANDALONE.md)):

1. Homeframe with `docker compose up -d` ([INSTALL.md](INSTALL.md)); answer **No, not yet** to "Do you use Home Assistant?" in the guided setup.
2. Settings → Calendars & weather: your town ([Weather without Home Assistant](help/weather-open-meteo.md)) and your calendars' links ([Calendar links](help/calendar-links.md)).
3. One screen, as above.

You get `calendar`, `weather`, `todo_lists`, `photos`, `notes`, `chores`, `countdowns`, `morning_brief` (weather, events, countdowns, notes) and screens dark at night on a clock. Add [Immich](help/immich.md) or an iCloud shared album for your photos, [Mealie](help/mealie.md) for meals, [Plex](help/plex.md) for the TVs. Connect Home Assistant later for everything else; nothing set up is lost.

## Things most households add next

These need nothing new beyond a stock Home Assistant, so the admin offers them under Finish setting up:

- **Weather, calendar, shopping list, morning brief** (`weather`, `calendar`, `todo_lists`, `morning_brief`): a weather service (new installs have Met.no), calendars and a to-do list in Home Assistant.
- **Wake-up alarms** (`alarms`): nothing; add speakers and the [speaker address](help/speaker-address.md) to ring speakers too.
- **Rules** (`rules`): nothing; presence sensors make "in the room" rules reliable.
- **An MQTT broker**: the add-on the most features need. Screens appear in Home Assistant (`screens_in_home_assistant`), and it is required for camera popups, greetings, and presence sensors in Home Assistant. On Home Assistant OS, install the Mosquitto add-on ([MQTT](help/mqtt.md)).

## By goal

### "I want a proper wall screen"

`wall_screens`

1. A Raspberry Pi 5 (best), 4 or 3, and a screen ([Hardware guide](help/hardware-guide.md)).
2. Raspberry Pi OS Lite (64-bit) with SSH on ([Raspberry Pi](help/raspberry-pi.md)).
3. Screens → Add a screen → Raspberry Pi.
4. Optional: [MQTT](help/mqtt.md), so Home Assistant can switch it off and on.

### "I want a tablet on the wall"

`tablet_app`, then optionally `battery_care`, `intercom`, `tablet_voice`, `tablet_camera`, `tablet_presence`

1. An Android 11+ tablet, kept plugged in ([Android tablets](help/android-tablet.md)).
2. Wireless debugging on ([Developer mode](help/android-debugging.md)).
3. Screens → Add a screen → Android tablet.
4. Optional: a [smart plug](help/smart-plug.md) for battery care (not needed on Samsung).

### "I want Homeframe on my TV"

`tv_app`, then optionally `tv_buttons`, `tv_remote`

1. An Android TV or Google TV box, Android 11+ ([Android TV](help/android-tv.md)).
2. Developer mode and debugging on the box ([Developer mode](help/android-debugging.md)).
3. Screens → Add a screen → TV.
4. [HDMI-CEC](help/hdmi-cec.md) on, so turning the box off turns the TV off.
5. Optional, for some buttons: [timers and helpers](help/home-assistant-helpers.md).

### "I want camera popups on my TV"

`cameras` → `camera_popups` (on a `tv_app`)

1. Homeframe on the TV (above).
2. [Frigate](help/frigate.md) with your cameras.
3. [go2rtc](help/go2rtc.md) streams in Frigate, for live video.
4. An [MQTT broker](help/mqtt.md), with **Frigate's MQTT pointed at the same broker** Homeframe uses. Without this the popup rule never fires.
5. Settings → Connections → Frigate and → MQTT broker in Homeframe.
6. Rules → "Person at a camera", choosing the cameras and rooms.
7. Optional: [presence sensors](help/occupancy-sensors.md) so it pops up only where someone is; [face recognition](help/face-recognition.md) to skip the household; [LLM Vision](help/llm-vision.md) for an AI check; the [Home Assistant app](help/phone-notifications.md) for a phone notification with the picture.

TVs reach Frigate and go2rtc directly. Keep go2rtc's RTSP server without a password for now.

### "I want a screen to greet people by name"

`greeting_by_name`

1. [Frigate](help/frigate.md) 0.16 or later, with [face recognition](help/face-recognition.md) on and the household's faces added.
2. [MQTT](help/mqtt.md) shared by Frigate and Homeframe.
3. A camera facing the screen: a room camera, or a Homeframe tablet's own camera through [go2rtc](help/go2rtc.md) (`tablet_camera`).
4. People → each person's Frigate face name; Screens → the screen → Who's looking.

### "I want room presence"

`room_presence`, then `morning_brief` per room, presence rules

1. [Bluetooth proxies](help/bluetooth-proxies.md), one per room.
2. [Bermuda](help/bermuda.md) from HACS; iPhones and Apple Watches through Private BLE Device.
3. People → each person's watch or phone room sensor.
4. Recommended: [presence sensors](help/occupancy-sensors.md) in each room, to confirm.
5. Optional: [face recognition](help/face-recognition.md) as another lane; a [bed sensor](help/sleep-sensors.md) for the bedroom; [MQTT](help/mqtt.md) to publish each person's room to Home Assistant.

### "I want the house to know when we are asleep"

`sleep_detection`, `night_mode`

1. A [bed sensor or a presence sensor](help/sleep-sensors.md) in the bedroom.
2. Household → Rooms → the bedroom → Sleep.
3. Optional: [MQTT](help/mqtt.md) for the room's sleep and occupancy sensors in Home Assistant; a Frigate camera at the bedroom door.

### "I want whole-home music"

`music` → `music_mode`, and `tv_music` on TVs

1. [Music Assistant](help/music-assistant.md) 2.9 or later, with your music services and speakers.
2. The Music Assistant integration in Home Assistant, with each player in its room's area.
3. A Music Assistant token; Settings → Connections → Music Assistant.
4. Household → Music: rooms, speakers, volumes.
5. If you have Sonos: the [Sonos integration](help/sonos.md) in Home Assistant, for reliable grouping.
6. For TV audio rooms: a [universal remote hub](help/universal-remotes.md) or the TV's debugging connection to turn it on.

### "I want my own photos on the screens"

`photos`

1. [Immich](help/immich.md), with an album.
2. An Immich API key; Settings → Connections → Immich; Pictures → Link an Immich album.

### "I want films on the TV"

`seasons`, `requests`, `watch_on_tv`, `plex_rows`, `media_center`

1. Homeframe on the TV.
2. [Plex](help/plex.md): address and token under Screens → Seasons. This gives seasonal rows and Watch on TV.
3. Optional: [Overseerr](help/overseerr.md) to request missing titles and show Coming soon.
4. Optional: the Plex integration in Home Assistant for the media center tile.
5. Plex (Connections → Plex) for the TVs' New, Continue and Watchlist rows; a [Plex rows publisher](help/plex-rows-publisher.md) of your own is optional.

### "I want recipes and a meal plan in the kitchen"

`recipes`, `meal_plan`

1. [Mealie](help/mealie.md), version 1 or 2, and an API token.
2. Settings → Connections → Mealie.
3. Optional: a [to-do list](help/todo-lists.md) in Home Assistant for the ingredients.

### "I want chores for the kids"

`chores` → `kids`

Nothing extra. Household → Chores; add children there. Optional: [MQTT](help/mqtt.md) for points in Home Assistant.

### "I want an intercom"

`intercom`

1. Homeframe tablets (app 0.9 or later) in the rooms, or phones.
2. For phones that talk: [HTTPS](help/https-and-domain.md).
3. For voice speakers: [voice speakers](help/voice-satellites.md) in areas, and the [speaker address](help/speaker-address.md).

### "I want to search the TV by voice"

`voice_search`, and `tablet_voice` for tablets

1. A voice assistant in Home Assistant ([Speech recognition and voice](help/voice-pipeline.md)).
2. A [voice speaker](help/voice-satellites.md) in the TV's room, in its area.
3. For a tablet as the speaker: [ESPHome](help/esphome.md) and Screens → the tablet → Voice.

### "I want Homeframe on my phone away from home"

`remote_access`, optionally `guest_board`

1. One of: Tailscale (simplest), a tunnel, or a reverse proxy with a domain ([Remote access](help/remote-access.md)).
2. [HTTPS](help/https-and-domain.md).
3. Settings → Network: the outside name, the proxy's address, and [your home network](help/home-network.md).
4. Optional: [single sign-on](help/single-sign-on.md) with Authelia or Authentik.

### "I want my automations to use the screens"

`screens_in_home_assistant`, `doorbell_from_automations`, `announcements`, `notes`

1. [MQTT](help/mqtt.md) for screen switches, brightness and sensors.
2. The [Homeframe integration](help/homeframe-integration.md) from HACS for actions: alerts, cameras, announcements, notes and TV commands.

### "I want an e-ink display"

`eink_displays`

1. A TRMNL-firmware display, or a Seeed reTerminal E1001 or Waveshare 7.5-inch ESP32 board ([E-ink displays](help/eink-displays.md)).
2. For ESPHome boards: the [ESPHome](help/esphome.md) add-on to flash the configuration Homeframe writes.
