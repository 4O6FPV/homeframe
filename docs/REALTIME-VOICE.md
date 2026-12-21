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
| Barge-in | the satellite's stop word | the wall satellite always loads `stop`; saying it during an answer stops playback (`stop_word_requests` in linux-voice-assistant). True talk-over needs echo cancellation, which is realtime-only for now |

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

## Not built yet

- **The screen's side of a realtime session.** Nothing on a screen opens
  `/api/voice/realtime/session` yet. The page's microphone path from the
  intercom (#242, 16 kHz PCM16 over a socket) is the start; it needs a way to
  begin (a tap on the voice pill, or handing over after the satellite's wake
  word), playback of 24 kHz PCM that stops on `interrupt`, and echo
  cancellation on a wall (PipeWire's echo-cancel module, untested). The admin
  says screens keep Home Assistant's pipeline until then and does not offer
  the screen list or the on switch.
- Gemini's usage figures were not reported on the free tier in the runs above,
  so its spend is not estimated.
