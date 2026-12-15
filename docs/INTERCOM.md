# Intercom

Call another room, a person wherever they are, or everyone, from a screen. The server (`backend/homeframe/intercom/`) knows who can be
called, rings, relays the audio and ends the call; the screens draw it; nothing is recorded.

## Who can call and be called

| End | Calls | Is called | How |
|---|---|---|---|
| Homeframe tablet app (≥ 0.9.0) | yes | live | The app does the audio: microphone with Android's echo cancellation, speakerphone. |
| Homeframe on an iPhone or iPad, as a screen for a room (in development) | yes | live | The app does the audio, as the tablet app does: microphone with iOS's echo cancellation, the speaker. It needs the microphone allowed ([the app](IPAD-APP.md#intercom-on-a-screen-for-a-room)). No camera in a call. |
| A signed-in phone | yes | live | The browser does the audio. It needs the https address for the microphone; over plain http the phone only listens. |
| A Home Assistant voice satellite (`assist_satellite.*` in an area) | no | message | The caller speaks a message, played there through `assist_satellite.announce`. "Okay Nabu, reply …" there comes back to the caller as text, spoken on a tablet. |
| A wall screen (a Pi or mini PC with Homeframe's agent) with **Intercom calls on this screen** on | yes | live | Its page does the audio, as a phone's browser does, with the microphone and speaker chosen for the screen ([wall screen sound](help/wall-screen-sound.md)). Off as it comes; it needs a microphone and its page open. With **Show this screen's camera in calls** on as well, the other end sees its camera ([below](#a-wall-screens-camera-in-a-call)). |
| Any other Pi or mini PC panel | no | no | It rings for the doorbell and shows it. A message to everyone plays on it when its room has no speaker. |

## Whom you can call

| Target | Rings | When nothing there can ring |
|---|---|---|
| **A room** (a Home Assistant area) | Every tablet in the room, at once. | A spoken message on the room's speaker. With neither, the room is not offered. |
| **A person**, wherever they are | The tablets of the room [Where is everyone](WHERE-IS-EVERYONE.md) puts them in, and their own phones with Homeframe open, at once. The Intercom sheet says which: "Call · in Kitchen", "Call · on their phone". | See the fallbacks below. |
| **Everyone** | With voice speakers in two or more other rooms: one spoken message, played on all of them, and on the screens of every other room that has no speaker (below). Otherwise every tablet outside your room and every signed-in phone, at once ("Rings every screen"). | Not offered with fewer than two speakers or two screens to ring. |

A message to everyone in a room with no voice speaker:

- **A Homeframe tablet** there is a voice satellite of its own (Home Assistant lists it in the room), so it takes the same announcement as a speaker.
- **A room with neither** (a Pi or mini PC panel, a tablet whose voice is off): each screen there with its page open chimes, plays the message through its own sound and says "Message from Kitchen" for a few seconds. A screen with no sound of its own shows the line alone.
- The room's screens decide whether it plays: a room asleep or a screen in its night (unless the message is urgent), a screen in a call or with an alarm ringing, and a screen whose access has ended are left out. Your own room never plays your own message.

A person is found in this order:

1. In a room with a tablet: that room's tablets and their phones ring together.
2. Away, not placed in a room, or in a room without a tablet: their phones alone.
3. No phone open, but in a room with a voice speaker: a spoken message there ("Message to the speaker in Kitchen").
4. Otherwise nobody rings, and the caller is told why: "Sam is away", or "Homeframe doesn't know where Sam is". The whole house is never rung to find one person. A person who cannot be reached now is not listed in the sheet.

Without Where is everyone, a person is their phone.

## A call

1. **Call**: Menu → Intercom → a room, a person or Everyone. Or by voice: "Okay Nabu, call the kitchen".
2. **Ring**: each called screen shows a card ("Bedside is calling") with Answer and Decline, and chimes for 30 s. The caller's bar says "Calling Kitchen…".
3. **Live**: both ends show the red bar ("On a call with Kitchen · 0:42") with Hang up. A phone also gets Mute.
4. **End**: Hang up on either end, or "Okay Nabu, hang up". A call also ends after 10 minutes, and if an end has had no audio for 15 s.

### A wall screen's camera in a call

A wall screen with a camera can show it to the other end of a call. It is the wall's own setting (Admin → Screens → the screen → Device → **Intercom** → **Show this screen's camera in calls**), off as it comes, and it does nothing without **Intercom calls on this screen**.

- **When.** Only while the call is live: a call the wall placed and somebody answered, or one answered on the wall by hand. Never while it rings, and never on a call that answered itself.
- **On the wall.** For as long as the camera is open, the wall shows its own picture in the corner (mirrored, as a mirror is; what the other end gets is not mirrored) with a green dot and "Your camera is on". **Stop camera** in the red bar closes the camera (not just the picture); **Start camera** opens it again. Hanging up closes it.
- **On the other end.** The picture sits in a corner of the screen or phone; a tap makes it big and small again. When the wall stops its camera, the picture goes after a few seconds and the call goes on.
- **Who sees it.** A screen or phone whose [profile](PERMISSIONS.md) may see cameras, with its page open. To any other end the wall sends nothing and does not open its camera.
- **A camera that is also a house camera** ([the screen's camera as a house camera](help/go2rtc.md)): only one program can have a USB camera. For the call, the wall's agent ends the house camera's stream and the browser takes the camera; when the call ends the stream starts again by itself (Frigate sees a gap as long as the call). The admin says "Paused: a call on this screen is using the camera" meanwhile. Needs screen software 0.7.25; with older software the stream keeps the camera and the call is sound only.
- **No camera, or one that cannot be had** (unplugged, busy, an older agent): the call is sound only. Nothing is said on either end.
- **Nothing is recorded.** The pictures are small JPEGs (640 pixels wide, about eight a second) relayed by the server to the other end's page and kept nowhere, as the sound is.
- A camera mounted upside down (the house camera's setting) is turned the right way up.

### A tablet's camera in a call

A tablet with the Homeframe app (0.24.0 and later) can show its front camera to the other end, by the same rules as a wall screen. It is the tablet's own setting (Admin → Screens → the tablet → Audio → **Intercom** → **Show this tablet's camera in calls**), off as it comes. With it off nothing changes: the app never opens the camera for a call and never asks for it.

Where it cannot work, the same card says why, in place of a switch that is on with nothing happening: "This tablet's app is 0.23.3. Showing its camera in calls needs 0.24.0 or newer, so its calls are sound only until the app is updated", or "This tablet says it has no front camera, so its calls are sound only".

- **When.** Only while a call is live: never while it rings, and never on a call that answered itself. Only with Homeframe in front on the tablet, since its page is what says the camera is on; behind another app the camera closes.
- **On the tablet.** The tablet shows its own picture (mirrored, as a mirror is) with a green dot and "Your camera is on" for as long as the app is sending. **Stop camera** closes the camera; **Start camera** opens it again. Hanging up closes it. Android's own camera indicator shows too.
- **On the other end.** As a wall's: the picture in a corner, a tap makes it big. It is upright whichever way the tablet is held, portrait or landscape, and is not mirrored.
- **Who sees it.** A screen or phone whose [profile](PERMISSIONS.md) may see cameras, with its page open.
- **The camera permission.** If Homeframe may not use the camera, Android asks the first time a live call needs it (once a call). Refused, the call is sound only and the tablet says so, with where to allow it (Android's Settings → Apps → Homeframe → Permissions → Camera).
- **The tablet's other uses of the camera** ([security camera](TABLET-APP.md#security-camera), face wake, the motion sensor, counting people): one owner at a time. They let go of the camera before the call opens it and take it back when the call ends; Frigate sees a gap as long as the call, and the tablet reports its stream as "paused for a call" meanwhile. The admin says so too: the tablet's camera chip reads **Camera paused for a call**, without a warning, and its Security camera section says the stream starts again when the call ends.
- **A tablet that is too hot**, has no front camera, or whose camera will not open: the call is sound only.
- Nothing is recorded or kept: each picture goes to the other end's page and is gone.

### States

The server holds the one call; every screen draws its own view of it, sent again on every change. So when several screens ring, the first Answer takes the call and the others stop ringing in the same step.

| State | The caller sees | A called screen sees |
|---|---|---|
| Ringing | "Calling Kitchen…" with Hang up | The card, Answer and Decline, the chime |
| Answered (live) | The red bar, named after the screen that answered | The red bar on the screen that answered. Every other screen that was ringing: "Answered on another screen", no chime, gone in a few seconds |
| Declined | "Kitchen said not now" | "Call declined" |
| Missed (30 s with no answer) | "Kitchen didn't answer" | "Missed call from Bedside", and a missed call |
| Given up (the caller hung up while it rang) | "Call canceled" | "Missed call from Bedside", and a missed call |
| Ended | "Call ended", "Call ended after 10 minutes" or "The call dropped" | The same |

- A second Answer that arrives after the first is refused (`409`, code `answered_elsewhere`); that screen is free for another call at once.
- **Decline** on a call to a room or a person declines the call: they are one party. On a call to **everyone** it only stops the ringing in that room; the call is declined when every room has said no.
- **Auto-answer** applies when a call rings exactly one tablet.

### Missed calls

A screen keeps the calls it did not get: nobody answered, the caller gave up, or it was not rung because of quiet hours. Menu → Intercom lists them above the rooms ("Kitchen · 7:42 AM · during quiet hours"); a tap calls back, **Clear** forgets them. The menu entry counts them ("Intercom · 2 missed calls"). They are kept for a day (the newest 20 per screen), in the server's store, so a restart keeps them.

**On a phone.** A call to a person that they did not get is a missed call on their phone too, whether Homeframe was open there or not: it is listed the next time they open it. When Homeframe was not open on their phone, the phone is also sent "Missed call from Kitchen" as a notification, the way a [message for their phone](MESSAGES.md) is sent: to their Homeframe app, and through the notification service picked for them under People (the Home Assistant app, ntfy). That covers a call nobody answered, one the caller gave up, and one that could not ring at all ("Sam is away": the caller is told "Their phone got a missed call").

- Nothing is sent to a person with no phone set up, or to one in a room that is asleep (the missed call waits for the morning) unless the call was urgent.
- One caller sends one person at most one notification a minute; every call is still listed.
- **Clear**, or calling back, takes the notification off the phone again.
- A call to a room or to everyone is nobody's in particular, and is not sent to a phone.

### Quiet hours

A screen in its night, a room whose sleep model says asleep, and a person who is in a room that is asleep (their phone included) are **not rung and not lit**: no card, no chime, no light. Instead:

- the caller is told at once ("Bedroom is asleep"), and the sheet already shows the room as asleep;
- the quiet screen keeps a **missed call**, marked "during quiet hours", for the morning;
- when only some of the called screens are quiet, the others ring as usual.

**Urgent** in the Intercom sheet, or "urgently call …", rings anyway. This is the same rule a [message](MESSAGES.md) follows: nothing that is not urgent reaches a sleeping room.

### Who may call and answer

By the [permissions](PERMISSIONS.md#intercom) profile of the screen (or, on a phone, of the person). Whom a Kid, Guest or Simple profile may call is a setting of the profile (Admin → Permissions → the profile → **Intercom**): rooms, people and everyone at once; rooms and people; or nobody. As the profiles come:

| Profile | Call a room or a person | Call everyone | Answer a call that rings there |
|---|---|---|---|
| Adult, Simple, or none set | yes | yes | yes |
| Kid | yes | no | yes |
| Guest | no (no Intercom entry) | no | yes |
| Access that has ended | no | no | no: the screen is not rung |

- Answering is not part of the setting: every profile answers a call that rings on its screen.
- When two profiles apply (someone's own app on a screen that has a profile too), the stricter one decides.
- The server decides (`403`, code `not_permitted`), for a call placed by voice too.

**Other refusals:**
- **Busy**: everyone called is already in a call, or an alarm is ringing there. A busy screen among several is skipped.

**Auto-answer** (Admin → Screens → the tablet → Intercom, off by default): a call that rings only that tablet connects after the chime, and the red bar says "Intercom: Bedside is listening". No microphone is ever open without the chime and the bar.

## Wire

- **REST**, at `/api/intercom`:
  - `GET /api/intercom`: `{can_call, can_answer, audio, rooms, calls, missed}`.
    - `rooms`: who this end can call. Each entry has `target`, `kind` (`everyone`, `room`, `person`), `name`, `how` (`live` or `walkie`), `busy` and `asleep`; a person also has `via` (`room`, `phone`, `speaker`), `room` and `where` (the room's name).
    - `calls`: this end's calls in flight, each as its own view (below).
    - `missed`: newest first, each `{id, from, target, why, urgent, at_ms}`. `why` is `no_answer`, `withdrawn`, `quiet` or (a doorbell that found the screen in a call) `busy`; `target` is what to call back.
  - `POST /api/intercom/calls {target, urgent}`: place a call. The target is `room:<area>`, `person:<person entity id>` (`person:sam` is short for `person:person.sam`), `everyone`, `user:<id>` (that account's phone only) or `panel:<id>` (one screen).
    - Refusals carry `detail: {error, code}`: `403 not_permitted`; `404 nobody`, `away`, `unplaced`; `409 busy`, `asleep`, `caller_busy`. A screen says a refusal in its own language by the `code`; `error` is the same in English. `name` is who it is about, where there is one, and `notified: true` says a missed call was sent to that person's phone.
  - `POST /api/intercom/calls/<id>/answer|decline|hangup|send`. `answer` on a call another screen took: `409 answered_elsewhere`.
  - `POST /api/intercom/missed/seen`: forget this end's missed calls.
  - `POST /api/intercom/calls/<id>/clip`: the message as a WAV, at most 20 s.
  - `GET /api/intercom/clips/<token>.wav`: unauthenticated, for the satellite to fetch. The token is random and lasts ten minutes.
- **Directive** `{"type":"intercom","call":{…}}`: the end's own view of the call, sent on every change to the page and the tablet app.
  - `{id, role, peer, mode, state, reason, urgent, auto, reply, started_ms, answered_ms, max_seconds, ring_seconds, audio, video}`. `audio` is who does this end's sound: `browser` (its page: a phone, a wall) or `native` (the tablet app).
  - `state`: `ringing`, `live`, `recording`, `sending`, `waiting`, `ended`.
  - `reason`, once ended: `declined`, `no_answer`, `withdrawn`, `answered_elsewhere` (only on a screen that stopped ringing), `hung_up`, `time_up`, `dropped`, and a message's `cancelled`, `delivered`, `replied`, `failed`.
  - A message to everyone, on a screen in a room with no speaker: the call arrives already `ended`, with `reason: "message"` and `clip`, the path of the WAV to play (`/api/intercom/clips/<token>.wav`).
  - `peer` for the caller is the room, person or everyone (`kind`: `room`, `person`, `everyone`) while several screens ring, then the end that answered.
- **Audio** on `WS /api/intercom/ws?call=<id>`: binary frames of 16 kHz mono PCM16, about 20 ms each, relayed to the other end and never stored.
- **A wall's camera** on `WS /api/intercom/video?call=<id>`: one JPEG a binary frame (at most 256 KB, at most 20 a second; anything else is dropped), from the end whose view says `video.send` to the page of the end whose view says `video.receive`, never stored. The socket is refused (`4409`) on a call with no camera in it.
  - The call's view carries `video: {send, receive, upside_down}`, all false but on a live call.
  - **A tablet** (`video.native` in its view): its WebView is given no camera, so the app sends the pictures on its own socket, `WS /api/intercom/video?call=<id>&send=1` with `X-Panel-Token`. That socket only sends (the tablet's page keeps the one the other end's pictures arrive on) and is refused (`4409`) for an end that is not a tablet showing its camera. The app opens the camera when the server has taken the socket and closes it when the socket ends. `POST /api/intercom/calls/<id>/camera_off` and `/camera_on` are the tablet's Stop camera and Start camera: the view's `video.off` follows, the app follows the view, and pictures from an end that is off are dropped. The app tells its page what it does with a `homeframe-call-camera` window event (`{call, state: on|off|denied, picture}`).
  - The wall's agent gets `{"type":"camera_hold","owner":"intercom","seconds":45}` when the call goes live and every 15 s while it is, and `seconds: 0` when it ends; a hold nobody renews runs out by itself.
- **Voice**: Home Assistant publishes over MQTT:
  - `<prefix>/intercom/call {from_area, room, urgent}`
  - `<prefix>/intercom/reply {area, text}`
  - `<prefix>/intercom/hangup {area}`

  The package is `voice_intercom.yaml` (in the house's HA config).

A call is logged as `intercom` events in each screen's history: placed, answered, sent, missed, ended, with the reason and length.

## The doorbell

The doorbell rings the house as a call from the door ([MOMENTS.md](MOMENTS.md#the-doorbell-rings) says how the doorbell and its camera are found). It uses the call's own rules, so nothing here is a second set:

- **Who rings**: every screen with its page open and every signed-in phone of the household, at once. No microphone is needed, so a Pi rings too.
- **The card**: the door's camera, live, and who is there: "Sam is at the front door" when Frigate knows the face, "Someone is at the front door" otherwise, and "A package is at the door" when Frigate sees one. One ding-dong, and one more each time the button is pressed again while it rings.
- **I'll get it**: the first screen or phone to press it has the door. Its camera stays up there until **Done** (or two minutes); every other screen stops ringing and says who has it ("Kitchen is getting the door"). A second press that arrives late is refused (`409 answered_elsewhere`), as for any call.
- **Dismiss**: stops the ring in that room; the others ring on. Dismissed everywhere, it is over.
- **Missed**: after 60 s with no answer, each screen that rang says "Missed doorbell at the front door" and keeps it with its missed calls ("Doorbell at the front door · 7:42 AM"). A door cannot be called back, so the line does not call anyone; with Frigate and a camera, tapping it opens Frigate's picture of that moment (a plain line otherwise). A screen with no microphone has the Intercom entry in its menu while it has missed calls.
- **Quiet hours**: a screen in its night, a room that is asleep and a person in a room that is asleep (their phone included) are not rung and not lit, and keep the missed ring, marked "during quiet hours". A doorbell is never urgent.
- **Profiles**: a screen whose access has ended is not rung. A Guest or Kid screen rings and may take it. A profile without **Cameras** gets the words alone: no picture, and no names.
- **Busy**: a screen in a call, with an alarm ringing, or with another door ringing on it, is not rung; it keeps the ring as a missed doorbell, with its picture. A real press takes a test ring down first.
- **Calling out while it rings**: a screen may place an intercom call while the door rings on it. The ring stops on that screen alone, as Dismiss would there, and goes on elsewhere.
- **No microphone opens by itself.** Taking the door is not a live call: the visitor is not heard and cannot hear you talk. With a speaker at the door you can answer with a quick reply (below).
- **Talk**, for a door camera that takes sound: the card's camera has the camera sheet's **Talk** button (`frontend/src/runtime/camera-talk.js`, #135). Your microphone goes to the camera's own speaker through go2rtc's WebRTC back channel, and the camera's sound comes back on the same call. The button shows only where go2rtc says the camera listens (an audio-only offer answered `recvonly` or `sendrecv`), on a screen the intercom lets call, with a microphone, on a secure page. A wall screen, a phone and the tablet app's page have it; a TV does not (see "Not yet").

### Quick replies at the door

A doorbell with a **Speaker at the door** (Settings, What Homeframe does on its own; [MOMENTS.md](MOMENTS.md#the-settings-that-shape-them)) rings with a row of quick replies on its card: "Be right there", "Leave it at the door", "No thanks", or the household's own (up to 6).

- **One tap says it at the door.** A voice satellite announces the words itself (`assist_satellite.announce`, the way the intercom reaches a room's speaker); a media player is spoken to by Home Assistant's text-to-speech (`tts.speak`, with the `tts` entity chosen for that door under **Voice**, else the first one Home Assistant has). A media player in a house with no text-to-speech cannot say anything: the settings page says so, and the card says the speaker did not take it.
- **The ring goes on.** A reply does not take or dismiss the door. The card says "Said at the door: …" for a few seconds, on every screen that still shows the ring, so two people do not answer twice.
- **Who may reply**: whoever the door rings for, by the rule for taking it: a screen or phone it is ringing on, and the screen that took it, while its camera is up (about two minutes). A screen that dismissed it, one whose access has ended, and one the door never rang cannot.
- **One at a time**: after a reply, the next one waits 5 seconds, whoever taps it (`429 too_soon`), and a ring takes 8 in all.
- **A test ring has no replies**: "Try it" never says anything at the door.
- With no speaker set for a doorbell, its ring has no replies and nothing changes.
- **On a TV** (the TV app 0.16.4 and later; on its picture-in-picture camera and in its language, a TV app after 0.16.6, #240): the replies are under the doorbell chip's own buttons while the door rings, Down from the button under OK. When the door's camera opens picture-in-picture over a film (by itself, or with **Watch live**), the replies are along its bottom too: Down from the picture reaches them, Up goes back, OK on one says it, Back closes the camera. What was said, or why not, shows under them as on the chip. A TV does not take the door: once somebody has it, or the ring is over, the replies go from the chip and the camera alike (the camera stays up), and a chip put away with Back takes them off the camera too.
- **The TV's words**: the chip's own buttons and hints ("Watch live", "OK  Watch live  ·  Back  dismiss"), the picture-in-picture hint and the reply lines are in the TV's language. The doorbell chip carries `door: {place, test}` (#240), and a TV app from then on titles it "Someone is at …" in its language from it; an older app shows the English `title` as before.

On the wire it is the same directive with `mode: "doorbell"`, `peer.kind: "doorbell"` and a `door` object:

- **Try it** (admin, Settings, What Homeframe does on its own): `POST /api/moments/doorbell/test` rings as a press would, with the same quiet hours and profiles, and marks the card "Test ring". Body `{silent, screen, tvs}`: `silent` shows the card without the chime, `screen` is one panel id to ring instead of all (no phones then), `tvs` also shows it on the TVs (they do not for a test). A test is never a missed call and sends no phone message. It works with no doorbell or camera: the card has the words alone.
- `POST /api/intercom/calls/{id}/door-reply` with `{reply}` (an index into the ring's `door.replies`) says that reply at the door and answers with the call as it is now. `409 no_speaker` for a door without one, `409 not_ringing` or `answered_elsewhere` when the door is not this end's, `422 bad_reply`, `429 too_soon`, `502 speaker_failed`, `503 no_tts`.
- A door with a speaker also carries `replies` (the words, in order) in `door`, and `said` (`{text, by, count}`) once one was said. Neither key is there for a door without a speaker.
- `door`: `{place, camera, who, by, test, silent, rings}`. `rings` counts presses while it rings (each chimes). `camera` is Frigate's name for the door's camera, or empty. `who` is `{names, person, package}` or null, sent again when Frigate learns more. `by` is the screen that took it.
- `state` is `ringing`, then `ended`; never `live`. `reason`: `answered` (on the screen that took it), `answered_elsewhere`, `declined` (dismissed there), `no_answer`, `cancelled` (the house's own automation rang the screens, so Homeframe took its ring back).
- A missed ring's `from.kind` is `doorbell`, and it carries `camera` when the screen may see cameras.

## Not yet

- The tablet app follows the same directive for its audio and needs no change for any of this. It does not show missed calls outside the page.
- A wall's echo: the browser's echo cancellation is on for a wall's microphone, and a microphone array cancels its own; how a plain USB microphone beside a loud speaker sounds is unmeasured.
- A missed call to everyone, or to a room, is not sent to anyone's phone.
- The notification's words ("Missed call from Kitchen") are English, as a doorbell's are.
- **Talking from a TV.** A TV cannot use Talk. The TV app has no microphone of its own: a remote's microphone reaches only Android's voice search, and the app neither asks for `RECORD_AUDIO` nor carries a WebRTC stack (its cameras play go2rtc's RTSP restream, which only receives). Talking from a TV would need both, plus a TV with a microphone an app may open. A screen with a microphone, or a phone, talks instead.
- **Talking to a door with no camera sound.** Talk needs the camera's own back channel in go2rtc. A door whose camera has none, but has a speaker, has the quick replies only; your own voice to that speaker (a recorded message) is not built.
- The quick replies are said in the words the household wrote; they are not translated per screen. The door's name ("the front door") is the household's words too, inside a translated line.
- The door's camera stream is started when the ring arrives, on the snapshot. No stream is kept running while nobody is at the door.
- Whether Frigate is asked who is there has no setting of its own: it is asked whenever Frigate is set up and the doorbell has a camera.
