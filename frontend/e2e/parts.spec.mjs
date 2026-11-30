/**
 * The four properties the parts library promises, measured in a browser.
 *
 * Every one of them is invisible to jsdom: a computed glyph size, a touch
 * floor resolved from `max()`, a transition property list, a line box. They
 * are exactly the properties that regressed — the same transport button reads
 * 54.5% of its box on the kitchen wall and 32.4% on the desk today — so a
 * unit test asserting the CSS text would prove nothing at all.
 *
 * Two stages at the two real densities, no backend, no dashboard and no build
 * step: the source tree is served as written and the browser's own module
 * loader and @import resolution do the rest, the way `short-cards.spec.mjs`
 * does. The question is only what a layout engine makes of these rules.
 */

import { createReadStream, existsSync } from 'node:fs';
import { createServer } from 'node:http';
import { dirname, extname, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, test } from '@playwright/test';
import { pinAfternoon } from './fixtures/clock.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '..');

/** A pixel of rounding is rounding; two is a layout decision. */
const SLOP = 1;

const TYPES = {
  '.js': 'text/javascript', '.mjs': 'text/javascript',
  '.css': 'text/css', '.html': 'text/html', '.json': 'application/json',
};

let page_ = null;
let server = null;
let origin = '';

function startServer() {
  return new Promise((done) => {
    server = createServer((request, response) => {
      const path = resolve(ROOT, `.${normalize(request.url.split('?')[0])}`);
      if (!path.startsWith(ROOT) || !existsSync(path)) {
        response.writeHead(404).end('no');
        return;
      }
      response.writeHead(200, { 'content-type': TYPES[extname(path)] ?? 'application/octet-stream' });
      createReadStream(path).pipe(response);
    });
    server.listen(0, '127.0.0.1', () => done(`http://127.0.0.1:${server.address().port}`));
  });
}

test.beforeAll(async ({ browser }) => {
  origin = await startServer();
  page_ = await browser.newPage({ viewport: { width: 1280, height: 1400 } });
  // Before the goto, not after: a clock pinned once the page is running has
  // already let the page read the real one.
  await pinAfternoon(page_);
  await page_.goto(`${origin}/e2e/fixtures/parts.html`);
  await page_.waitForFunction(() => document.title === 'ready');
});

test.afterAll(async () => {
  await page_?.close();
  await new Promise((done) => server.close(done));
});

const STAGES = ['wall', 'desk'];

/**
 * A length token, in pixels.
 *
 * `getComputedStyle().getPropertyValue('--hd-control')` hands back the token
 * stream as written — `max(…, calc(46px * var(--hd-scale)))` — because a custom
 * property is not resolved to a length unless it is registered with
 * `@property`, and these deliberately are not. So the engine is asked the
 * only way it will answer: give a probe that height and measure the probe.
 */
const tokenPx = (stage, token) => page_.evaluate(([id, name]) => {
  const node = document.getElementById(id);
  const probe = document.createElement('div');
  probe.style.position = 'absolute';
  probe.style.visibility = 'hidden';
  probe.style.blockSize = `var(${name})`;
  node.append(probe);
  const px = probe.getBoundingClientRect().height;
  probe.remove();
  return px;
}, [stage, token]);

/** What the stage says its own touch floor is, resolved by the engine. */
const touchFloorOf = (stage) => tokenPx(stage, '--hd-touch-min');

/**
 * What the engine makes of a declaration, asked on the stage that scopes it.
 *
 * The same trick as `tokenPx` and for the same reason: `--hd-accent-ink` and
 * `--hd-radius-row` come back as their token streams, so a colour or a length
 * is only comparable once something has actually been styled with it.
 */
const probeStyle = (stage, css, want) => page_.evaluate(([id, declarations, props]) => {
  const node = document.getElementById(id);
  const probe = document.createElement('div');
  probe.style.cssText = `position:absolute;visibility:hidden;${declarations}`;
  node.append(probe);
  const style = getComputedStyle(probe);
  const out = Object.fromEntries(props.map((name) => [name, style[name]]));
  probe.remove();
  return out;
}, [stage, css, want]);

test.describe('the parts, measured', () => {
  test('a glyph is the same percentage of its button at both densities', async () => {
    // The measure that fails today. `core/dom.js icon()` writes raw pixels,
    // so the button grows with --hd-scale and the glyph does not.
    const measured = await page_.evaluate((stages) => {
      const out = {};
      for (const id of stages) {
        out[id] = [...document.querySelectorAll(`#${id} [data-part='icon-button']`)].map((button) => {
          const svg = button.querySelector('svg');
          return {
            size: button.getAttribute('data-size'),
            ratio: svg.getBoundingClientRect().width / button.getBoundingClientRect().width,
            box: button.getBoundingClientRect().width,
          };
        });
      }
      return out;
    }, STAGES);

    for (const id of STAGES) {
      expect(measured[id].length, `${id}: icon buttons measured`).toBeGreaterThanOrEqual(3);
      for (const button of measured[id]) {
        const authored = button.size === 'lg' ? 0.38 : 0.52;
        expect(button.ratio, `${id} ${button.size}`).toBeCloseTo(authored, 2);
      }
    }
    // And equal across the stages, size for size — which is the sentence.
    for (const [index, wall] of measured.wall.entries()) {
      expect(wall.ratio, `${wall.size} across stages`).toBeCloseTo(measured.desk[index].ratio, 2);
    }
    // The desk's buttons really are bigger, so the equality above is not two
    // identical stages agreeing with each other.
    expect(measured.desk[1].box).toBeGreaterThan(measured.wall[1].box);
  });

  test('every button sits on its own stage\'s touch floor', async () => {
    for (const id of STAGES) {
      const floor = await touchFloorOf(id);
      expect(floor, `${id}: --hd-touch-min`).toBeGreaterThan(0);
      const boxes = await page_.evaluate((stage) =>
        [...document.querySelectorAll(`#${stage} [data-part='icon-button']`)].map((button) => {
          const box = button.getBoundingClientRect();
          return Math.min(box.width, box.height);
        }), id);
      expect(boxes.length).toBeGreaterThanOrEqual(3);
      for (const smallest of boxes) expect(smallest, `${id}`).toBeGreaterThanOrEqual(floor - SLOP);
    }
  });

  test("a button wears the part's own shape and ink, not the widget sheet's", async () => {
    // Three of these declarations were inert when B3 shipped: the part keeps
    // the class `hd-iconbtn` and is imported BEFORE the widgets, so at equal
    // specificity `buttons.css`'s border, radius and background won on source
    // order — and would all have woken together the day batch 1b deletes that
    // file. They are qualified now, and measured here so the choice is a fact.
    for (const id of STAGES) {
      const { color: ink } = await probeStyle(id, 'color: var(--hd-accent-ink)', ['color']);
      const { backgroundColor: sheetGround } =
        await probeStyle(id, 'background: var(--hd-surface-2)', ['backgroundColor']);
      const { borderTopLeftRadius: sheetRadius } =
        await probeStyle(id, 'border-radius: var(--hd-radius-row)', ['borderTopLeftRadius']);
      const rowRadius = parseFloat(sheetRadius);
      expect(rowRadius, `${id}: the sheet's row radius resolved`).toBeGreaterThan(0);

      const buttons = await page_.evaluate((stage) =>
        [...document.querySelectorAll(`#${stage} [data-part='icon-button']`)].map((button) => {
          const style = getComputedStyle(button);
          const label = button.querySelector('.hd-iconbtn__label');
          return {
            variant: button.getAttribute('data-variant'),
            border: style.borderTopWidth,
            radius: parseFloat(style.borderTopLeftRadius),
            background: style.backgroundColor,
            colour: style.color,
            box: button.getBoundingClientRect().width,
            labelDisplay: getComputedStyle(label).display,
            labelWidth: label.getBoundingClientRect().width,
          };
        }), id);

      expect(buttons.length, `${id}: buttons measured`).toBeGreaterThanOrEqual(4);
      for (const button of buttons) {
        expect(button.border, `${id} ${button.variant}: the part's own border`).toBe('0px');
        expect(button.radius, `${id} ${button.variant}: a pill`)
          .toBeGreaterThanOrEqual(button.box / 2 - SLOP);
        expect(button.radius, `${id} ${button.variant}: not the sheet's row radius`)
          .toBeGreaterThan(rowRadius);
        // The label hides by the part's own rule rather than by buttons.css's
        // `display: none`, and the button's box does not pay for it.
        expect(button.labelDisplay, `${id} ${button.variant}: the label's box`).toBe('block');
        expect(button.labelWidth, `${id} ${button.variant}: and it is invisible`)
          .toBeLessThanOrEqual(SLOP);
      }

      // The contrast bug that shipped: `var(--hd-on-accent, #fff)` names a
      // token this tree has never declared, so the fallback was white on the
      // accent — about 2.1:1. The house ink is ~9:1 on the same ground.
      const accent = buttons.find((button) => button.variant === 'accent');
      expect(accent, `${id}: an accent button is mounted`).toBeTruthy();
      expect(accent.colour, `${id}: accent ink is the house token`).toBe(ink);
      expect(accent.colour, `${id}: and is not the old white fallback`).not.toBe('rgb(255, 255, 255)');
      for (const quiet of buttons.filter((button) => button.variant === 'quiet')) {
        expect(quiet.background, `${id}: quiet is the part's mix, not the sheet's surface`)
          .not.toBe(sheetGround);
      }
    }
  });

  test('the census: what this spec actually measured', async () => {
    // A fixture that mounted nothing would pass every test above by
    // examining nothing. It cannot pass this one.
    const counted = await page_.evaluate((stages) => Object.fromEntries(stages.map((id) => [id, {
      buttons: document.querySelectorAll(`#${id} [data-part='icon-button']`).length,
      rings: document.querySelectorAll(`#${id} [data-part='ring']`).length,
    }])), STAGES);

    for (const id of STAGES) {
      expect(counted[id].buttons, `${id} ${JSON.stringify(counted[id])}`).toBeGreaterThanOrEqual(3);
      expect(counted[id].rings, `${id}`).toBeGreaterThanOrEqual(1);
    }
  });

  test('the ring draws its arc at the sweep it declares', async () => {
    const seen = await page_.evaluate((stages) => stages.map((id) => {
      const rings = [...document.querySelectorAll(`#${id} [data-part='ring']`)];
      const read = (root) => {
        const fill = root.querySelector('.hd-dial__fill');
        const style = getComputedStyle(fill);
        return {
          width: parseFloat(style.strokeWidth),
          attribute: parseFloat(fill.getAttribute('stroke-width')),
          transition: style.transitionProperty,
          // Chromium normalises the inline value to '98.96px 164.93px'.
          drawn: parseFloat(fill.style.strokeDasharray),
        };
      };
      return {
        id,
        count: rings.length,
        rim: parseFloat(getComputedStyle(document.getElementById(id))
          .getPropertyValue('--hd-dial-rim')),
        plain: read(rings[0]),
        thick: read(rings[1]),
      };
    }), STAGES);

    for (const ring of seen) {
      expect(ring.count, `${ring.id}: rings measured`).toBeGreaterThanOrEqual(2);
      // The rim comes from the token, and the second ring proves the first
      // measurement is not the attribute and the token agreeing by accident:
      // it asks for 14, and the drawn width follows it because the part
      // writes the custom property the rule reads, not just the attribute.
      expect(ring.plain.width, `${ring.id}: the token's rim`).toBeCloseTo(ring.rim, 1);
      expect(ring.thick.attribute, `${ring.id}: the caller's rim, as written`).toBe(14);
      expect(ring.thick.width, `${ring.id}: the caller's rim, as drawn`).toBeCloseTo(14, 1);
      expect(ring.thick.width, `${ring.id}: and it is not the token's`)
        .not.toBeCloseTo(ring.rim, 1);
      expect(ring.plain.transition, `${ring.id}`).toContain('stroke-dasharray');
      // set(0.5) — half of 2*pi*42*0.75.
      expect(ring.plain.drawn, `${ring.id}`).toBeCloseTo(Math.PI * 42 * 0.75, 2);
    }
  });
});
