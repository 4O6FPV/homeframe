# Homeframe promo script (60–75 s)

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
| 1 | 0:00–0:05 | Title card: the brand mark, then the line | Every screen in your home. One calm system. | **Every screen in your home.** / One calm system. |
| 2 | 0:05–0:11 | Quick cuts: a dark old tablet, a phone, a TV, each showing nothing useful (the demo's "Setting up" screen, a blank board) | Tablets in drawers. A different app on every screen. A wall display that does one thing. | Too many screens. / None of them talk. |
| 3 | 0:11–0:19 | The living-room wall, slow push-in; tap the lights, a light goes off | Homeframe turns them into one system. The room at a glance: the weather, the family calendar, and the lights, a tap away. | The room, at a glance. |
| 4 | 0:19–0:26 | Day → evening → night on the same wall | Calm by day. And at night, really dark. | Calm by day. / **Really dark at night.** |
| 5 | 0:26–0:33 | Kitchen tablet: menu, then Music mode, then every room, then Start | Music mode puts one queue in any room, or every room. | One queue. Every room. |
| 6 | 0:33–0:40 | "Pick your look": one card, the living-room wall in six themes side by side (Artifact, Linen, Cinema, Paper, Playroom, Night Hotel), each named | Eleven themes, for the whole house, one room, or a single screen. | **Pick your look** / Eleven themes. For the house, a room, or one screen. |
| 7 | 0:40–0:46 | Phone in hand: close the blinds; then the TV across the room, in the same theme | The same house on your phone. And on the TV. | Your phone. / Your TV. |
| 8 | 0:46–0:55 | Admin: add a screen (a Pi found on the network), pick a theme, Features | Set it all up from one web page. Add a tablet or TV in minutes. Turn on only what you need. | Set up in minutes. / From one web page. |
| 9 | 0:55–1:02 | The wall again, pull back to show it in its frame; Home Assistant and open-source badges | Built on your Home Assistant. Free, and open source. No subscription. | Works with Home Assistant. / **Free & open source.** |
| 10 | 1:02–1:08 | End card: the brand mark, "Try the live demo", the URL | Try the live demo. Right in your browser. | **Try the live demo** / homeframe.github.io/homeframe/demo |

About 120 words, which is roughly 55 s of speech at a calm pace, inside about
68 s of picture.

## Notes for the reviewer

- **One theme (#53):** every shot wears Artifact. Cutting between themes
  mid-tour changed the fonts from view to view, which a viewer found jarring;
  the themes appear once, side by side and named, in line 6.

- **Line 2 (the "problem" beat):** the demo has no messy real-world footage. It
  shows the demo's own "Setting up" and empty screens. To keep it purely
  positive, drop line 2 and start line 3 at 0:05.
- **"In minutes" (line 8):** honest for a browser or tablet screen. A Pi takes
  longer the first time, because it has to be imaged.
- **"No subscription":** true, and it is the family-hub selling point against
  paid wall calendars.
- **Voice:** ElevenLabs "Eric (Smooth, Trustworthy)", a premade voice, chosen
  from four auditioned on line 1 (Eric, Sarah, Brian, Bella). The fallback is
  local Kokoro (`af_heart`, `--tts kokoro`).
- **Music:** "Inspiration" from FreePD (CC0), ducked under the voice. The
  source and license are recorded in `licensing/inventory.toml`.
