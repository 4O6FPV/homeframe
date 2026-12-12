/**
 * The demo's landing page (docs/DEMO.md, "In-browser demo"): every kind of
 * Homeframe screen in the place it stands, at its real size and shape
 * (landing/scenes.js), on the made-up house, with the admin beside it.
 *
 * - A screen is the real runtime (demo/app) on the demo's in-browser server
 *   (demo/shim); the admin is the real admin; a new screen is the server's own
 *   pairing page (demo/pair). The TV shows the Android TV app's own screens
 *   (its store screenshots, from its built-in demo house) or, switched, the
 *   browser layout; e-ink shows what the server's e-ink renderer drew.
 * - Only the frames on the stage are loaded, when they are shown. A switch
 *   loads the new page in a frame behind the old one and crossfades once it
 *   has drawn, so the glass never goes blank.
 * - Themes and the time of day reach a screen the way the admin's theme
 *   gallery reaches a preview (runtime/preview-theme.js).
 * - The living house (shim/events.js): the doorbell, a timer, music, the night,
 *   a reminder, a note, sent to the screen's own socket.
 * - The time of day is Day unless the link or the visitor says otherwise (a demo
 *   opened at midnight used to greet with a dark screen); a line under the
 *   switch points at Night. `time=auto` (Now) follows the visitor's own hour.
 * - Every state has a link: ?device=&room=&theme=&time=&ha=0|1&text=&tour=&event=
 *   (and &tv=web, &eink=4, &setup=…); "Copy link" copies the one on screen.
 * - A gallery entry (?gallery=<id>, the docs site's "Try in the demo"): read from
 *   the gallery published beside the demo (../gallery/index.json). A board is
 *   shown as the demo house's own board in the closest room and on the closest
 *   screen; a theme is worn itself (its compiled ../gallery/<id>/theme.json).
 *   What the link names itself (device=, room=, time=) wins.
 * - The guided tour (landing/tour.js) on a first visit.
 * - Setup, simulated: add a screen by its code, "Do you use Home Assistant?",
 *   "What do you have?", a starter board. Build your board: the room editor
 *   beside the room's board on a wall, a tablet and a phone, live.
 *
 * `window.demoStage` drives it for the recordings (tools/media/record.py), and
 * `?stage=1` shows the screen alone, with room for a caption.
 */

import { t } from './words.js';
import { DEVICES, DEVICE_ORDER, buildScene, fitScene } from './landing/scenes.js';
import { createTour, tourSeen } from './landing/tour.js';
import { hear, read, write, forgetAll } from './shim/shared.js';
import { EVENTS, ON_SCREEN } from './shim/events.js';
import { imperial } from './shim/units.js';

/* --- what the page can show ------------------------------------------------ */

const VIEWS = [...DEVICE_ORDER, 'setup', 'build'];
const TIMES = ['auto', 'day', 'evening', 'night'];
const TEXTS = ['standard', 'large', 'larger'];
const SETUP_STEPS = ['pair', 'ha', 'have', 'starter'];
const FALLBACK_ROOMS = [
  { id: 'living_room', name: 'Living Room', board: 'livingroom-window' },
  { id: 'kitchen', name: 'Kitchen', board: 'kitchen-window' },
  { id: 'hall', name: 'Hall', board: 'hall-window' },
  { id: 'bedroom', name: 'Bedroom', board: 'bedroom-window' },
  { id: 'office', name: 'Office', board: 'office-window' },
];

let catalog = { themes: [], eink: [], rooms: FALLBACK_ROOMS };
const compiledThemes = new Map();

const params = new URLSearchParams(window.location.search);
const narrow = window.matchMedia('(max-width: 760px)').matches;
const pick = (value, list, fallback) => (list.includes(value) ? value : fallback);

const state = {
  device: pick(params.get('device'), VIEWS, narrow ? 'phone' : 'wall'),
  room: params.get('room'),
  theme: params.get('theme') ?? 'artifact',
  // `phase` and `solo` are the first demo's names for `time` and `ha=0`.
  time: pick(params.get('time') ?? params.get('phase'), TIMES, 'day'),
  ha: !(params.get('ha') === '0' || params.get('solo') === '1'),
  text: pick(params.get('text'), TEXTS, 'standard'),
  tv: params.get('tv') === 'web' ? 'web' : 'app',
  eink: params.get('eink') === '4' ? 4 : 2,
  setup: pick(params.get('setup'), SETUP_STEPS, 'pair'),
  tour: null,
};
/* --- a gallery entry (?gallery=<id>) --------------------------------------- */

const galleryId = /^[a-z0-9][a-z0-9-]{1,39}$/.test(params.get('gallery') ?? '') ? params.get('gallery') : null;
/** The entry shown, once read; a theme entry's catalog item when it is worn. */
let gallery = null;
const galleryThemeId = (id) => `gallery:${id}`;
const isGalleryTheme = (id) => String(id).startsWith('gallery:');

/** What a frame's `?theme=` says: a gallery theme is posted as a draft (no saved theme of that id). */
const frameTheme = (id) => (isGalleryTheme(id) ? 'draft' : id);

/**
 * "Open full screen": the frame's page, which wears a saved theme by its id. A
 * gallery theme is posted to the frame by this page, so on its own a screen would
 * wear the house's look: it opens this page's stage instead, which posts it.
 */
function fullUrl(url) {
  if (!url || !isGalleryTheme(state.theme) || !url.includes('theme=draft')) return url;
  const query = linkQuery();
  query.set('stage', '1');
  return `./?${query}`;
}

async function readJson(url) {
  try {
    const response = await fetch(url);
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

/** The words a room is known by, for an entry that names none (its id, title, description). */
const ROOM_WORDS = {
  living_room: ['living', 'lounge', 'sofa', 'couch'],
  kitchen: ['kitchen', 'counter', 'cook', 'cooking', 'recipe', 'recipes', 'pantry'],
  hall: ['hall', 'hallway', 'entry', 'entryway', 'door', 'porch', 'mudroom'],
  bedroom: ['bedroom', 'bedside', 'bed', 'nightstand', 'sleep'],
  office: ['office', 'desk', 'study'],
};

/** The demo house's room closest to an entry: the one it names, else the one its words say. */
function closestRoom(entry) {
  const known = (id) => catalog.rooms.some((r) => r.id === id);
  if (known(entry.demo?.room)) return entry.demo.room;
  const words = `${entry.id} ${entry.title ?? ''} ${entry.description ?? ''}`.toLowerCase().split(/[^a-z]+/);
  let best = null;
  let score = 0;
  for (const [room, names] of Object.entries(ROOM_WORDS)) {
    const hits = words.filter((w) => names.includes(w)).length;
    if (hits > score && known(room)) [best, score] = [room, hits];
  }
  return best;
}

/** The demo's screen closest to an entry: the one it names, else its first screen the demo has. */
function closestDevice(entry, room) {
  if (VIEWS.includes(entry.demo?.device)) return entry.demo.device;
  const device = (entry.devices ?? []).find((d) => VIEWS.includes(d)) ?? 'wall';
  // A tablet by the bed is the demo's bedside screen.
  return device === 'tablet' && room === 'bedroom' ? 'bedside' : device;
}

/** Show the entry: what the link does not name, from the entry. */
async function applyGallery(entry) {
  const room = closestRoom(entry);
  if (!params.has('device')) {
    // A theme is worn on a screen: never the e-ink picture or the TV app's shots first.
    const screens = entry.kind === 'theme' ? { ...entry, devices: (entry.devices ?? []).filter((d) => isBoard(d)) } : entry;
    state.device = closestDevice(screens, room ?? DEVICES[state.device]?.room);
  }
  if (!params.has('room') && room) state.room = room;
  const phase = entry.demo?.phase;
  if (!params.has('time') && !params.has('phase') && TIMES.includes(phase)) state.time = phase;
  if (!params.has('ha') && !params.has('solo') && entry.demo?.solo) state.ha = false;
  if (entry.kind === 'board') {
    if (!params.has('theme') && entry.demo?.theme) state.theme = entry.demo.theme;
    gallery = { entry, theme: null };
    return;
  }
  // A theme: itself, compiled as the server compiles it; else the one it starts from.
  const compiledTheme = await readJson(`../gallery/${encodeURIComponent(entry.id)}/theme.json`);
  if (!compiledTheme?.stages) {
    if (entry.based_on) state.theme = entry.based_on;
    gallery = { entry, theme: null };
    return;
  }
  const id = galleryThemeId(entry.id);
  const stage = (name) => compiledTheme.stages[name] ?? compiledTheme.stages.day ?? {};
  const item = {
    id,
    name: entry.title || compiledTheme.name,
    description: entry.description ?? '',
    swatch: {
      day: { paper: stage('day')['--hd-bg'], accent: stage('day')['--hd-accent'] },
      evening: { paper: stage('evening')['--hd-bg'], accent: stage('evening')['--hd-accent'] },
    },
  };
  catalog.themes = [item, ...catalog.themes.filter((th) => th.id !== id)];
  compiledThemes.set(id, compiledTheme);
  state.theme = id;
  gallery = { entry, theme: item };
}

const stageOnly = params.get('stage') === '1';
if (stageOnly) document.documentElement.dataset.stageOnly = '';
// The README's loops (tools/media/record.py --tight): the screen fills the frame,
// its caption in a band of its own under it, nothing of the room but the wall.
const tight = stageOnly && params.get('tight') === '1';
if (tight) document.documentElement.dataset.tight = '';
/** How much of the scene a device takes when filmed tight. */
const TIGHT_FILL = { phone: [0.9, 0.97], admin: [1, 1] };

const $ = (id) => document.getElementById(id);
const stage = $('stage');
const sceneHost = $('scene');

/* --- words ---------------------------------------------------------------- */

for (const node of document.querySelectorAll('[data-t]')) node.textContent = t(node.dataset.t);
for (const node of document.querySelectorAll('[data-t-label]')) node.setAttribute('aria-label', t(node.dataset.tLabel));

// The project's GitHub page, from where Pages serves this (owner.github.io/repo/demo/).
(() => {
  const owner = window.location.hostname.match(/^([^.]+)\.github\.io$/)?.[1];
  const repo = window.location.pathname.split('/').filter(Boolean)[0];
  const link = document.querySelector('[data-repo]');
  if (link && owner && repo) link.href = `https://github.com/${owner}/${repo}`;
  else link?.remove();
})();

/* --- rooms and boards ------------------------------------------------------ */

const isBoard = (device) => DEVICES[device]?.kind === 'board';

function roomOf(device = state.device) {
  return state.room ?? DEVICES[device]?.room ?? 'living_room';
}

function boardOf(room) {
  return catalog.rooms.find((r) => r.id === room)?.board ?? FALLBACK_ROOMS.find((r) => r.id === room)?.board ?? 'livingroom-window';
}

function boardUrl(device, room = roomOf(device), extra = {}) {
  const spec = DEVICES[device];
  // Setup and Build a board are about a house with Home Assistant, whatever the switch says.
  const ha = state.ha || state.device === 'build' || state.device === 'setup';
  const board = ha ? boardOf(room) : 'standalone-window';
  const query = new URLSearchParams({ as: spec.as ?? device, theme: frameTheme(state.theme), device: spec.themeDevice ?? 'wall' });
  if (state.time !== 'auto') query.set('phase', state.time);
  if (state.text !== 'standard') query.set('text', state.text);
  for (const [k, v] of Object.entries(extra)) query.set(k, v);
  return `./dashboards/${board}?${query}`;
}

const adminUrl = (route, step = null) => `./admin/${step ? `?step=${step}` : ''}#${route}`;

/* --- the link to this view ------------------------------------------------- */

function linkQuery() {
  const query = new URLSearchParams({ device: state.device });
  if (state.room) query.set('room', state.room);
  if (state.theme !== 'artifact' && !isGalleryTheme(state.theme)) query.set('theme', state.theme);
  if (state.time !== 'day') query.set('time', state.time);
  if (!state.ha) query.set('ha', '0');
  if (state.text !== 'standard') query.set('text', state.text);
  if (state.device === 'tv' && state.tv === 'web') query.set('tv', 'web');
  if (state.device === 'eink' && state.eink === 4) query.set('eink', '4');
  if (state.device === 'setup') query.set('setup', state.setup);
  if (state.tour !== null) query.set('tour', String(state.tour + 1));
  if (stageOnly) query.set('stage', '1');
  if (tight) query.set('tight', '1');
  // The entry, while it is what is shown: a theme while it is worn (another theme
  // picked is that theme's link); a board with the theme picked said outright, so
  // the entry's own theme does not come back in its place.
  if (gallery?.theme && state.theme === gallery.theme.id) query.set('gallery', gallery.entry.id);
  else if (gallery?.entry.kind === 'board') {
    query.set('theme', state.theme);
    query.set('gallery', gallery.entry.id);
  }
  return query;
}

function remember() {
  window.history.replaceState(null, '', `?${linkQuery()}`);
}

function viewLink() {
  const url = new URL(window.location.href);
  url.search = `?${linkQuery()}`;
  url.hash = '';
  return url.toString();
}

let toastTimer = 0;
let toastHide = 0;
/** What a visitor can press or type in on the landing page (the screens' frames included). */
const CONTROLS = 'button, a[href], input, select, textarea, iframe, summary, [role="radio"], [role="button"], [tabindex]:not([tabindex="-1"])';

/**
 * Where the toast goes: over no control of the page. Tried in order: the
 * stage's floor, then down from its top, then the notice in the header, then
 * the foot of the window; the first place that covers nothing wins (the
 * stage's floor when none is free, as on a phone filled by its screen).
 */
function placeToast(box) {
  const { width, height } = box.getBoundingClientRect();
  const gap = 12;
  const covered = [];
  for (const node of document.querySelectorAll(CONTROLS)) {
    if (box.contains(node) || node.closest('[hidden]')) continue;
    const rect = node.getBoundingClientRect();
    if (rect.width && rect.height && getComputedStyle(node).visibility !== 'hidden'
        && Number(getComputedStyle(node).opacity) > 0) covered.push(rect);
  }
  const free = (left, top) => top >= 0 && top + height <= innerHeight && covered.every((r) =>
    r.right <= left || r.left >= left + width || r.bottom <= top || r.top >= top + height);
  const spots = [];
  const room = stage.getBoundingClientRect();
  if (room.height) {
    const cx = room.left + room.width / 2;
    for (let top = room.bottom - height - gap; top >= room.top + gap; top -= 24) spots.push([cx, top]);
  }
  const notice = document.querySelector('.top .notice')?.getBoundingClientRect();
  if (notice?.height) spots.push([notice.left + notice.width / 2, notice.top + (notice.height - height) / 2]);
  spots.push([innerWidth / 2, innerHeight - height - gap]);
  const [cx, top] = spots.find(([x, y]) => free(x - width / 2, y)) || spots[0];
  box.style.left = `${Math.round(Math.min(Math.max(cx, width / 2 + gap), innerWidth - width / 2 - gap))}px`;
  box.style.top = `${Math.round(Math.max(top, gap))}px`;
}

/** A line over no control; `extra` (a node) goes under it, and keeps it up longer. */
function toast(text, extra = null) {
  const box = $('toast');
  box.replaceChildren(document.createTextNode(text), ...(extra ? [extra] : []));
  box.hidden = false;
  placeToast(box);
  clearTimeout(toastTimer);
  clearTimeout(toastHide);
  requestAnimationFrame(() => box.classList.add('is-on'));
  toastTimer = setTimeout(() => {
    box.classList.remove('is-on');
    toastHide = setTimeout(() => { box.hidden = true; }, 300);
  }, extra ? 9000 : 2600);
}

$('copy-link').addEventListener('click', async () => {
  const link = viewLink();
  try {
    await navigator.clipboard.writeText(link);
    toast(t('demo.link.copied'));
  } catch {
    // No clipboard (an old Safari, a refused permission): the link, selected, to copy by hand.
    const field = document.createElement('input');
    field.className = 'link-box';
    field.readOnly = true;
    field.value = link;
    field.setAttribute('aria-label', t('demo.link.manual'));
    toast(t('demo.link.manual'), field);
    field.focus();
    field.select();
  }
});

/* --- frames ---------------------------------------------------------------- */

/**
 * A pane: one place on the stage a page shows in (`glass`), with the frame
 * on it now and the one loading behind it. Every pane is fitted on resize.
 */
let panes = [];

function makePane(device, box, { label, css = null, fill = null } = {}) {
  const scene = buildScene(device);
  // Beside another pane, a page can be laid out narrower (bigger on the stage).
  if (css || fill) scene.spec = { ...scene.spec, ...(css ? { css } : {}), ...(fill ? { fill } : {}) };
  else if (tight) scene.spec = { ...scene.spec, fill: TIGHT_FILL[device] ?? [0.95, 0.95] };
  box.append(scene.root);
  const pane = { device, scene, box, frame: null, pending: null, ready: false, waiters: [], label };
  panes.push(pane);
  return pane;
}

function fitAll() {
  for (const pane of panes) fitScene(pane.scene, pane.box.getBoundingClientRect());
}

/** The page at `url` on the pane's glass: behind the old one, then forward. */
function loadFrame(pane, url, { title, readyBy = 'message' } = {}) {
  pane.ready = false;
  pane.pending?.remove();
  const [w, h] = pane.scene.spec.css;
  const next = document.createElement('iframe');
  next.className = 'frame is-next';
  next.title = title ?? t('demo.frame.title');
  next.width = String(w);
  next.height = String(h);
  next.style.width = `${w}px`;
  next.style.height = `${h}px`;
  next.src = url;
  pane.scene.glass.append(next);
  pane.pending = next;
  pane.url = url;
  if (readyBy === 'load') next.addEventListener('load', () => setTimeout(() => swap(pane, next), 700), { once: true });
  // Never left behind: a page that never says it is ready still comes forward.
  setTimeout(() => { if (pane.pending === next) swap(pane, next); }, 12000);
  return new Promise((resolve) => pane.waiters.push(resolve));
}

function swap(pane, next) {
  if (pane.pending !== next) return;
  pane.pending = null;
  const old = pane.frame;
  next.classList.remove('is-next');
  // The stage's screen is `#frame` (the recordings find it so: tools/media/record.py).
  if (pane === primary) {
    if (old) old.removeAttribute('id');
    next.id = 'frame';
  }
  pane.frame = next;
  pane.ready = true;
  if (old) {
    old.classList.add('is-leaving');
    setTimeout(() => old.remove(), 450);
  }
  if (DEVICES[pane.device]?.kind === 'board' || pane.device === 'tv') postTheme(pane);
  for (const resolve of pane.waiters.splice(0)) resolve(pane);
}

async function compiled(id) {
  if (compiledThemes.has(id)) return compiledThemes.get(id);
  try {
    const response = await fetch(`./themes/${encodeURIComponent(id)}.json`);
    const theme = response.ok ? await response.json() : null;
    compiledThemes.set(id, theme);
    return theme;
  } catch {
    return null;
  }
}

async function postTheme(pane, target = pane.frame) {
  const wanted = state.theme;
  const theme = await compiled(wanted);
  // Another theme picked while this one loaded: that one is posted, not this.
  if (state.theme !== wanted) return;
  target?.contentWindow?.postMessage({ type: 'homeframe:preview', ...(theme ? { theme } : {}),
    ...(state.time !== 'auto' ? { phase: state.time } : {}) }, window.location.origin);
}

window.addEventListener('message', (event) => {
  if (event.origin !== window.location.origin || event.data?.type !== 'homeframe:preview-ready') return;
  // A screen in the promo's "Pick your look" card: its own theme, by day.
  for (const [frame, id] of looks?.frames ?? []) {
    if (frame.contentWindow !== event.source) continue;
    compiled(id).then((theme) => frame.contentWindow?.postMessage(
      { type: 'homeframe:preview', ...(theme ? { theme } : {}), phase: 'day' }, window.location.origin));
    return;
  }
  const pane = panes.find((p) => p.pending && p.pending.contentWindow === event.source);
  if (!pane) return;
  const next = pane.pending;
  postTheme(pane, next);
  // A beat for its first paint (the wallpaper, the tiles), then forward.
  setTimeout(() => swap(pane, next), 800);
});

/* --- the stage ------------------------------------------------------------- */

let shown = null;
let primary = null;

function toolbar(items) {
  const bar = document.createElement('div');
  bar.className = 'stage-tools';
  bar.append(...items);
  return bar;
}

function segmented(label, options, current, onPick, attr) {
  const group = document.createElement('div');
  group.className = 'segmented small';
  group.setAttribute('role', 'radiogroup');
  group.setAttribute('aria-label', label);
  radios(group, options, current, onPick, attr);
  return group;
}

function note(text, cls = 'stage-note') {
  const p = document.createElement('p');
  p.className = cls;
  p.textContent = text;
  return p;
}

/** Build the stage for the current view (only when the view changed), then load it. */
function show(options = {}) {
  const keep = focusKey();
  const loaded = showStage(options);
  refocus(keep);
  return loaded;
}

function showStage({ rebuild = false } = {}) {
  const view = state.device === 'setup' ? `setup:${state.setup}` : state.device === 'tv' ? `tv:${state.tv}` : state.device;
  if (rebuild || shown !== view) {
    shown = view;
    clearInterval(tvTimer);
    panes = [];
    sceneHost.replaceChildren();
    sceneHost.dataset.view = state.device;
    primary = null;
    if (state.device === 'setup') buildSetup();
    else if (state.device === 'build') buildBuild();
    else buildDevice();
  }
  paintScene();
  fitAll();
  return loadAll();
}

function buildDevice() {
  const box = document.createElement('div');
  box.className = 'pane pane--solo';
  sceneHost.append(box);
  primary = makePane(state.device, box);
  if (state.device === 'tv') {
    sceneHost.append(toolbar([
      segmented(t('demo.tv.mode.label'), [['app', t('demo.tv.mode.app')], ['web', t('demo.tv.mode.web')]], state.tv, (v) => {
        state.tv = v;
        remember();
        show();
      }, 'tvMode'),
      note(state.tv === 'app' ? t('demo.tv.app.about') : t('demo.tv.web.about')),
    ]));
  }
  if (state.device === 'eink') {
    sceneHost.append(toolbar([
      segmented(t('demo.eink.levels.label'), [['2', t('demo.eink.levels.2')], ['4', t('demo.eink.levels.4')]], String(state.eink), (v) => {
        state.eink = Number(v);
        remember();
        show();
      }, 'einkLevels'),
      note(t('demo.eink.about')),
    ]));
  }
}

function loadAll() {
  const jobs = [];
  if (state.device === 'setup' || state.device === 'build') {
    const loading = Promise.all(loadSplit());
    $('open-full').href = (state.device === 'build' ? buildPanes : setupPanes)?.admin?.url ?? './admin/';
    return loading;
  }
  const pane = primary;
  const device = state.device;
  if (isBoard(device)) jobs.push(loadFrame(pane, boardUrl(device), { title: t('demo.frame.screen', { device: t(`demo.device.${device}`) }) }));
  else if (device === 'admin') jobs.push(loadFrame(pane, adminUrl('/home'), { readyBy: 'load', title: t('demo.frame.admin') }));
  else if (device === 'tv') jobs.push(state.tv === 'web' ? loadFrame(pane, boardUrl('tv'), { title: t('demo.frame.tvweb') }) : showTvApp(pane));
  else if (device === 'eink') jobs.push(showEink(pane));
  $('open-full').href = fullUrl(pane.url) ?? (device === 'tv' ? './media/tv-home.webp' : '#');
  return Promise.all(jobs);
}

/* --- the TV: the app's own screens ----------------------------------------- */

let tvShots = null;
let tvTimer = 0;
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

async function showTvApp(pane) {
  clearInterval(tvTimer);
  if (!tvShots) {
    try {
      tvShots = (await (await fetch('./media/tv-shots.json')).json()).shots ?? [];
    } catch {
      tvShots = [];
    }
  }
  // The stage moved on while the list loaded.
  if (!panes.includes(pane)) return pane;
  const glass = pane.scene.glass;
  glass.replaceChildren();
  const show_ = document.createElement('div');
  show_.className = 'tv-app';
  show_.setAttribute('role', 'region');
  show_.setAttribute('aria-roledescription', t('demo.tv.carousel'));
  show_.setAttribute('aria-label', t('demo.tv.app.label'));
  const badge = note(t('demo.tv.app.badge'), 'tv-badge');
  const caption = document.createElement('p');
  caption.className = 'tv-caption';
  // Said only when the visitor moves it, never on every turn of the slideshow.
  caption.setAttribute('aria-live', 'off');
  let at = 0;
  const imgs = tvShots.map((shot, i) => {
    const img = document.createElement('img');
    img.alt = t(`demo.tv.shot.${shot.id}`);
    img.decoding = 'async';
    img.loading = i === 0 ? 'eager' : 'lazy';
    img.width = shot.width;
    img.height = shot.height;
    img.src = `./media/${shot.file}`;
    img.className = i === 0 ? 'is-on' : '';
    return img;
  });
  const go = (n) => {
    if (!imgs.length) return;
    at = (n + imgs.length) % imgs.length;
    imgs.forEach((img, i) => img.classList.toggle('is-on', i === at));
    caption.textContent = `${t(`demo.tv.shot.${tvShots[at].id}`)} · ${t('demo.tv.count', { at: at + 1, count: imgs.length })}`;
  };
  const prev = document.createElement('button');
  prev.type = 'button';
  prev.className = 'tv-nav tv-prev';
  prev.setAttribute('aria-label', t('demo.tv.prev'));
  prev.addEventListener('click', () => { stopAuto(); go(at - 1); });
  // Playing or paused, by the visitor (WCAG 2.2.2): anything that moves can be stopped.
  const pauseButton = document.createElement('button');
  pauseButton.type = 'button';
  pauseButton.className = 'tv-nav tv-pause';
  const paintPause = () => {
    const playing = Boolean(tvTimer);
    pauseButton.setAttribute('aria-pressed', String(!playing));
    pauseButton.setAttribute('aria-label', playing ? t('demo.tv.pause') : t('demo.tv.play'));
    pauseButton.dataset.playing = playing ? '1' : '0';
  };
  pauseButton.addEventListener('click', () => {
    if (tvTimer) stopAuto();
    else if (imgs.length > 1) tvTimer = setInterval(() => go(at + 1), 5200);
    paintPause();
  });
  const next = document.createElement('button');
  next.type = 'button';
  next.className = 'tv-nav tv-next';
  next.setAttribute('aria-label', t('demo.tv.next'));
  next.addEventListener('click', () => { stopAuto(); go(at + 1); });
  const stopAuto = () => {
    clearInterval(tvTimer);
    tvTimer = 0;
    caption.setAttribute('aria-live', 'polite');
    paintPause();
  };
  show_.append(...imgs, badge);
  glass.append(show_);
  sceneHost.querySelector('.stage-tools')?.prepend(prev, pauseButton, caption, next);
  go(0);
  if (!reduceMotion && imgs.length > 1) tvTimer = setInterval(() => go(at + 1), 5200);
  paintPause();
  show_.addEventListener('pointerenter', stopAuto);
  sceneHost.querySelector('.stage-tools')?.addEventListener('focusin', (event) => {
    if (event.target !== pauseButton) stopAuto();
  });
  pane.ready = true;
  pane.url = './media/tv-home.webp';
  return pane;
}

/* --- e-ink: the server's renderer ------------------------------------------ */

function showEink(pane) {
  const glass = pane.scene.glass;
  const room = state.room ?? 'hall';
  // Drawn by the server, so not converted in the browser: the picture taken with the
  // house in the visitor's units (tools/demo/capture.py `eink_us`), when there is one.
  const us = imperial(catalog.appearance, params.get('locale'), navigator.languages ?? []);
  const all = catalog.eink ?? [];
  const mine = all.filter((s) => (s.units === 'us') === us);
  const shots = mine.length ? mine : all.filter((s) => !s.units);
  const shot = shots.find((s) => s.room_id === room && s.levels === state.eink)
    ?? shots.find((s) => s.levels === state.eink) ?? shots[0];
  const old = glass.querySelector('img');
  if (!shot) {
    glass.replaceChildren(note(t('demo.eink.missing'), 'eink-missing'));
    return Promise.resolve(pane);
  }
  const img = document.createElement('img');
  img.className = 'eink-picture';
  img.width = shot.width;
  img.height = shot.height;
  img.alt = t('demo.eink.alt', { room: catalog.rooms.find((r) => r.id === shot.room_id)?.name ?? shot.room_id, levels: shot.levels });
  img.src = `./${shot.file}`;
  // An e-ink panel's full refresh: black, white, then the new picture.
  glass.classList.remove('is-refreshing');
  void glass.offsetWidth;
  if (old && !reduceMotion) glass.classList.add('is-refreshing');
  setTimeout(() => glass.replaceChildren(img), old && !reduceMotion ? 380 : 0);
  pane.url = img.src;
  pane.ready = true;
  return Promise.resolve(pane);
}

/* --- setup, simulated ------------------------------------------------------ */

let setupPanes = null;

function buildSetup() {
  sceneHost.append(stepper());
  const split = document.createElement('div');
  split.className = `split split--setup split--${state.setup}`;
  sceneHost.append(split);
  const left = document.createElement('div');
  left.className = 'pane';
  const right = document.createElement('div');
  right.className = 'pane';
  split.append(left, right);
  const help = note('', 'setup-help');
  help.id = 'setup-help';
  help.setAttribute('aria-live', 'polite');
  sceneHost.append(help);
  if (state.setup === 'pair' || state.setup === 'starter') {
    setupPanes = { screen: makePane('tablet', left, { fill: [0.86, 0.8] }), admin: makePane('admin', right, { css: [1060, 860], fill: [0.99, 0.97] }) };
  } else {
    left.remove();
    split.classList.add('is-single');
    setupPanes = { screen: null, admin: makePane('admin', right, { css: [1180, 860], fill: [0.99, 0.97] }) };
  }
}

function stepper() {
  const nav = document.createElement('ol');
  nav.className = 'stepper';
  nav.setAttribute('aria-label', t('demo.setup.steps'));
  SETUP_STEPS.forEach((id, i) => {
    const li = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.setup = id;
    if (id === state.setup) button.setAttribute('aria-current', 'step');
    const n = document.createElement('span');
    n.className = 'step-n';
    n.textContent = String(i + 1);
    button.append(n, document.createTextNode(t(`demo.setup.step.${id}`)));
    button.addEventListener('click', () => setSetup(id));
    li.append(button);
    nav.append(li);
  });
  return nav;
}

function setSetup(id) {
  state.setup = id;
  remember();
  show();
}

function setupHelp(text) {
  const help = $('setup-help');
  if (help) help.textContent = text;
}

function loadSplit() {
  if (state.device === 'build') return loadBuild();
  const jobs = [];
  const { screen, admin } = setupPanes;
  switch (state.setup) {
    case 'pair':
      // A fresh code each time: the new screen asks for one as it starts.
      write('pairing', null, { quiet: true });
      // The old new-screen page goes first: two waiting pages would take the code from each other.
      screen.frame?.remove();
      screen.pending?.remove();
      screen.frame = null;
      jobs.push(loadFrame(screen, './pair/', { readyBy: 'load', title: t('demo.frame.pair') }));
      jobs.push(loadFrame(admin, adminUrl('/screens/add'), { readyBy: 'load', title: t('demo.frame.admin') }));
      setupHelp(t('demo.setup.pair.help'));
      break;
    case 'ha':
    case 'have':
      write('setup-progress', null, { quiet: true });
      jobs.push(loadFrame(admin, adminUrl('/settings/guide', state.setup), { readyBy: 'load', title: t('demo.frame.admin') }));
      setupHelp(t(`demo.setup.${state.setup}.help`));
      break;
    case 'starter':
      jobs.push(loadFrame(screen, boardUrl('tablet', 'kitchen'), { title: t('demo.frame.screen', { device: t('demo.device.tablet') }) }));
      write('starters', null, { quiet: true });
      jobs.push(loadFrame(admin, adminUrl('/rooms', 'starter'), { readyBy: 'load', title: t('demo.frame.admin') })
        .then(() => openRoomDrawer(admin, 'kitchen', 0)));
      setupHelp(t('demo.setup.starter.help'));
      break;
    default:
      break;
  }
  return jobs;
}

/** Open a room's drawer in the admin's Rooms (0: the starter board, 1: tiles and scenes). */
async function openRoomDrawer(pane, roomId, which) {
  const name = catalog.rooms.find((r) => r.id === roomId)?.name ?? roomId;
  for (let i = 0; i < 40; i += 1) {
    const doc = pane.frame?.contentDocument;
    // The room's row: the one whose name field holds the room's name.
    const field = doc && [...doc.querySelectorAll('input')].find((input) => input.value.trim() === name);
    let row = field?.parentElement ?? null;
    while (row && row.querySelectorAll('button[aria-expanded]').length < 2) row = row.parentElement;
    const buttons = row ? [...row.querySelectorAll('button[aria-expanded]')] : [];
    // The first is the starter board (when the room's board is still its own starter), then Tiles & scenes.
    const button = which === 0 ? buttons[0] : buttons[buttons.length >= 3 ? 1 : 0];
    if (button) {
      if (button.getAttribute('aria-expanded') !== 'true') button.click();
      setTimeout(() => field.scrollIntoView({ block: 'start', behavior: reduceMotion ? 'auto' : 'smooth' }), 300);
      return true;
    }
    await pause(250);
  }
  return false;
}

/** Set a field in the admin the way typing does, so React hears it. */
function typeInto(win, input, value) {
  const proto = input instanceof win.HTMLSelectElement ? win.HTMLSelectElement.prototype : win.HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(input, value);
  input.dispatchEvent(new win.Event(input instanceof win.HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
}

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** A button in the admin by its words (they are the admin's own). */
function adminButton(doc, words) {
  return [...doc.querySelectorAll('button')].find((b) => b.textContent.trim() === words && !b.disabled) ?? null;
}

/**
 * Adopt the new screen in the admin the way a person would: Adopt, the code
 * the screen shows, Find the screen; with `all`, a name and a room, then Pair
 * (the recordings and the tour).
 */
async function typeCode({ all = false } = {}) {
  const entry = read('pairing');
  const admin = setupPanes?.admin?.frame;
  const doc = admin?.contentDocument;
  if (!entry?.shown || !doc) return false;
  const win = admin.contentWindow;
  adminButton(doc, 'Adopt')?.click();
  await pause(400);
  const input = doc.querySelector('input[aria-label="Code on the screen"]') ?? doc.querySelector('#code-add input');
  if (!input) return false;
  input.scrollIntoView({ block: 'center', behavior: reduceMotion ? 'auto' : 'smooth' });
  typeInto(win, input, entry.shown);
  await pause(300);
  adminButton(doc, 'Find the screen')?.click();
  if (!all) return true;
  await pause(900);
  const name = doc.querySelector('#code-add input[placeholder="Hall screen"]');
  if (name) typeInto(win, name, t('demo.setup.pair.name'));
  const room = [...doc.querySelectorAll('#code-add select')][0];
  if (room) typeInto(win, room, 'kitchen');
  await pause(400);
  adminButton(doc, 'Pair')?.click();
  return true;
}

/* --- build your board ------------------------------------------------------ */

let buildPanes = null;

function buildBuild() {
  const split = document.createElement('div');
  split.className = 'split split--build';
  sceneHost.append(split);
  const left = document.createElement('div');
  left.className = 'pane pane--admin';
  const right = document.createElement('div');
  right.className = 'previews';
  split.append(left, right);
  const boxes = ['wall', 'tablet', 'phone'].map((device) => {
    const box = document.createElement('div');
    box.className = `pane pane--preview pane--${device}`;
    const label = document.createElement('p');
    label.className = 'preview-label';
    label.textContent = t(`demo.device.${device}`);
    box.append(label);
    right.append(box);
    return [device, box];
  });
  buildPanes = {
    admin: makePane('admin', left, { css: [1060, 900], fill: [0.99, 0.98] }),
    previews: boxes.map(([device, box]) => makePane(device, box, { fill: device === 'phone' ? [0.5, 0.78] : [0.8, 0.72] })),
  };
  const help = note(t('demo.build.help'), 'setup-help');
  help.id = 'setup-help';
  sceneHost.append(help);
}

function loadBuild() {
  const room = state.room ?? 'living_room';
  const jobs = buildPanes.previews.map((pane) => loadFrame(pane, boardUrl(pane.device, room),
    { title: t('demo.frame.preview', { device: t(`demo.device.${pane.device}`) }) }));
  jobs.push(loadFrame(buildPanes.admin, adminUrl('/rooms'), { readyBy: 'load', title: t('demo.frame.admin') })
    .then(() => openRoomDrawer(buildPanes.admin, room, 1)));
  return jobs;
}

/* --- what the other frames say --------------------------------------------- */

hear((message) => {
  if (message.kind === 'board') {
    // A board built in the admin: the screens beside it that show that board show it now.
    const room = state.device === 'build' ? state.room ?? 'living_room' : 'kitchen';
    const mine = message.id === boardOf(room);
    const targets = !mine ? [] : state.device === 'build' ? buildPanes?.previews ?? []
      : state.device === 'setup' && state.setup === 'starter' ? [setupPanes?.screen].filter(Boolean) : [];
    for (const pane of targets) {
      loadFrame(pane, pane.url, { title: pane.pending?.title ?? pane.frame?.title });
      pane.box.classList.remove('is-updated');
      void pane.box.offsetWidth;
      pane.box.classList.add('is-updated');
    }
    if (targets.length) toast(t('demo.build.updated'));
  }
  if (message.kind === 'pairing' && state.device === 'setup' && state.setup === 'pair') {
    setupHelp(t('demo.setup.pair.code', { code: message.code }));
    const fill = document.createElement('button');
    fill.type = 'button';
    fill.className = 'button small';
    fill.textContent = t('demo.setup.pair.type');
    fill.addEventListener('click', () => typeCode());
    $('setup-help')?.append(' ', fill);
  }
  if (message.kind === 'paired' && state.device === 'setup') {
    const pane = setupPanes?.screen;
    pane?.box.classList.add('is-arrived');
    setupHelp(t('demo.setup.pair.done', { name: message.name }));
    toast(t('demo.setup.pair.done', { name: message.name }));
  }
});

/* --- the living house ------------------------------------------------------ */

/** Which screen an event is best seen on, when the stage shows none. */
const EVENT_SCREEN = { note: 'tablet', night: 'bedside', okwake: 'bedside' };

/** A wall-sized board in the kitchen, by day, loaded fresh (nothing open on it). */
async function kitchenByDay(extra = null) {
  const device = isBoard(state.device) && state.device !== 'bedside' ? state.device : narrow ? 'phone' : 'wall';
  state.device = device;
  state.room = 'kitchen';
  state.ha = true;
  if (state.time !== 'day') state.time = 'day';
  paint();
  remember();
  await show();
  if (extra) {
    await loadFrame(primary, boardUrl(device, 'kitchen', extra), { title: t('demo.frame.screen', { device: t(`demo.device.${device}`) }) });
  }
  return primary;
}

/** What a person does on the screen itself (shim/events.js ON_SCREEN). */
async function onScreen(name) {
  if (name === 'morning') {
    // The board's own morning brief, whatever the hour (runtime/preview-pins.js).
    await kitchenByDay({ morning: '1' });
    return;
  }
  const pane = await kitchenByDay();
  // The screen's menu, then its entry, as a person presses them.
  if (!(await clickInFrame('.hd-win__more', pane))) return;
  await pause(500);
  if (name === 'dinner') {
    await clickInFrame('[data-entry="dinner"]', pane);
    return;
  }
  if (await clickInFrame('[data-entry="chores"]', pane)) {
    await pause(700);
    // The child with a chart: chores, a bedtime routine, points.
    const doc = pane.frame?.contentDocument;
    const jamie = doc && [...doc.querySelectorAll('button, [role=button], [role=tab]')].find((b) => b.textContent.trim() === 'Jamie');
    jamie?.click();
  }
}

async function screenFor(name) {
  const want = EVENT_SCREEN[name];
  if (want && state.device !== want) {
    if (name === 'note' && isBoard(state.device) && roomOf() === 'kitchen') return waitReady(primary);
    state.device = want;
    state.room = null;
    paint();
    remember();
    await show();
    return primary;
  }
  if (!isBoard(state.device)) {
    state.device = 'wall';
    paint();
    remember();
    await show();
    return primary;
  }
  return waitReady(primary);
}

function waitReady(pane) {
  return pane?.ready ? Promise.resolve(pane) : new Promise((resolve) => pane.waiters.push(resolve));
}

async function happen(name, { text = '' } = {}) {
  if (name === 'night') {
    await screenFor('night');
    if (state.time !== 'night') setTime('night');
    toast(t('demo.event.night.toast'));
    return;
  }
  if (ON_SCREEN.includes(name)) {
    await onScreen(name);
    toast(t(`demo.event.${name}.toast`));
    return;
  }
  const pane = await screenFor(name);
  const server = pane?.frame?.contentWindow?.__demo;
  if (!server) return;
  // The board's socket open, so the event reaches it (a fresh screen opens it as it boots).
  for (let i = 0; i < 40 && !server.panelOpen(); i += 1) await pause(100);
  await server.fire(name, { text });
  toast(t(`demo.event.${name}.toast`));
  if (name === 'reminder') {
    // A house alert that is not urgent waits on the status pill; open it as a
    // person would, so the visitor sees the card. (The doorbell is a call: its
    // card, with the door's camera, comes up by itself.)
    await pause(700);
    const doc = pane.frame?.contentDocument;
    if (doc && !doc.querySelector('.hd-win__attn-row')) await clickInFrame('.hd-win__pill.is-attention', pane);
  }
  if (name === 'music') {
    // Music mode, opened the way a person opens it: the screen's menu, then Music mode.
    const doc = pane.frame?.contentDocument;
    if (doc && !doc.querySelector('.hd-detail')) {
      if (await clickInFrame('.hd-win__more', pane)) await clickInFrame('[data-entry="music-mode"]', pane);
    }
  }
}

function paintEvents() {
  const host = $('happen');
  if (host.childElementCount) return;
  for (const name of EVENTS) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'happen-button';
    button.dataset.event = name;
    const icon = document.createElement('span');
    icon.className = `happen-icon happen-icon--${name}`;
    icon.setAttribute('aria-hidden', 'true');
    const label = document.createElement('span');
    label.textContent = t(`demo.event.${name}.button`);
    button.append(icon, label);
    button.addEventListener('click', () => {
      if (name === 'note') {
        const form = $('note-form');
        form.hidden = !form.hidden;
        button.setAttribute('aria-expanded', String(!form.hidden));
        if (!form.hidden) $('note-text').focus();
        return;
      }
      happen(name);
    });
    if (name === 'note') {
      button.setAttribute('aria-controls', 'note-form');
      button.setAttribute('aria-expanded', 'false');
    }
    host.append(button);
  }
  const input = $('note-text');
  input.placeholder = t('demo.event.note.default');
  $('note-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const text = input.value.trim() || t('demo.event.note.default');
    $('note-form').hidden = true;
    host.querySelector('[data-event=note]')?.setAttribute('aria-expanded', 'false');
    happen('note', { text });
  });
}

/* --- the switches ---------------------------------------------------------- */

/** A radio group with arrow keys moving the choice (ARIA radio pattern). */
function radios(host, items, current, onPick, attr) {
  host.replaceChildren(...items.map(([id, label, extra]) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('role', 'radio');
    const on = String(id) === String(current);
    button.setAttribute('aria-checked', String(on));
    button.tabIndex = on ? 0 : -1;
    button.dataset[attr] = id;
    if (extra) button.append(extra);
    button.append(document.createTextNode(label));
    button.addEventListener('click', () => onPick(id));
    button.addEventListener('keydown', (event) => {
      const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
      if (!(event.key in keys)) return;
      event.preventDefault();
      const all = [...host.querySelectorAll('[role=radio]')];
      const next = all[(all.indexOf(button) + keys[event.key] + all.length) % all.length];
      next.focus();
      next.click();
    });
    return button;
  }));
  if (!host.querySelector('[tabindex="0"]')) host.querySelector('[role=radio]')?.setAttribute('tabindex', '0');
}

/** The device glyph on its switch: its shape, to scale with the others. */
function glyph(id) {
  const spec = DEVICES[id];
  const g = document.createElement('span');
  g.className = `glyph glyph--${id}`;
  g.setAttribute('aria-hidden', 'true');
  if (spec?.screen) {
    const w = spec.screen[0] + spec.bezel * 2;
    const h = spec.screen[1] + spec.bezel * 2;
    // A log scale: a 55-inch TV and a phone on the same row.
    const k = 22 / Math.log2(130);
    const size = Math.max(6, Math.log2(Math.max(w, h)) * k);
    g.style.setProperty('--gw', `${(w / Math.max(w, h)) * size}px`);
    g.style.setProperty('--gh', `${(h / Math.max(w, h)) * size}px`);
  }
  return g;
}

/**
 * Where the keyboard was, by the switch's own data attribute, so a rebuild
 * (paint, a new stage toolbar) puts it back on the same switch.
 */
function focusKey() {
  const node = document.activeElement;
  if (!node || node === document.body || !node.closest?.('.rail, .stage-tools, .happen')) return null;
  const attr = [...node.attributes].find((a) => a.name.startsWith('data-') && a.name !== 'data-t' && a.name !== 'data-t-label');
  return attr ? `${node.tagName.toLowerCase()}[${attr.name}="${CSS.escape(attr.value)}"]` : null;
}

function refocus(key) {
  if (!key || (document.activeElement && document.activeElement !== document.body)) return;
  document.querySelector(key)?.focus({ preventScroll: true });
}

function paint() {
  const keep = focusKey();
  paintSwitches();
  refocus(keep);
}

function paintSwitches() {
  const views = VIEWS.map((id) => [id, t(`demo.device.${id}`), glyph(id)]);
  radios($('devices'), views, state.device, setDevice, 'device');
  radios($('times'), TIMES.map((id) => [id, t(`demo.time.${id}`)]), state.time, setTime, 'time');
  radios($('has'), [['1', t('demo.ha.yes')], ['0', t('demo.ha.no')]], state.ha ? '1' : '0', (v) => setHa(v === '1'), 'ha');
  radios($('texts'), TEXTS.map((id) => [id, t(`demo.text.${id}`)]), state.text, setText, 'text');
  $('ha-about').textContent = state.ha ? t('demo.ha.yes.about') : t('demo.ha.no.about');
  paintTimePointer();
  const room = $('room');
  if (!room.options.length) {
    for (const r of catalog.rooms) room.add(new Option(r.name, r.id));
    room.addEventListener('change', () => setRoom(room.value));
  }
  room.value = state.device === 'build' ? state.room ?? 'living_room' : roomOf();
  const screen = isBoard(state.device) || (state.device === 'tv' && state.tv === 'web');
  $('room-group').hidden = !(screen || state.device === 'build' || state.device === 'eink') || (!state.ha && state.device !== 'build');
  $('ha-group').hidden = !screen;
  $('time-group').hidden = !screen;
  $('text-group').hidden = !screen;
  $('theme-group').hidden = !(screen || state.device === 'build');
  const themes = $('themes');
  themes.replaceChildren(...catalog.themes.map((theme) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('role', 'radio');
    const on = theme.id === state.theme;
    button.setAttribute('aria-checked', String(on));
    button.tabIndex = on ? 0 : -1;
    button.dataset.themeId = theme.id;
    const swatch = document.createElement('span');
    swatch.className = 'swatch';
    swatch.setAttribute('aria-hidden', 'true');
    const day = theme.swatch?.day ?? {};
    const evening = theme.swatch?.evening ?? day;
    swatch.style.setProperty('--a', day.paper ?? '#eee');
    swatch.style.setProperty('--b', evening.paper ?? '#111');
    swatch.style.setProperty('--c', day.accent ?? '#eda63f');
    const name = document.createElement('span');
    name.textContent = theme.name;
    button.append(swatch, name);
    button.addEventListener('click', () => setTheme(theme.id));
    button.addEventListener('keydown', (event) => {
      const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
      if (!(event.key in keys)) return;
      event.preventDefault();
      const all = [...themes.querySelectorAll('[role=radio]')];
      const next = all[(all.indexOf(button) + keys[event.key] + all.length) % all.length];
      next.focus();
      next.click();
    });
    return button;
  }));
  if (!themes.querySelector('[tabindex="0"]')) themes.querySelector('[role=radio]')?.setAttribute('tabindex', '0');
  $('theme-about').textContent = catalog.themes.find((th) => th.id === state.theme)?.description ?? '';
  $('happen-group').hidden = ['setup', 'build'].includes(state.device);
  paintEvents();
}

/** One line under the time of day: where Night is (said as "it's night where you are" when it is). */
function paintTimePointer() {
  const line = $('time-about');
  line.hidden = state.time === 'night';
  if (line.hidden || line.childElementCount) return;
  const hour = new Date().getHours();
  const link = document.createElement('button');
  link.type = 'button';
  link.className = 'linkish';
  link.id = 'time-pointer';
  link.textContent = t('demo.time.pointer.link');
  link.addEventListener('click', () => {
    if (isBoard(state.device)) setTime('night');
    else happen('night');
  });
  line.append(t(hour >= 21 || hour < 6 ? 'demo.time.pointer.late' : 'demo.time.pointer'), ' ', link);
}

/** The room the scene is lit for: the chosen time, or the visitor's own hour. */
function paintScene() {
  let time = state.time;
  if (time === 'auto') {
    const hour = new Date().getHours();
    time = hour >= 7 && hour < 17 ? 'day' : hour >= 17 && hour < 21 ? 'evening' : 'night';
  }
  stage.dataset.time = time;
  stage.dataset.view = state.device;
}

function setDevice(id, { room } = {}) {
  state.device = id;
  if (room !== undefined) state.room = room;
  paint();
  remember();
  return show();
}

function setRoom(id) {
  state.room = id;
  paint();
  remember();
  return show({ rebuild: state.device === 'build' });
}

async function setTheme(id) {
  state.theme = id;
  paint();
  remember();
  // Every screen on the stage wears it at once, as the admin's gallery does.
  for (const pane of panes) if (pane.ready && pane.frame && (isBoard(pane.device) || pane.device === 'tv')) postTheme(pane);
  for (const pane of panes) if (pane.url?.includes('theme=')) pane.url = pane.url.replace(/theme=[\w:%-]+/, `theme=${frameTheme(id)}`);
  if (primary?.url) $('open-full').href = fullUrl(primary.url);
}

function setTime(id) {
  state.time = id;
  paint();
  remember();
  // A fresh board for the hour: the wallpaper and the face are chosen at boot.
  return show();
}

function setHa(on) {
  state.ha = on;
  // The admin follows the house (docs/STANDALONE.md): its mode, in this tab.
  write('standalone-mode', on ? null : 'standalone');
  paint();
  remember();
  return show();
}

function setText(id) {
  state.text = id;
  paint();
  remember();
  return show();
}

$('reset').addEventListener('click', () => {
  try {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith('homeframe-demo')) sessionStorage.removeItem(key);
  } catch {
    // Nothing kept.
  }
  forgetAll();
  if (!state.ha) write('standalone-mode', 'standalone', { quiet: true });
  toast(t('demo.reset.done'));
  show({ rebuild: true });
});

let fitTimer = 0;
window.addEventListener('resize', () => {
  cancelAnimationFrame(fitTimer);
  fitTimer = requestAnimationFrame(fitAll);
});

/* --- the tour -------------------------------------------------------------- */

/** A rect inside the screen's frame, in the page's own coordinates. */
function inFrame(selector, pane = primary) {
  const frame = pane?.frame;
  const node = frame?.contentDocument?.querySelector(selector);
  if (!node) return frame ?? null;
  const outer = frame.getBoundingClientRect();
  const inner = node.getBoundingClientRect();
  const scale = outer.width / frame.offsetWidth || 1;
  return new DOMRect(outer.left + inner.left * scale, outer.top + inner.top * scale, inner.width * scale, inner.height * scale);
}

async function clickInFrame(selector, pane = primary) {
  for (let i = 0; i < 30; i += 1) {
    const node = pane?.frame?.contentDocument?.querySelector(selector);
    if (node) {
      node.click();
      return true;
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  return false;
}

const deviceButton = (id) => document.querySelector(`button[data-device='${id}']`);

/** The kitchen's board for a tour step: fresh, by day, on the wall (a phone on a phone). */
const tourKitchen = () => kitchenByDay();

/*
 * The tour is the pitch in a minute (the reasons, not the interface): a room at
 * a glance, the doorbell, Dinner's ready, the family's chores, the TV, the
 * night, the phone, a new screen by its code, and where to go next. Each step
 * leaves something for the visitor to press.
 */
const TOUR = [
  { id: 'glance', target: () => inFrame('.hd-win__tile--light') ?? primary?.frame ?? stage,
    enter: tourKitchen },
  { id: 'doorbell', target: () => inFrame('.hd-intercom__door-cam, .hd-intercom'),
    enter: async () => { await tourKitchen(); await happen('doorbell'); } },
  { id: 'dinner', target: () => inFrame('[data-entry="dinner"]'),
    enter: async () => { const pane = await tourKitchen(); await clickInFrame('.hd-win__more', pane); } },
  { id: 'family', target: () => inFrame('.hd-detail, .hd-win__overlay'),
    enter: async () => onScreen('chores') },
  { id: 'tv', target: () => primary?.scene.device ?? deviceButton('tv'),
    enter: async () => setDevice('tv', { room: null }) },
  { id: 'night', target: () => primary?.scene.device ?? $('times'),
    enter: async () => { state.time = 'night'; await setDevice('bedside', { room: null }); } },
  { id: 'phone', target: () => primary?.scene.device ?? deviceButton('phone'),
    enter: async () => { state.time = 'day'; await setDevice('phone', { room: null }); } },
  { id: 'setup', target: () => $('setup-help') ?? deviceButton('setup'),
    enter: async () => { state.setup = 'pair'; await setDevice('setup'); } },
  { id: 'yours', target: () => document.querySelector('.foot a') ?? $('devices'),
    enter: async () => { state.time = 'day'; await setDevice(narrow ? 'phone' : 'wall', { room: null }); } },
].map((step) => ({ ...step, title: t(`demo.tour.${step.id}.title`), body: t(`demo.tour.${step.id}.body`) }));

const tour = createTour({
  steps: TOUR,
  onStep: (index) => {
    state.tour = index;
    remember();
  },
});
$('tour-start').addEventListener('click', () => tour.start(0));

/* --- the recordings' remote (tools/media/record.py) ------------------------ */

let captionTimer = 0;
let kineticTimers = [];

/* The promo's one "Pick your look" moment (tools/media/promo.json): the same
 * living-room wall in several themes, side by side, each named. The rest of the
 * promo stays in one theme, so the type never changes between views (#53).
 * Built once per set of themes, and kept while the card's words change: an
 * iframe moved in the document loads again. */
let looks = null;

function looksRow(ids) {
  const key = ids.join(',');
  if (looks?.key === key) return looks.row;
  const row = document.createElement('div');
  row.className = 'card-looks';
  const frames = new Map();
  const [w, h] = DEVICES.wall.css;
  for (const id of ids) {
    const name = catalog.themes.find((th) => th.id === id)?.name ?? id;
    const cell = document.createElement('figure');
    cell.className = 'card-look';
    const glass = document.createElement('div');
    glass.className = 'card-look__glass';
    const frame = document.createElement('iframe');
    frame.width = String(w);
    frame.height = String(h);
    frame.style.width = `${w}px`;
    frame.style.height = `${h}px`;
    frame.title = name;
    frame.tabIndex = -1;
    frame.src = boardUrl('wall', 'living_room', { theme: frameTheme(id), phase: 'day' });
    glass.append(frame);
    const label = document.createElement('figcaption');
    label.textContent = name;
    cell.append(glass, label);
    row.append(cell);
    frames.set(frame, id);
  }
  looks = { key, row, frames };
  return row;
}

/** The screens in the card, scaled to their cells. */
function fitLooks() {
  const glass = looks?.row.querySelector('.card-look__glass');
  if (glass) looks.row.style.setProperty('--look-scale', String(glass.clientWidth / DEVICES.wall.css[0]));
}
window.addEventListener('resize', fitLooks);

window.demoStage = {
  device: (id, options) => setDevice(id, options),
  /** Several switches at once, one load: {device, room, theme, phase|time, ha, text, setup, tv}. */
  go(next) {
    if (VIEWS.includes(next.device)) state.device = next.device;
    if (next.room !== undefined) state.room = next.room;
    if (catalog.themes.some((th) => th.id === next.theme) || next.theme === 'artifact') state.theme = next.theme;
    const time = next.time ?? next.phase;
    if (TIMES.includes(time)) state.time = time;
    if (typeof next.ha === 'boolean') state.ha = next.ha;
    if (TEXTS.includes(next.text)) state.text = next.text;
    if (SETUP_STEPS.includes(next.setup)) state.setup = next.setup;
    if (next.tv) state.tv = next.tv === 'web' ? 'web' : 'app';
    paint();
    remember();
    return show();
  },
  room: setRoom,
  theme: setTheme,
  phase: setTime,
  time: setTime,
  happen: (name, options) => happen(name, options),
  typeCode,
  tour: (n) => (n === null ? tour.stop() : tour.start(n)),
  get ready() {
    return panes.length > 0 && panes.every((p) => p.ready);
  },
  /** A title card over the stage (the recordings' opening and closing), or null to lift it. */
  card(card) {
    let box = document.getElementById('card');
    if (!card) {
      box?.classList.remove('is-on');
      return;
    }
    if (!box) {
      box = document.createElement('div');
      box.id = 'card';
      box.className = 'card';
      document.body.append(box);
    }
    // "Pick your look" already up: only its words change, its screens stay loaded.
    if (card.kind === 'looks' && looks && box.contains(looks.row) && looks.key === (card.themes ?? []).join(',')) {
      box.querySelector('.card-title').textContent = card.title ?? '';
      box.querySelector('.card-sub').textContent = card.sub ?? '';
      requestAnimationFrame(() => box.classList.add('is-on'));
      return;
    }
    const logo = document.createElement('img');
    logo.src = './brand/lockup-dark.svg';
    logo.alt = 'Homeframe';
    const title = document.createElement('p');
    title.className = 'card-title';
    title.textContent = card.title ?? '';
    const sub = document.createElement('p');
    sub.className = 'card-sub';
    sub.textContent = card.sub ?? '';
    const extra = [];
    // The promo's "problem" beat: screens that each do their own thing.
    if (card.kind === 'screens') {
      const row = document.createElement('div');
      row.className = 'card-screens';
      for (const kind of ['tablet', 'phone', 'wall', 'tv']) {
        const s = document.createElement('div');
        s.className = `card-screen card-screen--${kind}`;
        row.append(s);
      }
      extra.push(row);
    }
    if (card.badges?.length) {
      const row = document.createElement('div');
      row.className = 'card-badges';
      for (const text of card.badges) {
        const b = document.createElement('span');
        b.textContent = text;
        row.append(b);
      }
      extra.push(row);
    }
    if (card.kind === 'looks') {
      box.replaceChildren(title, sub, looksRow(card.themes ?? []));
      requestAnimationFrame(fitLooks);
    } else if (card.kind === 'screens') box.replaceChildren(...extra, title, sub);
    else box.replaceChildren(...(card.logo === false ? [] : [logo]), title, sub, ...extra);
    box.dataset.kind = card.kind ?? '';
    requestAnimationFrame(() => box.classList.add('is-on'));
  },
  /** A finger's touch at a point of the page, so a recording shows what was pressed. */
  tap(x, y) {
    const dot = document.createElement('div');
    dot.className = 'tap';
    dot.style.left = `${x}px`;
    dot.style.top = `${y}px`;
    document.body.append(dot);
    setTimeout(() => dot.remove(), 900);
  },
  caption(text, sub = '') {
    const box = $('caption');
    clearTimeout(captionTimer);
    if (!text) {
      box.classList.remove('is-on');
      captionTimer = setTimeout(() => { box.hidden = true; }, 400);
      return;
    }
    box.hidden = false;
    box.replaceChildren(document.createTextNode(text));
    if (sub) {
      const small = document.createElement('small');
      small.textContent = sub;
      box.append(small);
    }
    requestAnimationFrame(() => box.classList.add('is-on'));
  },
  /**
   * The promo's kinetic captions (tools/media/promo.json): lines that arrive word
   * by word, the newest bright and the ones before it dimmed, in the lower third.
   * `parts` is [{text, at (ms from now), strong}]; [] clears.
   */
  kinetic(parts) {
    const box = $('kinetic') ?? (() => {
      const made = document.createElement('div');
      made.id = 'kinetic';
      made.className = 'kinetic';
      stage.append(made);
      return made;
    })();
    for (const timer of kineticTimers) clearTimeout(timer);
    kineticTimers = [];
    if (!parts?.length) {
      box.classList.add('is-leaving');
      kineticTimers.push(setTimeout(() => box.replaceChildren(), 400));
      return;
    }
    box.classList.remove('is-leaving');
    box.replaceChildren();
    for (const part of parts) {
      kineticTimers.push(setTimeout(() => {
        for (const old of box.children) old.classList.add('is-before');
        const line = document.createElement('div');
        line.className = `kinetic-line${part.strong ? ' is-strong' : ''}`;
        part.text.split(/(\s+)/).forEach((word, i) => {
          if (!word.trim()) {
            line.append(word);
            return;
          }
          const span = document.createElement('span');
          span.textContent = word;
          span.style.animationDelay = `${i * 45}ms`;
          line.append(span);
        });
        box.append(line);
        while (box.children.length > 2) box.firstElementChild.remove();
      }, Math.max(0, part.at ?? 0)));
    }
  },
  /** A slow push-in (or pull-back) on the scene: to `scale` over `ms`. */
  push(scale = 1, ms = 0) {
    sceneHost.style.transition = ms ? `transform ${ms}ms cubic-bezier(0.25, 0.1, 0.25, 1)` : 'none';
    sceneHost.style.transform = `scale(${scale})`;
  },
};

/* --- start ------------------------------------------------------------------ */

async function start() {
  try {
    const response = await fetch('./themes.json');
    if (response.ok) {
      const body = await response.json();
      catalog = { themes: body.themes ?? [], eink: body.eink ?? [], appearance: body.appearance ?? null, rooms: body.rooms?.length ? body.rooms : FALLBACK_ROOMS };
    }
  } catch {
    // The rooms the demo house is known to have; no themes to pick.
  }
  const entry = galleryId ? (await readJson('../gallery/index.json'))?.entries?.find((e) => e.id === galleryId) : null;
  if (entry) await applyGallery(entry);
  if (!catalog.themes.some((th) => th.id === state.theme)) state.theme = catalog.themes[0]?.id ?? 'artifact';
  if (!state.ha) write('standalone-mode', 'standalone', { quiet: true });
  paint();
  remember();
  const loaded = show();
  const event = params.get('event');
  const tourAt = Number(params.get('tour'));
  if (!stageOnly && Number.isInteger(tourAt) && tourAt >= 1) tour.start(tourAt - 1);
  else if (!stageOnly && !tourSeen() && !event && !params.has('device') && !gallery) loaded.then(() => tour.start(0));
  // What is shown, said once (a theme that could not be read is the one it starts from: no word).
  const said = gallery?.theme ? 'demo.gallery.theme' : gallery?.entry.kind === 'board' ? 'demo.gallery.board' : null;
  if (said && !stageOnly) loaded.then(() => toast(t(said, { title: gallery.entry.title || gallery.entry.id })));
  if (EVENTS.includes(event)) loaded.then(() => happen(event));
}

start();
