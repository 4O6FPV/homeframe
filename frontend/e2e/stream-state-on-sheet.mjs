/* What state does the camera hold, and what does a sheet do to it?
 * Giving up a stream while a sheet owns the screen is the #156 fix working;
 * one still fetch is what falling back to snapshots costs. */
import { chromium } from 'playwright';
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? '9223'}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];
const read = () => page.evaluate(() =>
  [...document.querySelectorAll('[data-stream-state]')].map((e) => e.dataset.streamState));

await page.mouse.click(5, 5);
await page.waitForTimeout(1200);
console.log('at rest:        ', await read());

const t = await page.$('.hd-tile');
const b = await t.boundingBox();
await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
await page.mouse.down(); await page.waitForTimeout(700); await page.mouse.up();
await page.waitForTimeout(1000);
if (!await page.evaluate(() => document.documentElement.classList.contains('hd-has-detail'))) {
  console.error('FAILED TO MEASURE: no sheet opened');
  await browser.close(); process.exit(2);
}
console.log('sheet open:     ', await read());
await page.keyboard.press('Escape');
await page.waitForTimeout(1500);
console.log('sheet closed:   ', await read());
await browser.close();
