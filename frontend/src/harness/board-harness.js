/**
 * A GRID board, headless, on demo data: the tiles the widgets draw, laid out
 * the way a grid board was before the window replaced it (renderer.js now
 * refuses a page that is not the window, so nothing in the runtime lays tiles
 * out any more). This page exists so the themes' tile, widget and chrome
 * variants (runtime/css/themes/board.css) can be seen and crawled: the kitchen
 * board of the approved comps (ADMIN-UX-PLAN §16.4: header strip with the clock
 * and the status pills, scene chips, tabs, lights, camera, weather, calendar,
 * timer, people, shopping list, doors, speaker).
 *
 * Never shipped (vite.crawl.config.mjs builds it beside crawl/index.html).
 *
 *   ?theme=<id>             a shipped theme (harness/themes.json), as crawl-harness.js
 *   ?phase=evening|night    the stage the theme draws
 *   ?rest=1                 the resting stage ([data-rest] on the mount)
 *   ?device=wall|tv|phone   the device class the theme adapts to
 *   ?tier=low|standard|high the render tier (low: the Pi 3B swaps, core/world.js)
 *   ?scheme=light|dark      the no-theme palette (default light, as a wall by day)
 *   ?layout=<preset>        force a layout preset (otherwise the theme's)
 *   ?calendar=month|agenda  the calendar tile as the family calendar (four
 *                           calendars, three people: crawl-fixtures.js
 *                           standalone) in that view (#81)
 *
 * No server and no Home Assistant: services are recorded, never sent
 * (window.__crawlCalls). Pictures are the crawl's drawn stills (/__still/*).
 */
import { registerBuiltinWidgets } from '../runtime/index.js';
import { resolve } from '../widgets/registry.js';
import { wearWorld } from '../core/world.js';
import { apiFor, frigateFor, houseStates, standaloneApi, STANDALONE_PEOPLE } from './crawl-fixtures.js';
import { loadPeople } from '../core/people.js';
import THEMES from './themes.json';

const params = new URLSearchParams(globalThis.location.search);
const html = document.documentElement;
const device = ['tv', 'phone'].includes(params.get('device')) ? params.get('device') : 'wall';
html.dataset.tier = params.get('tier') ?? (device === 'wall' ? 'high' : 'standard');
html.dataset.theme = params.get('scheme') === 'dark' ? 'dark' : 'light';
if (params.get('phase')) html.dataset.phase = params.get('phase');
if (params.get('phase') === 'night') html.dataset.night = 'true';
const themeId = params.get('theme');
const theme = globalThis.__crawlTheme?.attrs ? globalThis.__crawlTheme : (themeId ? THEMES[themeId] : null);
if (theme) {
  wearWorld(theme, { deviceClass: device });
  // The device's own layout (devices.tv.layout / devices.phone.layout), as the
  // server's profile would pick it.
  const own = theme.devices?.[device]?.layout;
  if (own) html.setAttribute('data-th-layout', own);
  const cols = theme.devices?.phone?.columns;
  if (device === 'phone' && cols) html.style.setProperty('--hd-grid-phone-cols', String(cols));
}
if (params.get('layout')) html.setAttribute('data-th-layout', params.get('layout'));

registerBuiltinWidgets();

/* --- the demo house: the crawl's, plus what the comps show ---------------- */
const now = Date.now();
const minutes = (n) => new Date(now + n * 60000).toISOString();
const states = houseStates();
const put = (id, state, attributes) => { states[id] = { entity_id: id, state, attributes }; };
put('light.kitchen_main', 'on', { friendly_name: 'Ceiling', brightness: 178, supported_color_modes: ['brightness'] });
put('light.kitchen_counter', 'on', { friendly_name: 'Island', brightness: 115, supported_color_modes: ['brightness'] });
put('light.kitchen_cabinets_with_a_long_name', 'off', { friendly_name: 'Cabinets', supported_color_modes: ['brightness'] });
put('light.living_main', 'off', { friendly_name: 'Dining ceiling', supported_color_modes: ['brightness'] });
put('light.living_lamp', 'off', { friendly_name: 'Dining lamp', supported_color_modes: ['brightness'] });
put('timer.kitchen', 'active', { friendly_name: 'Porridge', duration: '0:06:45', finishes_at: minutes(4.2), remaining: '0:04:12' });
put('media_player.kitchen', 'playing', {
  friendly_name: 'Kitchen speaker', volume_level: 0.34, media_title: 'Morning mix', media_artist: 'A playlist',
  media_duration: 240, media_position: 30, media_position_updated_at: new Date(now).toISOString(),
});
put('weather.home', 'sunny', { friendly_name: 'Outside', temperature: 48, apparent_temperature: 45, temperature_unit: '°F' });
put('person.alex', 'home', { friendly_name: 'Alex' });
put('person.sam', 'Work', { friendly_name: 'Sam' });
put('lock.front_door', 'locked', { friendly_name: 'Front door' });
put('lock.back_door', 'locked', { friendly_name: 'Back door' });
put('binary_sensor.back_gate', 'on', { friendly_name: 'Front gate', device_class: 'door' });
put('climate.main', 'heat', { friendly_name: 'Heating', temperature: 70, current_temperature: 69, hvac_action: 'heating', hvac_modes: ['off', 'heat', 'cool'] });

const day = (offset) => { const d = new Date(now); d.setDate(d.getDate() + offset); return d; };
const at = (h, m) => { const d = new Date(now); d.setHours(h, m, 0, 0); return d.toISOString(); };
const familyCalendar = ['month', 'agenda'].includes(params.get('calendar')) ? params.get('calendar') : null;
if (familyCalendar) await loadPeople(async () => ({ ok: true, json: async () => ({ people: STANDALONE_PEOPLE }) }));
const api = apiFor({
  getTodoItems: async () => ['Coffee beans', 'Oat milk', 'Lemons'].map((summary, i) => ({ summary, status: 'needs_action', uid: String(i) })),
  getCalendarEvents: familyCalendar ? standaloneApi().getCalendarEvents : async () => [
    { summary: 'School run', start: at(8, 15), end: at(8, 45), entity_id: 'calendar.family' },
    { summary: 'Dentist, Sam', start: at(14, 30), end: at(15, 15), entity_id: 'calendar.family' },
  ],
  getForecast: async () => [52, 49, 46, 50, 47].map((t, i) => ({
    datetime: day(i).toISOString(), temperature: t, templow: t - 9, condition: i % 2 ? 'partlycloudy' : 'sunny',
  })),
});

/* --- the board ------------------------------------------------------------
 * `c`/`r`: the tile's span on the six-column rhythm. `in`: the layout presets
 * the tile is on (hero gives a column to the face and keeps six tiles; shelf
 * keeps one row of five; dense fills eight columns with twelve; roomy keeps
 * six larger ones). The presets choose, the CSS lays out (themes/board.css). */
const ALL = 'grid dense roomy hero shelf phone';
const TILES = [
  { id: 'face', type: 'clock', config: { show_date: true }, in: 'hero shelf', face: true },
  { id: 'lights', type: 'entity-group', in: ALL, config: { name: 'Kitchen lights', entity_ids: ['light.kitchen_main', 'light.kitchen_counter'] } },
  { id: 'camera', type: 'camera', in: ALL, config: { camera: 'front', live: false, name: 'Front door' } },
  { id: 'weather', type: 'weather', in: ALL, config: { entity_id: 'weather.home', forecast: 'daily' } },
  { id: 'calendar', type: 'calendar', in: 'grid dense roomy hero phone', config: familyCalendar
    ? { entities: ['calendar.homeframe_family', 'calendar.homeframe_school', 'calendar.homeframe_alex', 'calendar.homeframe_sam'], view: familyCalendar, name: 'Calendar' }
    : { entities: ['calendar.family'], name: 'Calendar' } },
  { id: 'timer', type: 'timer', in: 'grid dense phone', config: { entity_id: 'timer.kitchen', name: 'Timer' } },
  { id: 'people', type: 'people', in: 'grid dense roomy phone', config: { entity_ids: ['person.alex', 'person.sam'], name: 'People' } },
  { id: 'shopping', type: 'todo', in: 'grid dense roomy phone', config: { entity_id: 'todo.shopping', name: 'Shopping list' } },
  { id: 'doors', type: 'glance', in: ALL, config: { name: 'Doors', entity_ids: ['lock.front_door', 'lock.back_door', 'binary_sensor.back_gate'] } },
  { id: 'speaker', type: 'media', in: 'grid dense roomy hero shelf phone', config: { entity_id: 'media_player.kitchen', name: 'Kitchen speaker' } },
  { id: 'blinds', type: 'cover', in: 'dense', config: { entity_id: 'cover.living_right', name: 'Blinds' } },
  { id: 'heating', type: 'thermostat', in: 'dense', config: { entity_id: 'climate.main', name: 'Heating' } },
  { id: 'dining', type: 'entity-group', in: 'dense', config: { name: 'Dining lights', entity_ids: ['light.living_main', 'light.living_lamp'] } },
];
const DASHBOARD = {
  id: 'kitchen-grid',
  name: 'Kitchen',
  pages: ['Home', 'Media', 'House', 'Cameras', 'Recipes'].map((name) => ({ id: name.toLowerCase(), name, widgets: [] })),
};
const STATUS = { type: 'status', config: { scenes: ['scene.kitchen_cook', 'scene.kitchen_dim', 'scene.living_relax', 'scene.bed_night'] } };
const TABS = { type: 'tabs', config: {} };
for (const [id, name] of [['scene.kitchen_cook', 'Morning'], ['scene.kitchen_dim', 'Cooking'], ['scene.living_relax', 'Dinner'], ['scene.bed_night', 'Night light']]) {
  put(id, '2026-01-01T07:00:00+00:00', { friendly_name: name });
}

const calls = [];
globalThis.__crawlCalls = calls;
const frigate = {
  ...frigateFor(),
  getCamera: async (name) => ({ name, label: 'Front door', enabled: true, detect: true, record: true, online: true }),
  getEvents: async () => [],
  eventThumbnailUrl: () => '/__still/front.svg',
};
function contextFor(instance, widget) {
  return {
    config: instance.config ?? {},
    actions: {},
    state: states[instance.config?.entity_id] ?? null,
    states,
    mode: 'runtime',
    held: device === 'phone',
    panelId: null,
    activity: null,
    dock: { dismissed: () => false, restore: () => {}, subscribe: () => () => {} },
    dashboard: DASHBOARD,
    pageId: 'home',
    widget,
    api,
    frigate,
    callService: async (domain, service, data) => { calls.push({ domain, service, data }); return {}; },
    notify: () => {},
    navigate: () => {},
    confirm: async () => true,
    openMoreInfo: () => {},
    isUrlAllowed: () => false,
  };
}
function mount(instance, extra = {}) {
  const { widget } = resolve(instance.type);
  const ctx = contextFor(instance, widget);
  let element;
  try {
    element = widget.render(ctx);
  } catch (error) {
    console.error('board harness: render failed', instance.type, error);
    element = document.createElement('div');
    element.className = 'hd-tile hd-tile--broken';
    element.textContent = instance.type;
  }
  ctx.element = element;
  const wrapper = document.createElement('div');
  wrapper.className = 'hd-widget';
  wrapper.dataset.widgetId = instance.id ?? instance.type;
  wrapper.dataset.type = instance.type;
  for (const [k, v] of Object.entries(extra)) wrapper.dataset[k] = v;
  wrapper.append(element);
  try { widget.update?.(element, ctx); } catch { /* a widget that cannot update still shows its first paint */ }
  return wrapper;
}

const canvas = document.createElement('div');
canvas.className = 'hd-canvas hd-canvas--grid';
if (device === 'phone') canvas.dataset.held = 'phone';
if (theme?.photo) canvas.style.setProperty('--th-photo-img', `url('../runtime/themes/${theme.photo}.jpg')`);
const board = document.createElement('div');
board.className = 'hd-surface hd-grid-board';
const chrome = document.createElement('div');
chrome.className = 'hd-grid-board__chrome';
chrome.append(mount({ id: 'status', ...STATUS }, { chrome: 'status' }), mount({ id: 'tabs', ...TABS }, { chrome: 'tabs' }));
const grid = document.createElement('div');
grid.className = 'hd-grid';
for (const tile of TILES) grid.append(mount(tile, { in: tile.in, ...(tile.face ? { face: '1' } : {}) }));
board.append(chrome, grid);
// The ambient art at the foot (data-th-art): one layer, behind the board.
const art = document.createElement('div');
art.className = 'hd-grid-art';
art.setAttribute('aria-hidden', 'true');
art.innerHTML = '<svg viewBox="0 0 1600 300" preserveAspectRatio="none"><path class="hd-grid-art__h3" d="M0 170 C 220 120 420 140 640 110 S 1100 60 1600 120 V300 H0Z"/><path class="hd-grid-art__h2" d="M0 210 C 260 170 520 200 800 165 S 1300 150 1600 185 V300 H0Z"/><path class="hd-grid-art__h1" d="M0 250 C 300 225 600 245 900 222 S 1400 230 1600 240 V300 H0Z"/></svg>';
canvas.append(art, board);
const mountPoint = document.getElementById('hd-root');
if (params.get('rest') === '1') mountPoint.dataset.rest = 'window';
mountPoint.append(canvas);

// Lets the async faces (forecast, calendar, list) paint, then says so.
setTimeout(() => { globalThis.__crawlReady = true; }, 600);
globalThis.__hf = { states, calls, canvas };
