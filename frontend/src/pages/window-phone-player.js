/**
 * The phone's mini player (pages/window-phone.js): whenever anything plays, a
 * bar at the foot of the glass with the art, what it is and where, play/pause
 * and next; a tap on the rest of it opens music mode, the full player (rooms
 * with their sliders and the house's volume, up next, playlists, search, end).
 *
 * It is not a second player. The session's transport is music mode's own
 * controller (core/music-mode.js, pages/music-mode/controller.js), and with no
 * session it is the playing speaker's own media_player calls; the full player
 * is music mode itself. Music outside a session opens music mode's start view
 * with the rooms that are playing picked, so a tap carries it on as a session.
 *
 * A video playing on a wall screen (the integration's screen player, `tv`-class
 * so music skips it) takes the bar when no music plays: its title and where, play/pause and
 * stop, and a tap opens that player's own sheet (media_player.* calls, the same
 * state the Now Playing card and the dock follow).
 *
 * The page keeps the bar's height at its foot always (window.css), so the bar
 * arriving moves nothing and never covers the last row.
 */

import { el, icon as iconEl, NAME, resolvePicture, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { coverAt, getMusicMode, onMusicMode, roomsIn, sessionPhase } from '../core/music-mode.js';
import { loadCatalogs, t } from '../core/i18n.js';
import '../core/nowplaying-words.js';
import { groupOf, isWallScreen, playerPhase } from '../core/playing.js';
import { chooseActive } from '../runtime/nowplaying.js';
import { createMusicModeController } from './music-mode/controller.js';
import { musicModePress, openMusicMode } from './music-mode/index.js';
import { roomName, shareable } from './window-media.js';
import { optimistic } from './window-parts.js';
import { awayReason, houseGate } from './window-away.js';

/** A paused speaker keeps its bar this long (to press play again), then lets it go. */
export const PAUSED_KEEP_MS = 10 * 60_000;

/**
 * What the bar is about: the music mode session while it has something, else
 * the speaker playing (a group's leader), else the one this bar showed until
 * it was paused, for a while. `null`: no bar.
 */
export function miniSource(session, states, { speakers = [], kept = null, now = Date.now() } = {}) {
  if (session?.active && session.now_playing) {
    const np = session.now_playing;
    return {
      kind: 'session',
      key: 'session',
      title: np.title || np.name || 'Music',
      artist: np.artist ?? '',
      where: roomsIn(session).map((r) => isolate(r.name)).join(', '),
      playing: sessionPhase(np) === 'playing',
      image: coverAt(np.image, 120),
      rooms: roomsIn(session).map((r) => r.name),
    };
  }
  const playing = chooseActive(states, { includePaused: false, preferred: speakers });
  const wall = wallVideoIn(states);
  const music = playing && shareable(states?.[playing]) ? playing : null;
  const keptId = kept && now - kept.since < PAUSED_KEEP_MS && ['paused', 'playing'].includes(playerPhase(states?.[kept.id])) ? kept.id : null;
  // Music that plays wins; then a video that plays; then what was showing; then a paused video.
  const id = music ?? (wall?.playing ? wall.id : null) ?? keptId ?? wall?.id ?? null;
  const st = id ? states?.[id] : null;
  if (!st) return null;
  if (isWallScreen(st)) {
    const title = st.attributes?.media_title;
    if (!title && playerPhase(st) !== 'playing') return null;
    return {
      kind: 'wall',
      key: id,
      entity: id,
      title: title || t('nowPlaying.untitled'),
      artist: '',
      where: isolate(roomName(st, id)),
      playing: playerPhase(st) === 'playing',
      image: null,
      rooms: [],
    };
  }
  const a = st.attributes ?? {};
  if (!a.media_title && playerPhase(st) !== 'playing') return null;
  const members = groupOf(st, id);
  return {
    kind: 'speaker',
    key: id,
    entity: id,
    title: a.media_title || 'Playing',
    artist: a.media_artist ?? a.media_album_name ?? '',
    where: members.map((m) => isolate(roomName(states?.[m], m))).join(', '),
    playing: playerPhase(st) === 'playing',
    image: a.entity_picture ? resolvePicture(id, a.entity_picture) : null,
    rooms: members.map((m) => roomName(states?.[m], m)),
  };
}

/** The wall screens playing or holding a video: playing first, then by id. */
function wallVideoIn(states) {
  const found = Object.entries(states ?? {})
    .filter(([, st]) => isWallScreen(st) && ['playing', 'paused'].includes(playerPhase(st)))
    .map(([id, st]) => ({ id, playing: playerPhase(st) === 'playing' }))
    .sort((x, y) => (x.playing === y.playing ? x.id.localeCompare(y.id) : x.playing ? -1 : 1));
  return found[0] ?? null;
}

/** @param {object} w the window face's shared state (pages/window.js) */
export function createMiniPlayer(w) {
  const controller = createMusicModeController({ api: w.live.api, notify: (text) => w.showNote?.(text, 'warning') });
  const art = el('span', { class: 'hd-ph-mini__art', attrs: { 'aria-hidden': 'true' }, children: [iconEl(ICONS.music ?? ICONS.sensor)] });
  const title = el('b', { class: 'hd-ph-mini__title', attrs: { ...NAME } });
  const sub = el('span', { class: 'hd-ph-mini__sub' });
  // Home Assistant away: the bar grays and says why; a press says the same (window-away.js).
  const why = awayReason('hd-ph-mini__away');
  const open = el('button', {
    class: 'hd-ph-mini__open',
    attrs: { type: 'button', 'data-control': '', 'aria-haspopup': 'dialog' },
    children: [art, el('span', { class: 'hd-ph-mini__text', children: [title, sub, why] })],
    on: { click: () => openPlayer() },
  });
  let playIcon = iconEl(ICONS.pause, { size: 26 });
  const toggleBtn = el('button', {
    class: 'hd-ph-mini__btn',
    attrs: { type: 'button', 'data-control': '', 'aria-label': 'Pause' },
    children: [playIcon],
    on: { click: () => toggle() },
  });
  const nextBtn = el('button', {
    class: 'hd-ph-mini__btn',
    attrs: { type: 'button', 'data-control': '', 'aria-label': 'Next track' },
    children: [iconEl(ICONS.next, { size: 26 })],
    on: { click: () => next() },
  });
  // A wall video has no next track: it has stop.
  const stopBtn = el('button', {
    class: 'hd-ph-mini__btn',
    attrs: { type: 'button', 'data-control': '', 'aria-label': 'Stop' },
    children: [iconEl(ICONS.stop, { size: 26 })],
    on: { click: () => stopVideo() },
  });
  stopBtn.hidden = true;
  const root = el('div', {
    class: 'hd-ph-mini',
    attrs: { role: 'region', 'aria-label': 'Now playing', hidden: '' },
    children: [open, toggleBtn, nextBtn, stopBtn],
  });

  // Only a speaker's bar: a music mode session is Homeframe's own (it talks to
  // the music server itself) and stays live.
  const gate = houseGate(root, { reason: why, say: (text) => w.showNote?.(text, 'info'), needs: () => source?.kind !== 'session' && Boolean(source) });

  let source = null;
  let kept = null;
  let lastArt = null;
  const hold = optimistic();

  function paint(states = w.live.states) {
    // A speaker that was showing and is now paused stays (to press play again), for a while.
    if (source && source.kind !== 'session' && source.playing) kept = { id: source.entity, since: Date.now() };
    source = miniSource(getMusicMode(), states, { speakers: w.speakers?.() ?? [], kept });
    if (!source) {
      root.hidden = true;
      return;
    }
    root.hidden = false;
    gate.paint();
    const wall = source.kind === 'wall';
    nextBtn.hidden = wall;
    stopBtn.hidden = !wall;
    stopBtn.setAttribute('aria-label', t('nowPlaying.stopVideo'));
    if (art.dataset.wall !== String(wall)) {
      art.dataset.wall = String(wall);
      art.replaceChildren(iconEl(wall ? ICONS.mediaPlayer : (ICONS.music ?? ICONS.sensor)));
    }
    setText(title, source.title);
    setText(sub, [isolate(source.artist), source.where].filter(Boolean).join(' · '));
    open.setAttribute('aria-label', wall
      ? t('nowPlaying.openVideo', { title: isolate(source.title) })
      : `Open the player: ${isolate(source.title)}${source.where ? `, in ${source.where}` : ''}`);
    if (source.image !== lastArt) {
      lastArt = source.image;
      if (source.image) {
        // Decoded first: the old cover stays until the new one can replace it (MOT-9).
        const want = source.image;
        const img = new Image();
        img.onload = () => { if (lastArt === want) art.style.backgroundImage = `url("${want}")`; };
        img.src = want;
        art.classList.add('has-art');
      } else {
        art.style.backgroundImage = '';
        art.classList.remove('has-art');
      }
    }
    const playing = hold.shown(source.playing);
    const want = playing ? ICONS.pause : ICONS.play;
    if (playIcon.dataset.want !== String(playing)) {
      playIcon.replaceWith((playIcon = iconEl(want, { size: 26 })));
      playIcon.dataset.want = String(playing);
    }
    toggleBtn.setAttribute('aria-label', wall ? t(playing ? 'nowPlaying.pause' : 'nowPlaying.play') : (playing ? 'Pause' : 'Play'));
  }

  function toggle() {
    if (!source) return;
    const to = !hold.shown(source.playing);
    hold.press(to);
    paint();
    if (source.kind === 'session') {
      controller.toggle();
      return;
    }
    w.live.callService?.('media_player', 'media_play_pause', { target: { entity_id: source.entity } });
  }

  function stopVideo() {
    if (source?.kind !== 'wall') return;
    w.live.callService?.('media_player', 'media_stop', { target: { entity_id: source.entity } });
  }

  function next() {
    if (!source) return;
    if (source.kind === 'session') {
      controller.next();
      return;
    }
    if (source.kind === 'wall') return;
    w.live.callService?.('media_player', 'media_next_track', { target: { entity_id: source.entity } });
  }

  const playerRequest = () => [w.live, { preferRooms: source?.rooms ?? [], origin: open }];
  function openPlayer() {
    // A wall video's own sheet (title, seek, volume), not the music player.
    if (source?.kind === 'wall') { w.openMedia?.(source.entity); return; }
    openMusicMode(...playerRequest());
  }
  // Built ahead while the finger is still on the bar (./music-mode/intent.js).
  musicModePress(open, () => (source?.kind === 'wall' ? null : playerRequest()));

  const stop = onMusicMode(() => paint());
  // The words of the screen's language, when they are not English.
  loadCatalogs().then(() => paint(), () => {});
  paint();

  return {
    root,
    paint,
    destroy: () => stop(),
  };
}
