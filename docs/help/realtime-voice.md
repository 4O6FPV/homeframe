# Realtime voice and fast conversation

Homeframe's voice assistant can answer in two ways. Which one you get depends on the AI behind it.

## Which AI does what

| AI | How it talks | Answers after you stop talking | Talk over it to interrupt | Set up in |
|---|---|---|---|---|
| OpenAI Realtime (`gpt-realtime-2.1-mini`, `gpt-realtime-2.1`) | **Realtime**: hears your voice and speaks back itself | about 1 s, half of it making sure you stopped | yes | Homeframe, with your own key |
| Gemini Live (`gemini-live-1`, `gemini-4-live`) | **Realtime** | about 1 s; nearer 2 s when it switches something | yes | Homeframe, with your own key |
| Claude (through Home Assistant's Anthropic integration) | **Fast conversation**: speech-to-text, then Claude, then a voice | the time to understand you, plus Claude's first sentence, plus the first words of the voice | on a wall screen, yes; elsewhere say "stop" | Home Assistant |
| A local model (Ollama, llama.cpp, through Home Assistant) | **Fast conversation** | as above, depending on your hardware | on a wall screen, yes; elsewhere say "stop" | Home Assistant |
| Home Assistant's own assistant (no AI) | **Fast conversation** | the quickest for "turn on the kitchen lights" | on a wall screen, yes; elsewhere say "stop" | Home Assistant |

The admin shows the same list under Settings → API and assistants → **Voice assistant**, with the mode of the provider you pick.

**Why Claude isn't realtime.** The Claude API takes text and gives text. It has no way to hear sound or speak, so it can only be the brain between speech-to-text and a voice. That's still fast when every part streams (below). On a wall screen you can talk over its answer as with a realtime model; on other speakers, say "stop".

Measured on the same five made-up spoken requests ([how](../REALTIME-VOICE.md#measurements)), from the moment the speaker stopped to the first sound of the answer, each one's own wait for silence included: OpenAI's `gpt-realtime-2.1-mini` about 1.0 s, Gemini Live (`gemini-4-live`) about 1.0 s, and a cascade with speech-to-text on an ordinary server CPU about 3.3 s. Switching something takes longer on Gemini (about 1.7 s), which waits for Homeframe's answer before it speaks; OpenAI says "let me do that" first.

## Fast conversation: what you get today

Every Homeframe voice assistant answers this way now. Three things make it feel quicker, and each depends on Home Assistant and its parts:

- **Speaking at the first sentence.** With Home Assistant 2025.7 or later, an AI agent that streams (Claude, OpenAI's and Google's text models, Ollama) and a voice that streams (Piper 1.6 or later through Wyoming, or Home Assistant Cloud), the voice starts reading as soon as the first sentence exists. With a voice that doesn't stream, it waits for the whole answer.
- **Follow-ups without the wake word.** When the answer asks something back ("Which song?", "Which room?"), the speaker keeps listening for a few seconds. This needs Home Assistant 2025.4 or later. A wall screen plays a short chime when it listens again. Homeframe's own Kid and Guest assistant does this for its own questions too.
- **Stop.** Say "stop" while it talks and it stops. A wall screen always listens for "stop"; a phone or tablet does when its app supports it.
- **Talk over it, on a wall screen.** Start talking while a wall screen reads Home Assistant's answer and it stops and listens to you, without the wake word, the same as with realtime voice. It plays its listening chime first, so the first half second of what you said over the answer isn't heard; carry on talking.

Nothing to turn on: it works as soon as Home Assistant and its parts are new enough.

## Follow-up questions

One setting for every wall screen, whichever AI answers: Settings → API and assistants → Voice assistant → **Follow-up questions**.

- **When the answer asks something back** (the default): after "Which light, the main one or the lamp?" the screen keeps listening, so you just answer. After "The kitchen light is on." it's done.
- **After every answer**: the screen keeps listening after each answer, so you can go on ("and the hall too"). With realtime voice it listens for 8 seconds. With Home Assistant's voice pipeline, Home Assistant decides how long (about 15 seconds), and the screen plays its "done" sound if you said nothing.

Talking over an answer works the same either way.

## Realtime voice with your own key

Realtime voice is off on every new and upgraded Homeframe. To try it:

1. Get a key: OpenAI at platform.openai.com → API keys (pay as you go), or Gemini at aistudio.google.com → Get API key (free tier with daily limits).
2. Settings → API and assistants → **Voice assistant**: pick the provider, paste the key, **Save**.
3. **Test** asks the provider one made-up question with your key and shows how long it took to start talking.

The key stays encrypted on your Homeframe server. Screens never get it, it's never shown again, and it's never written to a log.

**Screens.** Under **Screens**, tick **Use realtime voice on the screens picked below** and pick the wall screens (a Pi or a PC with Homeframe's screen software) that should use it, then **Save**. On a picked screen:

- Say the wake word as always. The edge light shows **Listening…**, and you talk to the AI; its answer plays on the screen's speaker.
- Talk over the answer to interrupt it. It stops and listens.
- Ask something else straight after: it keeps listening as the **Follow-up questions** setting says (above).
- With OpenAI, each picked screen keeps a connection to OpenAI ready while its screen is on, so a quick request doesn't wait for one. An open connection costs nothing; OpenAI bills only what is said and heard. Gemini closes a connection that hears nothing for two minutes and its free tier counts every connection, so with Gemini the screen connects when you say the wake word (about half a second, while you talk).

A screen needs its voice assistant on (the screen's **Microphone, speaker and camera** settings), and switches over at its next software update if its voice assistant was set up before this one; the list says so. Tablets and phones keep Home Assistant's voice pipeline for now.

**When realtime can't answer**, the screen hands the request to Home Assistant's voice pipeline, so you still get an answer: when no key is stored, or when the provider refused or broke off. After a failure, the screens use Home Assistant for ten minutes, and the Voice assistant section says since when and why. **Test** or **Save** tries the provider again.

### Cost and privacy

- **OpenAI** bills your account per conversation. A short request costs about half a cent on `gpt-realtime-2.1-mini` and about two cents on `gpt-realtime-2.1` (measured at list prices).
- **Gemini's free tier** has daily limits, and Google may use free-tier conversations to improve its products. A paid key keeps them out of that.
- What is sent: the sound of what was said after the wake word, the screen's name and room, and the names of the devices the speaker may switch when the model asks for them. Nothing else of the house.

## What it can never do

The realtime assistant acts only through Homeframe, and every action is checked first, for the person speaking:

- **Kid and Guest screens** keep their rules exactly ([Voice on Kid and Guest tablets](scoped-voice.md)): their own room, their categories, never a lock, the alarm, the garage or a door.
- **Locks, garage doors, gates and the alarm are out of reach** on every screen, unless an adult ticks **Let a recognized grown-up's voice work the locks, the garage door and the alarm**. Even then, it happens only when the house's voice ID recognizes a grown-up speaking right then. What the AI thinks about who is speaking counts for nothing.
- **No scenes or scripts** by realtime voice yet: one could reach anything.
- Every refusal is listed under **Permissions → Recently not allowed**, and everything switched is in Settings → Activity.

## Common problems

- **Test says the provider refused**: check the key, and that the model is one your account can use.
- **A screen answers with Home Assistant's voice instead**: look at the Voice assistant section. It says when the screens fell back and why (no key, or what the provider said).
- **A screen doesn't hear you after the wake word**: its browser needs the microphone. Set up sound on the screen again from its **Microphone, speaker and camera** settings.
- **Test is slow**: a free Gemini key can be slowed or limited when its daily allowance runs low.
- **Fast conversation waits for the whole answer**: your text-to-speech doesn't stream. Update Piper, or use one that streams.
