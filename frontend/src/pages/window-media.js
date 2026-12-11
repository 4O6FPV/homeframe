/**
 * Media on the window (Phase 5, Direction B): one language for every room.
 *
 *   mediaSheet  — a speaker tile's sheet: what is playing here, or where it is
 *                 playing and "Play here" / "Join"; the rooms as chips that join
 *                 and leave; Everywhere; Pause all.
 *   mediaStage  — the tablet's media mode: the same, at full size over the
 *                 album art, with the room's TV remote beside it.
 *
 * Nothing here decides what is playing: `playerPhase` (core/playing.js) is the
 * one definition, and Music Assistant's own group_members say who is joined.
 */

import { el, icon as iconEl, NAME, resolvePicture, setText } from '../core/dom.js';
import { friendlyName, isolate } from '../core/format.js';
import { t } from '../core/i18n.js';
import { ICONS } from '../core/icons.js';
import { groupOf, playerPhase } from '../core/playing.js';
import { motionProfile } from '../core/motion.js';
import { createProgressDriver } from '../core/progress.js';
import { createSlider } from '../core/slider.js';
import { followedName, getMusicMode, musicModeLabel, onMusicMode, roomsIn } from '../core/music-mode.js';
import { createMusicModeController } from './music-mode/controller.js';
import { matchRooms } from './music-mode/match.js';
import { musicModePress, openMusicMode } from './music-mode/index.js';
import { dockTimeline } from '../runtime/nowplaying.js';
import { chip, chips, closeButton, label } from './window-parts.js';
import { setBackground } from '../core/picture-bg.js';

/** Can this music move between rooms: is it Music Assistant's own queue? */
export function shareable(state) {
  const app = state?.attributes?.app_id;
  return !app || app === 'music_assistant';
}

const glyph = (name) => iconEl(ICONS[name] ?? ICONS.mediaPlayer);

/** "Living Room Speaker" -> "Living room". */
export function roomName(state, id) {
  const name = friendlyName(state, {}, id).replace(/\s+(speaker|speakers|sonos|player)$/i, '');
  return name.charAt(0) + name.slice(1).toLowerCase();
}

/**
 * Who the music is coming from, seen from `here`: here itself when it plays (or
 * is paused with something loaded), else the first speaker playing whose group
 * does not already include here, else null.
 */
export function sourceFor(here, speakers, states) {
  const phase = playerPhase(states?.[here]);
  // In a group, its leader is the source whatever it is doing this second:
  // Music Assistant lists the leader first, and reports it idle for a moment
  // while a group forms (seen joining the kitchen to the office) — read by
  // phase, a joined room looked unjoined and its chip could not leave.
  const own = groupOf(states?.[here], here);
  if (own.length > 1 && own[0] !== here && speakers.includes(own[0])) return own[0];
  if (phase === 'playing') return here;
  const leader = speakers.find((id) => id !== here && playerPhase(states?.[id]) === 'playing'
    && groupOf(states[id], id).includes(here));
  if (leader) return leader;
  // Its own paused music before anything elsewhere: the sheet is this room's,
  // and the bedroom opened on its paused song and switched itself to the
  // living room's TV sound (which cannot come here) when that came back from a
  // five-second idle (recorded 2026-10-28). The room chips show the rest.
  if (phase === 'paused') return here;
  // Music that can come here first: the living room's TV audio was chosen over
  // the office's Music Assistant music (it sorts first) and hid Play here.
  // Elsewhere only for music that could come here: another room's TV sound
  // took the kitchen's headline (and its transport) while the kitchen sat idle.
  // The room rows show every room either way.
  const playing = speakers.filter((id) => id !== here && playerPhase(states?.[id]) === 'playing');
  return playing.find((id) => shareable(states[id])) ?? null;
}

/**
 * The music mode room a speaker is, while a session runs: matched by the name
 * people know it by (the session names rooms, Home Assistant names speakers),
 * so "Kitchen speaker" is the session's Kitchen. Null when no session is on or
 * the speaker is not one of its rooms.
 */
export function sessionRoomFor(state, id, session = getMusicMode()) {
  if (!session?.active) return null;
  const names = [roomName(state, id), friendlyName(state, {}, id)];
  const [match] = matchRooms(session.rooms, names);
  if (match) return session.rooms.find((room) => room.id === match) ?? null;
  // An unavailable room is still the session's (matchRooms offers only playable ones).
  const keys = names.map((name) => name.toLowerCase());
  return session.rooms.find((room) => keys.includes(room.name.toLowerCase())) ?? null;
}

/** What each room's chip says, relative to the source. */
export function chipState(id, source, states) {
  const phase = playerPhase(states?.[id]);
  if (source && id === source) return { text: phase === 'paused' ? 'Paused' : 'Playing', on: true };
  if (source && id !== source && groupOf(states?.[source], source).includes(id)) return { text: 'Joined', on: true };
  return { text: { playing: 'Playing', paused: 'Paused', idle: 'Idle', off: 'Off' }[phase] ?? 'Off', on: false };
}

/**
 * The music half, shared by the sheet and the stage. `here` is this room's
 * speaker; `speakers` every speaker the board names (config.speakers).
 */
function createMusic(live, here, speakers, { onFind = null, onWatch = null } = {}) {
  const call = (domain, service, target, serviceData = {}) =>
    live.callService?.(domain, service, { target: { entity_id: target }, serviceData });
  /* Music mode (docs/MUSIC-MODE.md). While a session runs, its rooms join and
   * leave through it: a speaker unjoined behind its back stayed "in" the
   * session, and was never given its volume or its TV back. */
  const canMode = typeof live.api?.musicModeRooms === 'function';
  const controller = canMode ? createMusicModeController({ api: live.api, notify: live.notify ?? (() => {}) }) : null;

  // Without artwork the square holds a note, not an empty gray box (2026-10-28).
  const art = el('div', { class: 'hd-win__np-art', children: [iconEl(ICONS.music)] });
  const where = el('div', { class: 'hd-win__np-where' });
  const title = el('div', { class: 'hd-win__np-title', attrs: { ...NAME } });
  const who = el('div', { class: 'hd-win__np-who' });
  const progress = el('i');
  /* The line moves with the music, by the compositor (core/progress.js): it
   * stood still between state batches and jumped on each (a width, so a
   * layout each time), and read Home Assistant's clock while music mode's
   * screen read the session's (2026-11-26). */
  const progressDriver = createProgressDriver({ fill: progress, smooth: motionProfile().transforms });
  const playPause = chip('', () => source && call('media_player', 'media_play_pause', source), { iconName: 'pause', label: 'Play or pause' });
  const transport = el('div', {
    class: 'hd-win__np-transport',
    children: [
      chip('', () => source && call('media_player', 'media_previous_track', source), { iconName: 'previous', label: 'Previous' }),
      playPause,
      chip('', () => source && call('media_player', 'media_next_track', source), { iconName: 'next', label: 'Next' }),
    ],
  });
  // No volume of its own: every room's row has one, this room's included — a
  // second slider for the same speaker was a full-width duplicate that pushed
  // the desk's sheet past its screen (2026-10-28).
  const hint = el('div', { class: 'hd-win__np-hint' });
  const away = el('div', {
    class: 'hd-win__np-away',
    children: [
      chip('Play here', () => source && live.callService?.('music_assistant', 'transfer_queue', {
        target: { entity_id: here }, serviceData: { source_player: source, auto_play: true },
      }), { solid: true }),
      chip('Join', () => source && call('media_player', 'join', source, { group_members: [here] })),
    ],
  });
  const roomsNode = el('div', { class: 'hd-win__rooms' });
  // The group as one thing: "Playing together in 3 rooms", over the rows.
  const groupLine = el('div', { class: 'hd-win__room-group', attrs: { hidden: '', role: 'status' } });
  // Choosing something to play: the library and search (pages/music.js) for this
  // room. The window had only what was already playing: "On the desk how do I
  // search music to play?" (2026-10-28).
  const find = onFind ? chip('Find music', () => onFind(here), { iconName: 'search', solid: true }) : null;
  // And something to watch: Plex search, play on a TV, Overseerr requests — the
  // old tablet board's "Watch something" page (widgets/media-center.js), which
  // the window had left behind (2026-10-29).
  const watch = onWatch ? chip('Watch something', () => onWatch(), { iconName: 'mediaPlayer' }) : null;
  // The way into music mode from a speaker: the running session as it stands,
  // or the start view with this room picked (opened from the kitchen's
  // "Kitchen speaker" tile there was none, 2026-11-26).
  const modeRequest = () => [live, {
    preferRooms: [roomName(live.states?.[here], here), friendlyName(live.states?.[here], {}, here)],
  }];
  const mode = canMode ? chip('Music mode', () => openMusicMode(...modeRequest()), { iconName: 'music' }) : null;
  if (mode) {
    mode.classList.add('hd-win__np-mode');
    // Built ahead while the finger is still on it (./music-mode/intent.js).
    musicModePress(mode, modeRequest);
  }
  const modeText = mode?.querySelector('span');
  // Beside play/pause, not under the rooms: on the tablet four rooms pushed
  // the last row below the sheet's fold (realgeom, 2026-10-29).
  const choose = find || watch || mode ? chips([find, mode, watch], 'hd-win__np-choose') : null;
  const actions = chips([
      chip('Everywhere', () => {
        // In music mode, everywhere is the session's: every room it can play in.
        if (controller && getMusicMode().active) {
          controller.start('all');
          return;
        }
        if (source) call('media_player', 'join', source, { group_members: speakers.filter((id) => id !== source) });
      }),
      chip('Pause all', () => {
        const playing = speakers.filter((id) => playerPhase(live.states?.[id]) === 'playing');
        if (playing.length) call('media_player', 'media_pause', playing);
      }),
  ]);
  const root = el('div', {
    class: 'hd-win__music',
    children: [
      el('div', { class: 'hd-win__np', children: [art, el('div', { class: 'hd-win__np-text', children: [where, title, who, el('div', { class: 'hd-win__np-progress', children: [progress] })] })] }),
      away,
      hint,
      el('div', { class: 'hd-win__np-row', children: [transport, choose] }),
      label('Rooms'),
      groupLine,
      roomsNode,
      actions,
    ],
  });

  let source = null;
  let group = null;
  let latest = {};
  const rows = new Map();

  /** The one thing a room's row offers, from where the music is now. */
  function roomAction(id, states) {
    const st = states?.[id];
    const room = controller ? sessionRoomFor(st, id) : null;
    if (room) {
      if (room.in) return { label: 'Leave', joined: true, run: () => controller.setRoom(room.id, false) };
      return room.available ? { label: 'Join', joined: false, run: () => controller.setRoom(room.id, true) } : null;
    }
    const group = source ? groupOf(states?.[source], source) : [];
    // In the music but not leading it: it can leave.
    if (source && id !== source && group.includes(id)) {
      return { label: 'Leave', joined: true, run: () => call('media_player', 'unjoin', id) };
    }
    // Its own music, that could come here: move it here.
    if (id !== here && playerPhase(st) === 'playing' && shareable(st) && !groupOf(st, id).includes(here)) {
      return {
        label: 'Here',
        joined: false,
        run: () => live.callService?.('music_assistant', 'transfer_queue', {
          target: { entity_id: here }, serviceData: { source_player: id, auto_play: true },
        }),
      };
    }
    // Quiet, and there is music it can join (not a TV's sound).
    if (source && id !== source && !['playing', 'unavailable'].includes(playerPhase(st)) && shareable(states?.[source])) {
      return { label: 'Join', joined: false, run: () => call('media_player', 'join', source, { group_members: [id] }) };
    }
    return null;
  }

  function roomRow(id) {
    const name = el('b');
    const status = el('span');
    const play = chip('', () => call('media_player', 'media_play_pause', id), { iconName: 'play', label: 'Play or pause' });
    play.classList.add('is-round');
    const volume = createSlider({
      value: 0,
      label: 'Volume',
      onCommit: (value) => {
        // A room in music mode keeps its level through the session, which
        // remembers it for the reset (and the global level's balance).
        const room = controller ? sessionRoomFor(latest?.[id], id) : null;
        if (room?.in) controller.setVolume(value, room.id);
        else call('media_player', 'volume_set', id, { volume_level: value / 100 });
      },
    });
    volume.root.classList.add('hd-win__room-volume');
    // Decided at the tap from the newest states, not the paint's.
    const action = chip('', () => {
      // A room that cannot join keeps its button, held, and says why on its row.
      if (action.hasAttribute('data-cant')) return;
      roomAction(id, latest)?.run();
    });
    action.classList.add('hd-win__room-action');
    const node = el('div', {
      class: 'hd-win__room',
      children: [el('div', { class: 'hd-win__room-text', children: [name, status] }), play, volume.root, action],
    });
    return { node, name, status, play, volume, action };
  }

  let stopMode = null;
  const api = {
    root,
    destroy() {
      stopMode?.();
      stopMode = null;
      progressDriver.destroy();
    },
    paint(states) {
      source = sourceFor(here, speakers, states);
      const session = getMusicMode();
      const hereRoom = controller ? sessionRoomFor(states?.[here], here, session) : null;
      if (mode) {
        const followed = followedName(session);
        const text = followed ? t('music.follow.chip', { name: followed })
          : session.active ? musicModeLabel(session) : 'Music mode';
        if (modeText && modeText.textContent !== text) modeText.textContent = text;
        mode.setAttribute('aria-pressed', String(session.active));
      }
      const st = source ? states?.[source] : null;
      const a = st?.attributes ?? {};
      const picture = a.entity_picture ? resolvePicture(source, a.entity_picture) : null;
      // Decoded before it is drawn, never an empty square then the cover (core/picture-bg.js).
      setBackground(art, picture);
      art.classList.toggle('is-empty', !picture);
      // Nothing playing: no empty square where the cover would be.
      art.hidden = !source;
      // Nothing playing: no empty progress line (it cost the desk's sheet its last row).
      progress.parentElement.hidden = !source;
      root.dataset.art = picture ?? '';
      const members = source ? groupOf(st, source).filter((id) => speakers.includes(id)) : [];
      // Drawn only: each room's name isolated from the " · " between them.
      const rooms = (members.length ? members : source ? [source] : []).map((id) => isolate(roomName(states?.[id], id)));
      const sessionNames = roomsIn(session).map((room) => isolate(room.name));
      setText(where, hereRoom?.in && sessionNames.length ? `Music mode · ${sessionNames.join(' · ')}`
        : !source ? isolate(roomName(states?.[here], here))
        : source === here || members.includes(here) ? rooms.join(' · ')
        : `Playing in ${rooms.join(' · ')}`);
      setText(title, a.media_title ?? (source ? '' : 'Nothing playing'));
      setText(who, [a.media_artist, a.media_album_name].filter(Boolean).map(isolate).join(' · '));
      // Where the track is now: music mode's clock when this is the session's
      // track, else Home Assistant's report carried by its timestamp.
      progressDriver.set(st ? dockTimeline(st, session) : null);
      const phaseIcon = playerPhase(st) === 'playing' ? 'pause' : 'play';
      if (playPause.dataset.icon !== phaseIcon) {
        playPause.dataset.icon = phaseIcon;
        playPause.replaceChildren(glyph(phaseIcon));
      }
      // Only Music Assistant's own music moves between rooms: a speaker playing
      // the TV's audio (or AirPlay, Spotify Connect) accepted a join and did
      // nothing (tried on the living room's Arc). No dead buttons.
      const movable = shareable(st);
      // In music mode, this room joins through its row (the session's Join):
      // "Play here" would pull the house's queue out of the session.
      away.hidden = !source || !movable || source === here || members.includes(here) || Boolean(hereRoom);
      transport.hidden = !source;
      latest = states;
      // Every room, built once and painted in place: rebuilt on each batch, a
      // row (and the volume under a finger) would be torn out mid-touch.
      for (const id of speakers) {
        let row = rows.get(id);
        if (!row) {
          row = roomRow(id);
          rows.set(id, row);
          roomsNode.append(row.node);
        }
        const st = states?.[id];
        const phase = playerPhase(st);
        const sessionRoom = controller ? sessionRoomFor(st, id, session) : null;
        const c = sessionRoom?.in ? { text: 'Music mode', on: true } : chipState(id, source, states);
        setText(row.name, `${isolate(roomName(st, id))}${id === here ? ' · here' : ''}`);
        const active = phase === 'playing' || phase === 'paused';
        // A soundbar on its TV input reports "playing" with the TV off: it reads as
        // the tile does, "TV sound", and gets no pause button (2026-10-28).
        const tvSound = active && !shareable(st);
        const playingTitle = active ? st?.attributes?.media_title : '';
        setText(row.status, tvSound ? 'TV sound' : playingTitle ? `${c.text} · ${isolate(playingTitle)}` : c.text);
        row.node.classList.toggle('is-in', c.on);
        row.node.classList.toggle('is-here', id === here);
        row.play.hidden = !active || tvSound;
        const icon = phase === 'playing' ? 'pause' : 'play';
        if (row.play.dataset.icon !== icon) {
          row.play.dataset.icon = icon;
          row.play.replaceChildren(glyph(icon));
        }
        const level = st?.attributes?.volume_level;
        row.volume.root.hidden = typeof level !== 'number';
        if (typeof level === 'number') row.volume.setValue(Math.round(level * 100));
        const action = roomAction(id, states);
        // The group control's words and reasons load after the first paint (./window-media-group.js).
        const why = group && !action ? group.cannotJoin(id, states, { here, source, shareable }) : null;
        row.action.hidden = !action && !why;
        if (action) setText(row.action, action.label);
        if (group && (action || why)) group.paintAction(row, action, why, roomName(st, id));
        row.node.classList.toggle('is-cant', Boolean(why));
      }
      // The group, as one thing playing in several rooms.
      const together = members.length;
      groupLine.hidden = !group || together < 2;
      if (group && together >= 2) setText(groupLine, group.groupText(together));
      // Everywhere and Pause all need music that can move; an empty row is no row.
      actions.hidden = !source || !movable;
      setText(hint, group && source && !movable ? group.hintText(roomName(st, source), a) : '');
    },
  };
  // A session starting, ending or changing rooms repaints the sheet at once,
  // not at the next state batch.
  if (controller) stopMode = onMusicMode(() => api.paint(latest));
  // The group words (in this screen's language) arrive after the first paint; paint again with them.
  import('./window-media-group.js').then(async (m) => { await m.speakerWords(); group = m; api.paint(latest); }).catch(() => {});
  return api;
}

export function mediaSheet(live, here, speakers, options = {}) {
  const music = createMusic(live, here, speakers, options);
  return { root: music.root, paint: (states) => music.paint(states), destroy: () => music.destroy() };
}

/* --- the room's TV, beside the music ------------------------------------- */

const DPAD = [
  [null, 'up', null],
  ['left', 'ok', 'right'],
  [null, 'down', null],
];

/** The last answer per room: a sheet opened again draws complete at once. */
const lastTv = new Map();

export function createRemote(live, room, volumeEntity, wanted = null) {
  const status = el('div', { class: 'hd-win__tv-status' });
  // Its own class reserves two rows of buttons (window.css): filled when the
  // TV answered, the row grew and the whole sheet jumped (desk, 2026-10-28).
  const apps = chips([], 'hd-win__tv-apps');
  const press = (key) => live.api?.roomTvKey?.(room, key)?.catch?.(() => {});
  const pad = el('div', {
    class: 'hd-win__dpad',
    children: DPAD.flat().map((key) => (key
      ? el('button', {
          class: ['hd-win__dpad-key', `is-${key}`],
          attrs: { type: 'button', 'data-control': '', 'aria-label': { up: 'Up', down: 'Down', left: 'Left', right: 'Right', ok: 'OK' }[key] ?? key },
          children: key === 'ok' ? [el('span', { text: 'OK' })] : [glyph(key === 'up' ? 'chevronUp' : key === 'down' ? 'chevronDown' : 'chevronLeft')],
          on: { click: () => press(key) },
        })
      : el('span'))),
  });
  const volume = volumeEntity
    ? chips([
        label('Volume'),
        chip('−', () => live.callService?.('media_player', 'volume_down', { target: { entity_id: volumeEntity } }), { label: 'Quieter' }),
        chip('+', () => live.callService?.('media_player', 'volume_up', { target: { entity_id: volumeEntity } }), { label: 'Louder' }),
      ], 'hd-win__tv-volume')
    : null;
  const nav = chips([
    chip('Back', () => press('back')),
    chip('Home', () => press('home')),
    chip('', () => press('playpause'), { iconName: 'play', label: 'Play or pause' }),
  ], 'hd-win__tv-nav');
  const root = el('section', {
    class: 'hd-win__tv',
    children: [label('TV'), status, pad, nav, apps, ...(volume ? [volume] : [])],
  });
  let last = null;
  const paint = () => {
    status.textContent = !last ? 'Not reachable'
      : !last.online || last.asleep ? 'Off'
      : last.screensaver ? 'Showing photos'
      : last.home ? 'Home screen'
      : last.foreground_label || 'On';
    // The board's own pick, in its order, when it names them: the TV lists
    // every package it has, utilities included.
    const list = Array.isArray(wanted) && wanted.length
      ? wanted.map((label) => (last?.apps ?? []).find((a) => a.label.toLowerCase() === String(label).toLowerCase())).filter(Boolean)
      : (last?.apps ?? []);
    const names = list.slice(0, 4).map((app) => app.package).join('|');
    if (apps.dataset.apps === names) return;
    apps.dataset.apps = names;
    apps.replaceChildren(...list.slice(0, 4).map((app) =>
      chip(app.label, () => live.api?.roomTvLaunch?.(room, app.package)?.catch?.(() => {}))));
  };
  if (lastTv.has(room)) {
    last = lastTv.get(room);
    paint();
  }
  return {
    root,
    // The pieces, for a sheet that arranges them itself (window-sheets.js tvSheet).
    parts: { status, pad, nav, apps },
    /** What the box last said, or null. */
    get last() { return last; },
    /** Whether the TV is in use: on and in an app, not on its home screen. */
    get active() {
      return Boolean(last?.online && !last.asleep && !last.home && !last.screensaver && last.foreground);
    },
    async refresh() {
      try {
        last = await live.api?.roomTv?.(room);
      } catch {
        last = null;
      }
      if (last) lastTv.set(room, last);
      paint();
      return last;
    },
  };
}

/**
 * The tablet's media mode. `config.media` = { entity, tv_room, tv_volume, tv_apps }.
 * `tv_apps` (labels) picks and orders the app buttons. Returns { root, remote,
 * paint(states), active(states), refresh() }.
 */
export function mediaStage(live, media, speakers, { onClose, onFind = null, onWatch = null }) {
  const music = createMusic(live, media.entity, speakers, { onFind, onWatch });
  const remote = media.tv_room ? createRemote(live, media.tv_room, media.tv_volume, media.tv_apps) : null;
  const backdrop = el('div', { class: 'hd-win__stage-art' });
  const close = closeButton(() => onClose?.(), 'Back to the room');
  const root = el('div', {
    class: ['hd-win__stage', remote ? 'has-tv' : null],
    children: [backdrop, close, music.root, ...(remote ? [remote.root] : [])],
  });
  return {
    root,
    remote,
    paint(states) {
      music.paint(states);
      const art = music.root.dataset.art;
      setBackground(backdrop, art);
    },
    /** Music playing for this room, or its TV in an app. */
    active(states) {
      const source = sourceFor(media.entity, speakers, states);
      const here = source && (source === media.entity || groupOf(states?.[source], source).includes(media.entity));
      // Music counts; the TV's own sound counts only through the TV itself. The
      // living room's Arc reports "playing TV Audio" whenever it sits on the TV
      // input, TV off included, and held the tablet in media mode, room tiles
      // hidden, all day (2026-10-28).
      const music = here && playerPhase(states?.[source]) === 'playing' && shareable(states?.[source]);
      return Boolean(music || remote?.active);
    },
    refresh: () => remote?.refresh(),
  };
}
