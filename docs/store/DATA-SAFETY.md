# Data safety form

Play counts data as **collected** when the app sends it off the device,
"irrespective of whether data is transmitted to you or a third-party server".
Homeframe's apps send data only to the user's **own** Homeframe server and Home
Assistant on their network; the project receives nothing. Play's help does not
say how a self-hosted server counts, so these answers take the conservative
reading: what goes to the user's server is declared as collected, for app
functionality, not shared, and never sold. (The other reading, "nothing
collected", would be defensible but invites a policy dispute.)

## Both apps: the opening questions

| Question | Answer |
| --- | --- |
| Does your app collect or share any of the required user data types? | **Yes** |
| Is all of the user data collected by your app encrypted in transit? | **No** (the server is plain HTTP on the home network unless the user sets up HTTPS) |
| Which of the following methods of account creation does your app support? | **My app does not allow users to create an account** |
| Do you provide a way for users to request that their data is deleted? | **Yes**: the data is on the user's own server; removing the screen in the admin deletes its records, and uninstalling the app deletes everything on the device. Deletion URL: `https://homeframe.github.io/homeframe/PRIVACY/#deleting-your-data` |
| Independent security review | No |
| Families policy | Not applicable (target audience 18+) |

For every type below: **Collected: yes. Shared: no. Processed ephemerally: no**
(the user's server keeps it) unless noted. **Purpose: App functionality.**
Whether it is required or optional is in the table.

## Homeframe for TV

| Category → type | Required? | What it is |
| --- | --- | --- |
| App activity → App interactions | Required | Whether the home screen is showing, the screensaver, screen on/off, which app is in front (to hold an update back while you watch) |
| App activity → Other actions | Optional | Voice searches you start from the TV go to the room's voice assistant (Home Assistant) |
| App info and performance → Crash logs | Required | The last crash's message, to the user's server |
| App info and performance → Diagnostics | Required | App version, Android version, device model, whether Home Assistant is connected |
| Device or other IDs | Required | The TV's IP address on the home network (the server reaches it there) |

Not collected: location, personal info, financial info, health, messages,
photos or videos (the TV only *shows* the user's photos and cameras), audio,
files, calendar, contacts, web browsing.

## Homeframe for tablets

| Category → type | Required? | What it is |
| --- | --- | --- |
| Photos and videos → Videos | **Optional** | The camera stream, only when the user turns it on, only to the address they set (their NVR or server), only in the mode they choose |
| Audio → Voice or sound recordings | **Optional** | After the wake word, speech goes to the user's Home Assistant (voice assistant); intercom calls go to the user's server. The wake word itself is heard on the tablet. Mark **processed ephemerally: yes** for the voice assistant (streamed, not stored by the app) |
| App activity → App interactions | Required | Touches (so the screen's idle timer agrees), screen on/off, which app is in front |
| App activity → Other user-generated content | Optional | Alarms set and snoozed on the panel |
| App info and performance → Diagnostics | Required | App version, battery level, temperature, charging, memory, a screenshot of the panel when the admin asks for one |
| Device or other IDs | Required | The tablet's IP address; a made-up MAC address the voice assistant uses as its id in Home Assistant |
| Personal info → Other info | Optional | Room occupancy counts (people and dogs) from the camera, when turned on; no images |

Not collected: location, financial info, health, messages, contacts, calendar
(the panel shows the user's calendar from their server but the app sends none
back), files, web browsing.

## Security practices (both)

- Data is encrypted in transit: **No** (see above).
- Users can request deletion: **Yes**.
- Committed to Play Families Policy: not applicable.
