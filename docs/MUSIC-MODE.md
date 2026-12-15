# Music mode

Whole-house music, one queue, any set of rooms, controlled from any screen or
by voice. This file is the contract the
backend, the web screens (panels, tablets, phone) and the native TV app build
against. Keep it current when the contract changes.

## What it does

- **Rooms.** Every room that can play music is a chip: Kitchen, Office,
  Bedroom, Living Room, Garage in the example below. A room has a **speaker** (a Music
  Assistant player) and optionally a **TV** (a Homeframe TV). Adding a Sonos
  or a TV later adds a chip, no code change.
- **Audio goes where the sound is best.** A room with a Sonos plays on the
  Sonos; its TV (if any) only *shows* music mode and makes no sound. The
  a TV whose sound already goes to a Sonos soundbar is the same case. A room
  with only a TV plays through the TV's own speakers (Music Assistant's
  Chromecast player for that TV; Music Assistant hides TVs until enabled, and
  a TV on another subnet needs its IP in the Chromecast provider's manual
  discovery list).
- **Sync.** All Sonos rooms are one native Sonos group: sample-accurate.
  A TV-audio room plays the same queue alongside it and may be a fraction of
  a second off, acceptable for a separate room.
- **One shared queue.** Play, pause, skip, seek, shuffle, repeat or a new
  song from any screen changes it everywhere, and every screen in music mode
  shows the same thing within about a second.
- **Volume.** Per room, plus a global level that moves every room together
  keeping their balance.
- **Search and library.** Songs, albums, artists, playlists, radio, across
  Spotify, YouTube Music and the library (the existing `/api/music/search` and
  `/api/music/library`). Playlists: browse, play, create, add/remove tracks.
- **Fully featured now playing.** Album art, title, artist, album, a live
  progress bar with seek, up next / queue (reorder, remove, play from here),
  shuffle/repeat, rooms with their volumes. Lyrics if Music Assistant has
  them (LRCLIB), a stretch goal.
- **Adding a room with a TV turns that TV on** and opens music mode on it.
- **Leaving music mode resets everything:** playback stops, every room is
  ungrouped, each room's volume goes back to where it was before music mode
  (never above its normal level), and each TV goes back to what it was
  doing (off if it was off, home if it was on).
- **Voice.** "Start music mode", "play <x> everywhere / in the kitchen and
  office", "add the garage", "drop the bedroom", "turn it up everywhere",
  "end music mode". Wired in Home Assistant to the API below.

## Rooms registry

Built from what Homeframe already knows (TV configs' `music_player`,
`room_settings` speakers, `core/window_plan.py` speakers per room), stored in
the `music_mode` store collection so admin can override:

```json
{"rooms": [
  {"id": "kitchen",     "name": "Kitchen",     "player_id": "<ma player id>", "audio": "speaker", "tv": null,          "normal_volume": 35},
  {"id": "office",      "name": "Office",      "player_id": "<ma player id>", "audio": "speaker", "tv": "office",      "normal_volume": 35},
  {"id": "bedroom",     "name": "Bedroom",     "player_id": "<ma player id>", "audio": "speaker", "tv": "bedroom",     "normal_volume": 20},
  {"id": "living_room", "name": "Living Room", "player_id": "<ma player id>", "audio": "speaker", "tv": "living_room", "normal_volume": null},
  {"id": "garage",      "name": "Garage",      "player_id": "<ma player id>",           "audio": "tv",      "tv": "garage",      "normal_volume": 30}
]}
```

`audio: "speaker"` = a Sonos-class player that can join the Sonos group;
`"tv"` = plays through the TV, outside the native group. `normal_volume`
null = no cap (e.g. a soundbar whose level is the TV's level): such a room
joins at its own level, and leaving (or the end) gives it back exactly the
level it had before music mode, never `default_normal_volume` (which only
seeds discovered rooms). The player ids
above are placeholders; real ones come from Music Assistant.

## Settings (admin)

Everything specific to a house is a setting, edited in the admin under
**Rooms & people → Music** (no names, ids or addresses in code): the rooms
list (name, Music Assistant player, audio via speaker or TV, the TV, normal
volume or no cap, start volume, whether adding the room turns its TV on,
whether it is part of "everywhere"), the leader preference, the idle auto-end
time, and whether TVs in speaker rooms show music mode. The admin offers
pickers from what was discovered (Music Assistant players, TVs, rooms).
Changes apply live.

## Session state

One session for the house. `GET /api/music/mode` returns it; the same object
is pushed on every change.

```json
{
  "active": true,
  "rooms": [
    {"id": "kitchen", "name": "Kitchen", "in": true, "available": true,
     "audio": "speaker", "tv": null, "volume": 32, "muted": false, "playing": true}
  ],
  "volume": 30,
  "now_playing": {
    "state": "playing",
    "uri": "spotify://track/...", "title": "...", "artist": "...", "album": "...",
    "image": "/api/media/cover?w=1024&url=...",
    "duration": 215.0, "position": 42.3, "position_at": 1795716000.123
  },
  "queue": {"index": 3, "offset": 0, "total": 57,
            "items": [{"id": "...", "uri": "...", "title": "...", "artist": "...", "album": "...", "image": "...", "duration": 200}]},
  "shuffle": false, "repeat": "off",
  "consistency": {"ok": true, "drift": [], "source": "home_assistant", "checked_at": 1795715990.0},
  "started_at": 1795715000.0, "updated_at": 1795716000.2, "now": 1795716000.2
}
```

Clients draw the progress bar from `position + (server now - position_at)`
while `state == "playing"`; they never poll for position.

**Progress (one clock, smooth everywhere).** `now` is the server's clock when
the state was sent. A screen's offset is `now - (its clock at receipt)`, the
largest of the last 8 (the fastest trip), so a screen whose clock is off
(a set-top box can run seconds behind) still draws the music's position.
The server publishes one timeline per track: a re-read of the speakers that
lands within 1.5 s of it keeps the same `position`/`position_at`, so a push
for a volume change does not move anyone's bar. Screens keep their own
timeline by the same rule (another track, play/pause, or more than 1.5 s off:
take it; anything else: ignore it) and draw it continuously: on the web one
compositor animation of `transform: scaleX` per timeline
(`core/progress.js`; music mode, the dock and the speaker sheet, the last two
on the session's clock when they show the session's track); on the TV one
frame clock drawing a scaled layer (no recomposition, no layout per frame).
`tools/uiqa` `*-music-progress.json` measures it on a real panel or TV.

**Consistency.** `consistency.drift` lists each room whose speaker is not
where the session says: `missing` (in the session, not in the group),
`extra` (in the group, not in the session), `foreign` (in the group and no
music room). `source` is whose reading that is: `home_assistant` (the Sonos
integration's `group_members` for the leader, the speakers' own word) or
`music_assistant`. `rooms[].playing` for a speaker room is "the session plays
and this speaker is in the group", never just the speaker's own state.

As built (backend):

- `rooms[].tv` is the Homeframe TV id (a TV finds its own room by
  `rooms[].tv == <its tv id>`). `rooms[].playing` is `in` and that room's
  Music Assistant player reporting `playing` (a group member reports the
  group's state; a TV-audio room its own Cast player's).
- `all_muted` is true when every room in the session is muted (false with no
  rooms in it); `rooms[].muted` is each speaker's own mute.
- A room added to a session already on starts at its `start_volume` (capped
  at `normal_volume`), else at its current level but never above
  `normal_volume` (no cap: its current level). Adding a room never pauses,
  stops or restarts what the others play.
- `volume` (global) is the loudest room in the session. Setting it scales
  every room by the same factor, and the rooms' balance is remembered through
  0, so pulling the global slider to 0 and back restores the mix.
- `queue.items` is a **window** of the queue, not all of it: up to 200 items
  starting 20 before the current track. `queue.index` is the current track's
  position **within `items`** (null when outside the window), `queue.offset`
  where the window starts in the whole queue, `queue.total` the queue's
  length. `/queue {action: move, to}` takes `to` as a position within
  `items` too.
- `image` (now playing and queue items) is `/api/media/cover?w=N&url=...`
  (1024 for now playing, 128 for the queue). The cover shrinker only fetches
  public addresses, so an image only Music Assistant itself can serve is
  `null`.
- `now_playing` is null when nothing is loaded; `state` is
  `playing|paused|idle`.

## API (all under `/api/music/mode`)

Auth for the session routes: a signed-in person or a panel (as for
`/api/music`, CSRF pair on POSTs), **or** a TV by its `x-device-token` header
(no CSRF), **or** Home Assistant by the integration's API token
(`Authorization: Bearer`, for the voice automations). The same session
routes are also on the TVs' own listener (the port the TV app already talks
to), by device token. `/api/media/cover` accepts a TV's `x-device-token` on
both listeners too.

| Method | Path | Body | Does |
|---|---|---|---|
| GET | `` | – | the session state above |
| POST | `/start` | `{rooms: [ids] \| "all", uri?, enqueue?}` | snapshot volumes and TV states, wake TVs, group, play `uri` (or resume) |
| POST | `/rooms` | `{add?: [ids], remove?: [ids]}` | join/leave without stopping; a removed room stops, gets its volume back, its TV restored |
| POST | `/transport` | `{action: play\|pause\|toggle\|next\|previous\|seek, position?}` | |
| POST | `/mode` | `{shuffle?: bool, repeat?: off\|one\|all}` | |
| POST | `/volume` | `{level: 0-100, room?: id}` | room, or global (scales all rooms together) |
| POST | `/mute` | `{muted: bool, room?: id}` | that room; no `room` = every room ("Mute all", only from a control that says so) |
| POST | `/play` | `{uri, enqueue: play\|next\|add\|replace}` | into the session queue |
| POST | `/queue` | `{action: play_index\|move\|remove\|clear, item_id?, to?}` | |
| POST | `/follow` | `{on: bool, person?: id}` | "Follow me" on or off for this session (below) |
| POST | `/follow/resume` | – | play again after following paused for someone who left |
| POST | `/end` | – | stop, ungroup, restore volumes and TVs, clear |

**Command log.** Every session command (start, rooms, transport, mode,
volume, mute / mute_all, play, queue, end) is logged at info as
`music_mode_command` with its action, a summary of its arguments, who sent it
(`who: {kind: tv|panel|user|token, id, name}`) and the error code when it was
refused; music mode's own actions (`stream_restart`) are logged with
`who: {kind: music_mode}`. The last 200 are kept in memory:
`GET /api/music/mode/log` (admin) answers `{entries: [...]}`, newest first.

Admin only (see Settings): `GET /log`, `GET /settings`, `PUT /settings`,
`GET /discovered`.

Notes: `/start` while a session is on adds the rooms (and plays `uri` if
given) instead of failing. `enqueue` also accepts `replace_next`. `/start`
with no `uri` resumes the leader's queue. Removing the last room ends the
session. Every session route answers with the session state.

### Follow me

Off until the household turns on the `music_follow` feature, and then per
session (music/follow.py; for the household: docs/help/music-follow.md). The
session state carries `follow`: `null` while the feature is off, else

```json
{"available": true, "people": [{"id": "person_alex", "name": "Alex", "signal": true}],
 "on": true, "person": {"id": "person_alex", "name": "Alex"}, "by": "Kitchen screen",
 "status": "following", "room": "kitchen", "note": null, "paused": false, "back": false,
 "pinned": ["office"], "moves": [{"at": 1795715990, "who": "Alex", "from": "Kitchen", "to": "Office"}]}
```

`people` is who "Where is everyone" places; `signal` is whether a watch or
phone says which room (only they can be followed). `status` is `off`,
`following`, `waiting` (away or no reading, inside the grace) or `paused`.
`note.code` says why the music stayed (`no_speaker`, `excluded`, `asleep`,
`busy`, `not_allowed`, `night`, with `room` and `kept`), that the person is
`away` or `lost`, that it paused (`paused_away`, `paused_lost`) or that the
followed room was let go while others play on (`left`). `moves` is the
session's, newest last, and is gone when it ends.

`POST /follow {on: true}` with no `person` follows the sender's own person, or
the only person who can be followed. Codes: `follow_off` (409, the feature is
off), `no_signal` (409), `person_needed`, `unknown_person`, `not_paused`
(409). A room added through `/rooms` or `/start` while following is pinned
(never dropped by following); following's own changes never wake a TV.
Settings: `follow` in the settings below (`FollowSettings`,
music/mode_settings.py).

Following looks when "Where is everyone" moves the person (it listens for
that), when a wait it is counting ends, and every 2 s regardless. A room
whose presence sensor sees the person (`Placement.sensed`, where/model.py)
waits `SENSED_DWELL` (3 s) instead of the dwell; "Where is everyone" has
already waited its own `presence_dwell_seconds` (8 s) on that sensor seeing
somebody arrive. The way back into the room just left keeps `flap_seconds`.

The TV app (tv-app MusicModeUi.kt `FollowPanel`) reads the same `follow`
block: a Follow button on the stage's bottom row (only where `follow` is not
null and the TV's music access is full) opens a panel with Follow <name>,
Stop following, Resume, the notes and the last three moves, in the TV's
language (strings.xml `music_follow_*`), and posts the same `/follow` and
`/follow/resume`. When a push says following brought the music into this
TV's room (`MusicModeLogic.followArrival`: following's room became this TV's
room, which was not in the session before, same person, not paused), the TV
shows a 6 s music chip, "Music followed <name> here" and the song (`MusicMode`
`followedHere`; not over a film playing in another app, nothing woken or
opened), and the home screen's music mode chip ("Music mode · following <name>")
and music card say so, as the walls' dock chip does. A test build (`HF_MUSIC_FAKE=1`) walks the followed
person into the TV's room with `--ez music_fake_walk_in true`. The dwell
counts from when the person's watch or phone first said the room, so the time
"Where is everyone" took to be sure is not waited twice. While it is on, who
is followed and which rooms are theirs are kept in the `music_mode`
collection, record `follow` (music/follow_keep.py), and removed when following
or the session ends. A server restart mid-session picks following up again
with the session, unless the record is older than 10 minutes, belongs to
another session, the queue is not playing, the feature is off, or the person
has no room signal any more: then it is dropped. Picking up never sends a
play.

Playlists (outside the session): `GET /api/music/playlists`,
`GET /api/music/playlists/{id}/tracks`, `POST /api/music/playlists {name}`,
`POST /api/music/playlists/{id}/tracks {uris}`,
`DELETE /api/music/playlists/{id}/tracks {positions}`.

Playlist ids are Music Assistant library ids. `GET /api/music/playlists`
answers `{playlists: [{id, uri, name, image, editable, ...}]}`;
`GET .../{id}/tracks` answers `{tracks: [{uri, name, artist, album, image,
position}]}` (`position` is what `DELETE ... {positions}` names);
`POST /api/music/playlists` answers `{playlist: {...}}`; the edits `{ok: true}`.

Errors: `{error, code}` with 4xx (FastAPI nests it under `detail`:
`{"detail": {"error": "...", "code": "not_active"}}`); a room that is
unavailable is reported in `rooms[].available`, never fails the whole call.
Codes: `not_active` (409), `unavailable` (409, none of the chosen rooms can
play), `unknown_room`, `not_in_session`, `unknown_item`, `no_rooms`,
`bad_request` (422), and the Music Assistant codes of `/api/music`
(`not_configured` 503, `not_connected` 502, `timeout` 504, `rejected` 502).

## Settings shape (GET/PUT /api/music/mode/settings)

`GET /api/music/mode/settings` returns `{settings, rooms, discovered}`: the
stored settings, the rooms the session actually uses, and whether those are
the discovered defaults (`settings.rooms == null`). `PUT` takes the settings
object below, validated, and applies live (no restart). Stored in the
`music_mode` store collection, record `settings`.

```json
{
  "rooms": [
    {"id": "kitchen", "name": "Kitchen", "player_id": "<ma player id>",
     "audio": "speaker", "tv": null,
     "normal_volume": 35, "start_volume": "keep",
     "wake_tv": true, "everywhere": true}
  ],
  "leader_order": ["office", "kitchen"],
  "idle_minutes": 30,
  "tv_in_speaker_rooms": true,
  "pushes_per_second": 4,
  "tv_drift_seconds": 3,
  "default_normal_volume": 40
}
```

- `rooms`: null = use the discovered rooms. Room `id` matches
  `^[a-z0-9_-]{1,64}$` and is unique; a player belongs to one room. `audio`
  `speaker|tv`; `tv` a Homeframe TV id or null; `normal_volume` 0-100 or null
  (no cap); `start_volume` 0-100 or `"keep"`; `wake_tv`: adding the room
  turns its TV on; `everywhere`: part of `rooms: "all"`.
- `leader_order`: room ids, preferred leader first (others follow in
  registry order). `idle_minutes` 0-1440, 0 = never. `tv_in_speaker_rooms`:
  whether a TV in a speaker room shows music mode (opened and closed with its
  room). `pushes_per_second` 0.5-10. `tv_drift_seconds` 0.5-30: a TV-audio
  room further than this from the leader is seeked back (at most every 15 s).
  `default_normal_volume`: what discovered rooms get.

`GET /api/music/mode/discovered` returns `{players, tvs, house_rooms, rooms}`:
Music Assistant's players (`{id, name, provider, type, available,
can_group_with, volume}`), the TVs (`{id, name, room, online}`), the house's
rooms (`{id, name}`), and the registry they would make (the `settings.rooms`
shape). Defaults: one room per house room with a Music Assistant speaker in
it (by Home Assistant area; the HA entity's `unique_id` is the MA player id)
or a TV whose `music_player` is one. A player that can group
(`can_group_with` non-empty) is `speaker`, one that cannot is `tv`; MA group
players are skipped.

## Push

- **Panels/tablets/phone** (panel websocket): message `{"type": "music_mode", "state": <session>}` on every change, and the current state on connect.
- **TVs** (TV websocket / directives): directive `{"type": "music_mode", "state": <session>}` on every change; `{"type": "music_mode_open"}` when its room is added (the TV wakes and shows music mode), `{"type": "music_mode_close", "restore": "off" \| "home"}` when its room leaves or the session ends.
- The backend subscribes to Music Assistant's player and queue events (the client currently drops them) and coalesces changes to at most ~4 pushes a second.

As built: panels get `{"type": "music_mode", "state": <session>}` through
the directive bus (every connected panel, tablet and phone socket), and the
current state on connect while a session is on (no frame on connect when it
is off: a screen assumes off, or GETs `/api/music/mode`). The last push of a
session is `active: false` (on `/end`, idle end, or the last room leaving). Every connected TV gets the
same message on every change, and on connect while a session is on (plus
`music_mode_open` when its room is in it). `music_mode_open` is
`{"type": "music_mode_open"}`; `music_mode_close` is
`{"type": "music_mode_close", "restore": "off" | "home"}`: `home` when the
server puts the TV back to sleep itself (it was off and music mode woke it;
the TV app's own TV-off on top of that pressed a toggle-power remote a second
time and turned the TV back on), `off` only when the
TV was off before and the server did not wake it. TV messages also carry the hub's `sent`
timestamp. A push goes out only when something drawn changed: the position
advancing on schedule is not a change; a jump of more than 1.5 s (a seek) is.
The server's restore is authoritative: a TV that was off and that music mode
turned on is turned off by the server alone.
Music Assistant subscribes every authenticated socket to its events itself;
after a reconnect the backend re-reads the players and the leader's queue.

## Grouping (as built)

- **Speaker rooms** are one native group: `players/cmd/group_many` under a
  leader chosen by `leader_order`. The queue is the leader's
  (`queue_id` = leader player id); every transport, mode, play and queue
  command goes to it.
- **A member that leaves** goes through Home Assistant's Sonos
  `media_player.unjoin` first (the speaker's own command; it leaves the
  speaker stopped), then Music Assistant's `players/cmd/ungroup` only if it
  still holds the speaker in a group. A speaker Music Assistant holds in a
  group is never sent a stop: Music Assistant "redirects the command" to the
  group's leader, which stops the whole house when one room leaves. A stop goes only to a speaker that is on its own and still
  playing.
- **A leader that leaves** is removed from its own group with
  `players/cmd/set_members {target_player: leader, player_ids_to_remove:
  [leader]}`, which Music Assistant answers by handing the group and the
  playing session to a remaining member (`group_commands.py`: it
  `transfer_queue`s to a member it elects, regroups the members it holds,
  and resumes). The new leader is then **read back**: the remaining speaker
  whose queue holds the session. Never a second transfer from the old leader:
  by then its queue is empty, and a second transfer wiped the queue the
  handover had just moved ("Nothing playing yet" while the speakers played).
  Only if no remaining speaker holds it (the handover was refused) is the
  queue transferred. Every remaining room is then grouped with the new leader
  at once (Music Assistant first, natively for what it will not group: a
  soundbar it holds through another provider stays behind with the old
  leader otherwise).
- **The end** stops the leader's queue and each TV room's, takes every
  speaker out (Home Assistant's `unjoin` for each one the speakers say is in
  the leader's group or that was joined natively; then Music Assistant's
  `ungroup` one speaker at a time, also for a speaker it sees as synced to a
  session speaker, such as the second half of a stereo pair; `ungroup_many`
  failed whole when one speaker refused) and stops whatever still plays on
  its own.
- **TV-audio rooms follow.** The backend plays the leader's current track on
  the TV's Cast player (`player_queues/play_media`, option `replace`), seeks
  it to the leader's position, mirrors pause and stop, replays on a track
  change, plays it again when it dropped out (idle on the leader's track, it would
  otherwise stay idle for the rest of a session; checked on its
  events and every 15 s, at most every 15 s), and seeks it back when it
  drifts past `tv_drift_seconds` (the follower's *queue* position: a Cast
  player in Music Assistant's flow mode reports ~0 as its own, which re-seeked
  it every 15 s).
- **Play after a pause.** Music Assistant's Sonos S1 player drops its stream
  at a pause ("Player <room> disconnected prematurely") and, on
  `player_queues/play` (an unpause), opens the next item's: reproduced
  with Music Assistant's own commands alone (paused at 20 s of
  item 0; play; item 0 at 0 s with `index_in_buffer` 1, then item 1). Its
  `player_queues/play` unpauses the player (`output_protocol.play()`) unless
  it decides the paused stream is lost (`has_lost_paused_stream`); its
  `player_queues/resume` starts the current item again at the paused
  position (`play_index` + `seek_position`), which plays on correctly. So a
  play (or toggle) on a paused session is `player_queues/play_index {index:
  <current item id>, seek_position: <paused position>}`, and 2 s later the
  queue is read: one item further on and nobody asked (next, play_index, a
  new uri) means the paused item is played again at its position (logged
  `music_mode_resume_skipped`, `resume_back` in the command log). A session
  of TV-audio rooms only leads from the first of them; a speaker joining
  takes the queue over (`player_queues/transfer`) and that TV becomes a
  follower.
- **Why not a universal group.** Music Assistant 2.11's universal group
  ("speakers of different protocols ... but not in sync", its manifest)
  sends every member its own stream (`universal_group/player.py`
  `play_media`), detaches members synced to another player
  (`_capture_members`), and accepts only non-group players as members. And
  once the Sonos leader is held by an active universal group, a `group_many`
  on it is redirected to the universal group (`grouping_plan.py`
  `set_members_group`), so a Sonos room added mid-play would join as one
  more unsynced stream: the Sonos rooms would stop being one sample-synced
  group. A sync group cannot hold a Cast player (one sync protocol per
  group). The follower keeps the native group and one queue, at the cost of
  the TV room being up to a few seconds off and its own MA queue holding
  only the current track.
- Music Assistant's `play_media` takes `start_position` only for audiobooks
  and episodes, so a follower is started, then seeked.
- **Speakers Music Assistant will not group** (it holds them through two Sonos
  providers, e.g. a soundbar through "sonos" and the rest through "sonos_s1")
  are joined natively through Home Assistant's Sonos integration
  (`media_player.join` on the leader's own entity). Music Assistant re-forming
  the group later drops such a member, so every grouping checks all the
  session's speakers, not only the new one. Native joins are saved with the
  session and undone at the end, after a restart too.
- **The reconciler.** The session's rooms are the truth. After every grouping
  change (3 s later, to let the speakers settle), on Music Assistant player
  events and Home Assistant Sonos state changes, after a restart, and every
  30 s while a session is on, the group is read and repaired: a missing room
  joined (Music Assistant, then natively), an extra room ungrouped and
  unjoined. A repair that does not take is retried after 10, 30, 60, 120, then
  every 300 s, and stays in `consistency.drift` (with `failed`, `retry_at`)
  meanwhile. Logged: `music_mode_drift`, `music_mode_repaired`,
  `music_mode_group_failed`. It never runs during a start, room change or end.
- **A soundbar its set takes back.** Waking a room's TV makes a Sonos soundbar
  that carries the set's sound (its Home Assistant entity offers a "TV"
  source) switch to the TV input a few seconds later (Sonos TV autoplay): a room alone
  goes silent for good, and as a member it leaves the group for ~8 s each time. For 25 s after such a wake the soundbar's source
  is watched; on "TV" the music is given back at once (the leader's item again
  at its position; a member joined again), logged `music_mode_soundbar_back`
  and `soundbar_back` in the command log.
- **A stream that went silent.** Once every layer said playing and
  nothing was heard until a pause/play. Music Assistant's "Player X
  disconnected prematurely from stream" (`streams/controller.py`) is a log
  line only: no event, no state, and the queue item's `stream_error` is not
  serialized, so no client can see it. (That night it was logged in the
  same second Home Assistant saw the Sonos go `paused`, i.e. it was the
  speaker dropping the connection at the manual pause, not the cause of the
  silence.) What is watched instead, while the session plays: `past_end`
  (the queue's position more than 8 s past the track's duration),
  `not_buffered` (`index_in_buffer`, the item whose stream the player last
  opened, behind `current_index` for 10 s), `other_item` (the leader player's
  `current_media.queue_item_id` is not the queue's current item for 10 s),
  and `frozen` (Music Assistant's Sonos providers poll the speaker every 5 s
  and re-publish its position only when it is more than 1.5 s off; the same
  position published twice, 3 s or more apart, is a speaker that stopped).
  A fifth, `leader_paused`: for a minute after a grouping change (a room added
  or removed, a handover, a TV room's stream started), the session meant to
  play (its own last transport command was not a pause) and the leader is
  paused anyway, for 5 s. A Sonos group has been seen to go to
  PAUSED_PLAYBACK by itself (no Home Assistant context, no command from
  Homeframe to the leader, "disconnected prematurely" in Music Assistant's
  log) when a TV room's Cast stream started, when a room left and
  at the handover, its members still saying PLAYING: ~45 s of silence until
  a manual play. Outside that minute a pause is somebody's (the Sonos app,
  Home Assistant) and is left alone.
  A suspect is read again 3 s later; still there, the leader's current item
  is started again at its position (`player_queues/play_index` with
  `seek_position`, a new stream; a track already past its end goes on to the
  next), logged `music_mode_stream_stalled` and
  `music_mode_stream_restarted` (and in the command log), at most once a
  minute and twice per track. These are heuristics: what that incident
  left behind (Home Assistant's history, Music Assistant's log) does not
  record the speaker's polled position, so which of them it would have
  tripped is not known; `frozen` is the likeliest.

## Surfaces

- **Only TVs are ever opened automatically** (the `music_mode_open` directive,
  when their room is added). Panels, tablets and phones are never forced into
  music mode: it is opt-in there, and the `music_mode` push only updates state.
- **Each screen gets the most it can handle.** Tiers follow the surface's
  capabilities, not its name: full (tablets, large panels), compact
  (small or low-power panels: no blurred backdrop, fewer animations, queue and
  search behind a tap), minimal (now playing, play/pause/skip, volume) where the
  hardware can't do more, phone (a phone in a hand, at any tier: an app's
  player, below), and a static now-playing on e-ink.
- **Phone:** three bands, and only the middle one scrolls. The head: close
  (a chevron), the rooms as one chip ("Office + Bedroom", "Kitchen + 3 more")
  that opens the rooms, and ⋯ (Rooms and volume, Clear up next, End music
  mode…, which still asks). The middle: now playing, fitted to the glass with
  nothing to scroll (the art takes what is left, at most 45 % of the height),
  title and artist with lyrics beside them, the bar, the transport and the
  whole home's volume; or the open pane. The tab bar: Playing, Up next, Rooms,
  Search, Playlists, equal segments over the home bar's inset. Rooms: every
  room with its switch, and for each one playing its mute and level, under
  the whole home's level. Up next: full-width rows (art, two lines of title,
  artist), the grip to reorder by touch, and one ⋯ per row with Play now,
  Play next, Move up, Move down and Remove. The page under it is pinned while
  it is up (no scroll leaks into the board behind).
- **Now Playing on walls and tablets (#128):** while music plays in a
  screen's room, or on the tablet itself, a card stands just above the tiles:
  the cover, the track and the artist, where it plays, a progress line,
  previous, play/pause, next and the room's volume. It leaves when nothing
  plays, and it never moves the tiles. A tap on the track opens the room's
  music (rooms, Find music, music mode).
  - **Which player a screen follows:** the tablet itself while it plays (a
    tablet set up as a speaker, [TABLET-APP.md](TABLET-APP.md)); else the
    room's speaker (the board's speaker tile, or the media players Home
    Assistant has in the screen's room) while it plays, or the leader of a
    group it is in. Music in another room is that room's: a wall is not the
    house's remote. A TV's sound is not music.
  - **Paused:** the card stays for ten minutes with Play to press, then lets
    go. At night it leaves as soon as the music pauses, and it is as dim as
    the rest of the glass; a resting screen shows no card.
  - **At rest (#202):** a resting screen shows one quiet line instead of the
    card, the track and who by, for as long as music plays in its room: at
    the foot of the glass on a wall or tablet that rests as itself, under the
    clock on the photo face, and on the ambient face as before. Words only,
    nothing to press. Nothing when nothing plays or the music is paused, and
    nothing at night on a screen that rests as itself. On a wall the line is
    left out where it would stand over the clock or the day's lines.
  - **Up next:** a button on the card lists the queue's next three songs
    (Escape or the button closes it). While the room plays music mode's
    session, the list is the session's. Outside a session (#202), a Music
    Assistant speaker's own queue is read from Music Assistant
    (`GET /api/music/up-next?entity=`, `music/upnext.py`): a screen asks when
    the track changes and when somebody opens a list older than 20 seconds,
    never on a timer and never while it rests; the server keeps one answer
    per queue for 20 seconds, shares one read between the screens that ask
    together, and drops the answer when Music Assistant says the queue
    changed. Home Assistant is not asked. A speaker that is not Music
    Assistant's has no queue Homeframe can read, and shows no button.
  - **A switch per screen (#202):** a screen's page in the admin has "Show
    Now Playing on this screen", on by default. Off, that screen shows no
    card, no line at rest and no new-track chip; the music is untouched, and
    the screen hears the change at once. A phone's mini player and a tablet's
    media mode are not part of it.
  - **Permissions:** a screen with less than full control of the music
    ([PERMISSIONS.md](PERMISSIONS.md), queue only or no music) sees what plays
    and what is next, with no transport and no volume, as a TV does.
  - **Home Assistant away:** a speaker's card grays and says "Home Assistant
    isn't answering"; pressing a control says the same and sends nothing.
    Music mode's own session stays live (it talks to Music Assistant itself).
  - **Without Music Assistant:** there is no session and no queue; the card
    still shows a Home Assistant speaker playing in the room. A house with no
    speakers shows nothing and asks the server for nothing.
  - A phone has its mini player instead (below); a board in media mode is its
    own now playing.
- **Web (panels, tablets via the tablet WebView, phone):** a full-screen music
  mode reachable from the existing music widget, the now-playing dock and
  window menu. Big art, controls, progress, room chips with per-room sliders
  and a global slider, queue, search, playlists (create, add to). "End music
  mode" behind a confirm. A room's mute button mutes that room; the button by
  the global slider is "Mute all rooms", and while every room is muted the
  player says "Every room is muted · Unmute all" (one tap).
- **TV app (native Compose):** a music mode screen opened by the directive or
  from the existing Music screen: blurred-art background, art, title/artist,
  live progress, up next, and every control on screen. Remote (the D-pad
  only ever moves the highlight; `MusicModeLogic.stageRows` / `moveFocus`):
  - Stage, top row: previous, play/pause (focus starts here), next,
    shuffle, repeat, volume. Bottom row: Join / Leave this TV's room (when
    the TV has one), Rooms & volume, Queue, Search, End music mode (a
    confirm that starts on "Keep playing"). Up/Down switch rows to the control
    nearest across (by its laid-out center), and the opposite key goes back to
    where the last Up or Down came from; nothing wraps or leaks out.
  - A volume control changes only after OK: then Left/Right step it, OK or
    Back finish, Up/Down move on (`MusicModeLogic.volumeKey`).
  - Rooms & volume, Queue and Search open a panel on the right; Back closes
    it, focus back on its button. Rooms: every room (this TV's first) with
    OK to add/remove, its volume and mute, plus "Every room" (global) and
    "Mute all". Queue: current marked, OK on a song for Play now / Play next /
    Move up / Move down / Remove; Clear the queue (confirm). Search: the box
    is a button (OK opens the keyboard; Up/Down leave it; Back closes the
    keyboard and the typing together, on the box, and Back again the panel), OK on a
    result for Play now / Play next / Add to the queue.
  - Back on the stage leaves the screen (music keeps playing); Menu opens
    Rooms (a shortcut only). Media keys play/pause/skip on any screen while
    this TV's room is in the session (and always on this screen); the
    volume keys set the session's level only while this TV's room is in
    it, otherwise they are the TV's own. The MUTE key mutes or unmutes
    **this TV's room only** (`MusicModeLogic.muteKey`), never the house.
  - Burn-in: nothing ever moves or drifts. After 3 minutes without a key the
    screen cross-fades into an ambient view (dark, dimmed: large art, title,
    artist, a thin progress line, "3 of 24" in the queue); every 4 minutes and
    on each new track its composition is replaced by one on the other side,
    by a slow cross-fade. Any key brings the full screen back with the
    highlight where it was (that key does nothing else; media and volume keys
    still act). Only the progress line ticks; times and volumes use tabular
    digits in fixed boxes.
  - The Music screen's tabs: Now playing, Playlists, Music mode (or Start
    music mode: here / everywhere), Search last. OK on a playlist or result
    opens the same menu holding OK does.
  - A test build (`HF_MUSIC_FAKE=1`) can show a pretend session kept on the
    TV alone: `adb shell am start -a android.intent.action.MAIN -c
    android.intent.category.HOME -n app.homeframe.tv/.HomeActivity --ez
    music_fake true` (false to leave it).
- **A TV room's audio (Cast):** Music Assistant casts to the TV box; the Cast
  receiver comes to the front at each track and Homeframe takes the screen
  back (`MusicMode.onForeground`, every 1.5 s, the cast keeps playing). The
  app in front is read from usage events, queried up to a year ahead: a box
  whose clock was once wrong keeps its current usage interval stamped in the
  future, Android leaves that interval out of any query ending before it
  starts, and the box sees no app in front at all (the receiver would stay
  over music mode for minutes). Where
  usage events still say nothing, Homeframe in front is "Home resumed" and the
  receiver in front is "Home not resumed and the receiver has a media session"
  (`MusicModeLogic.foregroundGuess`).
- **Web, the end.** A screen showing music mode that sees the session end
  (the push, or the read after a reconnect) says "Music mode ended" on the
  start view; patches drawn over the session are dropped, and an "ended" push
  is taken whatever its stamp.

## Voice search (UC-31, VOX-1..9)

A mic button in music search (the music face's Find music, music mode's
Search, the TV's Music screen and music mode Search panel). Nothing listens
until it is pressed.

- **Who listens.** A wall panel, a tablet and a TV: the voice satellite in the
  screen's own room (the `assist_satellite` Home Assistant puts in that area; a
  dedicated speaker before a tablet app's own satellite). No satellite there,
  no button. A phone or a browser signed in as a person: the browser's own
  speech recognition when it has one (the person holds the microphone; nothing
  in the house listens; Chrome and Safari send the audio to their vendor's
  recognizer). Without one, a room's satellite, the room picked once from the
  rooms that have one and remembered on that device.
- **API** (backend api/voice.py, voice/listen.py): `GET /api/voice?room=`
  (`available`, `who`, and for a person the `rooms`); `POST /api/voice/listen
  {room?, surface?}` → `{text, room}` or `{detail: {error, code}}` with
  `no_room`, `no_satellite` (404), `busy` (409: another press, or the
  satellite in a timer/announcement), `nothing_heard` (422), `cancelled`,
  `not_connected`, `stt_unavailable` (503), `failed`; `POST /api/voice/cancel`. A panel's and a TV's
  room is their own (a TV by `x-device-token`, also on the TVs' listener); a
  person names one.
- **How.** `assist_satellite.ask_question` with no `answers` and no spoken
  question: `question_media_id` is a 0.3 s ding this server makes and serves
  (`GET /api/voice/chime.wav`, no sign-in: Home Assistant fetches it for the
  speaker; at the LAN address in `allowed_hosts`, else Home Assistant's own
  preannounce sound), `preannounce` off, so the room hears one ding. With no
  answers it runs the pipeline to speech-to-text only (no intent: "play …" is
  not acted on) and returns `{id: null, sentence}`, the raw words. The screen
  shows "listening" on the press.
- **The ding's timing.** The satellite opens its microphone only when the
  sound has finished. Home Assistant's preannounce file is 2.1 s (a 0.5 s ding,
  then a quiet tail), so a Voice PE went `listening` 2.3 s after the press and
  words said right after the ding were lost; with the 0.3 s ding it is 0.5 s. The ding itself sounds about 0.1-0.2 s after the press
  (the satellite goes `responding` within 10 ms; Home Assistant transcodes and
  the speaker fetches the sound).
- **Ending a listen.** Home Assistant has no stop-listening call, and the
  house's speech-to-text does its own end-of-speech detection, so Home
  Assistant's 15 s VAD timeout does not apply (the first live listen ran 160 s
  with talk in earshot). So the speech-to-text ends it: just before
  `ask_question`, a one-line Wyoming event `{"type": "search-listen", "data":
  {"seconds": 15}}` goes to the STT named by `HOMEFRAME_VOICE_SEARCH_STT`
  (`host:port`), and every listen it starts in that window is a search listen:
  it ends at the first 0.8 s pause, at 4 s with nobody speaking at the
  microphone ("nothing heard", without asking Whisper what the room said), or
  at 8 s, and the STT keeps nothing of it (no recording, no voice-ID sample, no
  transcript in its log). After the words come back the window is closed
  (`{"off": true}`). An STT that is configured but can't be told means no
  listen (`stt_unavailable`, 503): untold, it would keep the search like a
  command. The house's STT is voice-brain (its README, "Bounded listening").
- **Watchdog.** A listen still running 20 s after the press is stopped by
  reloading the satellite's integration entry (`homeassistant.reload_config_entry`,
  a ~1.5 s `unavailable`), with a warning (`voice_listen_overran`). With the
  STT bounding the listen it does not fire (three live listens: 4-8 s of audio,
  the satellite never unavailable).
- **Cancel.** The screen is answered at once and the words, if any, dropped;
  the bounded listen ends by itself within seconds. The search window is left
  to expire rather than closed (that listen may not have started yet).
- **TV remote.** OK on the 🎤 next to the box; the remote's Search key
  (`KEYCODE_SEARCH`, where a remote sends it to the app) does the same while a
  music search is open. The Assistant / voice keys (`KEYCODE_ASSIST`,
  `KEYCODE_VOICE_ASSIST`) are never taken: they stay Google's. Back or OK
  again stops it.
- **Known limits.** Speech that runs on past 8 s is cut. Home Assistant keeps
  its usual in-memory pipeline debug of the run (the words), as for any voice
  command. In the live test the audio reached the STT 2-3 s after Home
  Assistant's `stt-start`, and Whisper took 1.8-3.4 s on room audio (0.5 s on
  the clean canary), so a search answers about 6-11 s after the press; that
  lag is upstream of Homeframe.

## Safety

- Music mode never unlocks, opens or disarms anything; it only touches
  media players, TVs and their volumes.
- An idle session (paused or stopped 30 minutes, nobody touching it) ends
  itself with the full reset.
- Restored volumes are clamped to each room's `normal_volume` so a reset can
  never leave a speaker loud.
- A TV music mode woke is put back to sleep the way its own "TV off" button
  does it (tv/actions.py: the house's `tv_action` hook where there is one,
  else the box's KEYCODE_SLEEP), by the server alone: the watch target's
  remote is the power-on path, and on some boxes (a SHIELD) its turn_off
  sleeps the box and leaves the set on.
- The only Home Assistant services music mode can call are `remote.turn_on`
  and `remote.turn_off` on a `remote.*` entity, for TV power through the
  room's Harmony activity (the watch target configured for that TV), and
  `media_player.join` / `media_player.unjoin` on a music room's own Sonos
  entity (grouping). Without
  one, the box is woken or slept over ADB (KEYCODE_WAKEUP / KEYCODE_SLEEP).
- The session (rooms, leader, the volumes and TV states from before) is saved
  in the `music_mode` collection, record `session`, so a server restart
  mid-session still resets the house when it ends (picked up again when the
  first screen reconnects).
