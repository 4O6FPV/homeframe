import { chromium } from '@playwright/test';
const b = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const page = b.contexts().flatMap(c => c.pages()).find(p => p.url().includes('/dashboards/'));
const m = await page.evaluate(() => {
  const layer = document.querySelector('.hd-ambient');
  if (!layer) return { resting: false };
  const card = [...layer.querySelectorAll('.hd-ambient__card')].map(c => c.textContent.trim().slice(0, 60));
  return {
    resting: true,
    time: layer.querySelector('.hd-ambient__time')?.textContent,
    weather: layer.querySelector('.hd-ambient__weather')?.textContent?.slice(0, 40),
    people: layer.querySelector('.hd-ambient__people')?.textContent?.slice(0, 40),
    cards: card,
  };
});
console.log(JSON.stringify(m, null, 1));
await page.screenshot({ path: process.argv[3] });
await b.close();
