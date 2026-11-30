/**
 * No card may show content it has clipped — at the sizes that break it.
 *
 * `gallery.spec.mjs` already asserts "no widget spills out of its tile", and it
 * passed for the whole time twenty tiles were spilling on three real panels.
 * Its cells are a comfortable 6x5; the cards that break these widgets are wide
 * and short, or short and narrow, or a 39px band — shapes the proof sheet never
 * had. A guarantee that only holds at one aspect ratio is not a guarantee.
 *
 * So this mounts the recorded census sizes (e2e/fixtures/short-cards.mjs) and
 * asserts two things about each:
 *
 *   - `scrollHeight <= clientHeight` on the card. This one cannot be satisfied
 *     by CSS: `overflow: hidden` and `overflow: clip` both still report the
 *     content's real height in Chromium (checked, not assumed), so the only way
 *     to pass is for the content to genuinely fit.
 *   - No descendant's box reaches past the card's edge. Stronger, and the
 *     measure the live census used: a region that clips its own overflow hides
 *     it from `scrollHeight` while still laying a row out below the fold.
 *
 * No backend and no dashboard, and no build step either: the source tree is
 * served as it is written and the browser's own module loader does the rest.
 * The question is only whether a widget can fit a box, and that needs a layout
 * engine and nothing else.
 */

import { createReadStream, existsSync, readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { dirname, extname, normalize, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, test } from '@playwright/test';
import { runtimeCssFiles } from '../tools/runtime-css.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '..');

/** A pixel of rounding is rounding; two is a layout decision. */
const SLOP = 2;

let page_ = null;
let server = null;
let origin = '';

const TYPES = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.html': 'text/html' };

/**
 * A file server over the source tree, and no build step at all.
 *
 * Every module under `src/` imports its neighbours by relative path with the
 * extension written out, which is exactly what a browser's own module loader
 * wants — so the widgets can be loaded as they are written. No bundler in the
 * test means nothing here can disagree with what ships, and nothing here breaks
 * the day the bundler under vite changes.
 */
function startServer() {
  return new Promise((done) => {
    server = createServer((request, response) => {
      const path = resolve(ROOT, `.${normalize(request.url.split('?')[0])}`);
      if (!path.startsWith(ROOT)) {
        response.writeHead(403).end();
        return;
      }
      // Existence first, then headers. Writing a 200 and *then* discovering
      // the file is missing throws "cannot write headers after they are sent",
      // which surfaces as every test in the file failing at once — the browser
      // asking for a favicon was enough.
      if (!existsSync(path)) {
        response.writeHead(404).end();
        return;
      }
      response.writeHead(200, { 'content-type': TYPES[extname(path)] ?? 'text/plain' });
      createReadStream(path).pipe(response);
    });
    server.listen(0, '127.0.0.1', () => {
      origin = `http://127.0.0.1:${server.address().port}`;
      done();
    });
  });
}

test.beforeAll(startServer);
test.afterAll(() => server?.close());

async function openSheet(page) {
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));

  await page.setViewportSize({ width: 1920, height: 1080 });
  await pinAfternoon(page);
  await loadCensus(page);
  // Forecast, logbook and calendar all paint on arrival; give them the tick.
  await page.waitForTimeout(1500);
  expect(errors, 'page errors while mounting the census').toEqual([]);
  page_ = page;
}

/* One load, and one more if the HOST's network moved under it.
 *
 * This file went red three times on 2026-09-25/26 — once in the C0 fix pass
 * and twice in a C3 gate — always the same way: `beforeEach` times out
 * waiting for `document.title === 'ready'`, on a different test each time,
 * and the whole file passes 7/7 in 17 s when run again. The retained trace
 * named the cause: at t+0.23 s of the first page load the console logged 77
 * × `net::ERR_NETWORK_CHANGED`, and `docker events` shows an unrelated
 * container on this box restarting at that moment, which reconfigures a
 * bridge network and makes Chromium abandon every request in flight.
 *
 * That is a host event, not a defect in the page, and it costs an eleven
 * minute gate every time it lands. So the load is retried ONCE, and only
 * for that class of failure: a load that fails because the page is broken
 * still fails, because the second attempt fails the same way and the error
 * is rethrown. The retry reloads rather than continuing, since a document
 * that lost half its subresources never reaches `ready` on its own.
 *
 * Deliberately not `test.retry()`: retrying the whole file would also hide
 * a real regression that happens to be intermittent, which is the failure
 * mode this project has been bitten by before. */
async function loadCensus(page) {
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      await page.goto(`${origin}/e2e/fixtures/short-cards.html`);
      await page.waitForFunction(() => document.title === 'ready', null, { timeout: 20_000 });
      return;
    } catch (error) {
      if (attempt === 2) throw error;
      console.warn(`[short-cards] census did not reach ready; reloading once (${error.message.split('\n')[0]})`);
    }
  }
}

/** Geometry of every mounted card, measured in one pass. */
function measureAll(page) {
  return page.evaluate(() => {
    const rows = [];
    for (const host of document.querySelectorAll('[data-widget-id]')) {
      const hostBox = host.getBoundingClientRect();
      const card = host.firstElementChild;

      // The descendant that reaches furthest past the card, *named*. "Something
      // overflows by 66px" sends you hunting; "the mode stack overflows by
      // 66px" is the answer.
      let below = 0;
      let worst = '';
      for (const node of host.querySelectorAll('*')) {
        const box = node.getBoundingClientRect();
        if (box.width === 0 && box.height === 0) continue;
        const past = box.bottom - hostBox.bottom;
        if (past > below) {
          below = past;
          worst = node.getAttribute('class') || node.tagName.toLowerCase();
        }
      }

      rows.push({
        id: host.dataset.widgetId,
        size: `${Math.round(hostBox.width)}x${Math.round(hostBox.height)}`,
        scrollPast: card ? card.scrollHeight - card.clientHeight : 0,
        below: Math.round(below),
        worst,
        shed: card?.dataset?.shed ?? '',
        text: (host.innerText ?? '').replace(/\s+/g, ' ').trim(),
      });
    }
    return rows;
  });
}

test.describe('short cards', () => {
  test.beforeEach(async ({ page }) => {
    await openSheet(page);
  });

  test('the sheet arrived through its own @imports, every part of it', async () => {
    // The fixture links runtime/runtime.css, which is an @import index, and
    // this server hands out the source tree as written, so the browser
    // resolves the imports itself. Nothing else in the suite proves that
    // works: Vite inlines them for the build and the text readers inline them
    // in Node. The geometry tests below would fail if the parts 404'd, but
    // only by implication, and a part Chromium cannot fetch is not an error
    // to it, it is an empty sheet. So this says it outright: the browser's
    // imports name the parts the index names, in order, and every part with
    // rules on disk delivered rules.
    const parts = runtimeCssFiles().map((file) => ({
      href: `/${relative(ROOT, file)}`,
      hasRules: /\{/.test(readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')),
    }));

    // The entry is the one stylesheet the fixture links. An import still in
    // flight has no sheet yet, so wait for the last to land before counting.
    await page_.waitForFunction(() => {
      const entry = document.querySelector('link[rel="stylesheet"]').sheet;
      return Boolean(entry) && [...entry.cssRules].every((rule) => !(rule instanceof CSSImportRule) || rule.styleSheet);
    });
    const loaded = await page_.evaluate(() =>
      [...document.querySelector('link[rel="stylesheet"]').sheet.cssRules]
        .filter((rule) => rule instanceof CSSImportRule)
        .map((rule) => ({
          href: new URL(rule.styleSheet.href, location.href).pathname,
          rules: rule.styleSheet.cssRules.length,
        })));

    expect(loaded.map((part) => part.href), 'the imports the browser resolved').toEqual(parts.map((part) => part.href));
    const empty = loaded.filter((part, index) => parts[index].hasRules && part.rules === 0).map((part) => part.href);
    expect(empty, 'parts the browser fetched and got no rules from').toEqual([]);
    // Fifteen hundred and fifty top-level rules at the split; a thousand is
    // the floor that says the whole sheet came, not a stub.
    expect(loaded.reduce((total, part) => total + part.rules, 0)).toBeGreaterThan(1000);
  });

  test('no card is taller than the box it was drawn in', async () => {
    const measured = await measureAll(page_);
    expect(measured.length).toBeGreaterThan(10);

    const over = measured
      .filter((row) => row.scrollPast > SLOP)
      .map((row) => `${row.id} (${row.size}): ${row.scrollPast}px of content past the card`);

    expect(over, 'cards whose content does not fit').toEqual([]);
  });

  test('nothing a card renders is laid out below its own edge', async () => {
    const measured = await measureAll(page_);

    const spilling = measured
      .filter((row) => row.below > SLOP)
      .map((row) => `${row.id} (${row.size}): ${row.worst} reaches ${row.below}px below`);

    expect(spilling, 'content laid out past the bottom of its card').toEqual([]);
  });

  test('a card that shed content still says something true', async () => {
    // The failure mode a shed pass invites: a card that fits because it is
    // blank. Every one of these has an entity behind it, so every one owes at
    // least a name and a reading.
    const measured = await measureAll(page_);

    const silent = measured
      .filter((row) => row.text.length < 3)
      .map((row) => `${row.id} (${row.size}) renders no text at all`);

    expect(silent, 'cards that fit by having nothing to say').toEqual([]);
  });

  test('a list that hid rows says how many', async () => {
    const measured = await measureAll(page_);
    const find = (id) => measured.find((row) => row.id === id);

    // The desk calendar has fourteen events and room for one or two of them.
    // "+N more" is the artifact's wording — see the counter in calendar.js,
    // which spends no words on "events" because the card's title already
    // says what it counts.
    expect(find('desk-calendar').text).toMatch(/\+\d+ more/);
    // Twenty-four logbook entries into a 365px card.
    expect(find('kitchen-logbook').text).toMatch(/\d+ earlier|Front Door/);
    // Five people into a 709x307 card. Since the Hallmark pass a wide, short
    // people card stands its people side by side (the artifact's
    // `.people.side`), so all five fit as pills and nothing is hidden — the
    // card says who, not how many it could not show. Both answers are honest;
    // the counter is asserted where it still has to fire (the people widget's
    // own tests), and here the test pins that no face was silently lost.
    const people = find('kitchen-people-away').text;
    for (const n of [0, 1, 2, 3, 4]) expect(people).toContain(`Person Number ${n}`);
    expect(people).not.toMatch(/\d+ more (person|people)/);
  });

  test('the weather card keeps its temperature at every size', async () => {
    const measured = await measureAll(page_);

    for (const id of ['desk-weather', 'kitchen-weather']) {
      // 71 degrees, whether it is set at 52px over a five-day forecast or
      // folded onto the state line of a 185px banner.
      expect(measured.find((row) => row.id === id).text, id).toContain('71°');
    }
  });

  test('the two capped figures are capped, in cells that carry their panel scale', async () => {
    /* The two measures above cannot see this. Both new cases fit their box
     * and would go on fitting it if the cap went inert — a figure that never
     * reaches its ceiling passes "nothing overflows" all day. So say what the
     * cap is for: each of these renders its number strictly BELOW the size
     * its widget authored and at or above the text floor, which is the whole
     * of `max(floor, min(ceiling, fit))` bearing weight.
     *
     * And the cell's scale has to be real for either number to mean anything:
     * a root-declared token is substituted at the root, so the stage records
     * what it restated (`scaledRootTokens`) and this reads the record. */
    const seen = await page_.evaluate(() => {
      /* The ceiling and the floor as pixels, resolved where the figure
       * itself resolves them — `getComputedStyle` hands back
       * `calc(84px * 1.5)` unevaluated, and `--hd-figure` is declared on the
       * tile for the group and on the readout itself for the gauge, so the
       * probe has to inherit from the figure's own element, not the cell. */
      const asPx = (node, expr) => {
        const probe = document.createElement('div');
        probe.style.cssText = `position:absolute;visibility:hidden;width:1px;height:${expr}`;
        node.append(probe);
        const height = probe.getBoundingClientRect().height;
        probe.remove();
        return height;
      };
      const read = (id, selector) => {
        const host = document.querySelector(`[data-widget-id="${id}"]`);
        const node = host.querySelector(selector);
        const cap = host.querySelector('.hd-inst__cap');
        const track = host.querySelector('.hd-group__track');
        const capBox = cap?.getBoundingClientRect();
        const trackBox = track?.getBoundingClientRect();
        return {
          id,
          size: Number.parseFloat(getComputedStyle(node).fontSize),
          ceiling: asPx(node, 'var(--hd-figure)'),
          floor: asPx(node, 'var(--hd-figure-floor)'),
          capOverTrack: capBox && trackBox
            ? capBox.bottom > trackBox.top + 1 && capBox.top < trackBox.bottom - 1
            : false,
        };
      };
      return {
        restated: (document.getElementById('stage').dataset.scaledTokens ?? '').split(' ').filter(Boolean),
        figures: [
          read('kitchen-gauge-short', '.hd-gauge__readout'),
          read('livingroom-group-short', '.hd-inst__big'),
        ],
      };
    });

    // The list the cells restate is read off the sheet, not kept here; these
    // two are the ones the figure contract cannot do without.
    expect(seen.restated).toContain('--hd-figure-lost');
    expect(seen.restated).toContain('--hd-font-sm');
    expect(seen.restated.length).toBeGreaterThan(15);

    for (const figure of seen.figures) {
      expect(figure.ceiling, `${figure.id} ceiling`).toBeGreaterThan(0);
      expect(figure.size, `${figure.id}: the cap did not bite — the figure is at its authored ceiling`)
        .toBeLessThan(figure.ceiling);
      expect(figure.size, `${figure.id}: the figure fell through the text floor`)
        .toBeGreaterThanOrEqual(figure.floor);
      expect(figure.capOverTrack, `${figure.id}: the caption is painted across the drag track`).toBe(false);
    }
  });

  test('the thermostat keeps the setpoint and a way to change it', async () => {
    const buttons = await page_.evaluate(() =>
      ['desk-thermostat', 'kitchen-climate', 'bedroom-climate'].map((id) => {
        const host = document.querySelector(`[data-widget-id="${id}"]`);
        const shown = [...host.querySelectorAll('.hd-thermostat .hd-iconbtn')]
          .filter((node) => node.getBoundingClientRect().height > 0);
        return { id, buttons: shown.length, text: host.innerText.replace(/\s+/g, ' ') };
      }));

    for (const row of buttons) {
      expect(row.text, `${row.id} setpoint`).toContain('71°');
      // Up and down. A thermostat you cannot set is a thermometer.
      expect(row.buttons, `${row.id} step buttons`).toBe(2);
    }
  });
});
