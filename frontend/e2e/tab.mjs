import { chromium } from '@playwright/test';
const [port, tab] = process.argv.slice(2);
const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = b.contexts().flatMap(c => c.pages()).find(p => p.url().includes('/dashboards/'));
await page.evaluate((label) => {
  const t = [...document.querySelectorAll('.hd-tabs__tab')].find(e => e.textContent.trim() === label);
  if (t) t.click();
}, tab);
await page.waitForTimeout(2500);
const m = await page.evaluate(() => ({
  cards: [...document.querySelectorAll('[data-widget-id]')].map(e => {
    const r = e.getBoundingClientRect();
    return { id: e.dataset.widgetId, type: e.dataset.widgetType, box: `${Math.round(r.width)}x${Math.round(r.height)} at ${Math.round(r.x)},${Math.round(r.y)}` };
  }),
  resting: !!document.querySelector('.hd-screensaver:not([hidden])'),
}));
console.log('resting:', m.resting);
for (const c of m.cards) console.log(` ${c.id.padEnd(18)} ${String(c.type).padEnd(10)} ${c.box}`);
await b.close();
