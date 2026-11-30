// Which tiles render more than their card can hold — the clipping census.
import { chromium } from '@playwright/test';
const [port, label] = process.argv.slice(2);
const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = b.contexts().flatMap(c => c.pages()).find(p => p.url().includes('/dashboards/'));
await page.mouse.click(10, 10); await page.waitForTimeout(1200);
const tabs = await page.evaluate(() => [...document.querySelectorAll('.hd-tabs__tab')].map(t => t.textContent.trim()));
for (const tab of tabs) {
  await page.evaluate((t) => [...document.querySelectorAll('.hd-tabs__tab')].find(e => e.textContent.trim() === t)?.click(), tab);
  await page.waitForTimeout(1800);
  const bad = await page.evaluate(() => {
    const out = [];
    const vh = window.innerHeight, vw = window.innerWidth;
    for (const card of document.querySelectorAll('[data-widget-id]')) {
      const r = card.getBoundingClientRect();
      const over = [];
      if (r.bottom > vh + 1) over.push(`card past viewport by ${Math.round(r.bottom - vh)}px`);
      if (r.right > vw + 1) over.push(`card past right by ${Math.round(r.right - vw)}px`);
      for (const el of card.querySelectorAll('*')) {
        const er = el.getBoundingClientRect();
        if (er.height === 0 || er.width === 0) continue;
        if (er.bottom > r.bottom + 2) { over.push(`${el.className || el.tagName} spills ${Math.round(er.bottom - r.bottom)}px below card`); break; }
      }
      if (card.scrollHeight > card.clientHeight + 2) over.push(`content ${card.scrollHeight - card.clientHeight}px taller than card`);
      if (over.length) out.push({ id: card.dataset.widgetId, type: card.dataset.widgetType, box: `${Math.round(r.width)}x${Math.round(r.height)}`, over });
    }
    return out;
  });
  if (bad.length) {
    console.log(`\n${label} / ${tab}:`);
    for (const x of bad) console.log(`  ${x.id.padEnd(16)} ${String(x.type).padEnd(12)} ${x.box}  ${x.over.join(' | ')}`);
  } else console.log(`${label} / ${tab}: clean`);
}
await b.close();
