// Walk every tab of a panel, screenshot each, and report the v2 landmarks:
// the chrome clock, exception chip type size, scene chips, media favorites,
// camera letterbox class, and any text node ending in an ellipsis.
// Usage: node e2e/v2-walk.mjs <port> <outdir> <label>
import { mkdirSync } from 'node:fs';
import { chromium } from '@playwright/test';

const [port, outdir, label] = process.argv.slice(2);
mkdirSync(outdir, { recursive: true });
const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = b.contexts().flatMap(c => c.pages()).find(p => p.url().includes('/dashboards/'));
if (!page) { console.log('NO PANEL PAGE'); process.exit(1); }

// Wake the panel if it is resting.
await page.mouse.click(10, 10);
await page.waitForTimeout(1200);

const tabs = await page.evaluate(() =>
  [...document.querySelectorAll('.hd-tabs__tab')].map(t => t.textContent.trim()));
console.log(`${label} tabs:`, tabs.join(' | '));

for (const tab of tabs.length ? tabs : ['(single)']) {
  if (tabs.length) {
    await page.evaluate((t) => {
      const el = [...document.querySelectorAll('.hd-tabs__tab')]
        .find(e => e.textContent.trim() === t);
      el?.click();
    }, tab);
    await page.waitForTimeout(2000);
  }
  const report = await page.evaluate(() => {
    const style = (el, prop) => el ? getComputedStyle(el)[prop] : null;
    const clock = document.querySelector('.hd-summary__clock');
    const chip = document.querySelector('.hd-summary__chip');
    const out = {
      phase: document.documentElement.dataset.phase,
      current: document.querySelector('.hd-tabs__tab[aria-current]')?.textContent.trim(),
      clock: clock ? `${clock.textContent.trim()} @ ${style(clock, 'fontSize')}/${style(clock, 'fontWeight')}` : 'MISSING',
      chipFont: chip ? style(chip, 'fontSize') : '(no chips)',
      scenes: [...document.querySelectorAll('.hd-scenes button, .hd-scenes .hd-btn')].map(b => b.textContent.trim()).slice(0, 6),
      favs: [...document.querySelectorAll('.hd-fav')].map(f => f.textContent.trim()).slice(0, 6),
      letterboxed: [...document.querySelectorAll('.hd-tile--camera.is-letterbox')].length,
      cameras: [...document.querySelectorAll('.hd-tile--camera')].length,
      ellipsized: [...document.querySelectorAll('.hd-tile__name, .hd-thermostat__mode-label, .hd-tile__value')]
        .filter(e => e.scrollWidth > e.clientWidth + 1 && /…$|…/.test(e.textContent))
        .map(e => e.textContent.trim()).slice(0, 5),
      subFloor: [...document.querySelectorAll('button, [role="button"]')]
        .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.height < 51 || r.width < 40) && r.height > 0; })
        .map(e => { const r = e.getBoundingClientRect(); return `${(e.getAttribute('aria-label') || e.textContent.trim() || e.className).slice(0, 28)} ${Math.round(r.width)}x${Math.round(r.height)}`; })
        .slice(0, 8),
    };
    return out;
  });
  const slug = tab.replace(/\W+/g, '-').toLowerCase();
  await page.screenshot({ path: `${outdir}/${label}-${slug}.png` });
  console.log(`\n== ${label} / ${tab} (phase=${report.phase}, current=${report.current})`);
  console.log(`  clock: ${report.clock}   chips: ${report.chipFont}`);
  if (report.scenes.length) console.log(`  scenes: ${report.scenes.join(' · ')}`);
  if (report.favs.length) console.log(`  favorites: ${report.favs.join(' · ')}`);
  console.log(`  cameras: ${report.cameras} (${report.letterboxed} letterboxed)`);
  if (report.ellipsized.length) console.log(`  ELLIPSIZED: ${report.ellipsized.join(' | ')}`);
  if (report.subFloor.length) console.log(`  SUB-FLOOR: ${report.subFloor.join(' | ')}`);
}
await b.close();
