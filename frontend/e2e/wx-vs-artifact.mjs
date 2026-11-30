/* The weather card on glass vs the artifact's, part by part. */
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';

import { openTab, putOnDevice } from './proto-device.mjs';

const port = process.argv[2] ?? '9225';
const DESK = { width: 873, height: 491 };
const PROPS = ['fontSize', 'fontWeight', 'letterSpacing', 'lineHeight', 'padding',
  'borderRadius', 'gap', 'flexDirection', 'color', 'backgroundColor'];

const browser = await chromium.launch();
const proto = await browser.newPage({ viewport: DESK });
await proto.goto(pathToFileURL(resolve(import.meta.dirname, '../../docs/north-star/v2-prototype.html')).href,
  { waitUntil: 'load' });
await proto.waitForTimeout(2000);
const onDevice = await putOnDevice(proto, 'Desk', 'day');
await openTab(proto, 'Office');

const A = await proto.evaluate((props) => {
  /* The prototype scales its screen to fit the stage.
   *
   * `.screen` carries a `transform: scale(k)` set from JS so a 1920-wide
   * device preview fits a 1400px page, and `getBoundingClientRect` reports
   * the *transformed* box. The first run of this compared those numbers
   * against the panel's real ones and dutifully reported the artifact's range
   * bar as 2x13 where its own stylesheet says 6x34 — a card cannot be smaller
   * than the CSS that draws it, so the impossible number was the probe.
   *
   * Computed styles are pre-transform, which is why every font-size and
   * colour comparison was sound while every box was not. */
  const screen = document.querySelector('.screen');
  const matrix = new DOMMatrixReadOnly(getComputedStyle(screen).transform);
  const k = matrix.a || 1;
  const read = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const cs = getComputedStyle(el);
    const out = {};
    for (const p of props) out[p] = cs[p];
    const r = el.getBoundingClientRect();
    out.box = `${Math.round(r.width / k)}x${Math.round(r.height / k)}`;
    return out;
  };
  const wx = document.querySelector('.tile.wx');
  const n = (sel) => (wx ? read(`.tile.wx ${sel}`) : null);
  return {
    found: !!wx,
    tile: read('.tile.wx'),
    strip: n('.wxstrip'),
    day: n('.wxday'),
    dayLabel: n('.wxday .d'),
    hi: n('.wxday .hi'),
    lo: n('.wxday .lo'),
    range: n('.wxday .range'),
    now: n('.wxnow'),
    k: n('.wxblock .k'),
    big: n('.wxblock .big'),
    sub: n('.wxblock .sub'),
    days: document.querySelectorAll('.tile.wx .wxday').length,
  };
}, PROPS);

const panel = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const live = panel.contexts().flatMap((c) => c.pages()).find((p) => p.url().includes('/dashboards/'));
if (!live) { console.error('no dashboard page'); process.exit(1); }
await live.evaluate(() => { document.querySelector('.hd-screensaver') && document.body.click(); });
await live.click('.hd-tabs__tab:has-text("Office")');
await live.waitForTimeout(1500);

const B = await live.evaluate((props) => {
  const canvas = document.querySelector('.hd-canvas');
  const scale = Number(getComputedStyle(canvas).getPropertyValue('--hd-scale')) || 1;
  const down = (v) => String(v).replace(/-?[\d.]+px/g,
    (px) => `${Math.round((parseFloat(px) / scale) * 100) / 100}px`);
  const read = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const cs = getComputedStyle(el);
    const out = {};
    for (const p of props) {
      out[p] = ['fontWeight', 'color', 'backgroundColor', 'flexDirection'].includes(p)
        ? cs[p] : down(cs[p]);
    }
    const r = el.getBoundingClientRect();
    out.box = `${Math.round(r.width / scale)}x${Math.round(r.height / scale)}`;
    return out;
  };
  const tile = document.querySelector('.hd-tile--weather');
  return {
    found: !!tile,
    tile: read('.hd-tile--weather'),
    strip: read('.hd-weather__forecast'),
    day: read('.hd-weather__period'),
    dayLabel: read('.hd-weather__period-label'),
    hi: read('.hd-weather__period-high'),
    lo: read('.hd-weather__period-low'),
    range: read('.hd-weather__range'),
    now: read('.hd-weather__now'),
    k: read('.hd-weather__k'),
    big: read('.hd-weather__big'),
    sub: read('.hd-weather__sub'),
    days: document.querySelectorAll('.hd-weather__period').length,
    shed: tile?.dataset.shed ?? '(none)',
    dense: !!document.querySelector('.hd-weather.is-dense'),
    spill: tile ? Math.round(tile.scrollHeight - tile.clientHeight) : null,
    stripSpill: (() => {
      const s = document.querySelector('.hd-weather__forecast');
      return s ? Math.round(Math.max(s.scrollHeight - s.clientHeight, s.scrollWidth - s.clientWidth)) : null;
    })(),
  };
}, PROPS);

console.log(`artifact device=${onDevice}   artifact days=${A.days}   panel days=${B.days}  shed=${B.shed} dense=${B.dense} spill=${B.spill}px stripSpill=${B.stripSpill}px\n`);
for (const part of ['tile', 'now', 'k', 'big', 'sub', 'strip', 'day', 'dayLabel', 'range', 'hi', 'lo']) {
  const a = A[part]; const b = B[part];
  if (!a || !b) { console.log(`  ${part}: ${!a ? 'missing in artifact ' : ''}${!b ? 'missing on panel' : ''}`); continue; }
  const diffs = ['box', ...PROPS].filter((p) => a[p] !== b[p]);
  if (!diffs.length) { console.log(`  ${part}: identical`); continue; }
  console.log(`  ${part}:`);
  for (const p of diffs) console.log(`      ${p.padEnd(15)} artifact=${a[p]}   panel=${b[p]}`);
}
await browser.close(); await panel.close();
