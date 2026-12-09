# Sound, camera and voice on a wall screen: design (#232)

How a Pi or mini PC screen with Homeframe's agent gets a microphone, a
speaker and a camera, and becomes a voice satellite. The owner's page is
[help/wall-screen-sound.md](help/wall-screen-sound.md).

**Status: written and unit-tested, not yet run on real hardware.** The list
under *Not verified* is what to check on a mini PC, in order.

## The sound path

The kiosk has no login session, so no user sound server. The screen runs
PipeWire, WirePlumber and pipewire-pulse as three system units for the kiosk
user (`hadash-audio*.service`), with their own runtime directory,
`/run/hadash-audio`. Everything speaks the Pulse protocol to
`/run/hadash-audio/pulse/native`:

| Who | How |
|---|---|
| The agent | `pactl -f json` to list and set, `parec` for the level test, `paplay` for the test sound |
| Chromium | `PULSE_SERVER=` in the kiosk's environment file (kept by the agent, preserved by `lib/kioskenv.sh`) |
| The satellite | the same socket, by device name |

One server means the kiosk, the tests and the satellite share the devices
instead of fighting over ALSA, and the agent can turn the kiosk down while the
assistant talks.

**Who gets it.** A new install or a Homeframe image: at install
(`install.sh`, step `sound`). A screen already on a wall keeps its sound until
an admin presses **Set up sound on this screen**: the server sends
`sound_setup`, the agent writes `/run/hadash/sound-request`, and the root
helper's `sound` job (`hadash-sound.path`) installs the Debian packages and
units and writes its result to `/var/lib/hadash-update/sound-result.json`. The
marker `/etc/hadash-agent/sound` says the screen has it. Updates carry the
helper, `lib/sound.sh` and the unit templates (`/usr/lib/hadash-agent`), but
never Debian packages on their own.

## Devices, choices and tests (`agent/hadash_agent/av.py`)

- **Listing** opens nothing: sinks and sources from `pactl`, cameras from
  sysfs (`/sys/class/video4linux`, capture nodes only, names from
  `/dev/v4l/by-id`). Ids are the Pulse names and the by-id names, which stay
  the same across restarts and ports. A cheap signature (`/proc/asound/cards`
  and the video nodes) is polled; the full list is read and reported only when
  it changes, at start, and when the server asks (`av_wanted`).
- **Automatic choice:** USB, then Bluetooth, then built in, then HDMI. A chosen
  device that is absent falls back to automatic. The report says which was
  picked and whether automatically. The pick becomes the Pulse default, so
  Chromium and the satellite follow it.
- **Tests** arrive as the `av_test` directive and run on a thread, one at a
  time; the result is posted to `/api/agent/av/result`, the camera's JPEG to
  `/api/agent/av/still`.
  - Microphone: 3 s of 16 kHz mono from `parec`; peak and RMS in dBFS and 30
    level buckets leave the screen, the samples do not.
  - Speaker: two notes synthesized by arithmetic (no sound file, nothing to
    license), played with `paplay` at the asked volume.
  - Camera: one MJPG frame with `v4l2-ctl`, with the standard Huffman tables
    added when the camera leaves them out.
- The server keeps the report, the last test and the still in memory only
  (`backend/homeframe/panels/av.py`), and writes each test to the audit log.

## The browser's microphone and camera

Chromium gives `getUserMedia` only to a secure origin and asks first. A kiosk
cannot answer a prompt, and most houses serve Homeframe over plain http. The
root helper writes a managed policy,
`/etc/chromium/policies/managed/homeframe-media.json`, for the screen's pinned
server origin (and its setup page's) only: `AudioCaptureAllowedUrls`,
`VideoCaptureAllowedUrls`, and for http
`OverrideSecurityRestrictionsOnInsecureOrigin`. It is written only where the
sound marker exists, and rewritten when the server address changes (`pin`,
`locate`).

Side effect to know: on those kiosks an http server origin becomes a secure
context, so the page's service worker registers there as it does over https.

## The voice satellite (`agent/hadash_agent/voice.py`)

**Choice.** [linux-voice-assistant](https://github.com/OHF-Voice/linux-voice-assistant)
(Open Home Foundation, Apache-2.0): it speaks the ESPHome native API, so Home
Assistant treats it exactly as it treats the tablet's satellite (Ava), with on
device wake words, announcements, timers and a media player. The alternative,
wyoming-satellite, is archived and points to it.

**Pins.** v2.1.1, commit `7c793c2e85c59a69108eeb3889f27281228987a5`, source
archive sha256 `4decc37617810f4c7d327309f22073411be3f93b182b302834489e4796f1f3e9`
(`agent/lib/sound.sh`). Its Python packages are locked with hashes for CPython
on Linux x86_64 and aarch64 in `agent/voice/requirements.txt` (from
`requirements.in`, with `uv pip compile --universal --generate-hashes`) and
installed with `pip --require-hashes --only-binary :all:`. It needs Debian's
`libmpv2`. 32-bit systems are refused.

**Install.** `hadash_ensure_voice` builds `/opt/hadash-voice` (`venv/`, `lva/`)
as root: at image build, or on a wall when the voice assistant is first turned
on (the agent asks through the same `sound` job; the page shows *Installing*,
then the outcome or the reason it failed). Only the microWakeWord models
okay_nabu, hey_jarvis, hey_mycroft, alexa and stop are kept
([LICENSING.md](LICENSING.md)).

**Running.** `hadash-voice.service`, as the kiosk user, outside the agent's
memory limit. The agent writes its arguments to
`/var/lib/hadash-agent/voice/voice.env` and the flag `/run/hadash/voice-on`;
`hadash-voice.path` starts the unit, and the agent stops or restarts it with
SIGTERM (same user, no root). Off means the unit is not running and the
microphone is closed.

**Settings.** The server's per-screen voice settings are the tablet's, unchanged
(`tablet_voice`: `enabled`, `wake_word`, `second_wake_word`, `name`; off by
default), set for a wall through `PUT /api/panels/{id}/voice`, and held by a
permissions profile the same way. A wall adds `av.voice_muted`.

**State.** The satellite's peripheral API (`ws://127.0.0.1:6055/v2`) says
idle, listening, thinking, responding, muted or error. The agent maps it to the
tablet's words and hands it to the page through the kiosk's DevTools socket, as
a `homeframe-voice` event and `window.__hfVoice`, so the page shows the same
edge light and pill. Mute is sent to the same socket. While the satellite is
not idle the kiosk's own streams are turned down to 25%.

**Home Assistant.** The satellite advertises `_esphomelib._tcp` on port 6053
itself; Home Assistant discovers it under Settings → Devices & services.

## Not verified

No fake ESPHome peer exists in the repository, so nothing here has spoken to
Home Assistant, and no test has opened a real sound device. Check on a mini PC
from the Homeframe image, with a USB microphone, speaker and camera, in this
order:

1. `systemctl status hadash-audio hadash-audio-session hadash-audio-pulse`:
   all three run with no login; `PULSE_SERVER=unix:/run/hadash-audio/pulse/native pactl info` answers.
2. The screen's Device page lists the three devices by name within a few
   seconds; unplug and replug one and the list follows.
3. Automatic picks the USB speaker over HDMI and says so.
4. **Play a test sound** is heard on the chosen speaker, at the set volume.
5. **Test the microphone** says good when spoken to, silent when muted.
6. **Take one picture** shows a picture.
7. The board still plays its own sounds (an alarm preview) after the kiosk
   restarts with `PULSE_SERVER` set.
8. `chrome://policy` on the kiosk shows the three policies for the server's
   origin; camera Talk opens the microphone with no prompt.
9. On a screen installed before this: **Set up sound on this screen** ends with
   the list appearing, and the kiosk restarts once at rest.
10. Turn the voice assistant on: *Running*; on a non-image screen, *Installing*
    first (the download and both hashes pass).
11. Home Assistant discovers it as an ESPHome device and adopts it.
12. The wake word shows the edge light and pill; the answer plays on the
    chosen speaker; the board's sound dips and returns.
13. Mute from Homeframe and from Home Assistant; a timer and an announcement.
14. Turn it off: the unit stops and `pactl list source-outputs` is empty.
15. Agent memory stays under its limit; the satellite's own use on a Pi 4.

## Open questions

- linux-voice-assistant keeps some choices (volume, wake words set from Home
  Assistant) in its preferences file; which side wins after a restart needs a
  look on a device.
- GitHub's generated source archives have been byte-stable for years but are
  not promised to be; if the hash ever fails, mirror the archive in a release.
- The wall's live intercom (calling from a wall) is not built: the page's
  browser audio path would now work, the server's rules still say tablets only.
- Echo cancellation: the satellite hears the board's own sound. PipeWire's
  echo-cancel module is the likely answer, untested.
