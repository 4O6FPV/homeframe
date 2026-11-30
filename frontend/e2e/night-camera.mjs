/**
 * At night, does the camera tile keep its picture?
 *
 * The stylesheet says out loud that it must: "If you have gone looking for the
 * driveway at two in the morning you want to see the driveway, and a desaturated
 * night image is unreadable." Every other tile is deliberately muted at night —
 * `filter: saturate(0.35) brightness(0.85)` — and the camera is meant to be the
 * one exception.
 *
 * The exception was written into a selector list whose second entry read
 * `:root[data-night] :root[data-night] .hd-tile--camera`, a `:root` nested
 * inside a `:root`. An html element cannot contain another html element, so the
 * rule matched nothing and the camera was muted along with everything else — a
 * comment describing behaviour the CSS never had.
 *
 * Checked in a real browser rather than by reading the file, because the whole
 * failure was that the file *looks* correct: the selector is there, spelled
 * right, in the right place. Only the cascade knows it never matches.
 */
import { chromium } from '@playwright/test';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.setContent(
  `<style>${css}</style>
   <div id="hd-root">
     <div class="hd-tile hd-tile--camera" id="cam">camera</div>
     <div class="hd-tile hd-tile--light" id="light">light</div>
     <div class="hd-alerts"><button class="hd-alerts__item is-critical" id="alert">smoke</button></div>
   </div>`,
);

const filters = async () => {
  const read = (id) => page.evaluate((s) => getComputedStyle(document.querySelector(s)).filter, id);
  return {
    camera: await read('#cam'),
    light: await read('#light'),
    alert: await read('#alert'),
  };
};

const day = await filters();
await page.evaluate(() => document.documentElement.setAttribute('data-night', 'true'));
const night = await filters();
await browser.close();

const rows = [
  ['day   camera', day.camera],
  ['day   light ', day.light],
  ['night camera', night.camera],
  ['night light ', night.light],
  ['night alert ', night.alert],
];
for (const [label, value] of rows) console.log(`${label}  ${value}`);

const problems = [];
// The point of the exception. Anything else means the picture is being dimmed.
if (night.camera !== 'none') {
  problems.push(`camera is filtered at night (${night.camera}) — the exception does not match`);
}
// The control. If the light is *not* muted the night tier itself is broken, and
// a passing camera check would mean nothing — it would be passing because no
// night styling applied at all.
if (!night.light.includes('saturate')) {
  problems.push(`light is not muted at night (${night.light}) — the night tier did not apply`);
}
// A critical alert must keep its colour, and does so by not being a tile rather
// than by any exception — `createTile` is what earns `.hd-tile`, and the alerts
// widget does not call it. Asserted because the removed rule implied otherwise:
// if alerts ever become tiles this fails, which is the moment to decide again.
if (night.alert !== 'none') {
  problems.push(`a critical alert is muted at night (${night.alert}) — a smoke alarm lost its colour`);
}

if (problems.length) {
  for (const p of problems) console.error(`FAIL  ${p}`);
  process.exit(1);
}
console.log('\nOK  the camera keeps its picture at night, and every other tile is muted');
