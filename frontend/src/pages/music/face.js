/**
 * Music — the face itself: its DOM, its state, and the wiring that installs
 * each concern onto one shared handle (`f`). The concerns call each other
 * through that handle at run time, so none of them imports another.
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { t } from '../../core/i18n.js';
import { ICONS } from '../../core/icons.js';
import { playerPhase } from '../../core/playing.js';
import { searchBox } from '../../core/searchbox.js';
import { createSlider } from '../../core/slider.js';
import { onHaAway } from '../../core/health.js';
import { createVoiceSearch } from '../../core/voice-search.js';
import { getMusicMode, musicModeLabel, onMusicMode } from '../../core/music-mode.js';
import { musicModePress, openMusicMode } from '../music-mode/index.js';
import { awayReason, houseGate } from '../window-away.js';
import { installFavourites } from './favourites.js';
import { installLoaders } from './loaders.js';
import { groupingNote } from './model.js';
import { sectionLabel } from './parts.js';
import { installPlayback } from './playback.js';
import { createHouseChip } from './room-chip.js';
import { installRooms } from './rooms.js';
import { installSearch } from './search.js';
// The face's words: English with the code, the screen's language beside it.
import './words.js';

/**
 * Build the face. One implementation, two mounts: the board's card (and the
 * whole page, when it owns one) and the detail screen the media player's
 * Search action opens. Two copies of a search box is two things to fix and one
 * to forget.
 *
 * @param {object} ctx widget context — needs `api`, `states`, `dashboard`, `notify`
 * @param {object} [options]
 * @param {string} [options.preferName] room to preselect, by player name
 * @returns {{root: HTMLElement, update: Function, destroy: Function, _state: object}}
 */
export function createMusicFace(ctx, { preferName = '' } = {}) {
  // Built by the shared helper — see src/core/searchbox.js. Music and Recipes
  // both wanted this row and both built it, which is exactly the drift the
  // component-name guard exists to catch.
  /* Leaving a search: one tap back to the library, the rooms and the
   * volume (the search's own state, below). */
  const clearButton = el('button', {
    class: 'hd-musicface__clear',
    attrs: { type: 'button', 'aria-label': t('music.find.clear') },
    children: [iconEl(ICONS.close, { size: 20 })],
  });
  clearButton.hidden = true;
  const { row: searchRow, field, note } = searchBox({
    placeholder: t('music.find.placeholder'),
    label: t('music.find.label'),
    extras: [clearButton],
  });
  /* The mic: the room's speaker (or a phone's own browser) listens once and the
   * words search at once (core/voice-search.js). `f` is built further down;
   * the words only arrive after it is. */
  const voice = createVoiceSearch({
    api: ctx.api,
    field,
    note,
    onText: (text) => {
      clearTimeout(state.timer);
      f.search(text);
    },
  });
  searchRow.append(voice.button);
  const results = el('div', { class: 'hd-results' });

  /* The filter row — the mock's chips with counts. Standing only while a
   * search is on screen: the shelves have their own headings, and a row of
   * zeros over "Recently played" would be the filters filtering nothing. */
  const filters = el('div', {
    class: 'hd-musicface__filters',
    attrs: { role: 'group', 'aria-label': t('music.find.narrow') },
  });
  filters.hidden = true;
  const scopedRow = el('div', {
    class: 'hd-musicface__rooms',
    attrs: { role: 'group', 'aria-label': t('music.find.rooms') },
  });
  const restRow = el('div', {
    class: 'hd-musicface__rooms hd-musicface__rooms--rest',
    attrs: { role: 'group', 'aria-label': t('music.find.otherRooms') },
  });
  restRow.hidden = true;

  const houseButton = createHouseChip({ text: t('music.find.wholeHouse'), iconName: 'home' });
  houseButton.setAttribute('aria-pressed', 'false');
  const moreButton = el('button', {
    class: 'hd-roomchip hd-roomchip--more',
    attrs: { type: 'button', 'aria-expanded': 'false' },
    children: [el('span', { text: t('music.find.moreRooms') })],
  });
  const extras = el('div', { class: 'hd-musicface__extras', children: [houseButton, moreButton] });

  /* A board naming a speaker Music Assistant has never heard of is an
   * authoring mistake, and it is silently survivable — which is the worst
   * combination. Without this the kitchen chip is simply absent and the board
   * looks like it was authored that way. */
  const missing = el('p', { class: 'hd-musicface__missing' });
  missing.hidden = true;

  const roomsLabel = sectionLabel(t('music.find.playIn'));

  /* The group volume, as one relative track (the mock's "42% · group volume ·
   * relative"). It moves every selected room by the same delta — the same
   * arithmetic as the lights instrument, from the same helper — and commits on
   * release only, because streamed per-member volume would burn the panel's
   * service budget (60 calls/min) in one slow drag. */
  const volReadout = el('span', { class: 'hd-musicface__volpct' });
  const volWhy = awayReason('hd-musicface__away');
  const volSlider = createSlider({
    value: 0,
    label: t('music.find.groupVolume'),
    stream: false,
    onCommit: (value) => f.commitVolume(value),
  });
  const volRow = el('div', {
    class: 'hd-musicface__vol',
    children: [
      el('span', { class: 'hd-musicface__vollabel', text: t('music.find.volume') }),
      volSlider.root,
      volReadout,
      volWhy,
    ],
  });
  volRow.hidden = true;
  /* Find music works without Home Assistant (Homeframe asks the music server
   * itself), but the room volume is Home Assistant's: with it away the track
   * goes gray and says why, like the board's other controls (#193). */
  const volGate = houseGate(volRow, { reason: volWhy, say: (text) => ctx.notify?.(text, 'info') });
  /* The room chips follow the same way: which rooms play is read from, and
   * the volume above set through, Home Assistant. One reason under them; the
   * "More rooms" disclosure stays live (it only opens the list). Rebuilt with
   * the chips, so `paintAway` runs after every repaint of them (rooms.js). */
  const roomsWhy = awayReason('hd-musicface__away');
  const notifyAway = (text) => ctx.notify?.(text, 'info');
  const roomGates = [
    houseGate(scopedRow, { reason: roomsWhy, say: notifyAway }),
    houseGate(restRow, { reason: roomsWhy, say: notifyAway }),
    houseGate(extras, { reason: roomsWhy, say: notifyAway, skip: (target) => moreButton.contains(target) }),
  ];
  const paintAway = (away) => {
    volGate.paint(away);
    roomGates.forEach((gate) => gate.paint(away));
  };
  paintAway();
  const stopAway = onHaAway(paintAway);


  /* Searching is one task (USER-REPORTED, the kitchen, 2026-11-26: "it
   * should fit and not be all crunched"). With a search on the glass — and
   * the panel's keyboard over half of it — the library card, the room chips
   * and the volume all stood above the results and left none of them in
   * view. So a search takes the face: the library card steps aside and where
   * it plays folds to this one line, which opens the chips again on a tap. */
  const summaryText = el('span', { class: 'hd-musicface__summarytext' });
  const summaryAct = el('small', { class: 'hd-musicface__summaryact', text: t('music.find.change') });
  const summary = el('button', {
    class: 'hd-musicface__summary',
    attrs: { type: 'button', 'aria-expanded': 'false' },
    children: [iconEl(ICONS.speaker, { size: 18 }), summaryText, summaryAct],
    on: { click: () => f.toggleRooms() },
  });

  const where = el('div', {
    class: 'hd-musicface__where',
    children: [summary, roomsLabel, scopedRow, extras, roomsWhy, restRow, volRow, note, missing],
  });

  const empty = el('div', {
    class: 'hd-musicface__empty',
    children: [
      iconEl(ICONS.music, { size: 34 }),
      el('b', { text: t('music.find.emptyTitle') }),
      el('span', { text: t('music.find.emptyNote') }),
    ],
  });

  /* The artifact's left card: what is playing here, or an invitation.
   *
   * The media tab was one full-bleed surface — search, room chips, then a wall
   * of album art. The artifact is two cards, and the left one is the whole
   * reason the tab reads as somewhere to *start* rather than somewhere to
   * browse: an eyebrow saying which room you are standing in and that it is
   * silent, "Start something" at display size, and a handful of one-tap
   * shortcuts. You can put music on without reading a single cover.
   *
   * The shortcuts are the house's own first playlists rather than a fixed
   * list, because a hard-coded "Favorites / Discover Weekly / DnB" is five
   * buttons that work on the prototype's data and nowhere else. */
  /* Music mode (docs/MUSIC-MODE.md): one queue in any set of rooms, full
   * screen. Opt-in, from here: the rooms chosen above are preselected on its
   * start view; a running session is opened as it stands. */
  const modeButton = el('button', {
    class: 'hd-roomchip hd-musicface__mode',
    attrs: { type: 'button' },
    children: [iconEl(ICONS.music, { size: 18 }), el('span')],
    on: { click: () => f.openMusicMode(null, modeButton) },
  });
  // Built ahead while the finger is still on it (../music-mode/intent.js):
  // what openMode below opens with no item.
  musicModePress(modeButton, () => [ctx, { preferRooms: selectedNames(), startItem: null, origin: modeButton }]);
  const paintMode = (session) => {
    const text = session.active ? musicModeLabel(session) : t('music.find.musicMode');
    const label = modeButton.lastChild;
    if (label.textContent !== text) label.textContent = text;
    modeButton.setAttribute('aria-pressed', String(session.active));
  };
  paintMode(getMusicMode());
  const stopMode = onMusicMode(paintMode);

  const heroEyebrow = el('div', { class: 'hd-musicstart__eyebrow' });
  const heroTitle = el('div', { class: 'hd-musicstart__title', text: t('music.find.start') });
  const heroFavs = el('div', {
    class: 'hd-musicstart__favs',
    attrs: { role: 'group', 'aria-label': t('music.find.startGroup') },
  });
  const hero = el('div', {
    class: 'hd-musicstart',
    // Music mode stands with the other ways to start: in the hero, not in
    // the room picker, whose rows are fixed furniture above the results.
    children: [heroEyebrow, heroTitle, modeButton, heroFavs],
  });

  /* The ⋯ options — the mock's action bar. It stands at the FOOT of the face
   * rather than as a popover, because a popover over the songs covers the very
   * rows it is about (measured on the mock's first draft and rejected there).
   * Opening it shrinks the results box; nothing is covered. */
  const optsWho = el('div', { class: 'hd-musicopts__who' });
  const optsActs = el('div', { class: 'hd-musicopts__acts' });
  const opts = el('div', {
    class: 'hd-musicopts',
    attrs: { role: 'group', 'aria-label': t('music.find.options') },
    children: [optsWho, optsActs],
  });
  opts.hidden = true;

  const side = el('div', {
    class: 'hd-musicface__side',
    children: [
      searchRow,
      voice.rooms,
      filters,
      where,
      el('div', { class: 'hd-musicface__results', children: [empty, results] }),
      opts,
    ],
  });

  const root = el('div', { class: 'hd-musicface', dataset: { searching: 'false' }, children: [hero, side] });

  const state = {
    /** Every Music Assistant player, as the server reported it. */
    players: [],
    /** Board scope, split: the board's rooms and everybody else's. */
    scoped: [],
    rest: [],
    missing: [],
    explicit: false,
    selected: new Set(),
    timer: null,
    run: 0,
    query: '',
    expanded: false,
    /** The active filter kind; '' is All. */
    kind: '',
    /** The last full (unfiltered) search's groups — the counts' source. */
    groups: {},
    /** MA player id → the HA entity the board named (volume reads/writes). */
    entityFor: new Map(),
    /** URIs with a play on the wire: a re-tap while one is pending is ignored. */
    inflight: new Set(),
    /** Why there are no speakers, when the server said — null when it did not. */
    reason: null,
    /** The speaker a `target` asked for (an entity id), or null. */
    want: null,
  };

  const say = (text, tone = '') => {
    note.textContent = text;
    note.dataset.tone = tone;
  };

  const allPlayers = () => [...state.scoped, ...state.rest];
  const chosenPlayers = () => allPlayers().filter((player) => state.selected.has(player.id));
  const selectedNames = () => chosenPlayers().map((player) => player.name);

  /** Open music mode; with an item, play it there (or start with it). */
  const openMode = (item = null, origin = null) => {
    const session = getMusicMode();
    // Played once the screen is open: at once, or once its code is in (music-mode/screen.js).
    return openMusicMode(ctx, {
      preferRooms: selectedNames(),
      startItem: session.active ? null : item,
      origin,
      onOpen: (screen) => {
        if (item && session.active) screen.view.controller.play(item, 'play');
      },
    });
  };

  /** Whether a search has the face (see `summary`). */
  const setSearching = (on) => {
    const next = on ? 'true' : 'false';
    if (root.dataset.searching === next) return;
    root.dataset.searching = next;
    if (!on) {
      root.dataset.rooms = '';
      summary.setAttribute('aria-expanded', 'false');
    }
    paintSummary();
  };
  const paintSummary = () => {
    const names = selectedNames();
    const text = names.length ? t('music.find.playsIn', { rooms: names.map(isolate).join(' + ') }) : t('music.find.pickWhere');
    if (summaryText.textContent !== text) summaryText.textContent = text;
    const open = root.dataset.rooms === 'open';
    summaryAct.textContent = open ? t('music.find.done') : t('music.find.change');
  };
  const toggleRooms = () => {
    const open = root.dataset.rooms !== 'open';
    root.dataset.rooms = open ? 'open' : '';
    summary.setAttribute('aria-expanded', String(open));
    paintSummary();
  };

  const f = {
    ctx, preferName, state, say, allPlayers, chosenPlayers, selectedNames,
    // The player a `target` asked for, once the players are known (else null).
    wantedId: () => (state.want ? [...state.entityFor].find(([, entity]) => entity === state.want)?.[0] ?? null : null),
    setSearching, paintSummary, toggleRooms, clearButton,
    openMusicMode: openMode,
    // The freshest states the runtime has handed over — volume must read what
    // the house says now, not what it said when the face mounted.
    statesNow: ctx.states,
    field, note, results, filters, empty, missing,
    scopedRow, restRow, roomsLabel, extras, houseButton, moreButton,
    volRow, volSlider, volReadout, paintAway: () => paintAway(),
    heroEyebrow, heroTitle, heroFavs,
    opts, optsWho, optsActs,
  };
  installRooms(f);
  installPlayback(f);
  installFavourites(f);
  installSearch(f);
  installLoaders(f);

  // Shape first, contents after. See `drawWaitingFavourites` for the frames
  // this came from — the page used to arrive empty and fill 180ms later.
  f.drawWaitingFavourites();

  const loaded = Promise.all([f.loadPlayers(), f.loadShelves()]);

  /**
   * The update contract, scoped to what live state can honestly move here: the
   * chips' playing/available marks. The query, the results, the selection and
   * the note are the person's own work in progress, and a state batch must
   * never clobber them.
   */
  const update = (states, changed = []) => {
    f.statesNow = states ?? f.statesNow;
    f.paintVolume();
    if (!state.players.length) return;
    let moved = false;
    for (const player of allPlayers()) {
      // MA player ids are not entity ids. The board's rooms are bridged by
      // `entityFor` (RINCON_… -> media_player.kitchen); looking the state up
      // by the MA id is what left the eyebrow reading "Nothing playing in
      // Kitchen" while the kitchen played. A `rest` player has no bridge and
      // still cannot hear a batch — a panel's states are its board's.
      const liveId = state.entityFor.get(player.id) ?? player.id;
      const next = states?.[liveId];
      if (!next || (changed.length && !changed.includes(liveId))) continue;
      const playing = playerPhase(next) === 'playing';
      const available = playerPhase(next) !== 'unavailable';
      if (player.playing !== playing || player.available !== available) {
        player.playing = playing;
        player.available = available;
        moved = true;
      }
    }
    // Repaint preserves the selection: the chips re-read `state.selected`.
    if (moved) f.paintRooms();
  };

  const destroy = () => {
    stopAway();
    voice.destroy();
    clearTimeout(state.timer);
    f.stopRetry();
    // Stop a search in flight from painting into a face that is gone.
    state.run += 1;
    // An observer nothing disconnected kept the whole detached face alive
    // behind the next one, on every Media-tab visit.
    f.disconnectFavourites();
    stopMode();
  };

  /* Kept between opens by the window (pages/window-keep.js): the shelves are
   * read again under what is shown (a search on screen is the person's own and
   * stands), and the rooms only when none came last time. The players are not
   * reloaded otherwise: a reload re-picks the starting room into a selection
   * somebody made. */
  const refresh = () => Promise.all([state.players.length ? null : f.loadPlayers(), f.loadShelves()]);

  /* One Find music page for every speaker (pages/window-open.js
   * openFindMusic): another room's speaker opens this same, kept page with
   * that room picked. Built per room, the page rose empty and filled ~750 ms
   * later (uiqa crawl, kitchen, 2026-11-27). Before the players have come,
   * the wish waits for them (loaders.js). */
  const target = (entityId) => {
    state.want = entityId || null;
    const id = f.wantedId();
    if (!id) return;
    state.selected = new Set([id]);
    f.paintRooms();
    say(groupingNote(selectedNames(), allPlayers().length));
  };

  return { root, update, destroy, refresh, target, _state: state, _field: field, _search: f.search, _loaded: loaded };
}
