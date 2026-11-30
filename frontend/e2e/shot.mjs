import { chromium } from '@playwright/test';
const b = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const page = b.contexts().flatMap(c => c.pages()).find(p => p.url().includes('/dashboards/'));
await page.waitForTimeout(1500);
const m = await page.evaluate(() => {
  const t = document.querySelector('.hd-clock__time');
  const s = t ? getComputedStyle(t) : null;
  return { phase: document.documentElement.dataset.phase,
           clock: t?.textContent, size: s?.fontSize, weight: s?.fontWeight, color: s?.color };
});
console.log(m);
await page.screenshot({ path: process.argv[3] });
await b.close();
