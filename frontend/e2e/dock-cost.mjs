/**
 * What does the dock actually cost the board, on each path?
 *
 * Fresh load: mount happens before the dock exists, then `refreshLayout` shrinks
 * the grid box under 1fr rows — nothing drops. Tab re-mount: the packer reads
 * `container.clientHeight` which CSS has already reduced by --hd-dock-h. This
 * prints both states so the arithmetic is visible.
 */
import { chromium } from '@playwright/test';
const b = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const page = b.contexts().flatMap(c => c.pages()).find(p => p.url().includes('/dashboards/'));

const read = (label) => page.evaluate((tag) => {
  const canvas = document.querySelector('.hd-canvas');
  const root = document.querySelector('.hd-root');
  const style = getComputedStyle(canvas);
  return {
    tag,
    cards: document.querySelectorAll('[data-widget-id]').length,
    clientHeight: canvas.clientHeight,
    dockH: style.getPropertyValue('--hd-dock-h').trim(),
    dockGap: style.getPropertyValue('--hd-dock-gap').trim(),
    hasDock: root.classList.contains('has-dock'),
    fit: canvas.dataset.fit ?? null,
  };
}, label);

console.log(await read('as-is'));
// Re-mount the same page via its own tab.
await page.evaluate(() => document.querySelectorAll('.hd-tabs__tab')[0]?.click());
await page.waitForTimeout(2500);
console.log(await read('after tab re-mount'));
await b.close();
