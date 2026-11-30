/**
 * The census, as a fixture.
 *
 * Twenty tiles across three panels were rendering content below their own
 * bottom edge, and every one of them was on a card the gallery's comfortable
 * 6x5 cell does not resemble: wide and short (945x185), short and narrow
 * (470x225), a 39px scene band. `e2e/gallery.spec.mjs` has asserted "no widget
 * spills out of its tile" for a while and passed throughout, because the size
 * that breaks these widgets was never on the sheet.
 *
 * So the sizes here are not chosen, they are *recorded*: each is a card the
 * packer actually drew on the desk, kitchen or bedroom panel, at that panel's
 * own scale and touch floor. Keep them as measured. A number rounded to
 * something tidier is a case that no longer reproduces anything.
 *
 * This module runs inside the browser; the spec bundles it and injects it, so
 * no backend and no dashboard are involved — the question is only whether a
 * widget can fit a box, and that needs a layout engine and nothing else.
 */

import calendarWidget from '../../src/widgets/calendar.js';
import entityGroupWidget from '../../src/widgets/entity-group.js';
import fallbackWidget from '../../src/widgets/fallback.js';
import peopleWidget from '../../src/widgets/people.js';
import scenesWidget from '../../src/widgets/scenes.js';
import { tier1Widgets } from '../../src/widgets/tier1.js';
import { tier2Widgets } from '../../src/widgets/tier2.js';

const byType = (list, type) => list.find((widget) => widget.type === type);
const mediaWidget = byType(tier1Widgets, 'media');
const sensorWidget = byType(tier1Widgets, 'sensor');
const thermostatWidget = byType(tier1Widgets, 'thermostat');
const weatherWidget = byType(tier2Widgets, 'weather');
const logbookWidget = byType(tier2Widgets, 'logbook');
const lockWidget = byType(tier2Widgets, 'lock');
const gaugeWidget = byType(tier2Widgets, 'gauge');

/**
 * The panels the census was taken on, plus the living-room tablet.
 *
 * `touch` is physical, not a multiple of the scale: the desk's 7in 1080p glass
 * is ~315 PPI, so 9mm of it is 112px, where the same 9mm on the kitchen's 15in
 * panel is 52. Those two numbers are most of why the same widget fits one wall
 * and not the other.
 */
export const PANELS = {
  desk: { scale: 2.2, touch: 112 },
  kitchen: { scale: 1, touch: 52 },
  bedroom: { scale: 1, touch: 52 },
  /* The living room's 10in 1920x1200 tablet: scale 1.5, and a 79px touch
     floor, both read off `e2e/fixtures/profiles.json` and the matrix's own
     `V5 touch-floor livingroom/home` entry. It is here for one card, the
     group control at the box the dock edge leaves it in. */
  tablet: { scale: 1.5, touch: 79 },
};

const iso = (ms) => new Date(ms).toISOString();
const dayAt = (offset, hour) => {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  date.setHours(hour, 0, 0, 0);
  return date.toISOString();
};

const state = (entityId, value, attributes = {}) => ({
  entity_id: entityId,
  state: value,
  attributes,
  last_changed: iso(Date.now() - 3_600_000),
});

const climate = state('climate.house', 'heat', {
  friendly_name: 'House Climate', temperature: 71, current_temperature: 69,
  hvac_modes: ['off', 'heat', 'cool', 'heat_cool', 'auto'],
  hvac_action: 'heating', min_temp: 50, max_temp: 90,
});
const playing = state('media_player.office_tv', 'playing', {
  friendly_name: 'Office TV', media_title: 'Some Long Track Title Here',
  media_artist: 'An Artist', volume_level: 0.4, media_duration: 300,
  media_position: 120, media_position_updated_at: iso(Date.now()),
  supported_features: 4 | 16 | 32 | 512 | 131072,
});
const sky = state('weather.home', 'partlycloudy', {
  friendly_name: 'Forecast Home', temperature: 71, apparent_temperature: 78,
  humidity: 55, wind_speed: 8, wind_speed_unit: 'mph',
});
const power = state('sensor.power', '319', {
  friendly_name: 'House Power', unit_of_measurement: 'W', device_class: 'power',
});
const frontDoor = state('lock.front', 'locked', { friendly_name: 'Front Door Lock' });
const battery = state('sensor.car_battery', '38',
  { friendly_name: 'Car battery', unit_of_measurement: '%', device_class: 'battery' });

const bulbs = {};
for (let index = 0; index < 8; index += 1) {
  bulbs[`light.g${index}`] = state(`light.g${index}`, index % 2 ? 'on' : 'off',
    { friendly_name: `Group Light Number ${index}`, brightness: 180 });
}
const household = {};
for (let index = 0; index < 5; index += 1) {
  household[`person.p${index}`] = state(`person.p${index}`, index % 2 ? 'home' : 'not_home',
    { friendly_name: `Person Number ${index}` });
}
const scenes = {};
for (let index = 0; index < 6; index += 1) {
  scenes[`scene.s${index}`] = state(`scene.s${index}`, 'unknown',
    { friendly_name: `Kitchen Scene Number ${index}` });
}

/**
 * Enough of a context to render. Every fetch resolves with a *full* answer —
 * seven forecast days, twenty-four logbook entries, fourteen events — because
 * the defect is about content that does not fit, and a fixture that returns
 * three of everything fits anywhere.
 */
const base = {
  actions: {},
  mode: 'runtime',
  callService: async () => ({}),
  notify: () => {},
  openMoreInfo: () => {},
  api: {
    musicStatus: async () => ({ available: true }),
    musicPlayers: async () => ({ players: [{ id: 'k', name: 'Kitchen', available: true }] }),
    musicSearch: async () => ({ results: [] }),
    getTodoItems: async () => [],
    getHistory: async () => ({ history: [] }),
    getForecast: async () => Array.from({ length: 7 }, (_, index) => ({
      datetime: dayAt(index, 12), condition: 'partlycloudy',
      temperature: 70 + index, templow: 50 + index,
    })),
    getLogbook: async () => ({
      entries: Array.from({ length: 24 }, (_, index) => ({
        when: Math.floor(Date.now() / 1000) - index * 900,
        name: 'Front Door',
        message: index % 2 ? 'was opened' : 'was closed',
      })),
    }),
    getCalendarEvents: async () => Array.from({ length: 14 }, (_, index) => ({
      summary: `Event number ${index + 1} with a fairly long title`,
      start: dayAt(Math.floor(index / 2), 9 + (index % 2) * 5),
      end: dayAt(Math.floor(index / 2), 10 + (index % 2) * 5),
      entity_id: 'calendar.family',
    })),
  },
};

/** Every card in the census, at the size it was measured. */
export const CASES = [
  // Every chip row this face can grow at once — app shortcuts, favorites and
  // the search chip — because that is the card the census measured. A media
  // tile with none of them configured fits anywhere and proves nothing.
  { id: 'desk-office-media', panel: 'desk', w: 945, h: 391, widget: mediaWidget,
    ctx: {
      config: {
        entity_id: 'media_player.office_tv',
        apps: 'Plex, YouTube, Netflix, Prime Video',
        favorites: 'Morning jazz=a, News=b, Focus=c',
      },
      state: playing,
      states: { 'media_player.office_tv': playing },
    } },
  { id: 'desk-house-group', panel: 'desk', w: 945, h: 458, widget: entityGroupWidget,
    ctx: { config: { name: 'House Lights', entity_ids: Object.keys(bulbs) },
      state: null, states: bulbs } },
  { id: 'desk-thermostat', panel: 'desk', w: 945, h: 476, widget: thermostatWidget,
    ctx: { config: { entity_id: 'climate.house' }, state: climate,
      states: { 'climate.house': climate } } },
  { id: 'desk-calendar', panel: 'desk', w: 945, h: 476, widget: calendarWidget,
    ctx: { config: { entities: ['calendar.family'] }, state: null, states: {} } },
  { id: 'desk-lock', panel: 'desk', w: 308, h: 233, widget: lockWidget,
    ctx: { config: { entity_id: 'lock.front' }, state: frontDoor,
      states: { 'lock.front': frontDoor } } },
  { id: 'desk-entity', panel: 'desk', w: 308, h: 233, widget: fallbackWidget,
    ctx: { config: { entity_id: 'lock.front' }, state: frontDoor,
      states: { 'lock.front': frontDoor } } },
  { id: 'desk-weather', panel: 'desk', w: 945, h: 185, widget: weatherWidget,
    ctx: { config: { entity_id: 'weather.home' }, state: sky,
      states: { 'weather.home': sky } } },
  { id: 'desk-power', panel: 'desk', w: 945, h: 185, widget: sensorWidget,
    ctx: { config: { entity_id: 'sensor.power', prominent: true }, state: power,
      states: { 'sensor.power': power } } },

  { id: 'kitchen-scenes', panel: 'kitchen', w: 1904, h: 39, widget: scenesWidget,
    ctx: { config: { entity_ids: Object.keys(scenes), max: 6 }, state: null, states: scenes } },
  { id: 'kitchen-weather', panel: 'kitchen', w: 470, h: 225, widget: weatherWidget,
    ctx: { config: { entity_id: 'weather.home' }, state: sky,
      states: { 'weather.home': sky } } },
  { id: 'kitchen-calendar', panel: 'kitchen', w: 948, h: 411, widget: calendarWidget,
    ctx: { config: { entities: ['calendar.family'] }, state: null, states: {} } },
  { id: 'kitchen-logbook', panel: 'kitchen', w: 948, h: 365, widget: logbookWidget,
    ctx: { config: { entity_id: 'lock.front' }, state: frontDoor,
      states: { 'lock.front': frontDoor } } },
  { id: 'kitchen-climate', panel: 'kitchen', w: 470, h: 225, widget: thermostatWidget,
    ctx: { config: { entity_id: 'climate.house' }, state: climate,
      states: { 'climate.house': climate } } },
  { id: 'kitchen-people-away', panel: 'kitchen', w: 709, h: 307, widget: peopleWidget,
    ctx: { config: { entity_ids: Object.keys(household) }, state: null, states: household } },

  { id: 'bedroom-climate', panel: 'bedroom', w: 948, h: 551, widget: thermostatWidget,
    ctx: { config: { entity_id: 'climate.house' }, state: climate,
      states: { 'climate.house': climate } } },
  { id: 'bedroom-people', panel: 'bedroom', w: 709, h: 272, widget: peopleWidget,
    ctx: { config: { entity_ids: Object.keys(household) }, state: null, states: household } },

  /* The two widgets whose display figure is capped against a container, at
   * the sizes where the cap actually bites. Unlike every case above these
   * two are not recorded off a live panel — no board draws either widget
   * this short — and that is the point: a cap nothing exercises is a cap
   * nobody has tested.
   *
   * The gauge: 470px is the kitchen's real gauge column, 185px its real
   * banner height. The header and the tile padding take 107px of it, so the
   * body is 78px, under the ~87px where `30cqh` first falls below the
   * authored 26px x scale. On the boards it is inert (the kitchen's own
   * dials have a 170px body) and the matrix says so. Measured here: body
   * 78.13px, readout 23.44px against the authored 26 — the cap bites. */
  { id: 'kitchen-gauge-short', panel: 'kitchen', w: 470, h: 185, widget: gaugeWidget,
    ctx: { config: { entity_id: 'sensor.car_battery', min: 0, max: 100 }, state: battery,
      states: { 'sensor.car_battery': battery } } },
  /* The group control at the living-room tablet's own box with the bar up,
   * 706.25 x 318.88 rounded to the pixel: the card whose figure was painting
   * its caption across its drag track.
   *
   * It renders here what the panel renders there, now that the cell restates
   * the scale-derived tokens (`scaledRootTokens` below): slot 65.00 against
   * the board's 64.88, track 21.00 against 21.00, number 30.00 against 29.88,
   * caption line box 24px — the slot flooring at the composed figure and
   * taking the track down to its own `14px x 1.5` floor to get there. Before
   * that restatement this cell drew the scale-1 arithmetic inside a 1.5
   * profile — number 22, slot 46, track 58 — and reproduced no card at all. */
  { id: 'livingroom-group-short', panel: 'tablet', w: 706, h: 319, widget: entityGroupWidget,
    ctx: { config: { name: 'Lights', entity_ids: Object.keys(bulbs) },
      state: null, states: bulbs } },
];

/**
 * Every token the sheet declares on `:root` whose value reaches
 * `var(--hd-scale)`, read off the live CSSOM.
 *
 * A custom property is substituted where it is DECLARED. The panels move the
 * root's `--hd-scale` (`src/runtime/index.js` `applyScale`) and every root
 * token follows; this sheet cannot, because all four panels are on one page,
 * so it sets the scale on each cell — where a root-declared token never hears
 * it. Left alone, a desk cell at 2.2 drew the wall's padding, the wall's type
 * and, since the display figure landed, a 6px figure gap and a 16px caption
 * line box under a correctly-scaled ceiling. `.hda-canvas` has the same problem
 * and solves it by restating the list (admin/styles/editor.css); a third
 * hand-kept copy of that list would be the one that drifts, so this reads the
 * list out of the stylesheet the page has already loaded.
 *
 * The closure is transitive: `--hd-tile-pad-x: var(--hd-tile-pad)` and
 * `--hd-figure-lost: calc(var(--hd-figure-gap) + …)` do no arithmetic of their
 * own and are exactly as frozen as what they are built from.
 *
 * It throws rather than returning an empty list. A proof sheet that quietly
 * restated nothing would keep passing while measuring the wrong card, which is
 * the failure this function exists to end.
 */
export function scaledRootTokens() {
  const declared = new Map();
  const visit = (rules) => {
    for (const rule of rules) {
      // The entry is an @import index, so the token block is never in the
      // sheet the page links — it is in the sheet that sheet imported.
      if (rule.styleSheet) visit(rule.styleSheet.cssRules);
      else if (rule.cssRules) visit(rule.cssRules);
      if (rule.selectorText !== ':root') continue;
      for (const name of rule.style) {
        if (name.startsWith('--')) declared.set(name, rule.style.getPropertyValue(name).trim());
      }
    }
  };
  for (const sheet of document.styleSheets) visit(sheet.cssRules);

  const reached = new Map();
  for (let grew = true; grew;) {
    grew = false;
    for (const [name, value] of declared) {
      if (name === '--hd-scale' || reached.has(name)) continue;
      const refs = [...value.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]);
      if (refs.includes('--hd-scale') || refs.some((ref) => reached.has(ref))) {
        reached.set(name, value);
        grew = true;
      }
    }
  }
  if (!reached.has('--hd-touch-min') || !reached.has('--hd-figure-lost')) {
    throw new Error(`short-cards: the sheet's scale-derived :root tokens did not read (${reached.size} found)`);
  }
  return reached;
}

/**
 * Resolve once the linked entry has delivered every sheet it imports.
 *
 * `scaledRootTokens` reads the CSSOM, and the token block is two files down
 * an `@import` index. A module script runs after the render-blocking link is
 * parsed, but an imported sheet can still be in flight then — and reading the
 * list a moment early would restate nothing and mount the whole census at the
 * root's scale. The same condition the spec's first test waits on.
 */
export async function sheetReady(timeoutMs = 10_000) {
  const ready = () => {
    const sheet = document.querySelector('link[rel="stylesheet"]')?.sheet;
    if (!sheet) return false;
    return [...sheet.cssRules].every((rule) => !(rule instanceof CSSImportRule) || rule.styleSheet);
  };
  const deadline = Date.now() + timeoutMs;
  while (!ready()) {
    if (Date.now() > deadline) throw new Error('short-cards: runtime.css did not finish importing');
    await new Promise((done) => { setTimeout(done, 25); });
  }
}

/**
 * Mount every case into `#stage`, each in a cell of exactly its recorded size.
 *
 * The cell carries the panel's `--hd-scale` and `--hd-touch-min` itself rather
 * than the document root, so all four panels can be on one page — which is the
 * only way a proof sheet of this is readable — and with them every root token
 * that scale reaches, so the cell renders at the panel's scale and not at the
 * root's 1. The stage records what was restated, so the spec can assert the
 * sheet did it rather than trust that it did.
 */
export function mountAll() {
  const stage = document.getElementById('stage');
  const scaled = scaledRootTokens();
  stage.dataset.scaledTokens = [...scaled.keys()].sort().join(' ');
  for (const item of CASES) {
    const panel = PANELS[item.panel];
    const cell = document.createElement('div');
    cell.className = 'hd-widget';
    cell.dataset.widgetId = item.id;
    cell.style.cssText = [
      `width:${item.w}px`, `height:${item.h}px`,
      ...[...scaled].map(([name, value]) => `${name}:${value}`),
      `--hd-scale:${panel.scale}`, `--hd-touch-min:${panel.touch}px`,
      'position:relative', 'margin:12px 0',
    ].join(';');
    cell.append(item.widget.render({ ...base, ...item.ctx }));
    stage.append(cell);
  }
}
