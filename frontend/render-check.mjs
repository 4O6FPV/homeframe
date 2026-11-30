import { chromium } from '@playwright/test';
const token = process.argv[2];
const base = 'http://127.0.0.1:8080';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });

await page.goto(`${base}/dashboards/kitchen?token=${encodeURIComponent(token)}`);
await page.waitForSelector('.hd-canvas [data-widget-id]', { timeout: 20000 });
await page.waitForTimeout(3500);

for (const [index, name] of ['home','house','cameras','recipes','away'].entries()) {
  if (index > 0) {
    const tab = page.locator('.hd-tabs__tab', { hasText: new RegExp(name, 'i') }).first();
    if (await tab.count()) { await tab.click(); await page.waitForTimeout(2500); }
  }
  const info = await page.evaluate(() => {
    const tiles = [...document.querySelectorAll('.hd-canvas [data-widget-id]')];
    return {
      total: tiles.length,
      missing: tiles.filter((t) => t.querySelector('.is-missing, .hd-tile--broken') || t.classList.contains('is-missing')).map((t) => t.dataset.widgetId),
      unavailable: tiles.filter((t) => t.querySelector('.is-unavailable') || t.classList.contains('is-unavailable')).map((t) => t.dataset.widgetId),
      fallback: tiles.filter((t) => t.querySelector('.hd-tile--fallback')).map((t) => t.dataset.widgetId),
    };
  });
  console.log(`${name.padEnd(8)} tiles=${String(info.total).padStart(2)}  missing=[${info.missing}]  unavailable=[${info.unavailable}]  fallback=[${info.fallback}]`);
  await page.screenshot({ path: `/tmp/homeframe-shots/kitchen-${name}.png` });
}
console.log('page errors:', errors.length ? errors.slice(0,5) : 'none');
await browser.close();
