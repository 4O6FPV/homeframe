/**
 * Reload a panel through its own browser.
 *
 * For the case the build-mismatch reload cannot cover: a panel whose runtime threw
 * before it ever opened a socket. `main.js` now retries that by itself, so this is
 * for driving a panel deliberately while checking something — not a recovery path.
 * It prints any error the page throws on the way up, which is the whole reason to
 * reach for it rather than power-cycling the board.
 *
 *   node e2e/reload.mjs 9231
 */
import { chromium } from '@playwright/test';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!page) {
  console.error('no dashboard page on that DevTools endpoint');
  process.exit(1);
}
page.on('pageerror', (error) => console.error('[pageerror]', error.stack ?? String(error)));
await page.reload({ waitUntil: 'load' });
await page.waitForTimeout(8000);
console.log(await page.evaluate(() => document.querySelector('script[src]')?.getAttribute('src')));
await browser.close();
