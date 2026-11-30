/**
 * Measure a live panel, tab by tab, and report what is wrong with the layout.
 *
 * Points a real browser at the real URL a real panel loads, because every other
 * surface has been wrong at some point: the builder canvas renders at 50%, jsdom
 * computes no layout at all, and the profile JSON says what was authored rather
 * than what was drawn. The only thing that settles "do these two cards overlap"
 * is the shipped page at the shipped size.
 *
 * Not a test — a reporter. Run it, read it, fix what it names:
 *   node e2e/audit-live.mjs http://host:8080/dashboards/desk?token=... 1920 1080
 */

import { chromium } from '@playwright/test';
import { mkdirSync } from 'node:fs';

import { MEASURE, defectsFrom } from './audit-shared.mjs';

const [url, wArg, hArg, outDir] = process.argv.slice(2);
if (!url) {
  console.error('usage: node e2e/audit-live.mjs <url> [width] [height] [outDir]');
  process.exit(2);
}
const width = Number(wArg) || 1920;
const height = Number(hArg) || 1080;
const out = outDir || '/tmp/homeframe-audit';
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width, height } });
const consoleErrors = [];
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
page.on('pageerror', (e) => consoleErrors.push(`pageerror: ${e.message}`));

/**
 * Wake the panel, and keep it awake.
 *
 * This browser authenticates with the panel's own device token, so it shares the
 * panel's identity — a screensaver directive addressed to the desk arrives here
 * too. A whole run was measured against a resting screen before that was
 * noticed, and the numbers looked plausible because "nothing overlaps" is
 * trivially true of a clock on a black field.
 */
async function wake() {
  await page
    .evaluate(() => {
      for (const type of ['pointerdown', 'pointerup', 'mousemove', 'keydown']) {
        document.dispatchEvent(new Event(type, { bubbles: true }));
      }
      document.body?.click();
    })
    .catch(() => {});
  await page.waitForTimeout(500);
}

await page.goto(url, { waitUntil: 'domcontentloaded' });
// The runtime paints from a WebSocket snapshot, so DOM-ready is too early. This
// waits for cards rather than a fixed sleep, which is the difference between a
// flaky audit and a slow one.
await page.waitForSelector('.hd-card, .hd-tile', { timeout: 20000 }).catch(() => {});
await page.waitForTimeout(2000);

const tabNames = (await page.evaluate(MEASURE)).tabs.map((t) => t.text);
const report = [];

for (let i = 0; i < Math.max(tabNames.length, 1); i += 1) {
  if (tabNames.length) {
    await page.evaluate((idx) => {
      document.querySelectorAll('.hd-tabs__tab')[idx]?.click();
    }, i);
    await page.waitForTimeout(1500);
  }
  await wake();
  // `resting` comes back inside the measurement now — see audit-shared.mjs.
  const m = await page.evaluate(MEASURE);
  const name = tabNames[i] || 'single';
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-') || `tab${i}`;
  await page.screenshot({ path: `${out}/${slug}.png` });

  report.push({
    tab: name,
    ...defectsFrom(m, width, height),
    shot: `${out}/${slug}.png`,
  });
}

console.log(JSON.stringify({ url, width, height, consoleErrors, report }, null, 2));
await browser.close();
