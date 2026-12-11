/**
 * Music mode — the screen (docs/MUSIC-MODE.md, §Surfaces · Web).
 *
 * One house queue in any set of rooms, controlled from here exactly as from
 * the TV: big art over a soft blurred-art backdrop, what is playing, a live
 * progress bar with seek, the transport, room chips that add and drop rooms at
 * once, per-room and global volume, up next, search, playlists, lyrics when
 * there are any, and "End music mode" behind a confirm that says what it
 * resets.
 *
 * Everything on it is painted from the session view (core/music-mode.js), so
 * a tap here, a tap on another panel and a voice command all arrive the same
 * way and two open screens are identical. How much of it stands is the
 * surface's (./tier.js).
 */

// The screen's own stylesheet, fetched with it: the start-up bundle carries
// neither (NFR-2, core/lazy.js).
import sheetUrl from './view.css?url';
import { el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { inlineStep, t } from '../../core/i18n.js';
import { ICONS } from '../../core/icons.js';
import {
  coverAt,
  getMusicMode,
  musicModeKnown,
  onMusicMode,
  roomsIn,
  sessionPhase,
} from '../../core/music-mode.js';
import { lazySheet } from '../../core/lazy.js';
import { musicAccess, onMusicAccess } from '../../core/music-access.js';
import { createMusicModeController } from './controller.js';
import { matchRooms } from './match.js';
import { createFinders } from './find.js';
import { createFollow } from './follow.js';
import { createScreenSound, createScreenSoundStart } from './screen-sound.js';
import { musicWords } from '../music/words.js';
import { createLyrics, lyricsOf } from './lyrics.js';
import { createActionSheet, iconButton, textButton } from './parts.js';
import { createPlayer } from './player.js';
import { createQueue, rowsInView } from './queue.js';
import { createRoomChips, createRoomLevels, createRoomList } from './rooms.js';
import { createHouseChip } from '../music/room-chip.js';
import { musicModeTier, readSurface } from './tier.js';

/* Here for the screen's tests and older imports; it lives in ./match.js so the
 * board's own callers do not pull this screen into the start-up bundle. */
export { matchRooms };

/**
 * The screen's stylesheet, linked once; settles when it applies (screen.js
 * waits for it). With it, the words of "a screen's sound" (./screen-sound.js,
 * i18n/<tag>/music.json) in this screen's language: English is in this chunk.
 */
export const styles = () => Promise.all([lazySheet(sheetUrl), musicWords()]);

export const END_MESSAGE =
  'Playback stops in every room, the rooms are ungrouped, each room’s volume goes back to where it was before, and any TV goes back to what it was doing.';

/** The rooms in a phone's head chip: "Office", "Office + Bedroom", "Kitchen + 3 more". */
export function roomsSummary(names) {
  if (!names.length) return 'No rooms';
  if (names.length <= 2) return names.join(' + ');
  return `${names[0]} + ${names.length - 1} more`;
}

/** With the session already known, the screen's own check of it waits at most this long (idle time first). */
const REFRESH_LATER_MS = 1500;

/** The backdrop canvas's side, in pixels: the cover is a blur of color, not a picture. */
const BACKDROP_PX = 48;

/**
 * The cover, blurred on a small offscreen canvas, into the backdrop picture —
 * once it has decoded, and only if it is still the one wanted (`current`).
 * The old one stays until then, as the art does. The backdrop shows once
 * something is drawn. A cover that cannot be drawn (it failed, or the canvas
 * is not there) is shown as it is, unblurred, rather than not at all.
 */
function drawBackdrop(picture, src, current) {
  const img = new Image();
  img.decoding = 'async';
  img.src = src;
  const show = (url) => {
    if (!current()) return;
    picture.src = url;
    picture.parentElement.hidden = false;
  };
  const draw = () => {
    if (!current()) return;
    try {
      const canvas = globalThis.document.createElement('canvas');
      const n = BACKDROP_PX;
      canvas.width = n;
      canvas.height = n;
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('no 2d context');
      // A blur that matches the old CSS one at this size, and the same
      // saturation; drawn a little past the edges so the blur has color
      // to take in there, not transparency.
      ctx.filter = 'blur(1px) saturate(1.3)';
      ctx.drawImage(img, -3, -3, n + 6, n + 6);
      show(canvas.toDataURL('image/png'));
    } catch {
      show(src);
    }
  };
  (typeof img.decode === 'function' ? img.decode() : Promise.reject(new Error('no decode'))).then(draw, () => {
    if (img.complete && img.naturalWidth) draw();
    else img.addEventListener('load', draw, { once: true });
  });
}

/**
 * @param {object} options
 * @param {object} options.api the runtime api (runtime/api.js)
 * @param {Function} [options.notify]
 * @param {object} [options.surface] the tier signals (./tier.js readSurface)
 * @param {string[]} [options.preferRooms] rooms to preselect when starting, by id or name
 * @param {object} [options.startItem] something to play when the session starts here
 */
export function createMusicModeView({
  api,
  notify = () => {},
  surface = null,
  preferRooms = [],
  startItem = null,
  controller = createMusicModeController({ api, notify }),
  onClose = null,
} = {}) {
  const root = el('div', { class: 'hd-mm', attrs: { 'aria-label': 'Music mode' } });
  let tier = null;
  let parts = null;
  let unsubscribe = null;
  let ticker = 0;
  /** The rooms picked on the start view, kept across repaints. */
  let picked = null;
  /** The first read failed and nothing has arrived since. */
  let readFailed = false;
  /* This screen saw the session on, then off: it says so ("Music mode ended")
   * instead of quietly turning into the start view. */
  let sawActive = false;
  let ended = false;

  /** What the surface said at the last read: the glass's size for up next's first rows. */
  let seen = null;
  const readTier = () => {
    seen = (typeof surface === 'function' ? surface() : surface ?? readSurface()) ?? {};
    return musicModeTier(seen);
  };

  function build() {
    parts?.destroy();
    tier = readTier();
    /* What this screen may do with the music (#67): a guest's ("queue only")
     * sees what plays and the queue and adds songs; none of the controls that
     * change the music are drawn (the server refuses them anyway). */
    const access = musicAccess();
    const limited = access.level !== 'full';
    const canAdd = access.level === 'queue';
    root.dataset.music = access.level;
    Object.assign(root.dataset, {
      layout: tier.layout,
      columns: String(tier.columns),
      backdrop: String(tier.backdrop),
      motion: String(tier.motion),
    });
    root.style.zoom = tier.zoom === 1 ? '' : String(tier.zoom);
    if (tier.zoom === 1) root.style.removeProperty('--mm-zoom');
    else root.style.setProperty('--mm-zoom', String(tier.zoom));

    // --- the backdrop: the cover, tiny and upscaled, which is most of the blur for free.
    /* Blurred once, on a canvas the size of a thumbnail, and shown as a plain
     * picture (not the canvas: a canvas is its own composited layer, and the
     * scrim over it and the whole screen then became layers of their own,
     * one more full-glass raster). A CSS blur(36px) on the full-screen cover was a full-glass filter
     * rastered with the screen on every open: half or more of the open's GPU
     * raster with a session playing, in single tasks of 43-70 ms that held
     * the frames (kitchen Pi 5, CDP traces, 2026-11-28). */
    const backdropImg = tier.backdrop ? el('img', { class: 'hd-mm__backdropimg', attrs: { alt: '', decoding: 'async' } }) : null;
    const backdrop = backdropImg ? el('div', { class: 'hd-mm__backdrop', attrs: { 'aria-hidden': 'true' }, children: [backdropImg] }) : null;
    /* Drawn only once there is a cover to blur. Without one (the start view,
     * a track with no art) it was a full-screen fixed layer of nothing but
     * its scrim, rastered with the screen: ~60 of the ~140 ms of GPU raster
     * in music mode's open, the frame after the first one waiting on it
     * (bedroom Pi 5, CDP traces, 2026-11-28). */
    if (backdrop) backdrop.hidden = true;

    const phone = tier.layout === 'phone';
    // The phone's menus (a queue row's verbs, the head's ⋯), inside this screen.
    // While a menu or the confirm is up on a phone, what is under it is inert:
    // out of reach of a finger, the keyboard and a screen reader (aria-modal).
    let inner = null;
    const holdUnder = (on) => { inner?.toggleAttribute('inert', on); };
    const sheet = phone ? createActionSheet({ onToggle: holdUnder }) : null;

    // --- the head: where it is playing, and the way to end it. On a phone:
    // close, the rooms as one chip (it opens the rooms), and ⋯ with End.
    const where = el('p', { class: 'hd-mm__where' });
    const guestNote = limited
      ? el('p', { class: 'hd-mm__guest', text: canAdd ? t('music.guest.note') : t('music.guest.noMusic') })
      : null;
    const endButton = textButton('End music mode', () => askEnd(), 'hd-mm__end');
    const closeButton = phone ? iconButton('chevronDown', 'Close music mode', () => onClose?.(), { className: 'hd-mm__close' }) : null;
    const roomsText = el('span', { class: 'hd-mm__roomstext' });
    const roomsButton = phone ? el('button', {
      class: 'hd-mm__roomsbtn',
      attrs: { type: 'button', 'aria-haspopup': 'true' },
      children: [iconEl(ICONS.speaker, { size: 18 }), roomsText, iconEl(ICONS.chevronDown, { size: 16 })],
      on: { click: (event) => { event.stopPropagation(); showPane('rooms'); } },
    }) : null;
    // Its own class first: the crawl (tools/uiqa/crawl/engine.py) knows a way back by it.
    if (closeButton) closeButton.className = 'hd-mm__close hd-mm__btn';
    const menuButton = phone && !limited ? iconButton('dotsVertical', 'More: end music mode', () => openMenu(), { className: 'hd-mm__menubtn' }) : null;
    const head = el('div', {
      class: 'hd-mm__head',
      children: phone
        ? (limited ? [closeButton, guestNote] : [closeButton, roomsButton, menuButton])
        : (limited ? [where, guestNote] : [where, endButton]),
    });

    // --- the start view, for a session that is not running.
    const startTitle = el('h3', { class: 'hd-mm__starttitle', text: 'Music mode' });
    const startNote = el('p', { class: 'hd-mm__startnote' });
    const startChips = createRoomChips({
      label: 'Rooms to play in',
      onToggle: (room) => {
        picked = new Set(picked ?? []);
        if (picked.has(room.id)) picked.delete(room.id);
        else picked.add(room.id);
        paint(getMusicMode());
      },
    });
    const everyRoom = createHouseChip({
      text: 'Every room',
      onClick: () => { picked = new Set(getMusicMode().rooms.filter((r) => r.available).map((r) => r.id)); paint(getMusicMode()); },
    });
    const startButton = el('button', {
      class: 'hd-mm__startbtn',
      attrs: { type: 'button' },
      text: 'Start music mode',
      on: { click: () => start() },
    });
    // A wall screen's sound, started with nothing playing yet, in the rooms
    // picked here (./screen-sound.js): shown only where the household turned
    // it on and a screen can.
    const startSound = limited || tier.layout === 'minimal' ? null
      : createScreenSoundStart({ controller, rooms: () => [...(picked ?? [])] });
    const startView = el('div', {
      class: 'hd-mm__start',
      // A guest cannot start the music: the start view only says so.
      children: limited
        ? [startTitle, startNote]
        : [startTitle, startNote, startChips.root, el('div', { class: 'hd-mm__startacts', children: [everyRoom, startButton] }), startSound?.root],
    });

    // --- the live view.
    // A phone's lyrics are one tap from the title (its tab bar has no room for a sixth).
    const lyricsButton = phone
      ? iconButton('textBox', 'Lyrics', () => showPane(paneKey === 'lyrics' ? '' : 'lyrics'), { className: 'hd-mm__lyricsbtn' })
      : null;
    const player = createPlayer({ controller, layout: tier.layout, motion: tier.motion, aside: lyricsButton, limited });
    const chips = tier.layout === 'minimal' || phone || limited ? null : createRoomChips({
      label: 'Rooms playing',
      onToggle: (room) => controller.setRoom(room.id, !room.in),
    });
    const levels = tier.layout === 'minimal' || limited ? null : phone ? createRoomList({ controller }) : createRoomLevels({ controller });
    // "Follow me": shown only where the household turned it on (./follow.js).
    const follow = tier.layout === 'minimal' || limited ? null : createFollow({ controller });
    // A wall screen's sound as the source: the same (./screen-sound.js).
    const screenSound = tier.layout === 'minimal' || limited ? null : createScreenSound({ controller });
    // Up next builds what can be in view with the screen (the rest comes after, ./queue.js).
    const queue = tier.layout === 'minimal' ? null : createQueue({
      controller,
      menu: sheet,
      firstRows: () => rowsInView({ height: seen?.height, scale: seen?.scale, zoom: tier?.zoom }),
      readOnly: limited,
      badges: !limited,
    });
    const finders = tier.layout === 'minimal' || access.level === 'none' ? null
      : createFinders({ api, controller, notify, guest: canAdd ? { playNext: access.playNext } : null });
    const lyrics = tier.layout === 'minimal' ? null : createLyrics();

    const panes = queue
      ? {
          ...(phone ? { now: { label: 'Playing', icon: 'music', node: null } } : {}),
          queue: { label: 'Up next', icon: 'queue', node: queue.root },
          ...(levels ? { rooms: { label: 'Rooms', icon: 'speaker', node: el('div', { class: 'hd-mm__roomspane', children: [levels.root] }) } } : {}),
          // A phone's keyboard is not raised by a tab: the field is one more tap.
          ...(finders ? { search: { label: canAdd ? t('music.guest.addSongs') : 'Search', icon: 'search', node: finders.search.root, onShow: () => { if (!phone) finders.search.focus(); } } } : {}),
          ...(finders?.playlists ? { playlists: { label: 'Playlists', icon: 'playlists', node: finders.playlists.root, onShow: () => finders.playlists.show() } } : {}),
          lyrics: { label: 'Lyrics', node: lyrics.root },
        }
      : {};
    // Full stands a pane open; compact opens one over the player on a tap; a
    // phone's tab bar always names one, now playing included.
    let paneKey = tier.layout === 'full' ? 'queue' : '';
    const tabs = el('div', { class: 'hd-mm__tabs', attrs: { role: 'tablist', 'aria-label': 'Music mode' } });
    const tabButtons = {};
    const paneNodes = Object.entries(panes).filter(([, pane]) => pane.node);
    for (const [key, pane] of Object.entries(panes)) {
      if (pane.node) {
        pane.node.classList.add('hd-mm__pane');
        pane.node.setAttribute('role', 'tabpanel');
        pane.node.id = `hd-mm-pane-${key}`;
      }
      tabButtons[key] = el('button', {
        class: 'hd-mm__tab',
        attrs: { type: 'button', role: 'tab', ...(pane.node ? { 'aria-controls': pane.node.id } : { 'aria-controls': 'hd-mm-now' }) },
        children: phone ? [iconEl(ICONS[pane.icon], { size: 22 }), el('span', { text: pane.label })] : null,
        text: phone ? undefined : pane.label,
        on: {
          click: () => {
            if (phone) showPane(key === 'now' ? '' : key);
            else showPane(paneKey === key && tier.layout !== 'full' ? '' : key);
          },
        },
      });
      tabs.append(tabButtons[key]);
    }
    if (phone && tabButtons.lyrics) tabButtons.lyrics.hidden = true;
    const backToPlayer = textButton('← Now playing', () => showPane(''), 'hd-mm__backtoplayer');
    const panel = queue
      ? el('section', {
          class: 'hd-mm__panel',
          // Full: the tabs head the panel. Compact: they stand under the
          // player, and the open pane offers the way back to it.
          children: [
            ...(phone ? [] : [tier.layout === 'full' ? tabs : backToPlayer]),
            ...paneNodes.map(([, pane]) => pane.node),
          ],
        })
      : null;

    function showPane(wanted) {
      const key = wanted && panes[wanted]?.node ? wanted : '';
      paneKey = key;
      root.dataset.pane = key || 'none';
      for (const [k, pane] of Object.entries(panes)) {
        const on = k === key || (phone && k === 'now' && !key);
        if (pane.node) pane.node.hidden = k !== key;
        tabButtons[k].setAttribute('aria-selected', String(on));
        tabButtons[k].tabIndex = on || (!phone && !key && k === 'queue') ? 0 : -1;
      }
      if (panel) panel.hidden = !key;
      if (phone) {
        playerCol.hidden = Boolean(key);
        // Each pane opens at its top, as a tab's page does.
        if (panel) panel.scrollTop = 0;
        lyricsButton?.setAttribute('aria-pressed', String(key === 'lyrics'));
      }
      if (key) panes[key].onShow?.();
    }
    // Arrow keys move along the tabs, as a tablist does.
    tabs.addEventListener('keydown', (event) => {
      const keys = Object.keys(panes).filter((k) => !tabButtons[k].hidden);
      const at = keys.indexOf(paneKey || (phone ? 'now' : 'queue'));
      // Along the tabs as they read: right to left, ArrowLeft is the next one.
      const step = inlineStep(event.key);
      if (!step) return;
      event.preventDefault();
      const next = keys[(at + step + keys.length) % keys.length];
      showPane(next === 'now' ? '' : next);
      tabButtons[next].focus();
    });

    const playerCol = el('div', {
      class: 'hd-mm__col',
      attrs: phone ? { id: 'hd-mm-now' } : {},
      children: [player.root, chips?.root, follow?.root, screenSound?.root, queue && tier.layout !== 'full' && !phone ? tabs : null],
    });
    // A phone: the middle (now playing, or the pane, which alone scrolls) over the tab bar.
    const live = el('div', { class: 'hd-mm__live', children: phone ? [playerCol, panel, tabs] : [playerCol, panel] });

    // --- the confirm, inside the screen so it needs no second overlay layer.
    const confirmEnd = el('button', {
      class: 'hd-mm__danger',
      attrs: { type: 'button' },
      text: 'End music mode',
      on: { click: () => { closeConfirm(); controller.end(); } },
    });
    const confirmKeep = textButton('Keep playing', () => closeConfirm());
    const confirm = el('div', {
      class: 'hd-mm__confirm',
      attrs: { role: 'alertdialog', 'aria-modal': 'true', 'aria-labelledby': 'hd-mm-confirm-title', 'aria-describedby': 'hd-mm-confirm-text' },
      children: [
        el('div', {
          class: 'hd-mm__confirmbox',
          children: [
            el('h3', { attrs: { id: 'hd-mm-confirm-title' }, text: 'End music mode?' }),
            el('p', { attrs: { id: 'hd-mm-confirm-text' }, text: END_MESSAGE }),
            el('div', { class: 'hd-mm__confirmacts', children: [confirmKeep, confirmEnd] }),
          ],
        }),
      ],
      on: {
        keydown: (event) => {
          // Escape closes the question, not the screen under it.
          if (event.key === 'Escape') {
            event.stopPropagation();
            event.preventDefault();
            closeConfirm();
          }
        },
        click: (event) => { if (event.target === confirm) closeConfirm(); },
      },
    });
    confirm.hidden = true;
    function askEnd() {
      confirm.hidden = false;
      if (phone) holdUnder(true);
      confirmKeep.focus({ preventScroll: true });
    }
    function closeConfirm() {
      confirm.hidden = true;
      if (phone) holdUnder(false);
      (phone ? menuButton : endButton).focus({ preventScroll: true });
    }
    function openMenu() {
      const session = getMusicMode();
      const upcoming = Math.max(0, (session.queue?.items?.length ?? 0) - (Number(session.queue?.index) || 0) - 1);
      sheet.open({
        title: 'Music mode',
        from: menuButton,
        actions: [
          { key: 'rooms', label: 'Rooms and volume', act: () => showPane('rooms') },
          upcoming > 0 && { key: 'clear', label: 'Clear up next', act: () => controller.clearQueue() },
          { key: 'end', label: 'End music mode…', act: () => askEnd(), danger: true },
        ],
      });
    }

    inner = el('div', { class: 'hd-mm__inner', children: [head, startView, live] });
    root.replaceChildren(...[backdrop, inner, limited ? null : confirm, sheet?.root].filter(Boolean));
    showPane(paneKey);

    let backdropKey;
    parts = {
      paint(session) {
        const active = session.active;
        if (active) {
          sawActive = true;
          ended = false;
        } else if (sawActive) {
          ended = true;
        }
        root.dataset.active = String(active);
        root.dataset.ended = String(ended);
        startView.hidden = active;
        live.hidden = !active;
        endButton.hidden = !active || limited;
        const names = roomsIn(session).map((room) => isolate(room.name)); // drawn only
        const whereText = active
          ? (names.length ? `Playing in ${names.join(', ')}` : 'No rooms playing')
          : '';
        if (where.textContent !== whereText) where.textContent = whereText;
        // A phone's head is its way out too: it stands on the start view, close alone.
        head.hidden = !active && !phone;
        if (phone && !limited) {
          roomsButton.hidden = !active;
          menuButton.hidden = !active;
          const summary = roomsSummary(names);
          if (roomsText.textContent !== summary) roomsText.textContent = summary;
          roomsButton.setAttribute('aria-label', `Rooms: ${names.length ? `playing in ${names.join(', ')}` : 'none playing'}. Change rooms and volume`);
        }

        if (!active) {
          if (!confirm.hidden) {
            confirm.hidden = true;
            if (phone) holdUnder(false);
          }
          sheet?.close();
          const rooms = session.rooms;
          if (picked === null && rooms.length) picked = new Set(matchRooms(rooms, preferRooms));
          startChips.paint(rooms, (room) => picked?.has(room.id) ?? false);
          everyRoom.hidden = !rooms.length;
          const known = musicModeKnown();
          if (limited) {
            startNote.textContent = !known
              ? (readFailed ? t('music.guest.notAnswering') : 'Loading…')
              : t('music.guest.notPlaying');
            return;
          }
          startNote.textContent = !known
            ? (readFailed ? 'Music mode is not answering right now.' : 'Loading…')
            : ended
              ? 'Music mode ended. Pick rooms to start it again.'
            : rooms.length
              ? (startItem ? `Pick the rooms to play ${isolate(startItem.name ?? startItem.title ?? 'it')} in.` : 'One queue in any set of rooms. Pick where it plays.')
              : 'Starts in every room that can play.';
          startButton.disabled = !known || (rooms.length > 0 && !(picked?.size));
          startSound?.paint(known ? session : null);
          return;
        }

        player.paint(session);
        chips?.paint(session.rooms);
        levels?.paint(phone ? session : session.rooms);
        follow?.paint(session);
        screenSound?.paint(session);
        queue?.paint(session);
        if (lyrics) {
          lyrics.paint(session);
          const has = Boolean(lyricsOf(session));
          if (phone) lyricsButton.hidden = !has;
          else tabButtons.lyrics.hidden = !has;
          if (!has && paneKey === 'lyrics') showPane(tier.layout === 'full' ? 'queue' : '');
        }
        if (backdropImg) {
          const src = coverAt(session.now_playing?.image, 64);
          if (src !== backdropKey) {
            backdropKey = src;
            if (src) drawBackdrop(backdropImg, src, () => backdropKey === src);
            else backdrop.hidden = true;
          }
        }
      },
      fit() {
        queue?.fit();
      },
      tick() {
        player.tick();
        lyrics?.tick(player.position());
      },
      destroy() {
        player.destroy();
        queue?.destroy();
        levels?.destroy();
        finders?.search.destroy();
      },
      limited,
      _controller: controller,
    };
  }

  function start() {
    const session = getMusicMode();
    const rooms = session.rooms.length ? [...(picked ?? [])] : 'all';
    if (Array.isArray(rooms) && !rooms.length) return;
    controller.start(rooms, startItem?.uri ? { uri: startItem.uri } : {});
  }

  function paint(session) {
    parts.paint(session);
    // The bar moves only while something plays.
    const playing = session.active && sessionPhase(session.now_playing) === 'playing';
    if (playing && !ticker) {
      ticker = setInterval(() => {
        if (globalThis.document?.hidden) return;
        parts.tick(getMusicMode());
      }, 1000);
    } else if (!playing && ticker) {
      clearInterval(ticker);
      ticker = 0;
    }
  }

  const onResize = () => {
    /* A phone or a tablet raising its own keyboard resizes the window: a
     * rebuild then would throw away the field being typed into, its text and
     * its results. The layout catches up on the next resize after. */
    const typing = globalThis.document?.activeElement;
    if (typing && root.contains(typing) && /^(INPUT|TEXTAREA)$/.test(typing.tagName)) return;
    const next = readTier();
    if (next.layout !== tier.layout || next.backdrop !== tier.backdrop || next.zoom !== tier.zoom) {
      build();
      paint(getMusicMode());
    } else if (next.columns !== tier.columns) {
      tier = next;
      root.dataset.columns = String(next.columns);
    }
  };

  build();
  paint(getMusicMode());
  unsubscribe = onMusicMode(paint);
  // The screen's profile changed while it was open (an admin's save): drawn again.
  const offAccess = onMusicAccess(() => {
    build();
    paint(getMusicMode());
  });
  globalThis.window?.addEventListener('resize', onResize);
  // The push is the authority, and the server sends the state on connect;
  // this read is for a screen opened before that (or against a mock). With
  // the state known it is only a check, made once the screen has come in:
  // read with the screen, its reply (a whole queue window parsed, every
  // listener repainted) landed on the release of the press that built it, or
  // in the first frames of its entrance.
  const refresh = () => Promise.resolve(controller.refresh()).then((ok) => {
    if (ok === false && !musicModeKnown()) {
      readFailed = true;
      paint(getMusicMode());
    }
  });
  let refreshLater = 0;
  if (!musicModeKnown()) refresh();
  else {
    const idleFn = globalThis.requestIdleCallback;
    refreshLater = typeof idleFn === 'function'
      ? idleFn(() => { refreshLater = 0; refresh(); }, { timeout: REFRESH_LATER_MS })
      : setTimeout(() => { refreshLater = 0; refresh(); }, REFRESH_LATER_MS);
  }

  return {
    root,
    destroy() {
      if (refreshLater) (globalThis.cancelIdleCallback ?? clearTimeout)(refreshLater);
      unsubscribe?.();
      offAccess();
      clearInterval(ticker);
      ticker = 0;
      globalThis.window?.removeEventListener('resize', onResize);
      parts?.destroy();
    },
    get tier() { return tier; },
    /** Up next filled to its pane, now that the screen is laid out (built ahead: ./screen.js). */
    fit() { parts?.fit(); },
    /** What takes the focus when the screen opens: a phone's own close. */
    get firstFocus() { return root.querySelector('.hd-mm__close'); },
    controller,
  };
}
