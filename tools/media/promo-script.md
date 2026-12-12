# Homeframe promo script: a day in the house (about 70 s)

The voiceover and on-screen captions for `homeframe-promo.mp4`
(`scripts/media-record.sh --promo`). Calm and confident, never hype. Short lines.
`tools/media/promo.json` holds the same words, timed. Edit the words here
first, then copy them across.

- **VO** is what the voice says.
- **Caption** is the kinetic on-screen text. It carries the story with the
  sound off (GitHub and Reddit autoplay muted).
- **Shot** is what the demo shows. Times are approximate: the voice sets the
  pace, and each shot is cut on the music's beat.

| # | Time | Shot | VO | Caption |
| --- | --- | --- | --- | --- |
| 1 | 0:00–0:05 | Title card: the brand mark, then the line | One home. Every screen in it. Here is a day in the house. | **The family's screens for your home.** / A day in the house. |
| 2 | 0:05–0:12 | Morning: the kitchen wall, slow push-in on the morning brief | Morning. The kitchen wall has the weather, the family calendar, and who needs to leave when. | Morning. / The day, at a glance. |
| 3 | 0:12–0:19 | The doorbell rings: the door's camera opens on the wall | The doorbell rings, and the door's camera is on every screen where someone is awake. | The doorbell rings. / The camera, on every screen. |
| 4 | 0:19–0:27 | Jamie's chore chart: three chores checked, the points and the goal count up | After school, chores get checked off on the wall, and the points add up toward a goal. | Chores, checked off. / Points toward a goal. |
| 5 | 0:27–0:33 | The house menu, then Dinner's ready | Dinner's ready. One tap, and everyone at home hears it, wherever they are. | **Dinner's ready.** / One tap. Everyone hears it. |
| 6 | 0:33–0:40 | Phone in hand: the blinds; then the TV across the room | In the evening, the same house is on your phone. And on the TV. | Your phone. / Your TV. |
| 7 | 0:40–0:45 | The living-room wall, evening into night | And at night, every screen goes really dark. | **Really dark at night.** |
| 8 | 0:45–0:54 | A new screen shows its code; the admin types it; the screen opens its board | An old tablet, a Raspberry Pi, a TV, an e-ink display. Each one is added with a code, from one web page. | Old tablets. A Pi. A TV. E-ink. / Added with a code. |
| 9 | 0:54–1:00 | The wall in the evening, pull back | It runs with your Home Assistant, or on its own. Free and open source. No subscription. | With Home Assistant, or on its own. / **Free & open source.** |
| 10 | 1:00–1:05 | End card: the brand mark, "Try the live demo", the URL | Try the live demo. Right in your browser. | **Try the live demo** / homeframe.github.io/homeframe/demo |

About 142 words, which is roughly 60 s of speech at a calm pace, inside about
70 s of picture. The 30-second cut is the title, the doorbell, Dinner's ready,
the night and the end card.

## Notes for the reviewer

- **One theme (#53):** every shot wears Artifact.
- **The order is a day:** morning, the doorbell, after school, dinner, the
  evening, the night; then how a screen is added and what it costs. The
  moments a family notices come before anything about setup.
- **"Every screen where someone is awake" (line 3):** the doorbell stays off
  screens in rooms that are asleep ([MOMENTS.md](../../docs/MOMENTS.md)).
- **Speaking it again:** the words changed, so the voice files must be made
  again before the promo is rendered (`--tts elevenlabs`, the approved voice
  below; `--tts silent` films it with no voice, to check the timing).
- **"No subscription":** true, and it is the family-hub selling point against
  paid wall calendars.
- **Voice:** ElevenLabs "Eric (Smooth, Trustworthy)", a premade voice, chosen
  from four auditioned on line 1 (Eric, Sarah, Brian, Bella). The fallback is
  local Kokoro (`af_heart`, `--tts kokoro`).
- **Music:** "Inspiration" from FreePD (CC0), ducked under the voice. The
  source and license are recorded in `licensing/inventory.toml`.
