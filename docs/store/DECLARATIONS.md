# Permission and foreground-service declarations

Play Console → the app → **Policy and programs → App content**. The play builds
need only these; everything else that would need a form was left out of them
(POLICY.md).

## Foreground service permissions

Asked for each FGS type in the manifest. One short video each (a phone or
screen recording uploaded unlisted to YouTube, or a Drive link): open the app,
show the feature, show the notification.

### Homeframe for TV

| Type | Paste as the description | Video shows |
| --- | --- | --- |
| `specialUse` ("Home screen live connection to the home hub and Home Assistant") | Homeframe for TV is the TV's home screen for a self-hosted smart-home server. A foreground service holds the live connection to the user's own Homeframe server and Home Assistant on their home network, so that the doorbell camera, alerts and the room's controls appear on the TV immediately, even while another app (for example a film) is playing. The user can see it in the "Homeframe connection" notification. No other API covers a persistent local-network connection that must react within a second. | A doorbell press (from the admin's test button) popping up over a video app; the notification |

### Homeframe for tablets

| Type | Paste as the description | Video shows |
| --- | --- | --- |
| `specialUse` ("Wall panel connection to the home's screens server") | The app turns a tablet into a wall panel for the user's own home server. A foreground service holds the live connection to that server on the home network, so the screen wakes, dims, shows alerts and rings alarms at once when the server says so, while the screen rests. No other API covers a persistent local-network connection that must react within a second. | The admin turning the panel's screen off and on, the alert arriving, the notification |
| `camera` | Optional, off until the user turns it on in the Homeframe admin and allows the camera. While the panel rests, the front camera looks for a face to wake the screen and counts whether the room is occupied, on the device; and, if the user turns on the camera stream, sends video to the user's own recorder while everyone is out. It must keep working with the screen off, which needs a foreground service. | Allowing the camera on the setup screen; walking up to the resting panel and it waking |
| `microphone` | Optional, off until the user turns on the voice assistant or the intercom and allows the microphone. The panel listens for a wake word on the device and then streams the request to the user's own Home Assistant, as a smart speaker does; intercom calls between the household's screens. It must listen with the screen off, which needs a foreground service. | Allowing the microphone; saying the wake word to the resting panel and Home Assistant answering |

## Full-screen intent (tablet)

Play Console → **Full-screen intent permission**: the app's core use is
**"Alarm"** (the panel's alarms ring over the lock screen). Video: an alarm
set in the admin ringing on a locked tablet; Snooze; Dismiss.

## Not needed (left out of the play builds)

Accessibility API, `QUERY_ALL_PACKAGES`, `USE_EXACT_ALARM`,
`REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, `REQUEST_INSTALL_PACKAGES` (never
used), device admin.

## Prominent disclosure (tablet, in the app)

`AccessPanel` in `tv-app/tablet/src/main/java/app/homeframe/tablet/SetupViews.kt`,
shown right after pairing: one row per permission or special access, each
saying what it is for and where the data goes, with its own button
("Allow camera", "Allow microphone", …) before Android's own dialog. Nothing is
asked without that tap; everything is optional. That screen is what the
camera and microphone videos should open on.
