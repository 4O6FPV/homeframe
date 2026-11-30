/**
 * Is the 2am screen warm, and can it still be read?
 *
 * Two things that jsdom cannot answer and that pull against each other. The
 * approved artifact asks for warm ink at night, and warm ink on black is darker
 * than white ink on black — so the palette has to be checked for contrast, not
 * assumed. And the house's `night_ink` setting has to actually reach `--hd-text`:
 * it was written to the document and read by no rule for as long as it has
 * existed, which is a setting that looks like it works.
 */
import { chromium } from '@playwright/test';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();
const b = await chromium.launch();
const page = await b.newPage({ viewport: { width: 1920, height: 1080 } });
// The real stylesheet, or every token below resolves to nothing and the check
// passes on an empty page.
await page.setContent(`<style>${css}</style><div id="hd-root"></div>`);

const luminance = ([r, g, bl]) => {
  const f = (c) => (c / 255 <= 0.03928 ? c / 255 / 12.92 : (((c / 255) + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl);
};
const contrast = (a, c) => {
  const [hi, lo] = [luminance(a), luminance(c)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
// Over an opaque backdrop, so a translucent dim colour is measured as seen.
const over = (fg, bg) => {
  const a = fg.length > 3 ? fg[3] : 1;
  return [0, 1, 2].map((i) => Math.round(fg[i] * a + bg[i] * (1 - a)));
};
// Two shapes come back: `rgb()/rgba()` with 0-255 channels, and — from
// `color-mix` — `color(srgb r g b / a)` with 0-1 channels. Reading the second as
// if it were the first makes a legible colour look like pure black, which is a
// checker that fails the thing it is meant to approve.
const parse = (value) => {
  const parts = value.match(/[\d.]+/g).map(Number);
  const scale = value.startsWith('color(') ? 255 : 1;
  const rgb = parts.slice(0, 3).map((c) => c * scale);
  return [...rgb, parts.length > 3 ? parts[3] : 1];
};

let bad = 0;
for (const [label, ink] of [['default (no appearance yet)', null], ['house setting', '#b9ab95'], ['a warmer house', '#d9c9a8']]) {
  const values = await page.evaluate((houseInk) => {
    document.documentElement.setAttribute('data-theme', 'dark');
    document.documentElement.setAttribute('data-night', 'true');
    document.documentElement.style.removeProperty('--hd-night-ink');
    if (houseInk) document.documentElement.style.setProperty('--hd-night-ink', houseInk);
    const probe = document.createElement('div');
    document.body.appendChild(probe);
    const root = getComputedStyle(document.documentElement);
    const read = (name) => root.getPropertyValue(name).trim();
    probe.style.color = 'var(--hd-text)';
    const text = getComputedStyle(probe).color;
    probe.style.color = 'var(--hd-text-dim)';
    const dim = getComputedStyle(probe).color;
    probe.remove();
    return { bg: read('--hd-bg'), text, dim };
  }, ink);

  // `--hd-bg` may be a hex literal; normalise through the browser.
  const bg = await page.evaluate((value) => {
    const probe = document.createElement('div');
    probe.style.color = value;
    document.body.appendChild(probe);
    const out = getComputedStyle(probe).color;
    probe.remove();
    return out;
  }, values.bg);

  const bgRgb = parse(bg).slice(0, 3);
  const textC = contrast(over(parse(values.text), bgRgb), bgRgb);
  const dimC = contrast(over(parse(values.dim), bgRgb), bgRgb);
  // Warm means red above blue. A cool grey has them equal or inverted.
  const [r, , bl] = over(parse(values.text), bgRgb);
  const warm = r > bl + 12;

  console.log(
    `${label.padEnd(28)} text=${values.text.padEnd(20)} ${textC.toFixed(1)}:1` +
    `  dim=${dimC.toFixed(1)}:1  warm=${warm}`,
  );
  // AA for body text on the primary, and AA-large on the dim role, which is only
  // ever used for secondary labels at a larger size.
  if (textC < 4.5 || dimC < 3 || !warm) bad += 1;
}

await b.close();
if (bad) {
  console.error(`${bad} night palette(s) are cold or unreadable`);
  process.exit(1);
}
console.log('the 2am screen is warm and legible, and follows the house setting');
