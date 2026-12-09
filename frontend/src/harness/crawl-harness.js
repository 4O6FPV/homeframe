/**
 * The UI crawl gate's page (tools/uiqa/crawl): one window board from the
 * fixture house (crawl-fixtures.js), mounted the way the runtime mounts it,
 * at whatever viewport the gate sets. `?board=kitchen` (see BOARDS); the tier
 * comes with the board. No server, no Home Assistant: services are recorded,
 * never sent (window.__crawlCalls), so nothing a crawl presses can act.
 */
import windowWidget from '../pages/window.js';
import frameWidget from '../pages/frame.js';
import { applyTouchMin } from '../runtime/sizing.js';
import { applyTextSize } from '../runtime/text-size.js';
import { applyRotation } from '../runtime/rotation.js';
import { attachAutoKeyboard, closeKeyboard } from '../core/keyboard.js';
import { watchGlass } from '../core/glass.js';
import { scopedBoard } from '../core/playing.js';
import { getSurfaceManager } from '../core/surface-manager.js';
import { setResting } from '../core/rest.js';
import { closeForHome, homeHold } from '../runtime/home-return.js';
import { setAlerts } from '../core/alerts.js';
import { offerAttention } from '../core/attention.js';
import { apiFor, BOARDS, edgeApi, edgeBoard, edgeStates, frigateFor, houseChores, houseStates, slowPicture, standaloneApi } from './crawl-fixtures.js';
import { setMusicMode } from '../core/music-mode.js';
import { createMockMusicServer } from '../pages/music-mode/mock.js';
import { wearWorld } from '../core/world.js';
import { getLocale, setLocale } from '../core/i18n.js';
import { createScreenLanguage } from '../runtime/screen-language.js';
import { loadPeople } from '../core/people.js';
import { setCalendarMode } from '../pages/window-calendar.js';
import { prefetchParts } from '../core/lazy.js';
import THEMES from './themes.json';
import { refusalWords } from '../core/access.js';
import { setMusicAccess } from '../core/music-access.js';
import { choresIo } from '../pages/window-chores.js';
import { tileKeys } from '../core/arrange.js';

const params = new URLSearchParams(globalThis.location.search);

/* An arrangement a household might make (`?arrange=1`, #121): the row the other
 * way round, the second tile pinned first and small, the first one large, a
 * tile whose rule cannot say (it shows), and the last one shown only for a
 * minute after midnight (hidden). The crawl judges the sized row, its presses
 * and its fit like any other board. */
function arrangedLayer(tiles) {
  const keys = tileKeys(tiles);
  if (keys.length < 2) return { order: [...keys].reverse(), tiles: {} };
  const own = {
    [keys[0]]: { size: 'l' },
    [keys[1]]: { size: 's', pinned: true },
  };
  if (keys.length > 3) own[keys[2]] = { when: { entity: 'input_boolean.crawl_unknown', state: 'on' } };
  if (keys.length > 4) own[keys[keys.length - 1]] = { when: { after: '00:00', before: '00:01' } };
  return { order: [...keys].reverse(), tiles: own };
}
// `?locale=en-XA`: the pseudo-locale (core/i18n.js), for the crawl's pseudo run;
// `?locale=ar`: a translated catalog, fetched before the board is drawn.
if (params.get('locale')) await setLocale(params.get('locale'));
const name = params.get('board') ?? 'kitchen';
// `?data=edge`: the same board on the edge house (long, emoji, CJK, RTL names,
// gone devices, thirty lights, broken pictures: crawl-fixtures.js).
const edge = params.get('data') === 'edge';
const base = edge ? edgeBoard(BOARDS[name] ?? BOARDS.kitchen) : (BOARDS[name] ?? BOARDS.kitchen);
// `?locks=N`: a house with N doors, so the Doors sheet is taller than the glass
// and grows into a page as it opens (window-nav.js afterMount; GLITCH SHEET-GREW).
const lockCount = Math.max(0, Math.min(40, Number(params.get('locks')) || 0));
const manyLocks = Array.from({ length: lockCount }, (_, i) => `lock.door_${i + 1}`);
const withLocks = lockCount ? { ...base, config: { ...base.config, locks: { entities: manyLocks } } } : base;
// `?stage=1`: the room's TV is on in an app, so the board is its media stage
// (window-playing.js: now playing with the TV's remote beside it, the living
// room tablet's usual evening face), the rooms' speakers at low levels.
const stageOn = params.get('stage') === '1';
const staged = stageOn ? { ...withLocks, config: { ...withLocks.config, media: { entity: 'media_player.living', tv_room: 'living_room' } } } : withLocks;
// `?access=kid|guest`: the board as a kid's or a guest's screen is served it
// (docs/PERMISSIONS.md, the server's permissions/service.py `board_for`): the
// doors as status only with a calm line under them, a tile for a thing the
// profile may never switch left off, and a press it may not make answered
// "Ask an adult" (or "Not available on this screen") rather than sent.
const access = ['kid', 'guest'].includes(params.get('access')) ? params.get('access') : null;
const NEVER = { kid: /^(lock|alarm_control_panel|script|scene|climate)\.|garage/, guest: /^(lock|alarm_control_panel|script|scene|media_player|switch)\.|garage/ };
const refusedHere = (id) => Boolean(access) && NEVER[access].test(String(id ?? ''));
const board = access ? { ...staged, config: {
  ...staged.config,
  tiles: (staged.config.tiles ?? []).filter((tile) => !refusedHere(tile.entity)),
  locks: { ...(Array.isArray(staged.config.locks) ? { entities: staged.config.locks } : staged.config.locks), read_only: true, ask: access === 'kid' ? 'ask_adult' : 'not_here' },
} } : staged;

// A guest's music ("queue only", #67): music mode and the music sheet as a
// guest's screen draws them (see what plays, add songs; no other controls).
if (access === 'guest') setMusicAccess({ music: 'queue', play_next: params.get('next') === '1' });

// `?chores=house` (#145): the chore chart of a house that knows itself, answered
// here instead of by a server: a chore the dishwasher made, an away person's
// chore up for grabs, what finishing unlocks, and a pet that has been fed.
if (params.get('chores') === 'house') Object.assign(choresIo, houseChores());

document.documentElement.dataset.tier = board.tier;
// `?theme=<id>`: the board wearing a shipped theme (core/world.js; the catalog
// compiled by the server, harness/themes.json). No theme: the stylesheet's own
// look, as before themes. `?phase=evening|night` sets the stage the theme draws.
const themeId = params.get('theme');
if (params.get('phase')) document.documentElement.dataset.phase = params.get('phase');
// A compiled custom theme the crawl hands in before the page loads (a fork, such
// as a migrated house's "Your current look") wins over `?theme=`.
const worn = globalThis.__crawlTheme?.attrs ? globalThis.__crawlTheme : THEMES[themeId];
if (worn) {
  wearWorld(worn, { deviceClass: board.held === 'phone' ? 'phone' : 'wall' });
}
if (board.widget !== 'frame') document.documentElement.classList.add('hd-has-window');
if (board.held === 'phone') document.documentElement.classList.add('hd-phone');
// The touch floor the server sends for these glasses: 9 mm at their size.
applyTouchMin(Number(params.get('touch')) || 52);
// `?text=large|larger`: Larger text (runtime/text-size.js), the screen's
// step, so the gate's FIT and overflow checks run at the bigger type.
if (params.get('text')) applyTextSize({ screen: params.get('text') }, { phone: board.held === 'phone' });
// `?rotate=<transform>`: the page turned in the browser (runtime/rotation.js),
// a browser screen's Rotation fallback, so the checks run on a turned page.
if (params.get('rotate')) applyRotation(params.get('rotate'));
attachAutoKeyboard(document);
// As the runtime boots it (runtime/boot-saver.js): every change gets its tail of frames.
watchGlass(document);

const calls = [];
globalThis.__crawlCalls = calls;
// Layers checked strictly (core/layer.js): a violation is recorded (window.__hfLayerViolations) and thrown.
globalThis.__HF_LAYER_STRICT = true;
const canvas = document.createElement('div');
canvas.className = 'hd-canvas';
if (board.held) canvas.dataset.held = board.held;
document.getElementById('hd-root').append(canvas);

/* A music mode session from the stand-in server (?mm=, pages/music-mode/mock.js):
 * its endpoints answer in the page and its pushes arrive as the socket's do, so
 * the crawl and the phone music-mode checks (tools/uiqa/crawl/phone_music.py)
 * press music mode's own controls with nothing reaching a house.
 *   start       no session: the start view
 *   one | two | many    playing in 1, 2 or 4 rooms
 *   long        2 rooms, 90-character titles and artists
 *   empty       nothing after the current track
 *   longqueue   60 tracks queued */
const MM = {
  one: { rooms: ['office'] },
  two: { rooms: ['office', 'bedroom'] },
  many: { rooms: ['kitchen', 'office', 'bedroom', 'living_room'] },
  long: { rooms: ['office', 'bedroom'], titles: 'long' },
  empty: { rooms: ['office', 'bedroom'], queue: 'empty' },
  longqueue: { rooms: ['office', 'bedroom'], queue: 'long' },
  paused: { rooms: ['office', 'bedroom'], paused: true },
};
const mmState = params.get('mm');
const musicServer = mmState ? createMockMusicServer({ latency: 40, images: params.get('covers') !== '0' }) : null;
if (musicServer) {
  if (MM[mmState]) musicServer.seed(MM[mmState]);
  musicServer.subscribe((state) => setMusicMode(state, Date.now(), { fresh: true }));
}

const states = edge ? edgeStates(houseStates()) : houseStates();
manyLocks.forEach((id, i) => { states[id] = { entity_id: id, state: 'locked', attributes: { friendly_name: `Door number ${i + 1}` } }; });
if (stageOn) {
  // Quiet rooms: the levels where a pill-shaped fill went to a sliver (GLITCH SLIDER-LENS).
  for (const [id, v] of [['media_player.bedroom', 0.04], ['media_player.office', 0.01], ['media_player.kitchen', 0.12]]) {
    states[id] = { ...states[id], attributes: { ...states[id]?.attributes, volume_level: v } };
  }
}
// The room's TV as its box reports it (window-media.js createRemote): on, in an app.
function withTv(api) {
  if (!stageOn) return api;
  const tv = { online: true, asleep: false, home: false, screensaver: false, foreground: 'com.example.video', app: 'A video app' };
  return new Proxy(api, { get: (target, key) => (key === 'roomTv' ? async () => tv : target[key]) });
}
const listeners = new Set();
const ownPhotos = board.photos ? { getPhotoManifest: board.photos } : {};
const ctx = {
  mode: 'runtime',
  config: board.config,
  states,
  // A house without Home Assistant answers from its own sources (crawl-fixtures.js standaloneApi).
  // A board's own photos (a Frame's: crawl-fixtures.js frame-fit), edge or not.
  // The edge house's answers lie over either (#116: a house of its own keeps its forecast and countdowns).
  api: withTv(((house) => (edge ? edgeApi(house, board) : house))(apiFor({ ...musicServer?.api, ...(board.standalone ? standaloneApi() : {}), ...ownPhotos }))),
  frigate: frigateFor(),
  panelId: null,
  // `?arrange=1`: the board as its household arranged it (#121, core/arrange.js).
  dashboard: { ...scopedBoard(board.config.speakers?.entities ?? []), arrange: params.get('arrange') === '1' ? arrangedLayer(board.config.tiles ?? []) : null },
  // An activity clock whose idle comes at once: the menu's heavy pages are
  // built ahead and parked as on a wall left alone (window-open.js warmNext),
  // so a crawl opens them as a person does, not as a first-ever open.
  // `?cold=1`: no idle at all, so nothing is built ahead: every heavy page's
  // first open is a first-ever open (window-open.js openUnbuilt).
  activity: params.get('cold') === '1' ? null : {
    whenIdle: (key, fn) => { const t = setTimeout(() => fn({ overdue: false }), 50); return () => clearTimeout(t); },
    inTask: () => false,
    isIdle: () => true,
  },
  callService: async (domain, service, data) => {
    const ids = [].concat(data?.target?.entity_id ?? []);
    if (access && (refusedHere(`${domain}.`) || ids.some(refusedHere))) {
      const said = { code: 'not_permitted', reason: access === 'kid' ? 'ask_adult' : 'not_here' };
      throw Object.assign(new Error(refusalWords(said)), said);
    }
    calls.push({ domain, service, data });
    return {};
  },
  notify: () => {},
  navigate: () => {},
  onStates: (fn) => listeners.add(fn),
};
// `?calendar=side`: the full calendar opens side by side (the family variant);
// `?calendar=month`: as a month (#81).
if (params.get('calendar') === 'side') setCalendarMode('people');
if (params.get('calendar') === 'month') setCalendarMode('month');
// The household /api/people would answer (a board's `people`), there before the board is drawn.
if (board.people) await loadPeople(async () => ({ ok: true, json: async () => ({ people: board.people() }) }));
// A Frame board draws the frame widget; every other board is a window.
const widget = board.widget === 'frame' ? frameWidget : windowWidget;
let root = widget.render(ctx);
canvas.append(root);
widget.update?.(root, { ...ctx, states });
// What a panel fetches ahead after its first paint (runtime/main.js): music
// mode's screen and the kitchen's pages, so a first tap is timed as a wall's is.
prefetchParts();

/* --- the state matrix and the invariants' view of the arbiter ----------
 * (tools/uiqa/crawl/invariants.js, soak.py). Harness only, never shipped:
 * the crawl and the soak put the board in the states a wall lives in (a
 * photo behind it, night, an alert up, after a rest) and read who the
 * arbiter says is in front, to compare with what the glass shows. */
// A photo behind the board, as runtime/backgrounds.js mounts an album (?photo=1).
function setPhoto(on) {
  document.querySelector('.hd-backdrop')?.remove();
  if (!on) return;
  const back = document.createElement('div');
  back.className = 'hd-backdrop';
  back.innerHTML = '<div class="hd-background hd-background--album"><img class="hd-album__photo is-in is-instant" alt="" src="/__still/garden.svg"></div>';
  document.getElementById('hd-root').prepend(back);
}
if (params.get('photo') === '1') setPhoto(true);
function setStates(patch) {
  Object.assign(states, patch);
  widget.update?.(root, { ...ctx, states });
}
// Night as the board reads it (crawl-fixtures COMMON.night).
const setNight = (on) => setStates({ 'input_select.sleep_state': { state: on ? 'asleep' : 'awake', attributes: { options: ['awake', 'asleep'] } } });
if (params.get('night') === '1') setNight(true);
// Music playing in this room (?music=1): the tile, the now-playing line.
const setMusic = (on) => setStates({ 'media_player.kitchen': on
  ? { entity_id: 'media_player.kitchen', state: 'playing', attributes: { friendly_name: 'Kitchen', volume_level: 0.2, media_title: 'A long song title for the fit check', media_artist: 'An artist', media_duration: 240, media_position: 30, media_position_updated_at: new Date().toISOString() } }
  : { entity_id: 'media_player.kitchen', state: 'idle', attributes: { friendly_name: 'Kitchen', volume_level: 0.2 } } });
if (params.get('music') === '1') setMusic(true);
// An alert from the house up (?alert=1): the card, then its pill once dismissed.
const ALERT = [{ rule_id: 'door_open', entity_id: 'binary_sensor.back_gate', name: 'Back gate', text: 'Back gate — open', severity: 'warning', seconds: 300 }];
if (params.get('alert') === '1') setTimeout(() => setAlerts(ALERT), 0);
// A rest as boot-saver.js's onEnter does it (and its exit), without the saver's own layer.
function setRest(on) {
  const html = document.documentElement;
  const mount = document.getElementById('hd-root');
  if (on) {
    html.classList.add('hd-rest-window');
    mount.dataset.saver = 'black';
    mount.dataset.rest = 'window';
    setResting(true);
    getSurfaceManager().rest();
    closeKeyboard();
  } else {
    html.classList.remove('hd-rest-window', 'hd-rest-photo');
    delete mount.dataset.saver;
    delete mount.dataset.rest;
    setResting(false);
  }
}
globalThis.__hf = {
  surfaces: getSurfaceManager(),
  // What a quiet spell does to the glass (runtime/home-return.js), without waiting it out.
  // What stays open is held (the defaults unless `stay` says), as on a wall.
  goHome: (stay) => {
    const surfaces = getSurfaceManager();
    if (homeHold(document, { surfaces, call: null, keyboard: false, ...(stay ? { stayOpen: stay } : {}) })) return false;
    closeForHome({ surfaces, doc: document });
    return true;
  },
  setPhoto,
  setNight,
  setMusic,
  setRest,
  ALERT,
  setStates,
  // The stand-in music server (?mm=): its state, and the calls the screen made.
  music: musicServer,
  // An alert from the house (core/alerts.js): [] clears.
  setAlerts: (list) => setAlerts(list),
  // A camera popup / an announcement card for `seconds` (window-attention.js).
  popup: (text = 'Dinner is ready', seconds = 8) => offerAttention({ type: 'toast', message: text, title: 'Announcement', seconds }),
  toast: (text = 'A passing line') => offerAttention({ type: 'toast', message: text }),
  // Somebody recognized at the screen (window-greet.js), their photo over a slow link.
  greet: (name = 'Alex', ms = 300) => offerAttention({ type: 'greet', name, lines: ['A line for them'], photo_url: slowPicture('front', ms), seconds: 4 }),
  // A photo sent from a phone (window-attention.js), over a slow link.
  photo: (ms = 300) => offerAttention({ type: 'photo', title: 'A photo', message: 'From a phone', image: slowPicture('garden', ms), seconds: 4 }),
  slowPicture,
};
// `?relocale=ar`: the board drawn in the house's English, then the screen's
// own language chosen while it runs (the `language` directive,
// runtime/screen-language.js): its catalog fetched, its words and direction
// switched and the board drawn again, with no reload. The crawl then judges
// the switched board as it judges one booted in that language.
if (params.get('relocale')) {
  const relanguage = createScreenLanguage({
    connection: { appearance: { locale: getLocale() } },
    remount: () => {
      root._destroy?.();
      const next = widget.render(ctx);
      root.replaceWith(next);
      root = next;
      widget.update?.(root, { ...ctx, states });
    },
  });
  await new Promise((resolve) => requestAnimationFrame(() => resolve()));
  await relanguage(params.get('relocale'));
}
globalThis.__crawlReady = true;
