"""Which AI does what by voice (#241, docs/REALTIME-VOICE.md "Which AI does what").

Two ways a spoken request is answered:

- **realtime**: one model hears the sound and speaks the answer itself
  (speech to speech). It starts answering about a second after you stop
  (half of that is making sure you did), and you can
  talk over it to interrupt. OpenAI's Realtime API and Google's Gemini Live do
  this; Homeframe connects to them with the household's own key.
- **fast**: fast conversation, the cascaded pipeline. Home Assistant turns the
  sound into words (speech-to-text), an AI or Home Assistant's own sentences
  answer in words, and a voice reads the answer (text-to-speech), starting at
  the first sentence when both the AI and the voice stream. Claude, local
  models (Ollama and friends) and Home Assistant's own assistant work this
  way: the Claude API takes and gives text, not sound, so it can only be the
  brain between the two.

The admin shows the mode when someone picks a provider (`GET
/api/voice/realtime`); the help article's table is this list.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Mode = Literal["realtime", "fast"]


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    mode: Mode
    #: Who connects to it: Homeframe itself, with a key stored here, or Home
    #: Assistant, as one of its conversation agents.
    via: Literal["homeframe", "home_assistant"]
    #: The models offered, the first one the default.
    models: tuple[str, ...] = field(default_factory=tuple)
    #: Voices the provider offers (realtime only), the first the default.
    voices: tuple[str, ...] = field(default_factory=tuple)
    #: Has a free allowance (the help article says what it costs and the catch).
    free_tier: bool = False
    #: Realtime only: how long a connection opened ahead for a screen is kept
    #: before it is opened afresh (warm.py); 0: opened at the wake word.
    warm_s: float = 0.0

    def public(self) -> dict:
        out = asdict(self)
        out["models"] = list(self.models)
        out["voices"] = list(self.voices)
        return out


PROVIDERS: tuple[Provider, ...] = (
    Provider("openai", "OpenAI Realtime", "realtime", "homeframe",
             models=("gpt-realtime-2.1-mini", "gpt-realtime-2.1"),
             voices=("marin", "cedar", "alloy", "verse"),
             # Billed by the tokens of what is said and heard, not by the
             # time a session is open; a session lasts 60 minutes at most and
             # an idle one is reported closed after about 15: renewed at 10.
             warm_s=600.0),
    Provider("gemini", "Gemini Live", "realtime", "homeframe",
             models=("gemini-live-1", "gemini-4-live", "gemini-2.5-flash-native-audio-latest"),
             voices=("Puck", "Kore", "Charon", "Aoede"), free_tier=True,
             # Not kept warm: Gemini Live closes a session that hears nothing
             # for 120 s (a ping does not count) and the free tier counts
             # every session opened (gemini-live-1: 20 a day), so a warm one
             # would be opened again some 700 times a day per screen.
             warm_s=0.0),
    Provider("claude", "Claude", "fast", "home_assistant"),
    Provider("local", "A local model (Ollama, llama.cpp)", "fast", "home_assistant"),
    Provider("home_assistant", "Home Assistant's own assistant", "fast", "home_assistant"),
)

#: The providers Homeframe itself connects to for realtime voice.
REALTIME_IDS: tuple[str, ...] = tuple(p.id for p in PROVIDERS if p.mode == "realtime")


def provider(provider_id: str) -> Provider | None:
    return next((p for p in PROVIDERS if p.id == provider_id), None)


def mode_of(provider_id: str) -> Mode | None:
    found = provider(provider_id)
    return found.mode if found is not None else None
