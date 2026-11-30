/**
 * Does the long-press sheet still fight the board underneath it?
 *
 * The measurements last time said the sheet was *stable*: no open/close
 * transitions, no mutations, opacity 1, opaque. A stable DOM that visibly
 * flickers is a compositing fault, not a state one — a full-screen fixed
 * overlay stacked above a live camera stream on a Pi.
 *
 * So this checks the thing the fix actually changed: with a sheet open, the
 * board behind it must not be painting at all.
 *
 *   node e2e/sheet-flash.mjs 9223
 */
import { chromium } from '@playwright/test';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? 9223}`);
const page = browser.contexts().flatMap((c) => c.pages()).find((p) => p.url().includes('/dashboards/'));
page.on('pageerror', (e) => console.error('[pageerror]', e.stack ?? String(e)));

await page.mouse.click(400, 300);
await page.waitForTimeout(800);
await page.evaluate(() => [...document.querySelectorAll('.hd-tabs__tab')]
  .find((t) => /home/i.test(t.textContent))?.click());
await page.waitForTimeout(1500);

// Find a group tile and hold it, the way a finger does.
const box = await page.evaluate(() => {
  const tile = document.querySelector('.hd-tile--group') ?? document.querySelector('.hd-tile');
  if (!tile) return null;
  const r = tile.getBoundingClientRect();
  return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
           name: tile.querySelector('.hd-tile__name')?.textContent };
});
console.log('holding:', box);
await page.mouse.move(box.x, box.y);
await page.mouse.down();
await page.waitForTimeout(900);
await page.mouse.up();
await page.waitForTimeout(1200);

console.log('with the sheet open:', JSON.stringify(await page.evaluate(() => {
  const screen = document.querySelector('.hd-detail, .hd-screen, [class*="detail"]');
  const canvas = document.querySelector('.hd-canvas');
  const vis = (n) => n && getComputedStyle(n).visibility;
  return {
    sheetOpen: !!screen,
    htmlHasDetail: document.documentElement.classList.contains('hd-has-detail'),
    // The whole point of the fix: the board behind must not be painting.
    canvas: vis(canvas),
    strip: vis(document.querySelector('.hd-strip')),
    tabs: vis(document.querySelector('.hd-tabs')),
    dock: vis(document.querySelector('.hd-dockwrap')),
    // A live video element under the overlay is the compositing suspect.
    videosPlaying: [...document.querySelectorAll('video')]
      .filter((v) => !v.paused).length,
    videosVisible: [...document.querySelectorAll('video')]
      .filter((v) => v.getBoundingClientRect().height > 0
                     && getComputedStyle(v).visibility !== 'hidden').length,
  };
})));

// Watch for eight seconds: any class flip, any mutation, is the fight.
console.log('watching 8s:', JSON.stringify(await page.evaluate(() => new Promise((resolve) => {
  const screen = document.querySelector('.hd-detail, .hd-screen, [class*="detail"]');
  if (!screen) return resolve({ noSheet: true });
  let mutations = 0, classFlips = 0;
  let lastClass = screen.className;
  new MutationObserver((records) => {
    mutations += records.length;
    if (screen.className !== lastClass) { classFlips += 1; lastClass = screen.className; }
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true });
  const opacities = new Set();
  const tick = setInterval(() => opacities.add(getComputedStyle(screen).opacity), 100);
  setTimeout(() => {
    clearInterval(tick);
    resolve({ mutations, classFlips, opacitiesSeen: [...opacities] });
  }, 8000);
}))));

await page.screenshot({ path: process.argv[3] ?? '/tmp/sheet.png' });
await browser.close();
