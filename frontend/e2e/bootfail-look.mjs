/**
 * How the boot-failure screen actually looks, against the real stylesheet.
 *
 * jsdom cannot see computed colour or layout, so the unit tests prove the element
 * is built and say nothing about whether anybody can read it. This renders it in a
 * real browser at each panel's size and checks the two things that matter on a
 * wall: it fills the screen, and the text has contrast against its own background.
 */
import { chromium } from '@playwright/test';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();
const b = await chromium.launch();
let bad = 0;

const luminance = ([r, g, b_]) => {
  const f = (c) => (c / 255 <= 0.03928 ? c / 255 / 12.92 : (((c / 255) + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b_);
};
const contrast = (a, c) => {
  const [hi, lo] = [luminance(a), luminance(c)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};
const rgb = (value) => value.match(/\d+/g).slice(0, 3).map(Number);

for (const [label, width, height] of [['desk', 1920, 1080], ['pi5', 1920, 1080], ['small', 800, 480]]) {
  const page = await b.newPage({ viewport: { width, height } });
  await page.setContent(`<style>${css}</style><div id="hd-root"></div>`);
  await page.evaluate(() => {
    const root = document.getElementById('hd-root');
    const panel = document.createElement('div');
    panel.className = 'hd-bootfail';
    panel.setAttribute('role', 'alert');
    const h = document.createElement('b');
    h.textContent = 'This panel could not start.';
    const s = document.createElement('span');
    s.textContent = "Retrying in 5s. Cannot access 'theme' before initialization";
    panel.append(h, s);
    root.appendChild(panel);
  });

  const m = await page.evaluate(() => {
    const panel = document.querySelector('.hd-bootfail');
    const heading = panel.querySelector('b');
    const detail = panel.querySelector('span');
    const box = panel.getBoundingClientRect();
    const style = getComputedStyle(panel);
    return {
      box: { w: Math.round(box.width), h: Math.round(box.height) },
      bg: style.backgroundColor,
      headingColor: getComputedStyle(heading).color,
      detailColor: getComputedStyle(detail).color,
      headingBox: (({ width, height }) => ({ width: Math.round(width), height: Math.round(height) }))(heading.getBoundingClientRect()),
      detailBox: (({ width, height }) => ({ width: Math.round(width), height: Math.round(height) }))(detail.getBoundingClientRect()),
      scrolls: document.documentElement.scrollWidth > window.innerWidth,
    };
  });

  const headingContrast = contrast(rgb(m.headingColor), rgb(m.bg));
  const detailContrast = contrast(rgb(m.detailColor), rgb(m.bg));
  const fills = m.box.w === width && m.box.h === height;
  const readable = headingContrast >= 4.5 && detailContrast >= 4.5;
  const sized = m.headingBox.width > 0 && m.headingBox.height > 0
    && m.detailBox.width > 0 && m.detailBox.height > 0;

  console.log(
    `${label.padEnd(6)} ${width}x${height}  covers=${fills}` +
    `  heading=${headingContrast.toFixed(1)}:1  detail=${detailContrast.toFixed(1)}:1` +
    `  boxes=${m.headingBox.width}x${m.headingBox.height}/${m.detailBox.width}x${m.detailBox.height}` +
    `  h-scroll=${m.scrolls}`,
  );
  if (!fills || !readable || !sized || m.scrolls) bad += 1;
  await page.close();
}

await b.close();
if (bad) {
  console.error(`${bad} viewport(s) would show an unreadable failure screen`);
  process.exit(1);
}
console.log('the failure screen is legible at every panel size');
