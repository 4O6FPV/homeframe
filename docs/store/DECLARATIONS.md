# App access, permission and foreground-service declarations

Play Console → the app → **Policy and programs → App content**. The play builds
need only these; everything else that would need a form was left out of them
(POLICY.md).

## App access (both apps)

Choose **All functionality is available without special access**. Both apps
have **Try a demo house** on their first screen (docs/DEMO.md, "In the apps"):
the whole app on a made-up house, with no Homeframe server, no account, no
password and no network. If the form still asks for instructions, paste:

```text
No account or server is needed. On the first screen ("How will you use this device?"
on a phone or tablet, "Set up Homeframe" on a TV), choose "Try a demo house" (on a TV
it has the highlight; press OK). The app then runs on a
built-in made-up house: a "Demo house" label is shown, every value is invented, and
nothing is sent over the network. "Leave demo" (TV: on the home screen and at the top
of Settings; tablet: on the label) goes back to the first screen.

In real use the app is the screen for the user's own self-hosted Homeframe server and
Home Assistant on their home network; pairing is by a code shown on the first screen.
```

What the reviewer sees there:

| App | In the demo house |
| --- | --- |
| TV | Home (clock, weather, today's calendar, who is home, the family note, the room's lights and thermostat, what's playing), New in Plex with a preview (made-up titles; Play says what would happen), the weather screen, the music screen and music mode, the morning brief, Settings |
| Tablet | The kitchen's wall board: clock, weather, calendar, the note, the lights, timers and the rest of the board; taps change the made-up house |

The demo asks for no permission: the tablet's access screen (camera,
microphone, notifications) comes only after pairing with a real server as a
screen for a room.

**As my personal app** (#90, docs/TABLET-APP.md "Phone mode") the app never asks
for the microphone, starts no foreground service and holds no kiosk: after
pairing it asks only for notifications (messages to the person), with a screen
saying what they are for first. The camera is asked for in one place only, on
either use: the setup screen's **Scan a code** button (#108, `ScanActivity`),
which reads the QR code on the Homeframe admin's Add a screen page. The camera
is asked for when that button is tapped, used only while the scanner is on
screen, the pictures are looked at on the device for the code and never kept
or sent, and a device that is set up never opens it. Its background work is a periodic
`JobScheduler` job (about every 15 minutes, network required), which needs no
declaration. Its quick-settings tile and home-screen widget need none either.
The camera, microphone and foreground-service declarations below are for the
room's-screen use only.

## Foreground service permissions

Asked for each FGS type in the manifest. One short video each (a phone or
screen recording uploaded unlisted to YouTube, or a Drive link): open the app,
show the feature, show the notification.

### Homeframe for TV

| Type | Paste as the description | Video shows |
| --- | --- | --- |
| `specialUse` ("Home screen live connection to the home hub and Home Assistant") | Homeframe for TV is the TV's home screen for a self-hosted smart-home server. A foreground service holds the live connection to the user's own Homeframe server and Home Assistant on their home network, so that the doorbell camera, alerts and the room's controls appear on the TV immediately, even while another app (for example a film) is playing. The user can see it in the "Homeframe connection" notification. No other API covers a persistent local-network connection that must react within a second. | A doorbell press (from the admin's test button) popping up over a video app; the notification. (A TV set up against a real server: the demo house has no doorbell.) |

### Homeframe for tablets

| Type | Paste as the description | Video shows |
| --- | --- | --- |
| `specialUse` ("Wall panel connection to the home's screens server") | The app turns a tablet into a wall panel for the user's own home server. A foreground service holds the live connection to that server on the home network, so the screen wakes, dims, shows alerts and rings alarms at once when the server says so, while the screen rests. No other API covers a persistent local-network connection that must react within a second. | The admin turning the panel's screen off and on, the alert arriving, the notification |
| `camera` | Optional, off until the user turns it on in the Homeframe admin and allows the camera. While the panel rests, the front camera looks for a face to wake the screen and counts whether the room is occupied, on the device; and, if the user turns on the camera stream, sends video to the user's own recorder while everyone is out. It must keep working with the screen off, which needs a foreground service. | Allowing the camera on the setup screen; walking up to the resting panel and it waking |
| `microphone` | Optional, off until the user turns on the voice assistant or the intercom and allows the microphone. The panel listens for a wake word on the device and then streams the request to the user's own Home Assistant, as a smart speaker does; intercom calls between the household's screens. It must listen with the screen off, which needs a foreground service. | Allowing the microphone; saying the wake word to the resting panel and Home Assistant answering |

## Bluetooth and location (tablet)

The optional Bluetooth proxy for Home Assistant (#241, off until the user turns
it on in the admin) scans for Bluetooth LE advertisements and passes them to the
user's own Home Assistant on the home network. Android 12 and later:
`BLUETOOTH_SCAN` declared `neverForLocation`, no location. Android 9 to 11:
`ACCESS_FINE_LOCATION`, which those versions require for any Bluetooth scan
(`maxSdkVersion` 30, so it is not requested on 12 and later), and no
`ACCESS_BACKGROUND_LOCATION`: no location declaration form. The app never reads
a location; Data safety stays "location: not collected". The setup screen's
"Nearby Bluetooth devices" row is its prominent disclosure.

## Full-screen intent (tablet)

Play Console → **Full-screen intent permission**: the app's core use is
**"Alarm"** (the panel's alarms ring over the lock screen). Video: an alarm
set in the admin ringing on a locked tablet; Snooze; Dismiss.

## Not needed (left out of the play builds)

Accessibility API, `QUERY_ALL_PACKAGES`, `USE_EXACT_ALARM`,
`REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, `REQUEST_INSTALL_PACKAGES` (the
direct tablet build's self-update only, #111: the Play builds have neither the
permission nor the code, so no form), device admin.

## Prominent disclosure (tablet, in the app)

`AccessPanel` in `tv-app/tablet/src/main/java/app/homeframe/tablet/SetupViews.kt`,
shown right after pairing: one row per permission or special access, each
saying what it is for and where the data goes, with its own button
("Allow camera", "Allow microphone", …) before Android's own dialog. Nothing is
asked without that tap; everything is optional. That screen is what the
camera and microphone videos should open on.
