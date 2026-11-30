/**
 * Nothing on the 2am screen may be brighter than the text.
 *
 * The dock failed this by a wide margin — a saturated magenta transport button
 * with a white glyph, across the bottom of a screen designed to be dim. Chrome is
 * easy to miss when the night rules are written per tile, so this measures every
 * painted surface on the screen against the ink and says which ones shout.
 */
import { chromium } from '@playwright/test';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();
const b = await chromium.launch();
const page = await b.newPage({ viewport: { width: 1920, height: 1080 } });
await page.setContent(`<style>${css}</style>
  <div id="hd-root">
    <div class="hd-dock" role="region">
      <button class="hd-dock__open"><div class="hd-dock__art"></div>
        <div class="hd-dock__text"><b>TV Audio</b><span>Living Room</span></div>
        <div class="hd-dock__bar"><i style="width:40%"></i></div></button>
      <button class="hd-dock__play"></button>
    </div>
  </div>`);

const luminance = ([r, g, bl]) => {
  const f = (c) => (c / 255 <= 0.03928 ? c / 255 / 12.92 : (((c / 255) + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl);
};
const parse = (value) => {
  const parts = value.match(/[\d.]+/g)?.map(Number) ?? [0, 0, 0];
  const scale = value.startsWith('color(') ? 255 : 1;
  return [...parts.slice(0, 3).map((c) => c * scale), parts.length > 3 ? parts[3] : 1];
};
// A translucent colour is only as bright as what shows through it, and every one
// of these sits on the night background. Measuring the raw value would call a
// 55%-opacity bar as bright as solid ink.
const NIGHT_BG = [0, 0, 0];
const flatten = (colour) =>
  [0, 1, 2].map((i) => colour[i] * colour[3] + NIGHT_BG[i] * (1 - colour[3]));

const measured = await page.evaluate(() => {
  document.documentElement.setAttribute('data-theme', 'dark');
  document.documentElement.setAttribute('data-night', 'true');
  document.documentElement.style.setProperty('--hd-night-ink', '#b9ab95');
  document.documentElement.style.setProperty('--hd-accent', '#eda63f');
  const read = (selector, property) => {
    const el = document.querySelector(selector);
    return el ? getComputedStyle(el)[property] : null;
  };
  const probe = document.createElement('div');
  document.body.appendChild(probe);
  probe.style.color = 'var(--hd-text)';
  const ink = getComputedStyle(probe).color;
  probe.remove();
  return {
    ink,
    play: read('.hd-dock__play', 'backgroundColor'),
    glyph: read('.hd-dock__play', 'color'),
    bar: read('.hd-dock__bar i', 'backgroundColor'),
  };
});

const inkLum = luminance(flatten(parse(measured.ink)));
let bad = 0;
for (const [name, value] of Object.entries(measured)) {
  if (name === 'ink') continue;
  const lum = luminance(flatten(parse(value)));
  const louder = lum > inkLum;
  console.log(`${name.padEnd(6)} ${value.padEnd(28)} luminance ${lum.toFixed(3)} vs ink ${inkLum.toFixed(3)}${louder ? '  ← brighter than the text' : ''}`);
  if (louder) bad += 1;
}

// And the transport control has to be warm, not merely dim: a dark blue button on
// a warm screen is the accent failing to arrive rather than a design.
const [r, , bl] = flatten(parse(measured.play));
if (!(r > bl + 12)) {
  console.error(`the transport control is not warm: ${measured.play}`);
  bad += 1;
}

await b.close();
if (bad) {
  console.error(`${bad} surface(s) on the night screen are brighter than its text`);
  process.exit(1);
}
console.log('nothing on the night screen outshines its own text');
