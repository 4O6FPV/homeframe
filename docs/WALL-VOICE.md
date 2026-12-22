# Sound, camera and voice on a wall screen: design (#232)

How a Pi or mini PC screen with Homeframe's agent gets a microphone, a
speaker and a camera, and becomes a voice satellite. The owner's page is
[help/wall-screen-sound.md](help/wall-screen-sound.md).

**Status: first run on a mini PC with a USB microphone array and a USB
camera (Debian 13); 0.7.3 carries the fixes from it.** The fixes themselves
are unit-tested with fakes and not yet run on the device. The list under
*Not verified* is what to check on a mini PC, in order.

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

**How the setup went.** The helper writes `sound-result.json` when it starts
(`state: running`) and when it ends (`done`, or `failed` with a `reason`:
`no_bundle`, `no_agent_user`, `not_64_bit`, `download_failed`,
`wrong_download`, `packages_failed`, `install_failed`). The agent reports it
as `sound_setup` whenever it changes, whether or not the voice assistant is
on; the server keeps the last one in memory and the Device page shows it. A
screen with no helper to ask reports `failed`, `no_helper`.

**An update carried out by an older helper.** The helper that installs an
update is the one from before it, and copies only the files its own list
names. A file new in that version stayed behind until the update after
(`lib/sound.sh` and the unit templates once: the setup said `no_bundle`).
Since 0.7.3 the helper brings the rest of its own list from the running
bundle itself (`_sync`): started by the helper that just replaced it, and at
its own first run otherwise (boot, the look for OS updates every 15 minutes,
a sound setup). Only when it is the running bundle's own helper, never beside
a version on trial, once per version (`helper-synced`). The same run puts
right what earlier versions left wrong (`_settle_in`).

## Sound devices with a known fault (`hadash-helper audio-quirks`)

Some USB sound devices need a push only their maker's own control command
gives. The helper has a small table, `_AUDIO_QUIRKS`, one row per device and
fault: the USB vendor (and product, when it matters), the fault, a `probe`
that proves the device speaks the protocol, and the `fix`. Another device is
another row.

| Row | Device | Fault | Fix |
|---|---|---|---|
| `xvf3800-no-capture` | XMOS XVF3800 boards from Seeed (USB vendor `2886`; seen on the reSpeaker Flex, `2886:001e`) | After every start of the computer the microphone is listed and gives no data (`arecord`: "Input/output error"; kernel: `retire_capture_urb ... -75`). Playback works; a USB reset does not help. | The chip's REBOOT command (Seeed's `xvf_host.py`: resid 48, cmdid 7), a USB control transfer through usbfs. It re-enumerates in about 8 seconds and records. |

`hadash-audio-quirks.service` runs the check at every start, ordered before
the sound server, and `hadash-audio-quirks.path` runs it when the agent asks
(`/run/hadash/audio-quirks-request`, an id and nothing else). For each
matching device with a capture stream root reads it directly for a moment
(`arecord`, in the device's own format from `/proc/asound/cardN/stream0`).
Data: nothing is sent. Held open by the sound server: the kernel's own
stream position says whether data arrives. No data: the probe, then the fix,
then a wait for the device to come back and one more read. The result is in
`/var/lib/hadash-update/audio-quirks.json`.

It cannot loop: the command goes to one port at most once in 10 minutes and
3 times between two starts of the computer, and the send is written down
before it is made. A device that will not open for another reason is never
taken for silent. `arecord` (Debian's `alsa-utils`) is in the sound packages
since 0.7.3; on a screen set up before, it is installed when the agent asks
for a check, never at boot.

The agent asks when its own microphone test gets no data at all from a USB
microphone (`no_data`, as distinct from `silent`, which is zeros): it tells
the admin (`fixing`), asks root, and when root says a device was put right
it tests once more. The table stays root's: the agent does not know which
devices are in it.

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
    license), played with `paplay` at full level into the speaker at the
    asked volume. While the voice satellite runs, the tone is played at the
    satellite's own playback level instead of full level (`paplay
    --volume`), because that is how its replies reach the speaker: see
    "How loud a reply is" below.
- **Volume.** `speaker_volume` is the sound server's volume for the picked
  speaker (`pactl set-sink-volume`), set whenever the pick, the setting or
  the device list changes, and the speaker is unmuted. With none chosen it is
  80% (`DEFAULT_SPEAKER_VOLUME`): WirePlumber brings a new device up at 40%.
  The browser and the satellite play at full level into it, so that one
  number is how loud the screen is.
  - Camera: one MJPG frame with `v4l2-ctl`, with the standard Huffman tables
    added when the camera leaves them out.
- The server keeps the report, the last test and the still in memory only
  (`backend/homeframe/panels/av.py`), and writes each test to the audit log.

## A microphone array's voice channel (`VOICE_SOURCES` in `av.py`)

Some USB microphone arrays send several channels, of which one is the voice.
The table `VOICE_SOURCES` has a row per device: its USB ids, the channel that
carries the voice, and the name of the one-channel source made of it.

| Row | Device | What was wrong | What the agent does |
|---|---|---|---|
| `xvf3800-voice-channel` | Seeed reSpeaker Flex, XVF3800 (`2886:001e`) | Six capture channels: 0 is the processed, beamformed voice, 1 and 4 are silent, 2, 3 and 5 are raw microphones. The sound server's profile is `analog-surround-21` (front-left, front-right, lfe), and a one-channel listener got the voice mixed with a silent channel and a raw microphone: 10 to 13 dB quieter than other satellites, worse transcripts, speaker identification failed. | `pactl load-module module-remap-source master=<its source> master_channel_map=front-left channel_map=mono remix=false source_name=hf_voice_mic` |

The agent runs as the sound server's user, so it makes the source itself
(`voice_plan`): when the device is there and the source is not; again when
the device is a new one under the same name (it restarted itself, or was
plugged in again); and it removes the source when the device is gone. The
sound server is asked once a minute on a screen that has such a device, so a
sound server that restarted gets the source back. In the device list the
source reads as the device's own microphone (its name, USB) and the
many-channel source is left out; Automatic picks it before any other
microphone; a microphone chosen before (the many-channel source's id) means
the same device. It becomes the default source, so the microphone test and
the satellite use it, and a running satellite is restarted when the source
is made (it chooses its microphone at start). If the sound server refuses
the module, the device is listed and used as it was.

## Who's looking, from the screen's own camera (`agent/hadash_agent/looking.py`)

A tablet says "Hello" to whoever walks up because its camera is a Frigate
camera: the app streams it, Frigate's face recognition names the face, and the
server greets (`rules/looking.py`, [TABLET-APP.md](TABLET-APP.md)). The tablet
itself only detects that *a* face is there, to wake; it never recognizes
anybody. A wall screen gets the same hello from its own camera with the same
enrollment (Frigate's face library and each person's face name), the same
per-screen settings (`Panel.looking`: score, cooldown), the same rule and the
same `greet` card. Only how the picture reaches Frigate differs.

**Why not a stream for this.** A stream means the camera open and, on most
cameras, an H.264 encoder running all day, and nothing else (the admin's test,
the browser) can open a V4L2 camera while it runs. That is right for a screen
whose camera should be a house camera (the next section), and too much for a
hello. And no face recognizer runs on the screen: one that works on a Pi would
be a second model, a second face library to enroll, and a heavy dependency in
an agent that has none.

**What it does instead.** Only while Who's looking is on for the screen with
**This screen's camera** (`looking.own_camera`, off by default, offered in the
admin only where the agent reports a camera):

1. Every 3 s the agent takes one 160x120 raw frame with `v4l2-ctl` (the
   camera is opened, gives a frame, and is closed), keeps about a thousand
   brightness samples of it in memory and compares them with the frame before
   (each frame's own mean taken out, so the exposure settling is not
   movement). A camera with no raw mode is compared by its JPEG's size. This is
   the cheap presence check: arithmetic on bytes, no model.
2. When enough of the picture changed, and the room is not dark, it takes one
   640x480 Motion-JPEG still, from the tool's output straight into memory (no
   file), and posts it to `POST /api/agent/looking/still`.
3. The server hands it to Frigate's `POST /api/faces/recognize` (Frigate 0.16
   and later), gets a name and a score, and calls `WhoIsLooking.look_own`.
   From there on it is the tablet's path: household members only, the screen's
   `min_score`, one greeting per `cooldown_minutes`, the viewer for ten
   minutes, nothing shown at night.
4. The reply's `wait` paces the agent: 120 s after somebody was recognized,
   5 s after nobody was, doubling on the agent up to 60 s while that goes on
   and starting over after a quiet minute; 300 s when Frigate cannot be asked.
   The server takes at most one still per screen every 2 s whatever the agent
   does.

5. Whoever walks up moves and then stands still to read: when the still for
   a movement named nobody, the next two rounds send a still without waiting
   for movement, 5 s apart and within 30 s of the movement. They do not
   lengthen the wait for the next movement.

**Why nobody was greeted.** The server keeps how the last still went, in
memory only (`last_look` on the panel, for admins): when, and one of
`no_face`, `unknown_face`, `low_score` (with the score and the score the
screen asks for), `not_household` (with the name Frigate gave), `greeted`,
`seen`, `unavailable`. Never a picture and never a household member's name.
The admin's Who's looking shows it as a sentence and asks again every 5 s
while the page is open.

**Where recognition runs:** in Frigate, on the house's own server. Nothing is
recognized on the screen or in Homeframe.

**What is kept: nothing.** The small frames never leave the agent's memory.
The still is in memory on the agent, on the Homeframe server for the one
request, and in Frigate while it is classified; none of them writes it to
disk (Frigate's handler was read in 0.16.0 and in its development branch).
It is not logged and no admin route returns it. A recognized person leaves
the line a tablet leaves in the screen's history (who, the score); anybody
else leaves none. Compared with a tablet, whose stream goes to Frigate all
day and may be recorded there, a wall sends single stills, and only when
something moved.

**Sharing the camera.** The camera is open for a fraction of a second per
look and never held. The admin's **Take one picture** and a look take turns
(`CameraUse.moment`, below). A look that finds the camera busy (the browser has
it) leaves it alone for 30 s. While the house camera's stream has the camera,
the watch stands down (state `house_camera`) and Frigate recognizes faces from
the stream instead: name the stream's Frigate camera as the screen's face
camera.

**Cost (expected, not measured).** One short `v4l2-ctl` run every 3 s and a
thousand-sample comparison: a few percent of one Pi 4 core at most, and no
resident memory beyond the agent's. A camera with an activity light blinks it
at each look.

**State.** The agent reports `looking: {state}` when it changes: `watching`,
`dark`, `no_camera`, `busy`, `house_camera`, `no_tools`, `failed`, `off`. The
admin's Who's looking shows it in a sentence.

## The house camera (`camera.py`, `camstream.py`, `rtsp.py`)

A tablet's front camera can be one more Frigate camera
([TABLET-APP.md](TABLET-APP.md), Security camera). A wall screen's camera is
the same feature with a second kind of device: the same per-screen setting
(`Panel.camera_stream`: `mode` off / always / away, `resolution`, `fps`,
`bitrate_kbps`), the same secret (the publish URL, in the server's encrypted
secret store under the same key), the same "only when nobody is home", and the
same editor in the admin (Screens → the screen → **Security camera**), offered
only where the agent reports a camera. `PUT /api/panels/{id}/camera` is the
tablet's route under a name that fits both. A wall has no battery and no
motion sensor setting; those two are not offered.

Off by default. While it is off the agent writes nothing, starts nothing and
never opens the camera for it.

**What the house must have** (Homeframe configures neither): a go2rtc stream
to publish into (an empty stream, `streams: {kitchen_screen: }`), and that
stream added to Frigate as a camera (`rtsp://127.0.0.1:8554/kitchen_screen`).
The admin gives Homeframe the publish address,
`rtsp://user:password@host:8554/kitchen_screen`.

**How the picture leaves the screen.** The screen pushes out; nothing on it
listens. The agent's own RTSP publisher (`rtsp.py`, the tablet's `Rtsp.kt` in
Python: ANNOUNCE, SETUP, RECORD, H.264 in RTP over the same TCP connection)
connects to the server and signs in before the camera is opened.

- **Transport.** RTSP over TCP on the home network, **not encrypted**, as the
  tablet's is: go2rtc has no RTSP-over-TLS listener. A wall also accepts an
  `rtsps://` address (TLS, certificate checked against the system's
  authorities) for a server that offers it, or a TLS proxy in front of go2rtc.
- **Sign-in.** The user and password in the address, sent as Digest when the
  server offers it and Basic otherwise. go2rtc has one RTSP login for the
  whole server, not one per camera. Basic over plain RTSP is readable by
  anything that can watch the network, as with the tablet.
- **Where the address is kept.** On the server, in the encrypted secret store;
  shown masked to an admin; in no log line, audit detail or report reply. It
  reaches the screen only in its own config (`camera.url`, over the screen's
  own connection to the server). On the screen it is in the agent's memory
  and in `/run/hadash/camera.json`: mode 0600, the agent's user, on tmpfs, so
  never on the disk and gone at a reboot, when off, and when the agent stops.
  It is never on a command line or in an environment (which other users can
  read): the capture tool below is given only the device and the picture
  format, and writes video to a pipe. Logs carry state codes only.

**Who makes the H.264.** `camstream.py` asks the camera what it offers
(`v4l2-ctl --list-formats-ext`) and takes the cheapest path, with no
per-device code:

1. The camera's own H.264 (many UVC cameras): `v4l2-ctl` copies it. No encoder
   runs, and ffmpeg is not needed.
2. Otherwise ffmpeg reads raw frames (or Motion-JPEG when raw is too slow at
   the size) and encodes with the first of: `h264_vaapi` (a mini PC's GPU,
   when a render node exists), `h264_v4l2m2m` (a Pi 4's encoder; a Pi 5 has
   none), `libx264` at `ultrafast`. An encoder that gives no picture is
   dropped and the next is tried.

Defaults are the tablet's: 1280x720, 5 frames a second, 1200 kbit/s. The
nearest size the camera has is used.

**Cost (expected, not measured).** A camera with its own H.264: close to
nothing. VAAPI: a few percent of a core. Software x264 at 720p and 5 frames a
second: perhaps a fifth to a half of one Pi core, more with a Motion-JPEG
camera (the decode). The unit caps it whatever happens.

**The unit.** `hadash-camera.service`, started by `hadash-camera.path` when
the agent writes `/run/hadash/camera-on`, as the agent's user:
`Restart=always`, `CPUQuota=100%` (one core at most), `Nice=10`,
`MemoryMax=256M`, no new privileges, a read-only system, and
`BindsTo=hadash-agent.service`: the stream never outlives the agent, which is
what hears "somebody came home". Inside, a failed round is retried after 2 s,
doubling to 60 s. Root installs the unit and ffmpeg with the sound stack
(`hadash_ensure_camera` in `lib/sound.sh`): on a fresh install, in the
images, and from **Set up sound on this screen** on a screen from before it.
The agent never asks root for it on its own; a screen without it says
`not_installed`.

**Only when nobody is home.** As the tablet: the server decides
(`panels/tablet_presence.py`), tells the screen in its config, in every
report's reply and as a `camera_presence` directive on a change. Unknown is
not empty, and an answer not heard again for 3 minutes is forgotten: a screen
cut off from the server stops streaming.

**On the glass.** While the stream may have the camera open, a small green dot
is drawn in the screen's top corner, over whatever page is showing (the agent
draws it through the browser's DevTools connection and redraws it every 15 s,
for a page that reloaded). A tablet has Android's own camera dot; this is the
wall's.

**State.** The stream writes `/run/hadash/camera-state.json`; the agent
reports `house_camera: {state, why, encoder, size}` when it changes: `off`,
`waiting` (away mode: somebody is home, or presence unknown), `starting`,
`live`, `in_use` (something else has the camera), `failed` with a code
(`unreachable`, `needs_login`, `refused`, `no_camera`, `no_ffmpeg`,
`encoder`, `not_installed`, ...). The admin shows it in a sentence under the
setting, and turns of it go in the screen's history.

**One camera, several users (`CameraUse` in `camera.py`).** A V4L2 camera
opens once. Everything in the agent that wants it goes through one object:

- a *holder* has the camera for as long as it wants it: the house camera
  (`house_camera`), and the page's browser for a call that shows this
  screen's camera (`intercom`, `CameraHold`: the server's `camera_hold`, for
  45 s, told again every 15 s while the call is live). Holders rank; a call outranks the stream, which
  ends, shows `in_use`, and starts again when the call releases.
- a *moment* is one still: the admin's **Take one picture** and a
  who's-looking look. While a holder has the camera a moment is told who, and
  does not open it: the watch stands down.
- the admin's test, while the house camera's stream has the camera, claims
  it as `camera_test`, which ranks above the stream and below a call
  (`AvManager._still_past_stream`): the stream's process is ended and its
  settings file (the URL) removed, as for a call, but the state stays as it
  was and **the dot stays lit**; the still is tried every half second until
  the stream's process has closed the device (20 tries), then the claim is
  let go and the stream starts again. The stream is a few seconds short in
  Frigate. A stream that never lets go ends the test as before ("in use as a
  house camera"); a call is never interrupted for a test (`busy`).

The server agrees: while the mode is `always` it does not serve
`looking.own_camera` at all. In `away` the camera changes hands with the
house, and the agent arbitrates.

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

**Its two names.** `--name` is the name Home Assistant shows, and the agent
passes the screen's (`homeframe-kitchen`). The satellite also logs "Device
name: lva-<mac>": in 2.1.1 that is built from the network card's address in
its `__main__.py` and no argument sets it.

**Install.** `hadash_ensure_voice` builds `/opt/hadash-voice` (`venv/`, `lva/`)
as root, except `lva/wakewords/downloaded` and `lva/wakewords/custom`, which
belong to the user the satellite runs as (`hadash_voice_dirs`: it stops at
every start when it cannot write to `downloaded/microwakeword`; 0.7.0 to
0.7.2 left them root's, and the next setup or update hands them over): at image build, or on a wall when the voice assistant is first turned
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
edge light and pill. Mute is sent to the same socket. What was heard and the
answer (`stt_text`, `tts_text`) are only on version 1 of that API, so the
agent holds a second, listening-only connection to `/v1` for those two
messages and hands them to the page with the state. They go to the pill and
nowhere else: not to the log, the report or the server. While the satellite is
not idle the kiosk's own streams are turned down to 25%.

**Home Assistant.** The satellite advertises `_esphomelib._tcp` on port 6053
itself; Home Assistant discovers it under Settings → Devices & services.

**Fast conversation (#241).** It starts playing an answer as soon as Home
Assistant streams it (`tts_start_streaming`), listens again without the wake
word when the answer asks something back (`continue_conversation`, with
`--enable-continue-conversation-sound 1` so the reopened microphone chimes),
and stops talking at "stop". What depends on Home Assistant's version, and
the opt-in realtime assistant, are in [REALTIME-VOICE.md](REALTIME-VOICE.md).

**Realtime voice (#241).** When the house picks this screen for realtime
voice, the agent keeps `/run/hadash/voice-realtime` and the satellite, patched
at its sound setup (`hadash_voice_realtime_handoff`), leaves the wake word to
the page, which talks to the server's realtime session; `voice_handback`
gives the request back to Home Assistant's pipeline (`listening_start`). The
whole path is in [REALTIME-VOICE.md](REALTIME-VOICE.md#on-a-wall-screen).

## Levels, from the admin and from the screen

One setting per screen, `ScreenAv.speaker_volume`, `microphone_volume` (0 to
100, or unset: leave the device as it is) and `voice_muted`, with two editors:

| Editor | Route | Who |
|---|---|---|
| The admin's Device page | `PUT /api/panels/{id}/av` | admins; devices, levels, mute |
| The board's own **Volume** sheet (`frontend/src/pages/window-sound.js`: house menu, bedside row) | `GET`/`PUT /api/panels/{id}/av/levels` | the screen itself with its own key (never another screen's), or a signed-in person; levels and mute only |

Both end in `panels/av.py set_settings`: saved, written to the audit log
(`panel:<id>` when the screen did it), and sent to the agent as the `av`
directive (and `voice` for the mute). The sheet shows a row only for what the
agent reports: a speaker or a microphone that was picked on a working sound
server, and the mute while the voice assistant is on.

**What the number means.** The percent is the sound server's own volume for the
picked sink and source (`pactl set-sink-volume <sink> N%`,
`set-source-volume <source> N%`), on its usual (cubic) scale: 0 is silent, 100
is the device's full level with no software gain. Everything on the screen
plays through that sink, so the level holds for the board's sounds, camera
Talk and the satellite alike. A level-only change is set at once on the
devices already picked (`AvManager._set_levels`), without the list being read
again; any other change takes the full refresh. Where no level is saved, the
sheet opens at the device's own level as the agent last read it
(`levels` in the report), or shows a dash.

**The satellite's own knobs (linux-voice-assistant v2.1.1, read from the
pinned source).**

| What | Where it exists | Used by Homeframe |
|---|---|---|
| Microphone volume, 0 to 100 | `--mic-volume`, the preferences file, a Home Assistant number entity. A software factor on the samples, 10% to 100%: it only turns down | No: left at 100, so the source's own volume is the one microphone level |
| Automatic gain, 0 to 31 | `--mic-auto-gain`, preferences, a Home Assistant entity (WebRTC) | No |
| Noise suppression, 0 to 4 | `--mic-noise-suppression`, preferences, a Home Assistant entity (WebRTC) | No |
| Wake word sensitivity (first, second, stop word) | Preferences and Home Assistant number entities only. No command line flag, and no command on the peripheral socket | Yes, the two wake words (`ScreenAv.wake_sensitivity`), through the preferences file: see below. The stop word's is left alone |
| Playback volume | The Home Assistant media player; `volume_set`, `volume_up`, `volume_down` on the peripheral socket (and `volume_status` from it); preferences. Its own player's level, on top of the sink's | Read, not set: reported and used by the speaker test, see below |
| Mute | `muted_on` / `muted_off` on the peripheral socket, the Home Assistant switch | Yes (`voice_muted`) |

**How loud a reply is.** The satellite plays its replies, wake sound and
announcements through its own mpv players, whose `volume` is the satellite's
level (0 to 100; 100 until somebody changes it on the device's media player
in Home Assistant, by voice or from the peripheral socket; kept in its
preferences as `volume`). mpv's `volume` is a software gain on mpv's cubic
scale, applied before the sound reaches the sink, and the sink's own volume
(`speaker_volume`, the sound server's cubic scale) is applied after it. So a
reply's gain is (satellite level)³ × (speaker level)³: the two multiply.
Everything else on the screen (the board's sounds, a video, the old test
tone) has only the second factor. With the satellite at 50% and the speaker
at 80%, a reply is 18 dB quieter than a board sound at the same 80%.

The speaker test is made honest by playing the way a reply plays: the
satellite says its level on the peripheral socket (`volume_status`),
`VoiceService.reply_level()` keeps it while the satellite runs, and
`speaker_test` passes it to `paplay --volume` (the same cubic scale, so N%
there is the gain N% is in mpv). The result carries `voice_volume`, the
report's `voice.volume` carries the level, and the admin says both: a line
under the speaker's volume while the satellite's level is below 100%, and
the test's result. Nothing sets the satellite's level from Homeframe: Home
Assistant's volume control and "set the volume" by voice keep working. With
the satellite off, or at 100%, the test is what it was.

**Wake word sensitivity.** The satellite's "sensitivity" is the probability a
wake word model must reach (`wake_word_1_sensitivity`,
`wake_word_2_sensitivity` in its preferences; lower wakes more easily), by
default each model's own `probability_cutoff` (okay_nabu 0.85, hey_jarvis
0.97, hey_mycroft 0.95, alexa 0.90). It reads them when it starts; there is
no flag and no socket command. `ScreenAv.wake_sensitivity` (`less`, `more`,
`most`, or unset for the model's own) is served as `voice.sensitivity`, and
`VoiceService._sensitivity` turns it into a threshold per wake word, a factor
on the model's own margin, 1 − (1 − cutoff) × factor with factors 0.5, 2 and
4 (okay_nabu: 0.925, 0.70, 0.40; hey_jarvis: 0.985, 0.94, 0.88), writes the
two values into the preferences file and ends the satellite, which systemd
starts again. Rules: once per choice (a note file `voice/sensitivity` says
what was written, for which words), so a value set in Home Assistant
afterwards holds until the admin chooses again; not before the satellite has
stored its `active_wake_words` (its first start replaces a stored sensitivity
with the model's own); unset writes null, and the satellite goes back to
each model's cutoff. The factors are a choice made at a desk, not measured in
a room.

## Not verified

The house camera has run only against the tests' fake server and fake capture
tool. Not yet tried: a real go2rtc accepting the publisher, any real camera,
any of the three encoders, `rtsps://`, the dot, and the unit's sandbox. Check,
on a mini PC and on a Pi 4, with go2rtc's stream page open: the stream appears
within about 10 s of turning it on; `ps` shows no address on any command
line; `top` agrees with the costs above; the dot is there and goes when the
setting goes off; **Take one picture** shows a picture and the stream is back
within about 10 s, the dot lit throughout; pulling the
network cable in away mode ends the stream within 3 minutes.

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
16. With an XVF3800 microphone: after a restart `journalctl -u
    hadash-audio-quirks` says `fixed`, and the microphone test says good with
    no "restarting" step. Unplug and replug it: the test still passes.
17. Update a screen from 0.7.2: within 15 minutes `/usr/lib/hadash-agent`
    has every file of the new version and `hadash-audio-quirks.path` runs;
    the satellite no longer stops on its download directory.
18. The speaker plays at 80% with no volume chosen (`pactl list sinks`), and
    at the chosen volume after a restart and after a replug.
19. With the reSpeaker Flex: `pactl list short sources` has `hf_voice_mic`,
    it is the default source, the Device page lists one microphone under the
    reSpeaker's name, the satellite records from it (`pactl list
    source-outputs`), and Home Assistant hears it at the level of other
    satellites. After the chip restarts itself and after `systemctl restart
    hadash-audio`, the same within a minute.

16. The board's **Volume** sheet: the speaker slider changes how loud a test
    sound and the assistant's answer are, at once; the microphone slider
    changes the level **Test the microphone** reports; the admin's page shows
    both after a reload; `pactl -f json list sinks` carries `volume` per
    channel with a `value` (what the sheet opens at when nothing is saved).
17. A USB speakerphone with its own hardware volume keys: whether the keys
    move the sink's volume (then the saved level and the device disagree
    until the next change).

Who's looking from the screen's own camera, with Frigate 0.16 or later and a
face in its library:

16. Who's looking → **This screen's camera** is offered only with a camera
    plugged in. Off: `v4l2-ctl` never runs (`journalctl`, the camera's light).
17. On: the camera gives a 160x120 YUYV frame through `--stream-to=-`; the
    admin says "watching"; an empty room sends no still for minutes (the
    movement threshold against a real camera's noise and exposure).
18. Walking up gets the hello within a few seconds; a stranger gets none, and
    stills stop while the person stays (the server's `wait`).
19. Frigate answers `/api/faces/recognize` with the account Homeframe uses.
20. **Take one picture** still works while the watch runs, and a browser page
    holding the camera makes the watch say "in use".
21. The agent's processor use with the watch on, on a Pi 4.
22. With the satellite's media player at 50% in Home Assistant: the Device
    page says so under the speaker's volume, **Play a test sound** says it
    played at 50%, and by ear the tone is about as loud as a reply (not as
    loud as a board sound); at 100% the line is gone.
23. **Wake word sensitivity** set to More sensitive with Okay Nabu: the
    satellite restarts once (`journalctl -u hadash-voice`),
    `voice/preferences.json` has `wake_word_1_sensitivity` 0.7, the device's
    Wake Word 1 Sensitivity in Home Assistant shows 0.7, and the wake word
    is heard from farther away; Standard brings 0.85 back. After a wake word
    change the value is written again once the satellite has started.
24. **Take one picture** while the house camera streams: a picture, the dot
    lit throughout, the stream live again within about 10 s, and Frigate
    recovers on its own.
25. The board's **Volume** sheet left open while the admin changes the
    speaker's volume: the slider moves within about 3 s.

## Open questions

- linux-voice-assistant keeps some choices (volume, wake words set from Home
  Assistant) in its preferences file; which side wins after a restart needs a
  look on a device. Its playback volume set from Home Assistant multiplies
  with the screen's speaker level: a quiet answer at a high level is that.
- The speaker test's tone peaks at about −6 dBFS and a spoken reply is
  usually louder than that: the test and a reply now go through the same two
  levels, but whether they sound equally loud to an ear is unmeasured.
- A wake word chosen in Home Assistant's own select (not in the admin)
  changes the satellite's slot under the admin's sensitivity, which was
  worked out for the admin's wake word.
- Mute is the satellite's. It does not mute the source itself; nothing else
  opens the microphone today, so the two are the same until the wall has a
  live intercom.
- GitHub's generated source archives have been byte-stable for years but are
  not promised to be; if the hash ever fails, mirror the archive in a release.
- The wall's live intercom is built (#242, docs/INTERCOM.md): off until the
  household turns it on per screen, the page's browser does the audio, and
  with a second setting the other end sees the wall's camera (the `intercom`
  holder above, claimed on the server's `camera_hold`). Unmeasured on a
  device: echo with a plain USB microphone, and how long the house camera's
  stream takes to give the camera to the browser.
- Echo cancellation: the satellite hears the board's own sound. PipeWire's
  echo-cancel module is the likely answer, untested.
