/**
 * The now-playing dock.
 *
 * Chrome rather than a widget, and that is the whole design. Transport controls
 * that live in a tile are somewhere you have to navigate to; a docked bar is
 * always in the same place, which is the Echo Show's single best idea. It
 * appears when something starts and leaves when nothing is playing, so it costs
 * nothing on a panel in a room with no speakers.
 *
 * Because it is chrome it also has to *make room for itself*: a fixed bar over
 * a fixed grid covers the bottom row of tiles. So it publishes its height as a
 * custom property on the root and the grid shrinks to match, which means the
 * last row of the dashboard is still on screen while music is on.
 *
 * When several things are playing it picks one — the loudest claim on your
 * attention, not the first in the list. Ties break toward the group with the
 * most members, because that is the one somebody deliberately set up.
 */

import { refreshGlass } from '../core/glass.js';
import { loadCatalogs, t } from '../core/i18n.js';
import '../core/nowplaying-words.js';
import { getWatching, onWatching, watchingTimeline } from '../core/watching.js';
import { NAME, el, icon as iconEl, resolvePicture } from '../core/dom.js';
import { friendlyName, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { loadIgnored, withoutIgnored } from '../core/ignored.js';
import { groupAverage, relativeTargets } from '../core/levels.js';
import { motionProfile } from '../core/motion.js';
import { followedName, getMusicMode, musicModeLabel, onMusicMode, sessionTimeline } from '../core/music-mode.js';
import { isMusic, playerPhase } from '../core/playing.js';
import { createProgressDriver } from '../core/progress.js';
import { isResting, onWake } from '../core/rest.js';
import { createSlider } from '../core/slider.js';
import { groupOf, progressOf } from '../detail/media.js';

/**
 * The dock's height comes out of the grid, and the *renderer* does that — see
 * `_applyProfile`. This used to be done here, which was wrong in a way that
 * looked exactly like the code not running: `_applyProfile` writes the
 * profile's authored row height on every render, so a shrink applied from
 * here survived until the next state batch and no longer.
 *
 * All this side has to do is say when the answer changed.
 */

/**
 * Which player the bar should be about.
 *
 * Playing beats paused, then the largest group, then entity id so the choice is
 * stable — a bar that swaps between two idle speakers every state batch is a
 * flicker nobody can explain.
 */
export function chooseActive(
  states,
  /**
   * `includePaused` — paused counts by default: you want the bar to still be
   * there to press play.
   *
   * Not everyone does. Asked directly — "is there a good way where the media
   * thing at the bottom only shows if media is playing?" — and a paused
   * speaker in another room holding a bar on the wall is a fair thing to
   * object to. So it is a per-dashboard setting rather than a judgment baked
   * into the runtime: a kitchen panel that pauses music to answer the door
   * wants the bar, a desk panel probably does not.
   */
  { includePaused = true, preferred = [], musicOnly = true } = {},
) {
  const wanted = includePaused ? ['playing', 'paused'] : ['playing'];
  let candidates = Object.entries(states ?? {})
    .filter(([id, state]) => id.startsWith('media_player.') && wanted.includes(playerPhase(state)))
    // A television is not "what the house is listening to". On by default —
    // see `isMusic` (core/playing.js) — because the surfaces this feeds are
    // about music. One argument: the registry branch needs `entityId` too and
    // is inert without it, so this call is byte-equivalent to the local copy
    // this file carried until batch 1a.
    .filter(([, state]) => !musicOnly || isMusic(state))
    .map(([id, state]) => ({
      id,
      state,
      playing: playerPhase(state) === 'playing',
      members: groupOf(state, id).length,
    }));
  if (!candidates.length) return null;

  // The board's players are a scope, and the scope wins whenever it has
  // anything to say — a desk panel has no business wearing the kitchen's
  // dinner music while the office is playing its own. A member of a scoped
  // player's *group* counts, because joining the office pair to the kitchen is
  // still the office playing. An empty scope means the whole house.
  //
  // But the scope must never be able to leave the panel with *no* bar. It did:
  // this filtered hard and returned null, so a board scoped to one speaker
  // showed no transport at all while its own status strip read "4 playing" —
  // music audible in the room, and no way to pause it, change the volume, or
  // even see what it was. Reported from the office, where the scoped speaker
  // was not the one the music had started on.
  //
  // So: choose from the scope when the scope has any candidate, and fall back
  // to the rest of the house only when it has none. That keeps the kitchen's
  // music off a desk that has its own, and still guarantees a control surface
  // for whatever is actually making noise. The bar names its player, so the
  // fallback reads as "the kitchen is playing" rather than as a mistake.
  //
  // The fallback is PLAYING-ONLY. It exists for music that is audible with no
  // control surface, and a paused speaker is not audible: with the paused
  // allowance applied to the whole house, one record paused in the office
  // held a "paused" bar on every wall in the house for as long as nobody
  // pressed stop there. Inside the scope paused still counts (the board said
  // so, `dock_while_paused`); outside it only what is making noise earns
  // the bar.
  if (preferred.length) {
    const wantedIds = new Set(preferred);
    const inScope = candidates.filter(
      ({ id, state }) =>
        wantedIds.has(id) || groupOf(state, id).some((member) => wantedIds.has(member)),
    );
    candidates = inScope.length ? inScope : candidates.filter((candidate) => candidate.playing);
    if (!candidates.length) return null;
  }

  candidates.sort((a, b) => {
    if (a.playing !== b.playing) return a.playing ? -1 : 1;
    if (a.members !== b.members) return b.members - a.members;
    return a.id.localeCompare(b.id);
  });
  return candidates[0].id;
}

/**
 * Where the track is *now*, not where it was when the state batch arrived.
 *
 * Home Assistant reports `media_position` once and lets `media_position_
 * updated_at` carry the clock from there — a playing track's position
 * attribute can be minutes stale and perfectly correct. `progressOf` reads the
 * attribute as written (right for a paused player, whose position really is
 * where it stopped); this advances it by the time since the report while the
 * player is actually playing, which is what lets the dock's line move between
 * state batches instead of standing still for a whole song.
 */
export function liveProgressOf(state, now = Date.now()) {
  const base = progressOf(state);
  if (base === null || playerPhase(state) !== 'playing') return base;
  const attributes = state?.attributes ?? {};
  const reportedAt = Date.parse(attributes.media_position_updated_at ?? '');
  if (!Number.isFinite(reportedAt)) return base;
  const elapsed = Math.max(0, (now - reportedAt) / 1000);
  return Math.min(1, (attributes.media_position + elapsed) / attributes.media_duration);
}

/**
 * A Home Assistant player's track as a progress timeline (core/progress.js):
 * `media_position` at `media_position_updated_at`, moving while it plays.
 * Null when there is no position to show.
 */
export function haTimeline(state) {
  if (progressOf(state) === null) return null;
  const attributes = state.attributes;
  const reportedAt = Date.parse(attributes.media_position_updated_at ?? '');
  return {
    key: `${state.entity_id ?? ''}|${attributes.media_content_id ?? ''}|${attributes.media_title ?? ''}`,
    position: attributes.media_position,
    atMs: Number.isFinite(reportedAt) ? reportedAt : Date.now(),
    playing: playerPhase(state) === 'playing',
    duration: attributes.media_duration,
  };
}

/**
 * The line for a player: music mode's own clock when a session is on and the
 * player shows the session's track (one clock for every bar in the house),
 * else Home Assistant's.
 */
export function dockTimeline(state, session) {
  const own = haTimeline(state);
  const np = session?.active ? session.now_playing : null;
  const title = state?.attributes?.media_title;
  if (np && np.duration > 0 && title && np.title === title) return sessionTimeline(np);
  return own;
}

/** "Kitchen + Living · 2 rooms", or just the room when it is alone. */
export function whereText(entityId, states) {
  const members = groupOf(states?.[entityId], entityId);
  const names = members.map((id) => isolate(friendlyName(states?.[id], {}, id)));
  if (names.length <= 1) return names[0] ?? '';
  const shown = names.slice(0, 2).join(' + ');
  return `${shown}${names.length > 2 ? ` +${names.length - 2}` : ''} · ${names.length} rooms`;
}

export function createNowPlaying({
  /* `callService` is used again — the transport is back on the bar, so this
   * layer commands the player directly. It was dropped from the signature when
   * the buttons were removed, while every caller kept passing it; taking it
   * back costs nothing at the call sites.
   *
   * `notify` stays ignored on purpose. A pause that fails is visible in the
   * glyph not changing, and a toast for every transport tap on a wall panel is
   * noise. #179 covers telling the user when a *play* is rejected, which is the
   * case where silence really does mislead. */
  root, onOpen, onDockChange, callService,
  // Music mode's screen (pages/music-mode): while a session runs, the line
  // and the "Music mode · N rooms" chip open it instead of one player.
  onOpenMusicMode = null,
  // A way into it, told on creation so a press can build it ahead
  // (pages/music-mode/intent.js); `when()` says whether a tap there opens it.
  pressMusicMode = null,
  // Read through a getter rather than captured once: the dock outlives a page
  // change and a dashboard switch, and a value copied at construction would be
  // whichever board happened to be showing first.
  showWhilePaused = () => true,
  preferredPlayers = () => [],
  // Default ON, per-board opt-out (direct ask): a board says dock_enabled:
  // false to go without; saying nothing gets the bar.
  enabled = () => true,
  // Swappable for tests; a browser session is the right lifetime for "I slid
  // it away" — a reboot starts fresh, a page change does not.
  storage = typeof sessionStorage !== 'undefined' ? sessionStorage : null,
}) {
  // The dock auto-surfaces whatever is playing, so the house-wide ignore list
  // applies — a Tesla playing a podcast on the driveway is not what the kitchen
  // panel is for. Kick the load here rather than relying on a caller: the
  // `withoutIgnored` calls below read the shared cache this fills, and the
  // status strip loads it the same way from its own `render`.
  loadIgnored();
  const art = el('div', { class: 'hd-dock__art' });
  /* The artwork is guilty until proven loadable. Painting the URL as soon as
   * the attribute was truthy is what produced the empty square: the glyph was
   * removed on the attribute's word, and a CSS background that 404s fails
   * without a sound. So the glyph holds the square while an off-DOM Image
   * probes the URL (the pattern the music page's cover tiles use), and the art
   * only lands once the bytes have actually answered. `artWanted` is what the
   * latest update asked for — a slow probe for the previous track must not
   * paint stale art over the current one — and it doubles as the memo that
   * stops the once-a-second state batches from re-probing a URL that has not
   * changed.
   *
   * Decode-then-swap, not blank-then-swap. The earlier version called
   * `showGlyph` up front on *every* URL change — including one cover to the
   * next at a track boundary — which blanked the square to the speaker glyph
   * and only swapped the new cover in on the probe's `onload`. That empty→cover
   * gap is a visible flash on every track change, and the Pi5's GLES
   * stale-buffer holds the blank frame longer than the swap that follows. So a
   * cover that is already up stays up while the next one loads off-screen, and
   * the visible art is replaced in a single assignment once the bytes answer.
   * The glyph only stands in when there is genuinely nothing up yet — the first
   * cover, or after a load fails — never between two good covers. */
  let artWanted;
  // The URL currently painted, or null while the glyph holds the frame. This is
  // what decides whether a new cover may blank to the glyph while it loads: it
  // may not if a cover is already up.
  let artShown = null;
  const showGlyph = () => {
    art.style.backgroundImage = '';
    art.classList.add('is-empty');
    art.replaceChildren(iconEl(ICONS.speaker, { size: 22 }));
    artShown = null;
  };
  const showCover = (picture) => {
    art.style.backgroundImage = `url("${picture}")`;
    art.classList.remove('is-empty');
    art.replaceChildren();
    artShown = picture;
  };
  const paintArt = (picture) => {
    if (picture === artWanted) return;
    artWanted = picture;
    // Genuinely nothing to show.
    if (!picture) {
      showGlyph();
      return;
    }
    // Hold the frame with the glyph only when nothing is up yet — the first
    // cover, or the frame after a failure. A cover that is already painted is
    // left exactly where it is while the next one decodes off-screen, so a
    // track change never blanks it to the glyph and back.
    if (!artShown && !art.classList.contains('is-empty')) showGlyph();
    const probe = new Image();
    probe.onload = () => {
      if (artWanted !== picture) return;
      showCover(picture);
    };
    // A load that actually fails falls back to the glyph rather than leaving a
    // cover from the track before this one standing over the new track.
    probe.onerror = () => {
      if (artWanted !== picture) return;
      showGlyph();
    };
    probe.src = picture;
  };
  const title = el('b', { attrs: { ...NAME } });
  const where = el('span');
  const fill = el('i');
  const bar = el('div', { class: 'hd-dock__bar', children: [fill] });
  let current = null;
  /* A video playing on this very screen (core/watching.js): the bar tells it
   * the way it tells music, and the player's own account is the only source.
   * It has no entity, so `current` stays null and every control asks the
   * player instead of a speaker. */
  let video = null;
  // The play/pause state the glyph and the transport labels were last rendered
  // for. `update` runs on every 50ms state batch, most of which change nothing
  // media-relevant; remounting the SVG icon and rewriting the labels on each is
  // real DOM work the Pi5's stale-buffer then holds. The icon is swapped and
  // the labels rewritten only when this actually flips. `null` forces the first
  // paint through.
  let lastPlaying = null;

  // The whole line opens the player. There is nothing beside it to compete
  // with the tap any more, which is the point of it being a line.
  const open = el('button', {
    class: 'hd-dock__open',
    attrs: { type: 'button' },
    children: [art, el('div', { class: 'hd-dock__text', children: [title, where] }), bar],
    on: {
      click: () => {
        if (video) video.expand?.();
        else if (onOpenMusicMode && getMusicMode().active) onOpenMusicMode();
        else if (current) onOpen?.(current);
      },
    },
  });

  /* The way into music mode while a session runs: says so, and how many
   * rooms. Only a chip — the session never moves this screen anywhere by
   * itself; somebody taps. */
  const modeChip = el('button', {
    class: 'hd-dock__mode',
    attrs: { type: 'button' },
    on: {
      click: (event) => {
        event.stopPropagation();
        onOpenMusicMode?.();
      },
    },
  });
  modeChip.addEventListener('pointerdown', (event) => event.stopPropagation());
  pressMusicMode?.(modeChip, () => true);
  pressMusicMode?.(open, () => Boolean(onOpenMusicMode) && getMusicMode().active);
  const paintMode = (session) => {
    const on = Boolean(onOpenMusicMode) && session.active;
    modeChip.hidden = !on;
    if (!on) return;
    // Following somebody says so wherever the session is named.
    const followed = followedName(session);
    const text = followed ? t('music.follow.chip', { name: followed }) : musicModeLabel(session);
    if (modeChip.textContent !== text) modeChip.textContent = text;
    modeChip.setAttribute('aria-label', `${text}, open music mode`);
  };
  paintMode(getMusicMode());
  onMusicMode(paintMode);

  /* A line that says something is playing, not a transport.
   *
   * REQUESTED, twice: "The bar at the bottom shouldn't be there maybe you can
   * show if something is playing lightly at the bottom etc like progress and
   * where and what or something not the normal play bar etc."
   *
   * What it showed was already right — what, where, and how far through. What
   * made it a play bar was the transport: a full-height accent play button on
   * every page of every board, for a thing you glance at far more often than
   * you operate. So the button goes and the line stays, and pausing is one tap
   * away through the same detail screen the rest of the card has always opened.
   *
   * The button's own comment argued the opposite — "pausing is the one thing
   * you should never have to open anything for" — and that was a fair call when
   * the bar was the only way to reach the player. It is not any more: the strip
   * at the top of every board carries the room, and the Media tab is a tab. */
  /* The transport is back, by direct instruction: "it was supposed to be a play
   * bar, when things are playing... no play pause stop or volumn no album art".
   *
   * The argument above for removing it — that pausing is one tap away through
   * the detail screen — was answered by use. A person hearing music in the room
   * wants to stop it where they can see it is playing, not open a screen first.
   * The earlier request this bar was built from ("not the normal play bar") was
   * about the v1 bar's *bulk* — a full-height accent slab on every page — and I
   * read it as "no controls at all", which went too far. So the controls come
   * back sized as icon buttons on the line rather than as a slab, and the whole
   * bar still hides when nothing is playing and can still be slid away.
   *
   * Volume is a pair of steps rather than a slider: a slider on a 158px bar is
   * a drag target the width of a finger, and the detail screen already has the
   * real one. Steps are unambiguous at a glance and safe to hit while walking
   * past. */
  const step = (name, iconPath, label, run) =>
    el('button', {
      class: ['hd-iconbtn', `hd-dock__${name}`],
      attrs: { type: 'button', 'aria-label': label, title: label },
      children: [iconEl(iconPath, { size: 24 })],
      on: {
        click: (event) => {
          // The line beneath opens the player; a control must not do both.
          event.stopPropagation();
          if (current) run(current);
        },
      },
    });

  const stopBtn = el('button', {
    class: ['hd-iconbtn', 'hd-dock__stop'],
    attrs: { type: 'button' },
    children: [iconEl(ICONS.stop, { size: 24 })],
    on: {
      click: (event) => {
        event.stopPropagation();
        video?.command?.('stop');
      },
    },
  });
  stopBtn.hidden = true;

  /* The wire shape is `{ target, serviceData }` — connection.js destructures
   * exactly those two keys and nothing else. A flat `{ entity_id }` here was
   * silently discarded and every transport tap went out addressed to nobody:
   * five buttons that looked wired, commanded nothing, and resolved their
   * promises. detail/media.js had the correct shape all along. */
  const call = (service, data = {}) => (entityId) =>
    callService?.('media_player', service, {
      target: { entity_id: entityId },
      serviceData: data,
    });

  /* The rooms, as chips on the bar (the D grammar's "where it's playing"):
   * check = in the group, tap to drop; + = tap to add. Only the board's own
   * scope — the bar is this room's control surface, not a house map — and
   * only rebuilt when what it would say changes, because this runs on every
   * state batch. */
  const rooms = el('div', {
    class: 'hd-dock__rooms',
    attrs: { role: 'group', 'aria-label': 'Playing in' },
  });
  rooms.hidden = true;
  let roomsSignature = '';
  const paintRooms = (states) => {
    const scope = (preferredPlayers() ?? []).filter((id) => states[id]);
    if (!current || scope.length < 2) {
      rooms.hidden = true;
      roomsSignature = '';
      return;
    }
    const members = groupOf(states[current], current);
    const signature = `${current}|${scope.join(',')}|${members.join(',')}`;
    rooms.hidden = false;
    if (signature === roomsSignature) return;
    roomsSignature = signature;
    rooms.replaceChildren(
      ...scope.map((id) => {
        const joined = id === current || members.includes(id);
        // The leader cannot drop itself from its own group — what would be
        // left playing is undefined — so its chip reads, and does nothing.
        const leader = id === current;
        const name = friendlyName(states[id], {}, id);
        return el('button', {
          class: ['hd-dock__room', joined ? 'is-in' : null],
          attrs: {
            type: 'button',
            'aria-pressed': joined ? 'true' : 'false',
            'aria-label': joined
              ? (leader ? `Playing in ${isolate(name)}` : `Stop playing in ${isolate(name)}`)
              : `Also play in ${isolate(name)}`,
            ...(leader ? { 'aria-disabled': 'true' } : {}),
          },
          children: [el('span', { text: name, attrs: { ...NAME } })],
          on: {
            click: (event) => {
              // The bar around the chips opens the player; a chip must not.
              event.stopPropagation();
              if (leader || !current) return;
              // The shapes detail/media.js proved: join targets the leader
              // and names the newcomer; unjoin targets the member leaving.
              // The chips repaint from the next state batch — the truth —
              // rather than optimistically.
              if (joined) {
                callService?.('media_player', 'unjoin', {
                  target: { entity_id: id }, serviceData: {},
                });
              } else {
                callService?.('media_player', 'join', {
                  target: { entity_id: current },
                  serviceData: { group_members: [id] },
                });
              }
            },
          },
        });
      }),
    );
  };

  const prevBtn = step('prev', ICONS.previous, 'Previous track', call('media_previous_track'));
  let playIcon = iconEl(ICONS.pause, { size: 26 });
  const playBtn = el('button', {
    class: ['hd-iconbtn', 'hd-dock__play'],
    attrs: { type: 'button', 'aria-label': 'Pause', title: 'Pause' },
    children: [playIcon],
    on: {
      click: (event) => {
        event.stopPropagation();
        if (video) video.command?.(video.state === 'paused' ? 'resume' : 'pause');
        else if (current) call('media_play_pause')(current);
      },
    },
  });
  const nextBtn = step('next', ICONS.next, 'Next track', call('media_next_track'));

  /* Volume, as one relative slider over the whole playing group — the +/-
   * steps it replaces moved one player one notch and said nothing about the
   * rest. Same arithmetic as every group control on these boards
   * (core/levels.js): the average moves, every room travels by the delta,
   * clamped at its ends, and rooms landing together share one call. Commit on
   * release only — the panel has a 60 calls/min service budget and a streamed
   * per-member drag would spend it in seconds. */
  const volumePairs = (states) => {
    if (!current || !states?.[current]) return [];
    return groupOf(states[current], current)
      .map((id) => [id, states?.[id]?.attributes?.volume_level])
      .filter(([, level]) => Number.isFinite(level))
      .map(([id, level]) => [id, Math.round(level * 100)]);
  };
  const volume = createSlider({
    value: 0,
    label: 'Group volume',
    stream: false,
    onCommit: (value) => {
      if (video) { video.command?.('volume', value); return; }
      const pairs = volumePairs(lastStates ? withoutIgnored(lastStates) : {});
      if (!pairs.length) return;
      const byValue = new Map();
      for (const [id, level] of relativeTargets(pairs, value)) {
        if (!byValue.has(level)) byValue.set(level, []);
        byValue.get(level).push(id);
      }
      for (const [level, ids] of byValue) {
        callService?.('media_player', 'volume_set', {
          target: { entity_id: ids },
          serviceData: { volume_level: level / 100 },
        });
      }
    },
  });
  volume.root.classList.add('hd-dock__vol');
  // A drag on the slider is a volume change, not a pull on the bar — the
  // bar's own downward-drag dismissal must not fire from it.
  volume.root.addEventListener('pointerdown', (event) => event.stopPropagation());

  const transport = el('div', {
    class: 'hd-dock__transport',
    children: [prevBtn, playBtn, nextBtn, stopBtn, volume.root],
  });

  const dock = el('div', {
    class: 'hd-dock',
    attrs: { role: 'region', 'aria-label': 'Now playing' },
    children: [open, modeChip, rooms, transport],
  });
  dock.hidden = true;

  /* The bar leaves the way it arrived (#113): music ending is a state change
   * worth saying, and a fixed bar vanishing in one frame reads as a crash.
   * `hidden` is held until `hd-dock-out` finishes — with a timer as the net,
   * because an `animationend` that never comes (a display:none ancestor, a
   * throttled tab) must not leave a ghost bar over the board forever. Skipped
   * entirely when the motion profile has no transforms: the low tier cuts,
   * by design. */
  let isDocked = false;
  // Slid away with music still on: the bar is gone and nothing stands in for
  // it, which is a different thing from no music at all — the strip's chip
  // offers it back, and layout reserves nothing (see `collapsed` below).
  let isCollapsed = false;
  let leaveTimer = 0;
  const finishLeave = () => {
    if (!dock.classList.contains('is-leaving')) return;
    clearTimeout(leaveTimer);
    leaveTimer = 0;
    dock.classList.remove('is-leaving');
    dock.hidden = true;
    wrap.hidden = !current && start.hidden;
    // Gone from every buffer the wall presents, not only the next (core/glass.js).
    refreshGlass();
  };
  // A permanent listener guarded by the class, rather than a once-listener per
  // exit: a stale once-listener would fire on the *entrance* animation's end
  // and hide a bar that had just been asked back.
  dock.addEventListener('animationend', finishLeave);

  /* The progress line moves with the music (core/progress.js): one timeline,
   * taken from a state batch only when it says something new (another track,
   * play/pause, a jump past 1.5 s), drawn by one compositor animation. Before,
   * a 1 s tick restarted a 1 s transition and every batch re-read Home
   * Assistant's whole-second position, so the line sped up, slowed down and
   * jumped (2026-11-26). In music mode the line follows the session's clock,
   * the same one music mode's own bar uses, when the dock shows its track.
   * The low tier (no transforms to spend) steps once a second.
   *
   * And it stands still while the panel rests. MEASURED on the kitchen
   * (2026-09-15): a moving line under the opaque ambient face kept the
   * swapchain rotating under the resting clock. `setResting(true)` tells
   * nobody (only the wake notifies), so every batch and the second timer
   * look too; the wake picks the clock up again, a snap, not a glide. */
  const driver = createProgressDriver({ fill, smooth: motionProfile().transforms });
  let moving = true;
  const paintProgress = (state) => {
    const timeline = video ? watchingTimeline(video) : dockTimeline(state, getMusicMode());
    bar.hidden = timeline === null;
    driver.set(timeline);
  };
  const syncTicker = (state) => {
    const wanted = Boolean(state) && isDocked && !isResting();
    if (wanted === moving) return;
    moving = wanted;
    if (wanted) driver.resume();
    else driver.pause();
  };
  // Once per dock, and a dock lives as long as the runtime: the wake picks the
  // line up where the music is now.
  onWake(() => {
    const shown = video ?? (current && lastStates ? withoutIgnored(lastStates)[current] : null);
    if (!shown) return;
    paintProgress(shown);
    syncTicker(shown);
  });

  /* Slide away, come back (direct ask): the bar must be easy to get out of
   * the way without losing it. Swiping down — or pressing the Hide button,
   * because a gesture nobody can see is not an affordance — sends it away
   * entirely, band and all; the status strip's playing chip brings it back
   * (`show()` below, called from `widgets/status.js`).
   *
   * **What is remembered is the session, not the preference.** A plain
   * "collapsed: true" was the first shape and it fought people in the other
   * direction: dinner music dismissed at six left the panel with no bar at all
   * when somebody put a record on at nine, and nothing on the glass explained
   * why. So the dismissal names the playback it was about. A different player
   * takes the bar, and silence ends the session outright — the next thing to
   * start is a new one and gets the bar back. Within the session it is
   * absolute: a track change, a pause, a resume and a page change all leave it
   * dismissed, which is the whole point of dismissing it.
   *
   * The value is a session token rather than a flag so it can survive storage
   * as itself; empty means "nothing dismissed", so no `removeItem` is needed
   * from a storage object that may not have one. */
  const DISMISSED_KEY = 'hd-dock-dismissed';
  let dismissedSession = storage?.getItem(DISMISSED_KEY) || null;
  let lastStates = null;

  /* Cold start (v2 #2): a board with named speakers, all idle, used to lose
   * the dock entirely — the panel could steer music but nothing on it could
   * begin any. Now one quiet chip stays where the bar would be and opens the
   * media screen for the board's first reachable speaker, which carries the
   * search box and the room grouping. Quiet is the design: a chip, not a bar,
   * because silence is the normal state of a room and chrome for the normal
   * state has to earn almost nothing. An overlay rather than a reserved row
   * — an idle house must not pay a row of glass forever for a button it taps
   * twice a day. */
  const start = el('button', {
    class: 'hd-dock__start',
    attrs: { type: 'button', 'aria-label': 'Start music' },
    children: [iconEl(ICONS.music, { size: 18 }), el('span', { text: 'Play…' })],
    on: {
      click: () => {
        const target = coldTarget();
        if (target) onOpen?.(target);
      },
    },
  });
  start.hidden = true;

  /** The speaker the cold-start chip opens: the board's first named player
   * still standing — an `unavailable` one would open a screen of dead
   * controls when a living sibling is configured right beside it. */
  const coldTarget = () => {
    const states = lastStates ? withoutIgnored(lastStates) : {};
    const scoped = (preferredPlayers() ?? []).filter((id) => states[id]);
    return scoped.find((id) => playerPhase(states[id]) !== 'unavailable') ?? scoped[0] ?? null;
  };

  const remember = (session) => {
    if (dismissedSession === session) return false;
    dismissedSession = session;
    try { storage?.setItem(DISMISSED_KEY, session ?? ''); } catch { /* private mode */ }
    return true;
  };

  const setCollapsed = (value) => {
    // Dismissing names what was dismissed. There is nothing to name when the
    // bar is not about anything, so a dismissal with no player is a no-op
    // rather than a preference that outlives the silence.
    if (value && (!current || video)) return;
    // The token also names the group's size at dismissal: "this music, in
    // these rooms". This room being ADDED to a group afterwards is a new
    // listening event and brings the bar back (the D bar's contract — never
    // on a track change, always on the group growing); see `update`.
    const states = lastStates ? withoutIgnored(lastStates) : {};
    const token = value
      ? `${current}::${groupOf(states[current], current).length}`
      : null;
    if (!remember(token)) return;
    if (lastStates) update(lastStates);
  };

  /* The visible way out. The downward drag stays — it is the nicer gesture on
   * glass — but it is undiscoverable, and "you can also hide that player" is a
   * request for a control, not for a secret. */
  const dismiss = el('button', {
    class: 'hd-dock__dismiss',
    attrs: { type: 'button', 'aria-label': 'Hide the playback bar' },
    children: [iconEl(ICONS.chevronDown, { size: 20 })],
    on: { click: () => setCollapsed(true) },
  });
  dock.appendChild(dismiss);

  // The gesture: a clear vertical pull on the bar, not a tap. Taps keep
  // opening the detail screen; only a deliberate downward drag dismisses.
  let dragStartY = null;
  dock.addEventListener('pointerdown', (event) => { dragStartY = event.clientY; });
  dock.addEventListener('pointermove', (event) => {
    if (dragStartY !== null && event.clientY - dragStartY > 36) {
      dragStartY = null;
      setCollapsed(true);
    }
  });
  dock.addEventListener('pointerup', () => { dragStartY = null; });
  /* No pill (D1). A dismissed bar used to leave a slim handle at the bottom
   * edge, and layout held one touch-min band under it so the target did not
   * float over live controls — a 3px miss on the kitchen once closed six
   * blinds. The band is what the board wanted back, and the way back does
   * not need chrome of its own: the status strip already carries a "N
   * playing" chip, already a control, already in the chrome row. Tapping it
   * re-opens the bar (`widgets/status.js` reads `ctx.dock`), and the strip
   * marks it `data-dock="folded"` while the bar is down. */

  const wrap = el('div', { class: 'hd-dockwrap', children: [dock, start] });
  wrap.hidden = true;

  /** The bar for a video on this screen: what it is, play/pause, stop, volume; a tap opens the player. */
  function paintVideo() {
    stopBtn.hidden = false;
    dismiss.hidden = true;
    prevBtn.hidden = true;
    nextBtn.hidden = true;
    rooms.hidden = true;
    roomsSignature = '';
    const titleText = video.title || t('nowPlaying.untitled');
    if (title.textContent !== titleText) title.textContent = titleText;
    const whereStr = t('nowPlaying.thisScreen');
    if (where.textContent !== whereStr) where.textContent = whereStr;
    paintArt(video.poster || null);
    paintProgress(video);
    syncTicker(video);
    const level = Number(video.volume);
    volume.root.hidden = !Number.isFinite(level);
    if (!volume.root.hidden) volume.setValue(Math.round(level));
    const playing = video.state !== 'paused';
    const openLabel = t('nowPlaying.openVideo', { title: isolate(titleText) });
    if (open.getAttribute('aria-label') !== openLabel) open.setAttribute('aria-label', openLabel);
    if (playing !== lastPlaying) {
      lastPlaying = playing;
      playIcon.replaceWith((playIcon = iconEl(playing ? ICONS.pause : ICONS.play, { size: 26 })));
    }
    const verb = t(playing ? 'nowPlaying.pause' : 'nowPlaying.play');
    playBtn.setAttribute('aria-label', verb);
    playBtn.setAttribute('title', verb);
    const stopWord = t('nowPlaying.stopVideo');
    stopBtn.setAttribute('aria-label', stopWord);
    stopBtn.setAttribute('title', stopWord);
  }

  function update(allStates) {
    // The dock derives its own contents, so the ignore list applies here — a
    // Tesla playing a podcast on the driveway is not what the kitchen panel is
    // for. A speaker you deliberately put a tile on is untouched.
    lastStates = allStates;
    const states = withoutIgnored(allStates);
    video = enabled() === false ? null : getWatching();
    const entityId = enabled() === false || video
      ? null
      : chooseActive(states, {
          includePaused: showWhilePaused() !== false,
          preferred: preferredPlayers() ?? [],
        });
    current = entityId;
    const subject = video ? 'video' : entityId;

    /* Silence ends the dismissed session. The bar the person slid away was
     * about *that* music; when it stops, the next thing to play is a new
     * session and gets the bar back rather than inheriting a decision made
     * about something else hours ago. A different player takes the bar for the
     * same reason — the dismissal named one, and this is not it. */
    let collapsed = false;
    // Silence ends the dismissed session outright — the next thing to start
    // is a new one and gets the bar back (the pre-existing contract).
    if (!subject && dismissedSession) remember(null);
    if (entityId && dismissedSession) {
      const [dismissedId, sizeThen] = String(dismissedSession).split('::');
      const sizeNow = groupOf(states[entityId], entityId).length;
      if (dismissedId !== entityId) {
        remember(null);
      } else if (sizeThen !== undefined && sizeNow > Number(sizeThen)) {
        // The room joined a bigger group since the dismissal — somebody
        // deliberately sent music here, and a hidden bar would be the panel
        // ignoring it. (A token from before this format has no size and keeps
        // the old absolute behavior.)
        remember(null);
      } else {
        collapsed = true;
      }
    }

    // `hidden` and a root flag, because the grid needs to know too. Only on a
    // *change*: re-laying out the board on every state batch would be a
    // reflow of the whole panel every time a track ticks forward a second.
    // A collapsed bar counts as "no dock" for the bar's own visuals AND for
    // layout: sliding it away gives the whole band back, at once, through
    // the glide. It used to keep one touch-min band for the pill that
    // brought the bar back, because a 16px target floating over the last row
    // of live controls was measured closing six blinds on the kitchen from a
    // 3px miss; the pill is gone and the strip's chip is the way back, so
    // there is nothing left to hold room for.
    // A video is never folded away: nothing on the strip would bring it back.
    const docked = Boolean(subject) && !collapsed;
    isDocked = docked;
    isCollapsed = Boolean(entityId) && collapsed;
    if (docked) {
      // Asked back mid-exit: cancel the leave rather than finishing it under
      // a bar that is supposed to be arriving.
      clearTimeout(leaveTimer);
      leaveTimer = 0;
      dock.classList.remove('is-leaving');
      dock.hidden = false;
    } else if (!dock.hidden && !dock.classList.contains('is-leaving')) {
      if (motionProfile().transforms) {
        dock.classList.add('is-leaving');
        leaveTimer = setTimeout(finishLeave, 400);
      } else {
        dock.hidden = true;
      }
    }
    // Cold start: the board named speakers and every one of them is silent —
    // not playing, not paused, not buffering. That is when the quiet Play…
    // chip stands in for the bar. It never coexists with the bar, and a
    // board with no named speakers keeps the old nothing: the chip needs
    // somewhere to send the tap.
    const scopedIds = enabled() === false ? [] : (preferredPlayers() ?? []).filter((id) => states[id]);
    /* The cold-start chip is OFF, by the user's decision, twice stated.
     *
     * "We have a weird play chip that shows up bottom right. Idk if that's
     * colliding ontop of other things? Is that a v1 remnant?" — and later, with
     * a photograph of the kitchen wall, "the old media play thing still shows in
     * the bottom right corner".
     *
     * It is not a remnant; it was a deliberate trade. The argument was that an
     * idle house should not pay a row of glass forever for a button it needs
     * twice a day, so the chip floats instead of the bar reserving a band. The
     * cost was written down at the time — "on the desk that puts the chip on top
     * of the second door of the Doors card" — and measured again today on the
     * kitchen's Cameras page, where it sits at (1856, 1034) directly over the
     * `c_kennel` camera tile. A floating affordance on a full board always lands
     * on something.
     *
     * A person who wants music has the Media tab, which is one tap away and is
     * the whole reason it exists. Read as a live control that covers a camera,
     * this loses that argument. Kept as a single flag rather than deleted, so
     * turning it back on is one word if the judgment changes. */
    const COLD_START_CHIP = false;
    const cold = COLD_START_CHIP && !subject && scopedIds.length > 0
      && !scopedIds.some((id) => ['playing', 'paused'].includes(playerPhase(states[id])));
    start.hidden = !cold;
    // No eligible player and no cold-start face, no trace at all — the wrapper
    // itself leaves; while the bar is animating out it stays for exactly that
    // long.
    wrap.hidden = !subject && dock.hidden && !cold;
    // The *layout* answer is immediate either way: the grid takes its row
    // back while the bar fades, not 140ms later. The bar's edge is the only
    // one raised here: the chip coming and going used to raise it too, as a
    // second path into the reserve, and the reserve never counted the chip
    // (index.js sizes the band from `docked` and `collapsed` alone;
    // `_dockHeight` in renderer.js says why the chip reserves nothing).
    if (root && root.classList.contains('has-dock') !== docked) {
      root.classList.toggle('has-dock', docked);
      onDockChange?.(docked);
    }
    if (!subject) {
      syncTicker(null);
      return;
    }
    if (video) {
      paintVideo();
      return;
    }
    if (!stopBtn.hidden) {
      // Back from a video: the music bar's own controls and words again.
      stopBtn.hidden = true;
      dismiss.hidden = false;
      prevBtn.hidden = false;
      nextBtn.hidden = false;
      lastPlaying = null;
    }

    const state = states[entityId];
    const attributes = state?.attributes ?? {};

    // Every write below is guarded on an actual change. A state batch that
    // moves only the progress (or nothing media-relevant at all) must produce
    // no DOM write here — the fill's scaleX is compositor-only and painted in
    // `paintProgress` — so the glass is not needlessly re-rastered once a
    // second while a song plays.
    const titleText = attributes.media_title || friendlyName(state, {}, entityId);
    if (title.textContent !== titleText) title.textContent = titleText;
    const whereStr = whereText(entityId, states);
    if (where.textContent !== whereStr) where.textContent = whereStr;

    paintArt(resolvePicture(entityId, attributes.entity_picture));

    paintProgress(state);
    syncTicker(state);

    paintRooms(states);
    // The slider follows the house unless a finger is on it (setValue refuses
    // during a drag); no reachable volume hides it rather than showing 0%.
    const volumeNow = groupAverage(volumePairs(states));
    volume.root.hidden = volumeNow === null;
    if (volumeNow !== null) volume.setValue(volumeNow);

    /* The line says what it is, and what a tap will do. The transport beside it
     * carries its own labels, so this names the track and the verb for the
     * *line*, which opens the player rather than pausing it. */
    const playing = playerPhase(state) === 'playing';
    const openLabel = `${isolate(titleText)}${playing ? ' — playing' : ' — paused'}, open the player`;
    if (open.getAttribute('aria-label') !== openLabel) open.setAttribute('aria-label', openLabel);

    // The glyph is the state: a playing player offers pause, a paused one play.
    // Swapped by replacing the path rather than toggling a class, so there is
    // exactly one place the icon is decided and it cannot drift from the label.
    // Only when the state actually flips — remounting an unchanged SVG on every
    // batch is churn the compositor holds, not a correctness need.
    if (playing !== lastPlaying) {
      lastPlaying = playing;
      playIcon.replaceWith((playIcon = iconEl(playing ? ICONS.pause : ICONS.play, { size: 26 })));
      playBtn.setAttribute('aria-label', playing ? 'Pause' : 'Play');
      playBtn.setAttribute('title', playing ? 'Pause' : 'Play');
    }
  }

  // A video starting, moving on or ending on this screen repaints the bar now,
  // not at the next state batch; the words of the screen's language follow.
  const repaint = () => update(lastStates ?? {});
  onWatching(repaint);
  loadCatalogs().then(repaint, () => {});

  return {
    root: wrap,
    update,
    get entityId() { return current; },
    /** Whether the bar is up. A collapsed or absent bar says false — including
     * one still animating its way out. What layout reserves is decided from
     * this AND `collapsed` by the reserve in index.js, which is also what
     * lets the band linger for a moment after the bar leaves. */
    get docked() { return isDocked; },
    /** Slid away with music still on: the bar is off the glass and layout
     * reserves NOTHING for it. There is no pill; the way back is the status
     * strip's playing chip, which calls `show()`. */
    get collapsed() { return isCollapsed; },
    /** Bring a dismissed bar back — the strip's chip, and nothing else, asks
     * for this. Ends the dismissal session the same way tapping the old pill
     * did, so the next state batch docks the bar again. */
    show() { setCollapsed(false); },
  };
}
