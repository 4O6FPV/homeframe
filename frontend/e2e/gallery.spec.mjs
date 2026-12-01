/**
 * Every registered widget, mounted, on real state — FR-W-3.
 *
 * This exists because of a specific failure. Every widget had been proved
 * against one dashboard, which uses about a dozen of the thirty-odd registered
 * types, and the rest were never on a screen. `gauge` shipped drawing an SVG
 * with no stroke and no size — a blank card. `map` was a bare `<ul>`. Every
 * typed input showed the browser's own control. None of that failed a test,
 * because no test ever put those widgets in a browser.
 *
 * So the assertion here is deliberately crude and deliberately universal: mount
 * one of everything and require that each tile *shows something* — a body with
 * real area, content inside its own bounds, and no unstyled native control. A
 * crude check that runs on all thirty beats a careful check that runs on twelve.
 *
 * When you add a widget, add it here. The registry-coverage test at the bottom
 * fails if you forget, which is the only part of this file that will ever
 * remind you.
 */

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { panelViewport, pinAfternoon } from './fixtures/clock.mjs';

let ha;
let backend;

// Six columns by five rows: big enough that a widget which only looks right at
// its default size has nowhere to hide, and the same box for all of them so the
// screenshot reads as a proof sheet.
const COLUMNS = 6;
const HEIGHT = 5;

/**
 * One entry per registered widget type.
 *
 * `config` uses the mock house's entities. `sparse` marks the handful whose
 * body is legitimately empty until something happens — a group container with
 * nothing placed in it, a spacer — so the "shows something" assertion can skip
 * them by name rather than by accident.
 */
const WIDGETS = [
  // --- entity control
  { type: 'light', config: { entity_id: 'light.kitchen_main' } },
  { type: 'toggle', config: { entity_id: 'switch.kitchen_kettle' } },
  { type: 'sensor', config: { entity_id: 'sensor.bedroom_temperature', prominent: true } },
  { type: 'gauge', config: { entity_id: 'sensor.bedroom_temperature', min: 0, max: 100 } },
  { type: 'cover', config: { entity_id: 'cover.garage_door' } },
  { type: 'lock', config: { entity_id: 'lock.front_door' } },
  { type: 'fan', config: { entity_id: 'fan.bedroom' } },
  { type: 'vacuum', config: { entity_id: 'vacuum.downstairs' } },
  { type: 'thermostat', config: { entity_id: 'climate.hallway' } },
  { type: 'media', config: { entity_id: 'media_player.living_room' } },
  { type: 'entity', config: { entity_id: 'binary_sensor.bedroom_motion' } },
  { type: 'button', config: { entity_id: 'script.goodnight' } },
  { type: 'chip', config: { entity_id: 'binary_sensor.bedroom_motion' } },

  // --- input
  { type: 'select', config: { entity_id: 'input_select.house_mode' } },
  { type: 'number', config: { entity_id: 'number.brightness_limit' } },
  { type: 'text-input', config: { entity_id: 'input_text.note' } },
  { type: 'datetime', config: { entity_id: 'input_datetime.alarm' } },
  { type: 'timer', config: { entity_id: 'timer.laundry' } },

  // --- data
  { type: 'todo', config: { entity_id: 'todo.shopping' } },
  { type: 'logbook', config: { entity_id: 'lock.front_door', hours: 24 } },
  { type: 'graph', config: { entity_id: 'sensor.bedroom_temperature', hours: 24 } },
  { type: 'weather', config: { entity_id: 'weather.home', forecast: 'daily' } },
  { type: 'calendar', config: { entities: ['calendar.family'] } },
  { type: 'traffic', config: { entity_id: 'sensor.bedroom_temperature', baseline: 20 } },
  { type: 'template', config: { template: '{{ 1 + 1 }} things' } },

  // --- composite
  { type: 'people', config: { entity_ids: ['person.sam'] } },
  { type: 'entity-group', config: {
    entity_ids: ['light.kitchen_main', 'light.kitchen_under_cabinet'],
    show_position: true, show_individual: true,
  } },
  { type: 'map', config: { entity_ids: ['person.sam'] } },
  { type: 'auto-list', config: { domain: 'light' } },
  { type: 'camera', config: { camera: 'front_door', live: false } },
  { type: 'picture-elements', config: { image: '', elements: [] }, sparse: true },

  // --- system
  { type: 'clock', config: {} },
  { type: 'header', config: { text: 'A heading' } },
  { type: 'markdown', config: { content: '## Title\n\nSome **text**.' } },
  { type: 'navigation', config: { target: 'home', label: 'Go home', icon: 'light' } },
  { type: 'image', config: { url: '' }, sparse: true },
  { type: 'iframe', config: { url: 'about:blank' }, sparse: true },
  { type: 'group', config: { title: 'A group' }, sparse: true },
  // A 1px rule is the whole widget: it is meant not to fill its cell.
  { type: 'divider', config: {}, sparse: true, skipFill: true },
  { type: 'spacer', config: {}, sparse: true, skipFill: true },
  { type: 'tabs', config: {} },
  { type: 'status', config: {} },
  { type: 'scenes', config: { entity_ids: ['scene.movie_night', 'script.goodnight'] } },
  { type: 'rooms', config: {} },
  // Draws its quiet line here rather than a list: the gallery has no
  // server pushing alerts, which is also the state a panel is in when it
  // first loads and worth seeing.
  { type: 'alerts', config: {} },

  // --- the late arrivals. The coverage test failed exactly here: five types
  // registered after this board was written, and a gallery that silently
  // lags the registry is testing yesterday's product. Page-owning widgets
  // (music, recipes, media-center) render their empty-integration faces in
  // the harness, which is itself a state worth seeing — a house without
  // Music Assistant or Plex gets exactly these cards.
  { type: 'glance', config: {
    entity_ids: ['lock.front_door', 'binary_sensor.bedroom_motion'], name: 'Status' } },
  { type: 'energy', config: {} },
  { type: 'media-center', config: { entity_id: 'media_player.living_room' } },
  { type: 'music', config: {} },
  { type: 'recipes', config: {} },
];

const DASHBOARD = {
  id: 'gallery',
  name: 'Gallery',
  profile_id: 'pi-15in-1080p',
  pages: [
    {
      id: 'all',
      name: 'All',
      widgets: WIDGETS.map((widget, index) => ({
        id: `w-${widget.type}`,
        type: widget.type,
        x: (index % 4) * COLUMNS,
        y: Math.floor(index / 4) * (HEIGHT + 1),
        w: COLUMNS,
        h: HEIGHT,
        config: widget.config,
      })),
    },
  ],
};

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  await backend.publishDashboard(DASHBOARD);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
});

async function openGallery(page) {
  // The canvas is taller than any viewport once forty widgets are on it, and
  // `getBoundingClientRect` on an off-screen tile is still meaningful — layout
  // happens whether or not it is scrolled into view.
  await panelViewport(page, 'pi-15in-1080p');
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/gallery`);
  await expect(page.locator('[data-widget-id="w-light"]')).toBeVisible();
  // Several widgets fetch (forecast, to-do, logbook, calendar) and paint on
  // arrival; give them the round trip before measuring.
  await page.waitForTimeout(2500);
}

/** Geometry and content of every mounted widget, measured in one pass. */
async function measureAll(page) {
  return page.evaluate(() => {
    const rows = [];
    for (const host of document.querySelectorAll('.hd-canvas [data-widget-id]')) {
      const hostBox = host.getBoundingClientRect();
      const root = host.firstElementChild;
      const rootBox = root ? root.getBoundingClientRect() : null;

      // The descendant that reaches furthest past the tile it was drawn into,
      // named — "something overflows by 66px" sends you hunting; "the mode
      // stack overflows by 66px" is the answer.
      let overflowRight = 0;
      let overflowBottom = 0;
      let worst = '';
      // The same exemption the fit engine makes (core/fit.js): content past
      // the bottom of a *scroller* is reachable by design, not spilled. The
      // music card at tile size proved the difference — its results scroller
      // was bounded to the pixel while the empty-state block inside it laid
      // out past the host, exactly as scrollable content should.
      const insideScroller = (node) => {
        for (let up = node.parentElement; up && up !== host; up = up.parentElement) {
          if (/(auto|scroll)/.test(getComputedStyle(up).overflowY)) return true;
        }
        return false;
      };
      for (const node of host.querySelectorAll('*')) {
        const box = node.getBoundingClientRect();
        if (box.width === 0 && box.height === 0) continue;
        if (insideScroller(node)) continue;
        const right = box.right - hostBox.right;
        const bottom = box.bottom - hostBox.bottom;
        if (Math.max(right, bottom) > Math.max(overflowRight, overflowBottom)) {
          worst = node.getAttribute('class') || node.tagName.toLowerCase();
        }
        overflowRight = Math.max(overflowRight, right);
        overflowBottom = Math.max(overflowBottom, bottom);
      }

      rows.push({
        id: host.dataset.widgetId,
        host: { w: Math.round(hostBox.width), h: Math.round(hostBox.height) },
        root: rootBox ? { w: Math.round(rootBox.width), h: Math.round(rootBox.height) } : null,
        overflowRight: Math.round(overflowRight),
        overflowBottom: Math.round(overflowBottom),
        overflowNode: worst,
        text: (host.innerText ?? '').trim(),
        paintedNodes: [...host.querySelectorAll('*')].filter((node) => {
          const box = node.getBoundingClientRect();
          return box.width > 4 && box.height > 4;
        }).length,
        // A native control with the UA's own chrome is the tell that a widget
        // was never styled: `appearance` is the one property nobody sets by
        // accident, and every input we own sets it.
        unstyledControls: [...host.querySelectorAll('input, select, textarea')]
          .filter((node) => {
            const style = getComputedStyle(node);
            return style.appearance === 'auto' && node.type !== 'checkbox';
          })
          .map((node) => node.className || node.tagName),
      });
    }
    return rows;
  });
}

test('every registered widget renders something', async ({ page }) => {
  await openGallery(page);
  const measured = await measureAll(page);
  const sparse = new Set(WIDGETS.filter((w) => w.sparse).map((w) => `w-${w.type}`));

  // Deliberately a floor, not a standard: a widget that draws nothing at all.
  // A clock is three nodes and one line of text and is complete; the check that
  // catches a *wrongly* empty widget is the stroke test below, not a node count
  // that would have to be tuned per widget to mean anything.
  const empty = measured
    .filter((row) => !sparse.has(row.id))
    .filter((row) => row.paintedNodes < 2 && row.text.length === 0)
    .map((row) => `${row.id}: ${row.paintedNodes} painted nodes, text ${JSON.stringify(row.text)}`);

  expect(empty, 'widgets that render nothing at all').toEqual([]);
});

test('every widget fills the tile it was given', async ({ page }) => {
  await openGallery(page);
  const measured = await measureAll(page);

  const skip = new Set(WIDGETS.filter((w) => w.skipFill).map((w) => `w-${w.type}`));
  const collapsed = measured
    .filter((row) => !skip.has(row.id))
    .filter((row) => row.root && (row.root.w < row.host.w - 2 || row.root.h < row.host.h - 2))
    .map((row) => `${row.id}: root ${row.root.w}x${row.root.h} in host ${row.host.w}x${row.host.h}`);

  expect(collapsed, 'widget roots smaller than their grid cell').toEqual([]);
});

test('no widget spills out of its tile', async ({ page }) => {
  await openGallery(page);
  const measured = await measureAll(page);

  // A pixel or two is rounding; anything more is a child laid out past the
  // edge, which `overflow: hidden` then crops mid-word. The thermostat's mode
  // stack did exactly this with four modes in a one-column grid.
  const spilling = measured
    .filter((row) => row.overflowRight > 2 || row.overflowBottom > 2)
    .map((row) =>
      `${row.id}: +${row.overflowRight}px right, +${row.overflowBottom}px bottom (${row.overflowNode})`);

  expect(spilling, 'widgets whose content escapes the tile').toEqual([]);
});

test('no widget shows an unstyled native control', async ({ page }) => {
  await openGallery(page);
  const measured = await measureAll(page);

  const unstyled = measured
    .filter((row) => row.unstyledControls.length)
    .map((row) => `${row.id}: ${row.unstyledControls.join(', ')}`);

  expect(unstyled, 'native controls with the browser\'s own chrome').toEqual([]);
});

test('no widget draws an SVG shape nobody can see', async ({ page }) => {
  await openGallery(page);

  // The gauge shipped with `stroke: none` on both its arcs — a path with real
  // geometry, real size and no paint. Nothing else caught it: the element was
  // in the DOM, the tile had text, and the widget's own unit tests never
  // rendered. Any shape carrying a `d` or an `r` has to resolve to *some*
  // paint, or it is decoration nobody asked for.
  const invisible = await page.evaluate(() =>
    [...document.querySelectorAll('.hd-canvas [data-widget-id]')].flatMap((host) =>
      [...host.querySelectorAll('path[d], circle[r], rect, line')]
        .filter((node) => {
          const box = node.getBoundingClientRect();
          if (box.width < 2 && box.height < 2) return false;
          const style = getComputedStyle(node);
          const painted = (value) => value && value !== 'none' && !value.endsWith(', 0)');
          return !painted(style.stroke) && !painted(style.fill);
        })
        .map((node) => `${host.dataset.widgetId}: <${node.tagName}> with no stroke and no fill`),
    ),
  );

  expect(invisible, 'SVG shapes with neither stroke nor fill').toEqual([]);
});

test('no widget draws an icon with no shape in it', async ({ page }) => {
  await openGallery(page);

  // A separate check from the one above, because an undefined path is a
  // *different* kind of invisible: `icon(undefined)` sets `d=""`, which lays out
  // as a zero-by-zero box and is therefore filtered out of the no-paint test as
  // "too small to matter". The thermostat's `heat_cool` chip referenced an icon
  // constant that does not exist and shipped as a blank-but-pressable button.
  //
  // An empty `d` is never intentional — there is no reason to build an <svg>
  // around nothing — so this needs no size threshold at all.
  const empty = await page.evaluate(() =>
    [...document.querySelectorAll('.hd-canvas [data-widget-id]')].flatMap((host) =>
      [...host.querySelectorAll('svg path')]
        .filter((node) => !(node.getAttribute('d') ?? '').trim())
        .map(() => host.dataset.widgetId),
    ),
  );

  expect([...new Set(empty)], 'widgets drawing an empty icon path').toEqual([]);
});

test('no widget falls back to the unknown-entity icon', async ({ page }) => {
  await openGallery(page);

  // `helpCircle` is what `iconForEntity` returns when it recognizes nothing.
  // On a tile that was configured correctly it means the widget has no single
  // entity to resolve from and never passed an explicit icon — which is how
  // four tiles came to be captioned with a question mark.
  const unknown = await page.evaluate(() => {
    const HELP_CIRCLE_START = 'M10,19H13V22H10V19M12,2C17.35';
    return [...document.querySelectorAll('.hd-canvas [data-widget-id]')]
      .filter((host) => (host.querySelector('.hd-tile__icon')?.dataset.path ?? '')
        .startsWith(HELP_CIRCLE_START))
      .map((host) => host.dataset.widgetId);
  });

  expect(unknown, 'tiles showing the unknown-entity glyph').toEqual([]);
});

test('the gallery covers every registered widget type', async () => {
  // Read straight from the registry rather than through the page: the runtime
  // deliberately exposes no global, and adding one so a test could see it
  // would be the test changing the product. The widget modules are plain ESM
  // and only touch the DOM inside `render`, so Node can import them.
  const { registerBuiltinWidgets } = await import('../src/runtime/index.js');
  const { listWidgets, _resetRegistry } = await import('../src/widgets/registry.js');
  _resetRegistry();
  registerBuiltinWidgets();

  const covered = new Set(WIDGETS.map((widget) => widget.type));
  const missing = listWidgets()
    .map((widget) => widget.type)
    .filter((type) => !covered.has(type))
    .sort();

  expect(missing, 'registered widgets with no gallery entry').toEqual([]);
});

