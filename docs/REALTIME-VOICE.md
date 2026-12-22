# Realtime voice and fast conversation: design (#241)

The owner's page is [help/realtime-voice.md](help/realtime-voice.md). Today a
screen hears its wake word and Home Assistant's Assist pipeline does
speech-to-text, a conversation agent and text-to-speech, one turn at a time
([WALL-VOICE.md](WALL-VOICE.md#the-voice-satellite-agenthadash_agentvoicepy),
[help/scoped-voice.md](help/scoped-voice.md)). This adds two things: the
cascaded pipeline made as quick as Home Assistant allows ("fast
conversation"), and an opt-in speech-to-speech assistant with the household's
own key ("realtime").

## Which AI does what

| AI | Mode | Audio in, audio out | Interrupt | Where it is set up |
|---|---|---|---|---|
| OpenAI Realtime: `gpt-realtime-2.1-mini`, `gpt-realtime-2.1` | realtime | yes, one model | talk over it (server VAD sends `input_audio_buffer.speech_started`) | Homeframe (`voice/realtime/`) |
| Gemini Live: `gemini-live-1`, `gemini-4-live`, `gemini-2.5-flash-native-audio-latest` | realtime | yes, one model | talk over it (`serverContent.interrupted`) | Homeframe |
| Claude | fast (cascaded) | no: the Claude API has no audio input or output and no realtime endpoint | "stop" wake word | Home Assistant's Anthropic integration |
| Local models (Ollama, llama.cpp) | fast | no | "stop" | Home Assistant |
| Home Assistant's built-in agent | fast | no | "stop" | Home Assistant |

The list is `voice/realtime/catalog.py`; the admin reads it from
`GET /api/voice/realtime` and shows each provider's mode next to it.

## Fast conversation (cascaded)

What makes the cascade quick is Home Assistant's, and Homeframe uses it where
it holds the pieces:

| Piece | What it needs | Homeframe's part |
|---|---|---|
| Speak at the first sentence | Home Assistant 2025.7+, a streaming agent (Anthropic, OpenAI, Google, Ollama integrations stream), a streaming TTS (Wyoming Piper 1.6+, Home Assistant Cloud) | linux-voice-assistant 2.1.1 already starts playback on `tts_start_streaming` (its `satellite.py`); nothing to change |
| Follow-up without the wake word | Home Assistant 2025.4+ (`ConversationResult.continue_conversation`, set by the LLM agents when the answer asks something back) | the wall satellite gets `--enable-continue-conversation-sound 1` (agent/hadash_agent/voice.py), so the reopened microphone is heard; the scoped agent sets `continue_conversation` on its own questions ("Which song?", custom_components/homeframe/conversation.py), falling back on older Home Assistant |
| Barge-in | the satellite's stop word, and on a wall talking over it | the wall satellite always loads `stop`; saying it during an answer stops playback (`stop_word_requests` in linux-voice-assistant). On a wall the page also hears the person over the answer and the agent stops it and starts a new turn ("One way to talk" below) |

Checked against Home Assistant 2026.12.2's `conversation/models.py`
(`continue_conversation`) and linux-voice-assistant at its pinned commit
(`7c793c2e`). The scoped pipeline copies the preferred pipeline's STT and TTS,
so it streams when they do.

## Realtime

```
screen mic --PCM16 16 kHz--> Homeframe /api/voice/realtime/session --WSS--> OpenAI | Gemini
screen speaker <--PCM16 24 kHz-- Homeframe <-- audio, transcripts, tool calls --
                                    |
                                    +-- gate.py decides every tool call --> ctx.services.call(caller=panel:<id>)
```

- **One interface** (`voice/realtime/providers.py`): `open`, `send_audio`,
  `end_audio`, `send_text`, `tool_result`, `interrupt`, `events`, `close`;
  events are `audio`, `transcript_out`, `transcript_in`, `tool_call`,
  `speech_started` (barge-in), `turn_done`, `usage`, `error`. OpenAI takes and
  gives 24 kHz (the screen's 16 kHz is resampled); Gemini takes 16 kHz and
  gives 24 kHz.
- **The key** is in the secret store (`voice.openai_key`, `voice.gemini_key`),
  sent in a header (`Authorization`, `x-goog-api-key`), never in a URL, a
  response or a log line. Screens never hold it: they talk to Homeframe.
- **Settings** (`voice/realtime/settings.py`): off by default; provider, model,
  voice, the screens that may use it, and `sensitive`, an adult's yes to
  locks, kept with who and when (an admin whose linked person is a kid is
  refused). Every change is in the audit trail.
- **The session** (`voice/realtime/session.py`): the screen's frames in, the
  answer's audio out, `{"type": "interrupt"}` to the screen the moment the
  provider hears speech over its answer. Five minutes at most. Nothing of the
  sound or the words is kept or logged.

### Tools and permissions

The model gets three tools (`voice/realtime/tools.py`): `find_devices(query)`,
`control_device(entity_id, action, brightness_pct?)` and `get_state(entity_id)`.
It never sees a list of the house: `find_devices` lists only what the speaker
may switch. Every call goes through `gate.py`:

1. A Kid or Guest screen, or an Adult screen holding an unknown voice (#126):
   the scoped voice's own `check_voice`, with the speaker resolved as the
   scoped pipeline does (`ScopedVoice.resolve`).
2. The house's own voice: lights, switches, fans, covers, climate, media and
   input booleans anywhere; no scenes or scripts.
3. A lock, the alarm, a garage door, a gate or a door (`is_sensitive`):
   refused unless an adult allowed it in the admin **and** the house's voice
   ID recognizes a grown-up speaking right now (`ScopedVoice.known_adult`).
   The model's own claims about the speaker are never asked.
4. A tool or action Homeframe doesn't know: refused.

What is allowed then runs through the screen's own service gateway
(`caller=panel:<id>`), so the screen's profile is checked a second time.

Tests: `backend/tests/unit/test_realtime_voice_gate.py` (every sensitive kind,
default, allowed-but-unrecognized, allowed-and-recognized, a Kid screen
never; providers' event parsing; no key in an address) and
`backend/tests/integration/test_realtime_voice_api.py` (off by default, a key
never shown, the adult's yes kept, a screen not listed gets no session, and a
session where the model asks to unlock the door and open the garage, refused
and not run, then switches a light).

## Measurements

`tools/voice-compare.py` speaks five made-up requests with Piper on the
build machine, streams each at speaking pace with 1.5 s of silence after,
and times from the end of speech to the first sound of the answer. Realtime
times include each provider's own wait for silence (OpenAI's server VAD is
set to 500 ms). The tools answer from a pretend house (a kitchen light, a
living room lamp). Run on 2026-12-21, on a loaded 8-core server:

| Provider | Runs | Median s | Fastest | Slowest | Notes |
|---|---|---|---|---|---|
| OpenAI `gpt-realtime-2.1-mini` | 10 | 0.99 | 0.90 | 3.07 | requests that switch something speak a short "let me…" first; the slowest searched twice for a lock it may not see |
| OpenAI `gpt-realtime-2.1` | 5 | 1.08 | 0.97 | 1.21 | |
| Gemini `gemini-4-live` | 10 | 1.01 | 0.94 | 1.85 | silent until a tool answers: 1.6 to 1.9 s when it switches something |
| Gemini `gemini-live-1` | 10 | 1.05 | 0.97 | 2.03 | the same, about 2.0 s with a tool |
| Gemini `gemini-2.5-flash-native-audio-latest` | 5 | 2.72 | 2.25 | 6.36 | slower, and once asked for a device it made up |
| Cascaded: faster-whisper + `gpt-5.4-mini` + Piper | 10 | 3.34 | 2.73 | 5.47 | speech-to-text on the busy CPU 1.2 to 1.8 s, first sentence 0.8 to 3.5 s, Piper 0.04 to 0.3 s |

Every answer was right for the pretend house; no request was refused that
should not have been. Spend for all runs: about $0.15 on OpenAI at list
prices (the realtime runs $0.14; the text model ran on the free daily
allowance); Gemini on the free tier.

Claude was not measured: no Anthropic credential on the build machine (the
script skips it then; run it with `ANTHROPIC_API_KEY` set for
`claude-haiku-5-5` and `claude-sonnet-5-5`). The cascaded row uses an OpenAI
text model to show the cascade's shape: local faster-whisper `base.en` on the
CPU, the first streamed sentence, Piper's first audio, plus 0.5 s for
Home Assistant's end-of-speech wait.

## On a wall screen

A Pi or PC wall screen (Homeframe's agent and its kiosk browser,
[WALL-VOICE.md](WALL-VOICE.md)) uses realtime voice when the house turned it
on, the screen is on the list and a key is stored
(`voice/realtime/screens.py` `uses_realtime`, sent to the agent as
`realtime` in its `voice` settings). The wake word is unchanged: the
satellite hears it on the device.

```
satellite: wake word --> /run/hadash/voice-realtime? --yes--> no Home Assistant run;
                                                              tells the agent (v2 state wake_word)
agent: --> page (`homeframe-realtime`, voice.py realtime_script)
page:  microphone (intercom-audio.js openMic, 16 kHz, echo cancellation)
         --> WS /api/voice/realtime/session --> provider
       <-- 24 kHz answer, played as it comes; `interrupt` stops it (barge-in)
```

- **The hand-over.** linux-voice-assistant has no switch for "hear the wake
  word, start nothing", so the sound setup puts three lines into its `wakeup`
  (lib/sound.sh `hadash_voice_realtime_handoff`, run with
  `hadash_voice_no_actions` at every setup and update): while
  `/run/hadash/voice-realtime` exists, it tells the peripherals it heard its
  wake word, goes back to idle and returns. The agent keeps that file only
  while the server says `realtime` **and** the installed satellite has those
  lines (`hands_over`): an unpatched satellite with the file would start Home
  Assistant's pipeline as well, and both would answer. The report's
  `voice.realtime` says whether it hands over now; the admin says "Switches
  over at this screen's next software update" while it does not.
- **The page** (`frontend/src/runtime/realtime-voice.js`, loaded at the first
  hand-over): the intercom's microphone path, opened at once; what is heard
  before the socket opens is kept (about 4 s) and sent first. The answer is
  played on its own 24 kHz audio context.
- **Talking over it is the screen's decision** (`runtime/barge-in.js`), so it
  works the same whichever backend answers: the screen owns the microphone
  (the browser's echo cancellation on) and the speaker, and speech over a
  playing answer (louder than the echo left in the microphone, about a fifth
  of a second of it) stops every piece playing or queued, tells the server
  `stop` (the provider is told to stop talking) and listens for the next
  turn. What the provider still sends of the old answer is dropped. The
  provider's own `interrupt`, when it hears it first, does the same. One
  follow-up setting and window, `FOLLOW_UP_MS` (8 s), for every backend
  ("One way to talk" below).
- **What the screen shows.** The edge light and pill are the satellite's
  (`homeframe-voice` events, `source: realtime`): Listening…, the answer's
  words while it speaks, Listening… again after it. The follow-up window
  with nothing said and nothing answered ends it (`bye`); the server ends it
  at five minutes.
- **Falling back** (`screens.py`). The session refuses, and the server sends
  the agent `voice_handback`, when realtime is off or the screen is not
  listed (4403), no key is stored (4409), the provider failed in the last ten
  minutes (4503) or fails to open now (4502); and when the provider breaks
  off before any answer was heard, or the page has no microphone (it sends
  `handback`). The agent then asks the satellite for `listening_start`, the
  same as a button press: Home Assistant's pipeline takes the request. A
  provider failure sends every listed screen to Home Assistant for ten
  minutes; the admin shows when and why, and Test or Save tries again.
- **The key** stays on the server: the page talks to Homeframe only.

- **Connections opened ahead** (`voice/realtime/warm.py`). While realtime
  voice is on, the server keeps one provider connection ready for each
  picked screen that could hear a wake word now: realtime on, a key, the
  provider not failing, the screen listed, its satellite handing over
  (`voice.realtime` in its report), its page connected and its screen awake
  (`screen_state` on or the screensaver). Anything else closes it within
  five seconds. The session takes it (no handshake), a conversation never
  inherits another's (a fresh one is opened after it ends), it is renewed
  before the provider's limits, and a dropped or refused one is opened again
  quietly, waiting longer each time; it never sends the screens to Home
  Assistant (the wake word then opens its own, as before). The admin's
  `GET` says which screens hold one (`warm`).

  | Provider | What its docs say | What Homeframe does |
  |---|---|---|
  | OpenAI Realtime | a session lasts 60 minutes at most; billed by the tokens of what is heard and said, not the time open (an idle session costs nothing); an idle session is reported closed after about 15 minutes (forum reports, not the docs) | kept warm, renewed every 10 minutes (`catalog.py` `warm_s`) |
  | Gemini Live | a session that hears nothing for 120 s is closed (code 1008, "client inactivity"; a ping does not count); a connection lasts about 60 minutes on `gemini-live-1`/`gemini-4-live`; the free tier counts the sessions opened (`gemini-live-1`: 20 a day, 5 at once) | not kept warm: it would be opened again some 700 times a day per screen, and keeping it alive means streaming sound it bills; opened at the wake word |

Proof (`scripts/realtime-voice-browser.sh`, CI step `realtime-browser`): the
demo image, its kitchen wall's board in headless Chromium with a WAV as the
microphone (`--use-file-for-fake-audio-capture`), the agent's own hand-over
script, and the pretend provider (`HOMEFRAME_REALTIME_STUB=1`,
`voice/realtime/stub.py`, which takes two seconds to open as a real one does,
`HOMEFRAME_REALTIME_STUB_OPEN_MS`): the kitchen's agent reports it hands
over, the server opens a connection ahead, the session opens at once (the
check fails past 1 s), Listening…, the answer played at 24 kHz, stopped when
the WAV talks over it, the kitchen light switched through the wall's own
gateway, the key never on the page. `RT_COLD=1` runs it with no connection
ahead, as before.

### Time to the first sound on a wall

The browser check's timeline (`tools/ci/realtime_browser.py`), in ms after the
wake word reached the page: the microphone open, the session's socket open,
the answer's first sound, and that sound after the request's speech ended.
One run each on 2026-12-22, the CI runner, the made-up "Turn on the kitchen
light." against the demo house (it switches the light through two tool
calls; Gemini asked which light instead). OpenAI spend for every live run of
the day, about $0.10 at list prices; Gemini on the free tier.

| Run | Ahead | Socket open | First sound after wake | After speech ended |
|---|---|---|---|---|
| pretend provider (2 s to open), request ends 1.5 s in | no | 2083 | 2697 | 1111 |
| pretend provider | yes | 56–78 | 2122–2240 | 565–593 |
| OpenAI `gpt-realtime-2.1-mini`, request ends 1.7 s in | no | 1508 | 3670 | 1890 |
| OpenAI, the same | yes | 39 | 3771 | 1990 |
| OpenAI, request ends 1.2 s in | no | 1212 | 2590 | 1262 |
| OpenAI, the same | yes | 41 | 2339 | 1059 |
| Gemini `gemini-4-live`, request ends 1.7 s in | no (never) | 459 | 3365 | 1580 |

What this says:

- **The "about two seconds waiting for the provider" was mostly not
  there.** The page keeps what it hears while the socket opens and sends it
  all at once, so a connection that opens before the person stops talking
  costs nothing. OpenAI's took 1.2 to 1.5 s from here, Gemini's 0.5 s. The
  5.2 s of the first wall run (OpenAI, 2026-12-21) was counted from the page's
  start, not from the wake word; from the wake word it is 2.3 to 3.8 s, of
  which the request itself is 1.2 to 1.7 s.
- **A connection ahead helps the short request**: whenever the person stops
  talking before the provider would have answered the handshake (a quick
  "lights off", a slower network), it saves the rest of the handshake, up
  to the whole 1.2 to 1.5 s. On a longer request it changes nothing.
- **What is left is the model's**: OpenAI waits 0.5 s of silence (server
  VAD), then two tool calls (`find_devices`, then `control_device`), each a
  model turn, about 0.5 s apiece; then its voice. Sometimes it speaks a short
  "Sure, let me check…" first, which is the earlier first sound. Single runs
  vary by a few hundred ms. Ideas, not built: a shorter silence (350 ms) and
  telling the model the screen's own room's devices so a plain request needs
  one tool call, not two (it would then see that room's device names, which
  today it sees only after asking).

## One way to talk (every mode on a wall)

The same three things whichever answers, realtime or Home Assistant's
pipeline, so nobody has to know which one is listening:

| | Realtime | Home Assistant's pipeline on a wall |
|---|---|---|
| Talk over the answer | the page hears it (`barge-in.js`), stops the answer, tells the provider `stop` | the page hears it the same way (`runtime/ha-voice-turns.js`, the microphone open only while the satellite's answer plays) and says so (`POST /api/voice/screen/barge-in`); the server tells the agent `voice_turn`; the agent asks the satellite `listening_stop` (it cuts the answer, as its "stop" word does) and then `listening_start` (it listens again, with its start sound) |
| Follow-up without the wake word, `asked` (the default) | when the answer ends with a question mark | when Home Assistant's answer asks something back (`continue_conversation`, 2025.4+, set by its AI agents when the answer ends with a question mark) |
| Follow-up, `always` | after every answer, for `FOLLOW_UP_MS` (8 s) | after every answer the agent asks the satellite `listening_start` |
| "Stop" | also works | the satellite's stop word, as before |

One setting, `follow_up` (`asked` or `always`), in the realtime settings
(`settings.py`), shown under Voice assistant in the admin, sent to the page
in the session's first message (`hello`) and to every wall's agent in its
`voice` settings.

**Talking over an answer the browser did not play.** The satellite plays
Home Assistant's answer outside the browser, so the browser's echo
cancellation cannot take it out of the microphone. The detector follows the
answer's own level instead: it learns it over the answer's first third of a
second, follows it after, and needs speech `ECHO_MARGIN` (2.5) times that for
a fifth of a second. A wall whose microphone cancels the speaker itself (an
array with its own echo canceling) hears the person far better.

What depends on versions:

- `listening_stop` and `listening_start` are linux-voice-assistant's
  peripheral API, version 2, at the pinned commit (`7c793c2e`,
  `peripheral_api/v2/api.py`): `listening_stop` calls `stop_listening`, which
  stops the reply and finishes the turn; `listening_start` starts a run as a
  button press does (it plays its start sound first, so the first half
  second said over the answer is not in the new request; the realtime path
  keeps it).
- Follow-ups without the wake word need Home Assistant 2025.4 or later for
  `continue_conversation` (`asked`); with `always`, an answer nobody follows
  ends on Home Assistant's own timeout (its voice activity detection gives a
  turn 15 s, `assist_pipeline/vad.py` `timeout_seconds`), then the
  satellite's "ended" sound: the window there is Home Assistant's, not 8 s.
  linux-voice-assistant cannot end a listening run early from outside
  (`stop_listening` leaves its microphone streaming until Home Assistant ends
  the run).
- An announcement is never cut or followed up (only an answer, the
  satellite's `tts` state), and talking over a realtime answer is the page's,
  not the agent's.

Proof: `tools/ci/ha_voice_browser.py`, in the same CI step: the same demo
server and kitchen wall's page with realtime off, a pretend satellite driven
through the agent's own `VoiceService`, and this script on the agent's own
socket (`/api/agent/ws`). The satellite says `tts`, the page opens its
microphone (66 ms after the answer started), the WAV talks over it, and the
page, the server, the agent's code and the satellite do the rest: the
satellite was asked `listening_stop` then `listening_start`, and the page
showed Listening… again 462 ms after the person started talking. Unit tests:
`barge-in.test.js` (a loud answer's own echo does not stop it),
`ha-voice-turns.test.js`, `realtime-voice.test.js` (the follow-up setting),
`agent/tests/test_voice.py` (barge-in, announcements, the setting),
`test_realtime_voice_warm.py` and `test_realtime_voice_api.py`.

## Not built yet

- **Talking over a wall's answer with its real speaker** is not tested on a
  device yet: CI's microphone is a WAV with no echo in it. How loud a wall's
  own answer is in its microphone, and whether 2.5 times that is right, is
  the first thing to look at on a real wall.
- **Gemini has no "stop talking" message**: our `interrupt` for it does
  nothing, and the screen's drop of the rest of the old answer does the work.
- **Tablets and phones.** The Android and Apple apps' satellites still go to
  Home Assistant; the admin offers wall screens only, and the barge-in above
  is the wall's.
- **The Voice PE and other Home Assistant speakers** keep their own behavior
  (their "stop" word, their own follow-ups).
- Gemini's usage figures were not reported on the free tier in the runs above,
  so its spend is not estimated.
