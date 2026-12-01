# Music mode: review and test plan

The bar is "rock solid on every TV, tablet, phone and wall screen". This is the
checklist every change to music must pass on real devices, not just in tests.
Each item is a pass/fail with a screenshot (or a note of what was pressed and
what happened).

## 0. Ground rules (input)

**TV remote (D-pad + OK + Back + Menu + media and volume keys):**

1. The D-pad and OK **only ever navigate and select**. Up/Down/Left/Right never
   change volume, skip, seek or toggle anything by themselves.
2. Volume: the remote's **volume keys** (to the session while this TV's room
   is in one; otherwise the TV/speaker as before). An on-screen volume control
   changes only after OK puts it in an explicit "adjusting" state, with
   Left/Right, and OK/Back leaves that state.
3. Play/pause/next/previous: the **media keys**, or focused on-screen buttons.
4. **Back** always goes one level up and is never a dead end; from the top
   level of music mode it leaves the screen (music keeps playing).
5. **Focus is always visible** (a clear highlight on exactly one element) and
   never lands on something invisible or disabled.
6. **No focus traps:** a text field never keeps the D-pad (Up/Down leave it;
   typing only after OK opens the keyboard). Every row is reachable from
   every other with arrows alone.
7. Hidden gestures (hold OK) may exist as shortcuts, never as the only way.

**Touch (panels, tablets, phones):** targets at least 44 px; one tap does one
thing; an on-screen keyboard never covers the thing you're typing into or
closes the sheet behind it; nothing reflows under a finger.

**Stable screens:** progress ticks and pushes never re-layout text (fixed
widths, tabular numbers); no visible drifting. Burn-in protection changes
content, never position: the ambient view after 3 idle minutes, its layout
swapped by cross-fade (MUSIC-MODE.md).

## 1. Device matrix

| Surface | Device used for testing | Input | Tier |
|---|---|---|---|
| TV, Google TV Streamer | office TV (empty room, main test TV) | remote via ADB key events | — |
| TV, Shield | living room TV (short checks only, people present) | remote via ADB | — |
| TV, TV-audio room | garage TV (Cast receiver audio) | remote via ADB | — |
| Wall panel, Pi 5, 1920x1080 | kitchen panel | touch, on-screen keyboard | high |
| Wall panel, Pi 3 | desk kiosk | touch | low |
| Tablet (WebView app) | bedside / living room tablet | touch | held |
| Phone | Homeframe web on a phone (390x844) | touch | held |
| Harness | music-harness.html at each size | mouse/touch emulation | all |

## 2. Flows (run on every surface that offers them)

Each flow lists what must be true at the end, on **every** screen in music
mode (they must all agree within about a second).

1. **Open** music: from Home / the music card / the speaker tile / the menu;
   focus (TV) or first tap target (touch) is the obvious one.
2. **Start music mode** with chosen rooms; with "everywhere"; from what's
   already playing (no interruption) and with a new song.
3. **This room**: join the session from this screen; leave it (music goes on
   elsewhere; this room stops, its volume and TV are restored).
4. **Other rooms**: add, remove, see which are playing / unavailable.
5. **Search**: type (TV keyboard, on-screen keyboard, phone keyboard), see
   results by type, then play now / play next / add to queue / add to a
   playlist; leave search without losing the session view.
6. **Queue**: view (current track marked), play from an item, remove, move up
   and down (and drag on touch), clear.
7. **Transport**: play/pause, next, previous, seek, shuffle, repeat.
8. **Volume**: per room, global (keeps balance), mute; caps respected.
9. **Playlists**: browse, open, play, create, add/remove tracks.
10. **End music mode**: confirm (defaults to Cancel), then everything resets:
    playback stops, groups split, volumes back (never above normal), TVs back
    to how they were (asleep if they were asleep).
11. **Long session**: 30+ minutes, several track changes, an idle pause that
    auto-ends; no drift, no jitter, positions stay right.
12. **Failure cases**: a speaker offline; Music Assistant restarts; Homeframe
    restarts mid-session; a TV loses Wi-Fi; two people change things at once.

## 3. Known gotchas to check explicitly

- TV: Up/Down changing volume instead of moving (found 2026-11-26).
- TV: search field capturing the D-pad on the Music screen (found).
- TV: Left/Right skipping tracks while trying to move focus.
- TV: hold-OK as the only way to rooms/end (found).
- TV: text and art drifting on the music mode screen (found).
- TV (TV-audio room): the Cast receiver taking the screen on start and on
  track changes; Homeframe coming back without fighting a user's app.
- TV: Back from music mode landing somewhere odd; the "music mode is on" chip
  on Home re-opening it.
- Wall: the on-screen keyboard's close closing the whole Find music sheet.
- Wall: the speaker tile's sheet with no way into music mode (found).
- Wall: the wake animation flashing (separate fix in progress).
- All: a room shown as playing that never joined (fixed: the group is read back).
- All: the TV a session woke staying on afterwards (fixed for TVs with no
  screen reading).
- All: Music Assistant holding speakers through two Sonos providers (it
  refuses to group across them; native grouping covers it).

- All: pause then play skipping to the next track (Music Assistant's Sonos
  S1 player; a paused session is restarted at its item and position).
- All: removing a room or the leader stopping or splitting the house; the
  queue going empty after a handover (fixed 2026-11-27, live verification
  pending).
- All: the group paused by itself at a Cast room's start (the stall watch's
  `leader_paused` plays it again within ~8 s).
- TV-audio room: the Cast follower idle for the rest of the session.
- Wall: the music mode screen still "on" after the end.

## 4. How results are recorded

For each surface × flow: pass/fail, the key presses or taps, screenshot
paths, and the fix commit when it failed. A change ships only when its
surface's flows pass on the real device; the wall and TV results go in the
pull/commit message.

## 5. Results

### TV, office Google TV Streamer, 0.16.1 performance pass (2026-11-26)

Measured with the QA build (`assembleDirectQa`, FramePulse: see tools/uiqa README on
screenrecord stamping late when nothing redraws) and, on the device's own clock,
atrace (key event to the app's frame drawn).

| Flow | 0.16.0 | 0.16.1 |
|---|---|---|
| Home D-pad, first change (uiqa) | 96–366 ms | 62–118 ms (the two >100 are tab switches) |
| Home D-pad, key to frame drawn (atrace) | 26–120 ms, idle frames queued ahead | 42–66 ms |
| Home idle, 60 s (uiqa, tv-home-idle) | 142 moving frames (photo drift) | 0 moving frames |
| Music rail, first change | 92–179 ms | 37–134 ms |
| Music → Playlists settled | 1766–2308 ms (covers popping in) | 350–366 ms, covers in place |
| Back to Home | 866–1068 ms (Home rebuilt) | key to frame 31–48 ms (atrace); see the commit for uiqa |
| For Thanksgiving tab | empty boxes | posters via TMDB fallback (server), else a designed title card |
| Music mode idle | 10-min dim, 2 dp shift | ambient view after 3 min, swaps sides by cross-fade |

### TV, office Google TV Streamer, 0.16.0-rc5 (2026-11-26)

Music mode walked with a pretend session (`HF_MUSIC_FAKE=1` build) so the house
was not touched; the Music screen with the real session, arrows/OK/Back only.

| Check | Result |
|---|---|
| D-pad never changes volume / skips (§0.1, gotchas 1 and 3) | pass: Left/Right/Up/Down only move the highlight on the stage; next/previous are buttons and media keys |
| Volume only in an adjusting state (§0.2) | pass: OK on Volume shows ◀ 36% ▶, Left/Right step, OK/Back finish, Up/Down leave |
| Media keys (§0.3) | pass for MEDIA_NEXT on the screen; volume keys through KeyService not verifiable with adb-injected keys |
| Back one level (§0.4) | pass: adjusting → panel → stage → Home; panel Back lands on its button |
| Focus always visible (§0.5) | pass after fix (the search box showed no highlight in rc1) |
| No traps (§0.6, gotcha 2) | pass: Search is last on the rail, its box only types after OK, Up/Down leave it, Down with no results stays |
| Hold-OK not the only way (§0.7, gotcha 4) | pass: rooms, queue, search, end are buttons; OK on a result opens the menu |
| No drift / jitter (gotcha 5) | pass by construction (unit-tested shift schedule, tabular fixed-width times); a 12-minute still period not watched on the device |
| This room join/leave, other rooms, per-room volume and mute (flows 3, 4, 8) | pass (pretend session) |
| Queue: current marked, play / next / move / remove / clear confirm (flow 6) | pass (pretend session): move up kept focus on the moved song, remove moved focus to the next |
| Search → play now / next / add (flow 5) | pass (pretend session): results take the highlight; session menu |
| End with confirm defaulting to Keep playing (flow 10) | pass (confirm only; End not pressed on the real house) |
| uiqa rail walk | first visible change 99–179 ms per press (budget 100); Back to Home 1068 ms (Home's own redraw, not music) |

## Live end-to-end run (2026-11-26 23:47 - 00:11 UTC) and fixes (music-harden)

| # | Found | Cause (evidence) | Fix |
|---|---|---|---|
| 1 | Adding the garage (Cast) left the Sonos group PAUSED_PLAYBACK ~45 s; the garage then stayed idle | Homeframe sent nothing to the leader (no grouping in Music Assistant's log at 23:53; only the garage queue's play_media/seek); the group paused by itself 0.4 s after the garage's seek (Home Assistant: no context). Not reproduced with Music Assistant alone (00:20). `mirror` had no branch for an idle follower | stall watch `leader_paused` after grouping changes; idle follower replayed |
| 2 | Cast receiver over Homeframe 5+ min (garage) | the garage's usage stats interval begins 2027-07-10, so `queryEvents(.., now)` is empty: the TV reported `app: ""` (HA `sensor.garage_tv_activity`), `onForeground` returned at once | query ahead; fallback from Home resumed / the Cast media session (TV 0.16.3) |
| 3 | Removing the living room stopped the house | `players/cmd/ungroup` failed (`_unjoin`), then `players/cmd/stop` on the soundbar was "redirected to Kitchen" | Home Assistant unjoin first, no stop to a synced member. Level restored to 60: no cap means its own level back (kept) |
| 4 | Re-add stayed idle | the house had been stopped by #3; 60 % is the no-cap rule | covered by #3 and `leader_paused` |
| 5 | Leader removal: rooms split, queue empty | Music Assistant had handed over (queue to the office); Homeframe then transferred the kitchen's empty queue over it | the queue holder is read back; remaining rooms grouped at once |
| 6 | Pause, play skips a track | Music Assistant's S1 player opens the next stream on unpause (reproduced 00:18 with its own commands; `player_queues/resume` at 00:19 kept the item) | play after pause = `play_index` + `seek_position`; a skip within 2 s goes back |
| 7 | Silences with members saying PLAYING | see #1 | `leader_paused` |
| 8 | Panel still "on" after the end; a pair half PLAYING | patches over the session could outlive it; `ungroup_many` failed whole | ended push taken, patches dropped, "Music mode ended"; per-speaker ungroup |
| 9 | "No music_mode events" | the reconciler is deployed (drift/repaired at 00:00:22, 00:01:47 in prod); the stall watch and the command log are not (d4867ad not deployed) | `music_mode_started` says what watches run |

### Live verification of music-harden (2026-11-27 00:58 - 01:06 UTC, house empty)

Pass: garage add (no group pause; the TV took the screen back from the Cast
receiver in 0.3 s and 3 s, logcat `MusicMode`), garage remove, living-room
remove while playing (house played on; its volume back to its own 30), re-add
(no pause), pause/play via the API and the office TV's key (same track and
position), the command log, End (every speaker stopped and ungrouped by Sonos
SOAP, volumes back, the kitchen panel's open music mode said "Music mode
ended"). The office pair's second half (.187) reports PLAYING with
`x-rincon:<office>` and RelTime NOT_IMPLEMENTED with no session at all: a
bonded satellite's AVTransport, not playback.

Found and fixed in music-harden-2: the garage re-seeked every 15 s (its Cast
player position read ~0); a 24 s start and a 17 s gap for the bedroom and the
soundbar at the kitchen's handover (Home Assistant joins racing Music
Assistant's grouping, 10 s timeouts); the living room's TV back on after End
(the server and the TV app both pressed its toggle power).

### Re-verification of music-harden-2 (2026-11-27 01:34 - 01:43 UTC)

Pass: the garage in step (1.6 s) with two flow streams at its start and none
after; Cast takeover on 0.16.4; the kitchen's handover with every room back
within ~4 s; pause/play on the same track and position; End by SOAP.
Fixed in music-harden-3: start still 24 s (Music Assistant answers
group_many before the S1 group forms, so every member still looked missing:
it now waits up to 3 s for the speakers it can group, natively joins only
the rest, and opens the TVs after the music, in parallel); the living room's
set left on after its removal (the Shield's remote turn_off slept the box
only, so the re-add saw the set on and End kept it: off is now the TV's own
"TV off"). Open: the office's `binary_sensor.office_tv_screen` stayed "on"
from 20:04 while its LG was off 01:30-01:34, so the session took the office
TV as on before and left it on after (screen_watch, not music mode).

### Final validation (2026-11-27 02:45 - 04:15 UTC, people home, session muted)

Someone at the kitchen panel pressed "Mute all" 40 s into the run (the
command log named the panel), so the run went on muted and was checked by
Sonos SOAP, Music Assistant's queues and the TVs' screens, unmuting one room
for a second only where a test needed it.

Pass: start everywhere (no Home Assistant join timeout; music at ~10 s, 5.5 s
of it a Spotify rate-limit retry); every TV woke into music mode, the garage
took the screen back from the Cast receiver; seek, pause → play (same track
and position, also after a pause long enough that Music Assistant's queue went
idle), next, previous, shuffle, repeat; queue play-from-here, move, remove,
play next, add, a playlist added; playlists create / add / list / remove a
track (then deleted); per-room volume, the global level keeping the balance
(30/30/24/20/10 → 15/15/12/10/5); a room's mute only that room, Mute all and
Unmute all (by SOAP, every speaker); media play/pause from the office TV; the
living room removed (house played on, its level and TV restored) and re-added;
the leader (kitchen) removed: handover to the office with the queue intact,
garage following the new leader; garage removed and re-added; `docker restart
screens` mid-session (resumed, TVs reconnected in 3 s, positions right); the
garage follower 1.0-3.0 s behind over 30+ minutes and every track change;
two screens at once (TV next + API next + volume + another TV's toggle within
1.2 s): every screen and speaker agreed; the 30-minute idle end.
Stall watch: only `frozen` suspects that recovered by themselves (no restart).

Found and fixed (final-music): a room joining a house muted by "Mute all"
played out loud (it now joins muted); the start waited for every set to wake
(18 s, past the TV app's 8 s timeout: "The server isn't answering" while the
music played; the TVs now open after the answer, start/rooms/end get 45 s on
the TV); the garage TV's "TV off" did nothing (Home Assistant's
`homeframe_action` had no garage branch: added, `remote.garage_tv`).
Not verifiable with injected keys: the TV remote's MUTE (adb key events do
not reach the KeyService filter); `MusicModeLogic.muteKey` is unit-tested.
Seen, not fixed: re-waking the living room's LG drops the Arc from the group
for ~1-5 s (it switches to the TV's input) until the reconciler re-joins it.

### Living room (2026-11-27 17:00 - 17:22 UTC, TV app 0.16.6)

Pass: the living room added to a running session (grouped with the office by
SOAP, `x-rincon:` to the leader), per-room and global volume (balance kept,
12/15 → 16/20), its mute, removed (set off, level back) and added again, the
leader handover when it was the only speaker left, End (set off, the hub at
Powered Off); the TV remote: D-pad only moves the highlight (no volume or skip
in the command log), Down keeps the column, OK on Volume then Left steps it
(18 → 15 → 12, global), OK finishes, the Rooms and Queue panels open and Back
closes them onto their button, Back on the stage goes Home with the music on.

Found and fixed (69b1eba): waking the LG makes the Arc switch to its TV input
~10 s later (Sonos TV autoplay); alone it left the session silent, as a member
it dropped out ~4-8 s. The soundbar is now watched after a wake and given the
music back (verified: alone, back at the same position ~1 s after the switch).
Home Assistant (`homeframe_room.yaml`, backup
`/backup/claude/homeframe_room.yaml.20261127-livingroom`): the living room's
TV-off now ends with the set's own webOS off and the hub at Powered Off (music
mode wakes the set through the Shield, the hub stayed Powered Off and its off
did nothing: End left the LG on); "back to TV sound" also acts when the set is
on and the Sonos has no source (after an end the Sonos has already dropped the
stream, so the music-only condition never fired); it still skips the quiet-TV
blips (the set is off then).

## Open findings (2026-11-26, live)

- All four speakers ended up muted at once during the session (cause not
  recorded: no request log). A TV remote's MUTE key, or a mute control, mutes
  every room in the session. Decide: mute key on a TV mutes only that TV's
  room (or toggles the TV's own sound), never the whole house; global mute
  only from an explicit "mute all" control. Log every session command (who,
  surface, action) so a change like this can be traced.
- The bedroom speaker was in the session at 48% though its normal level is
  20% (rooms added mid-session keep their current volume).
- Silent playback (2026-11-26 23:00 UTC): every layer reported "playing"
  (Sonos transport PLAYING, position advancing, unmuted; Music Assistant queue
  advancing) but nothing was audible until a pause/play opened a new stream;
  Music Assistant logged "Player Kitchen disconnected prematurely from stream".
  Detect it (MA stream events / stalled stream) and restart the stream
  automatically, logged.
