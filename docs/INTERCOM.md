# Intercom

Call another room from a screen. The server (`backend/homeframe/intercom/`) knows who can be
called, rings, relays the audio and ends the call; the screens draw it; nothing is recorded.

## Who can call and be called

| End | Calls | Is called | How |
|---|---|---|---|
| Homeframe tablet app (≥ 0.9.0) | yes | live | The app does the audio: microphone with Android's echo cancellation, speakerphone. |
| A signed-in phone | yes | live | The browser does the audio. It needs the https address for the microphone; over plain http the phone only listens. |
| A Home Assistant voice satellite (`assist_satellite.*` in an area) | no | message | The caller speaks a message, played there through `assist_satellite.announce`. "Okay Nabu, reply …" there comes back to the caller as text, spoken on a tablet. |
| A Pi panel | no | no | It has no microphone. |

A room is a Home Assistant area. Calling a room reaches a tablet in it first, and its speaker if there's no tablet.

## A call

1. **Call**: Menu → Intercom → a room or a phone. Or by voice: "Okay Nabu, call the kitchen".
2. **Ring**: the callee shows a card ("Bedside is calling") with Answer and Decline, and chimes for 30 s.
3. **Live**: both ends show the red bar ("On a call with Kitchen · 0:42") with Hang up. A phone also gets Mute.
4. **End**: Hang up on either end, or "Okay Nabu, hang up". A call also ends after 10 minutes, and if an end has had no audio for 15 s.

**Refusals:**
- **Busy**: the callee is already in a call, or an alarm is ringing there.
- **Asleep**: the callee's room sleep model says asleep, or its screen is in its night. **Urgent** in the Intercom sheet, or "urgently call …", rings anyway.

**Auto-answer** (Admin → Screens → the tablet → Intercom, off by default): the call connects after the chime, and the red bar says "Intercom: Bedside is listening". No microphone is ever open without the chime and the bar.

## Wire

- **REST**, at `/api/intercom`:
  - `GET /api/intercom`: who this end can call, and its calls.
  - `POST /api/intercom/calls {target, urgent}`: place a call. The target is `room:<area>`, `user:<id>` or `panel:<id>`.
  - `POST /api/intercom/calls/<id>/answer|decline|hangup|send`.
  - `POST /api/intercom/calls/<id>/clip`: the message as a WAV, at most 20 s.
  - `GET /api/intercom/clips/<token>.wav`: unauthenticated, for the satellite to fetch. The token is random and lasts ten minutes.
- **Directive** `{"type":"intercom","call":{…}}`: the end's own view of the call, sent on every change to the page and the tablet app.
- **Audio** on `WS /api/intercom/ws?call=<id>`: binary frames of 16 kHz mono PCM16, about 20 ms each, relayed to the other end and never stored.
- **Voice**: Home Assistant publishes over MQTT:
  - `<prefix>/intercom/call {from_area, room, urgent}`
  - `<prefix>/intercom/reply {area, text}`
  - `<prefix>/intercom/hangup {area}`

  The package is `voice_intercom.yaml` (in the house's HA config).

A call is logged as `intercom` events in each screen's history: placed, answered, sent, ended, with the reason and length.
