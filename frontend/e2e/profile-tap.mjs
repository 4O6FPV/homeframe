/**
 * What is actually running during a tab change — by function, not by guess.
 *
 * A soak showed the cost is page-specific: on the kitchen, switching to House
 * paints in 59ms and switching to Home takes 328ms. Six times the work for a
 * board of the same size, which no amount of staring at the layout explains.
 * So this asks Chromium's own sampling profiler and reports where the time
 * went.
 *
 * The tap is one `Input.synthesizeTapGesture` rather than a touchStart and a
 * touchEnd sent separately. That matters for the other number this prints:
 * measuring finger-to-click across two CDP round trips folds the round trips
 * into the answer, and 120ms of "touch lag" that turns out to be the test
 * harness talking to the panel is exactly the kind of finding that wastes a
 * day.
 *
 *   node e2e/profile-tap.mjs <port> <pageId>
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const pageId = process.argv[3] ?? 'home';
// Which page to leave FROM: the transition matrix showed the cost belongs to
// the origin, not the destination (leaving cameras is 318-414ms whatever you
// tap; leaving media is 52-81ms).
const from = process.argv[4] ?? (pageId === 'house' ? 'home' : 'house');

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);

/** Land somewhere else first, so the tap under test is a real page change. */
const goto = async (id) => {
  const at = await page.evaluate((sel) => {
    const node = document.querySelector(sel);
    if (!node) return null;
    const box = node.getBoundingClientRect();
    return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  }, `.hd-tabs__tab[data-page-id="${id}"]`);
  if (!at) throw new Error(`no tab ${id}`);
  // dispatchTouchEvent, NOT synthesizeTapGesture: the latter produced no
  // pointerdown, no click and no page change at all — a probe that taps
  // nothing and reports an idle profile.
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart',
    touchPoints: [{ x: at[0], y: at[1], radiusX: 8, radiusY: 8, force: 1 }] });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  return at;
};

await goto(from);
await page.waitForTimeout(2500);

// Arm the in-page clock before the tap, and leave it armed.
await page.evaluate(() => {
  window.__t = { down: null, click: null, paint: null };
  document.addEventListener('pointerdown', () => { window.__t.down = performance.now(); },
    { once: true, capture: true });
  document.addEventListener('click', () => { window.__t.click = performance.now(); },
    { once: true, capture: true });
  const mo = new MutationObserver(() => {
    if (window.__t.down === null || window.__t.paint !== null) return;
    requestAnimationFrame(() => { window.__t.paint = performance.now(); mo.disconnect(); });
  });
  mo.observe(document.documentElement, { subtree: true, childList: true, attributes: true });
  window.__long = [];
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      window.__long.push({ name: entry.name, start: Math.round(entry.startTime), ms: Math.round(entry.duration) });
    }
  }).observe({ entryTypes: ['longtask'] });
});

await cdp.send('Profiler.enable');
await cdp.send('Profiler.setSamplingInterval', { interval: 200 });  // 0.2ms
await cdp.send('Profiler.start');
await goto(pageId);
await page.waitForTimeout(2500);
const { profile } = await cdp.send('Profiler.stop');

const timing = await page.evaluate(() => {
  const t = window.__t;
  const rel = (v) => (v === null || t.down === null ? null : Math.round(v - t.down));
  return { click: rel(t.click), paint: rel(t.paint), long: window.__long };
});

console.log(`=== ${from} -> ${pageId} on port ${port}`);
console.log(`   finger -> click : ${timing.click}ms   (one synthesised tap, no extra round trip)`);
console.log(`   finger -> paint : ${timing.paint}ms`);
if (timing.long?.length) {
  console.log(`   long tasks (>50ms): ${timing.long.map((l) => `${l.ms}ms`).join(', ')}`);
}

/* Self time per function. The profiler hands back a node tree plus a sample
 * stream; a sample lands on exactly one node, so counting samples per node and
 * multiplying by the interval gives self time directly. */
const byId = new Map(profile.nodes.map((node) => [node.id, node]));
const self = new Map();
const total = profile.samples.length;
for (const id of profile.samples) self.set(id, (self.get(id) ?? 0) + 1);

const rows = [...self.entries()]
  .map(([id, count]) => {
    const node = byId.get(id);
    const f = node?.callFrame ?? {};
    const where = `${f.url ?? ''}`.split('/').pop()?.split('?')[0] ?? '';
    return {
      name: f.functionName || '(anonymous)',
      where: where || (f.url ? f.url.slice(0, 30) : 'native'),
      line: f.lineNumber >= 0 ? f.lineNumber + 1 : '',
      count,
      pct: (count / Math.max(total, 1)) * 100,
    };
  })
  .sort((a, b) => b.count - a.count);

const duration = (profile.endTime - profile.startTime) / 1000;
console.log(`\n   ${total} samples over ${duration.toFixed(0)}ms of wall clock`);
console.log('   self%   name                                  file:line');
for (const r of rows.slice(0, 22)) {
  if (r.pct < 0.4) break;
  console.log(
    `   ${r.pct.toFixed(1).padStart(5)}%  ${r.name.slice(0, 36).padEnd(36)}  ${r.where}:${r.line}`,
  );
}
await browser.close();
