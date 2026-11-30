/* Is the camera widget the SAME node after a sheet opens and closes?
 * A property stamped on the element survives a re-render but not a remount. */
import { chromium } from 'playwright';
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? '9223'}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];

await page.evaluate(() => {
  let n = 0;
  for (const el of document.querySelectorAll('[data-stream-state]')) el.__mark = ++n;
  window.__marked = n;
  window.__canvasMark = (document.querySelector('.hd-canvas').__mark = 'canvas');
});

/* The first touch on an idle panel only wakes it, so it never reaches the
 * tile — a run that measured a wake tap and called it a sheet is worthless. */
await page.mouse.click(5, 5);
await page.waitForTimeout(1200);

const target = await page.$('.hd-tile');
const box = await target.boundingBox();
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await page.mouse.down(); await page.waitForTimeout(700); await page.mouse.up();
await page.waitForTimeout(1000);
const opened = await page.evaluate(() => document.documentElement.classList.contains('hd-has-detail'));
const whileOpen = await page.evaluate(() => ({
  cams: [...document.querySelectorAll('[data-stream-state]')].map((e) => e.__mark ?? null),
  canvas: document.querySelector('.hd-canvas')?.__mark ?? null,
}));
await page.keyboard.press('Escape');
await page.waitForTimeout(1200);
const after = await page.evaluate(() => ({
  cams: [...document.querySelectorAll('[data-stream-state]')].map((e) => e.__mark ?? null),
  canvas: document.querySelector('.hd-canvas')?.__mark ?? null,
}));

if (!opened) {
  console.error('FAILED TO MEASURE: no sheet opened, so this run proves nothing');
  await browser.close();
  process.exit(2);
}
console.log('sheet opened:', opened);
console.log('camera marks while sheet open:', JSON.stringify(whileOpen.cams), 'canvas:', whileOpen.canvas);
console.log('camera marks after close:     ', JSON.stringify(after.cams), 'canvas:', after.canvas);
const lostOpen = whileOpen.cams.some((m) => m === null);
const lostClose = after.cams.some((m) => m === null);
console.log(lostOpen || lostClose
  ? `REMOUNT: camera nodes replaced ${lostOpen ? 'when the sheet opened' : ''}${lostClose ? ' when the sheet closed' : ''}`
  : 'same nodes throughout — not a remount');
await browser.close();
