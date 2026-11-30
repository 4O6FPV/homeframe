/**
 * Does anything jump on a tab change?
 *
 * "No things jumping around" is a separate complaint from the flash and from
 * the wait, and it has never been measured. The browser will tell us directly:
 * a `layout-shift` entry is emitted whenever a visible element moves without a
 * user action causing it, which is exactly the definition of the complaint.
 *
 * Reported per tap rather than as a cumulative score, because the question is
 * not "how does this page rank" but "which tap moved something, and what". The
 * sources are named — an element that shifts is a specific card with a specific
 * box, and naming it is the difference between a number and a fix.
 *
 * A shift within 500ms of the tap is the page arriving and is expected; the
 * interesting ones are late, because those are cards settling after the user
 * has already started reading.
 *
 *   node shift.mjs <port> [rounds]
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const rounds = Number(process.argv[3] ?? 3);

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);

const PAGES = ['home', 'media', 'house', 'cameras'];

await page.evaluate(() => {
  window.__shift = [];
  window.__tapAt = 0;
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      // hadRecentInput means the user did it on purpose — scrolling, typing.
      if (entry.hadRecentInput) continue;
      window.__shift.push({
        at: Math.round(entry.startTime - window.__tapAt),
        score: +entry.value.toFixed(4),
        sources: (entry.sources ?? []).slice(0, 3).map((s) => {
          const el = s.node;
          const cls = el instanceof Element
            ? String(el.className || '').split(' ').filter(Boolean).slice(0, 2).join('.')
            : '';
          const from = s.previousRect ?? {};
          const to = s.currentRect ?? {};
          return {
            what: el instanceof Element ? `${el.tagName.toLowerCase()}${cls ? `.${cls}` : ''}` : '(text)',
            moved: `${Math.round((to.x ?? 0) - (from.x ?? 0))},${Math.round((to.y ?? 0) - (from.y ?? 0))}`,
          };
        }),
      });
    }
  }).observe({ type: 'layout-shift', buffered: false });
});

const tap = async (id) => {
  const at = await page.evaluate((sel) => {
    const node = document.querySelector(sel);
    if (!node) return null;
    const box = node.getBoundingClientRect();
    return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  }, `.hd-tabs__tab[data-page-id="${id}"]`);
  if (!at) return false;
  await page.evaluate(() => { window.__tapAt = performance.now(); window.__shift = []; });
  await cdp.send('Input.dispatchTouchEvent', {
    type: 'touchStart',
    touchPoints: [{ x: at[0], y: at[1], radiusX: 8, radiusY: 8, force: 1 }],
  });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  return true;
};

const all = [];
for (let round = 0; round < rounds; round += 1) {
  for (const id of PAGES) {
    if (!(await tap(id))) { console.log(`  MISSING tab ${id}`); continue; }
    await page.waitForTimeout(2500);
    const shifts = await page.evaluate(() => window.__shift);
    const total = shifts.reduce((s, x) => s + x.score, 0);
    const late = shifts.filter((x) => x.at > 500);
    all.push({ id, count: shifts.length, total: +total.toFixed(4), late: late.length, shifts });
    if (shifts.length) {
      console.log(`  -> ${id.padEnd(8)} ${shifts.length} shifts, score ${total.toFixed(4)}`
        + `${late.length ? `, ${late.length} LATE (>500ms)` : ''}`);
      for (const s of shifts.slice(0, 4)) {
        console.log(`       +${String(s.at).padStart(5)}ms  ${s.score.toFixed(4)}  `
          + s.sources.map((x) => `${x.what} moved ${x.moved}`).join(' | '));
      }
    }
  }
}

console.log(`\n=== ${all.length} tab changes on port ${port}`);
const byPage = new Map();
for (const r of all) {
  if (!byPage.has(r.id)) byPage.set(r.id, { n: 0, shifts: 0, score: 0, late: 0 });
  const b = byPage.get(r.id);
  b.n += 1; b.shifts += r.count; b.score += r.total; b.late += r.late;
}
console.log('page      taps  shifts  total score  late(>500ms)');
for (const [id, b] of byPage) {
  console.log(`${id.padEnd(9)} ${String(b.n).padStart(4)}  ${String(b.shifts).padStart(6)}`
    + `  ${b.score.toFixed(4).padStart(11)}  ${String(b.late).padStart(12)}`);
}
const worst = all.flatMap((r) => r.shifts).sort((a, b) => b.score - a.score)[0];
if (worst) {
  console.log(`\nlargest single shift: ${worst.score} at +${worst.at}ms — `
    + worst.sources.map((x) => `${x.what} moved ${x.moved}`).join(' | '));
} else {
  console.log('\nno layout shifts recorded — nothing moved on any tab change');
}
await browser.close();
