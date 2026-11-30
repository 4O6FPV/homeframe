/**
 * Put the kitchen blinds back where they were.
 *
 * They were closed before the dial was driven to verify the fix; this closes them
 * again, through the panel's own controls rather than a separate API path, so it
 * exercises the same route it is undoing.
 */
import { chromium } from '@playwright/test';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));

const before = await page.evaluate(() => {
  const closeAll = [...document.querySelectorAll('button')]
    .find((b) => /close/i.test(b.getAttribute('aria-label') ?? b.title ?? ''));
  return closeAll ? closeAll.getAttribute('aria-label') ?? closeAll.title : null;
});
console.log('close control:', before);

await page.evaluate(() => {
  const card = [...document.querySelectorAll('[data-widget-id]')]
    .find((el) => el.querySelector('.hd-tile__name')?.textContent?.toLowerCase().includes('blind'));
  const closeAll = [...card.querySelectorAll('button')]
    .find((b) => /close/i.test(b.getAttribute('aria-label') ?? b.title ?? ''));
  closeAll?.click();
});
await page.waitForTimeout(3000);
console.log(await page.evaluate(() => document.querySelector('.hd-tile__value')?.textContent));
await browser.close();
