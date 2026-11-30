/* Count what the camera tiles actually do — every transition between poster and
 * live is a visible flicker, so the transition count IS the stutter count. */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const seconds = Number(process.argv[3] ?? 12);
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];

// Get to a page with cameras on it.
const tabs = await page.$$eval('.hd-tabs__tab', (ns) => ns.map((n) => n.textContent.trim()));
const cams = tabs.findIndex((t) => /camera/i.test(t));
if (cams >= 0) {
  await page.$$eval('.hd-tabs__tab', (ns, i) => ns[i].click(), cams);
  await page.waitForTimeout(2500);
}

const result = await page.evaluate(async (secs) => {
  const tiles = [...document.querySelectorAll('[data-stream-state]')];
  const log = [];
  const obs = new MutationObserver((records) => {
    for (const r of records) {
      if (r.attributeName !== 'data-stream-state') continue;
      log.push({
        at: Math.round(performance.now()),
        cam: r.target.querySelector('.hd-camera__name')?.textContent?.trim() ?? '?',
        to: r.target.dataset.streamState,
      });
    }
  });
  for (const t of tiles) obs.observe(t, { attributes: true, attributeFilter: ['data-stream-state'] });
  await new Promise((r) => setTimeout(r, secs * 1000));
  obs.disconnect();
  return {
    tiles: tiles.map((t) => ({
      cam: t.querySelector('.hd-camera__name')?.textContent?.trim() ?? '?',
      state: t.dataset.streamState,
    })),
    transitions: log,
  };
}, seconds);

console.log(`tiles (${result.tiles.length}):`);
for (const t of result.tiles) console.log(`  ${t.state.padEnd(9)} ${t.cam}`);
console.log(`transitions in ${seconds}s: ${result.transitions.length}`);
const per = {};
for (const t of result.transitions) per[t.cam] = (per[t.cam] ?? 0) + 1;
for (const [cam, n] of Object.entries(per).sort((a, b) => b[1] - a[1])) console.log(`  ${String(n).padStart(3)}  ${cam}`);
for (const t of result.transitions.slice(0, 20)) console.log(`   ${t.at}ms  ${t.cam} -> ${t.to}`);
await browser.close();
