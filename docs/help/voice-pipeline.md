# Speech recognition and voice

Home Assistant's voice assistant needs speech-to-text (to understand you) and text-to-speech (to answer). They can run on your own hardware, connected over the Wyoming protocol: for example [Whisper](https://github.com/rhasspy/wyoming-faster-whisper) for speech-to-text and [Piper](https://github.com/rhasspy/wyoming-piper) or Kokoro for the voice. Home Assistant Cloud provides both too.

## What it adds to Homeframe

- A Homeframe tablet can be a voice assistant in its room.
- Voice search on TVs and screens uses whichever pipeline the room's speaker uses.
- Optional, for advanced setups: a speech server that understands Homeframe's "search listen" signal stops a TV voice search as soon as you finish. Give its address (`host:port`) to Homeframe in the `HOMEFRAME_VOICE_SEARCH_STT` setting.

## Do you need it?

Only for voice features. Homeframe does not run speech recognition or a voice itself.

## What to install, and where

Follow [Home Assistant's local voice guide](https://www.home-assistant.io/voice_control/voice_remote_local_assistant/): install Whisper and Piper (add-ons on Home Assistant OS, or Docker), add the [Wyoming integration](https://www.home-assistant.io/integrations/wyoming/), and make an Assist pipeline that uses them. Whisper is much faster on a GPU.

## How Homeframe finds it

Homeframe sees the Wyoming integration in Home Assistant. It does not check the pipeline itself; try it from a speaker.

## Common problems

- **Slow answers**: speech-to-text on a CPU. Use a smaller Whisper model, or a GPU.
