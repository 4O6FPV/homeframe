/**
 * Why is the same page change sometimes 43ms and sometimes 320ms?
 *
 * Six causes have been eliminated for the page-change cost — input, our JS,
 * image decode, the <video> elements, layer count (17 -> 9, verified, no
 * change) and the snapshot burst (blocked outright, no change) — and the
 * timeline says GPUTask 410ms against Layout 12ms. That reads as "the GPU is
 * simply slow here", except for one fact that will not fit: some transitions
 * complete in 43ms. The work CAN be done fast, so something intermittent is
 * adding the rest.
 *
 * So this traces each transition separately and prints the phase totals
 * alongside its own duration, sorted fast to slow. If the slow ones are slow in
 * GPUTask, the extra work is on the GPU; if they are slow somewhere else, the
 * 410ms figure was an average hiding two different populations.
 *
 *   node e2e/trace-spread.mjs <port> <from> <to> [runs]
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const from = process.argv[3] ?? 'cameras';
const to = process.argv[4] ?? 'media';
const runs = Number(process.argv[5] ?? 8);

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);

const tap = async (id) => {
  const at = await page.evaluate((sel) => {
    const node = document.querySelector(sel);
    if (!node) return null;
    const box = node.getBoundingClientRect();
    return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  }, `.hd-tabs__tab[data-page-id="${id}"]`);
  if (!at) throw new Error(`no tab ${id}`);
  await cdp.send('Input.dispatchTouchEvent', {
    type: 'touchStart',
    touchPoints: [{ x: at[0], y: at[1], radiusX: 8, radiusY: 8, force: 1 }],
  });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
};

await page.evaluate(() => {
  window.__t = { down: null, paint: null };
  document.addEventListener('pointerdown', () => {
    window.__t.down = performance.now(); window.__t.paint = null;
  }, true);
  new MutationObserver(() => {
    if (window.__t.down === null || window.__t.paint !== null) return;
    requestAnimationFrame(() => { window.__t.paint = performance.now(); });
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true });
});

/** Sum a trace by phase. 'X' carries its own duration; B/E must be paired. */
const summarise = (events) => {
  const totals = new Map();
  const open = new Map();
  for (const e of events) {
    if (e.ph === 'X' && typeof e.dur === 'number') {
      totals.set(e.name, (totals.get(e.name) ?? 0) + e.dur / 1000);
    } else if (e.ph === 'B') {
      if (!open.has(e.name)) open.set(e.name, []);
      open.get(e.name).push(e.ts);
    } else if (e.ph === 'E') {
      const stack = open.get(e.name);
      if (stack?.length) totals.set(e.name, (totals.get(e.name) ?? 0) + (e.ts - stack.pop()) / 1000);
    }
  }
  return totals;
};

const rows = [];
for (let i = 0; i < runs; i += 1) {
  await tap(from);
  // Vary the dwell so the tap lands at different points in every timer cycle
  // on the board — the whole question is what the slow ones coincide with.
  await page.waitForTimeout(1500 + i * 700);

  const events = [];
  const onData = ({ value }) => events.push(...value);
  cdp.on('Tracing.dataCollected', onData);
  await cdp.send('Tracing.start', {
    // BOTH categories. GPUTask lives in the disabled-by-default one, and the
    // first run of this file omitted it — so every GPU column read 0 and the
    // trace looked like the slow transitions did no work at all.
    traceConfig: {
      includedCategories: ['devtools.timeline', 'disabled-by-default-devtools.timeline'],
    },
    transferMode: 'ReportEvents',
  });

  await tap(to);
  await page.waitForTimeout(1800);

  const complete = new Promise((resolve) => cdp.once('Tracing.tracingComplete', resolve));
  await cdp.send('Tracing.end');
  await complete;
  cdp.off('Tracing.dataCollected', onData);

  const ms = await page.evaluate(() => (window.__t.paint === null || window.__t.down === null)
    ? null : Math.round(window.__t.paint - window.__t.down));
  if (!Number.isFinite(ms)) continue;
  const t = summarise(events);
  rows.push({
    ms,
    gpu: Math.round(t.get('GPUTask') ?? 0),
    run: Math.round(t.get('RunTask') ?? 0),
    layout: Math.round(t.get('Layout') ?? 0),
    paint: Math.round(t.get('Paint') ?? 0),
    raster: Math.round(t.get('RasterTask') ?? 0),
    commit: Math.round(t.get('Commit') ?? 0),
    fn: Math.round(t.get('FunctionCall') ?? 0),
  });
}

rows.sort((a, b) => a.ms - b.ms);
console.log(`=== ${from} -> ${to}, ${rows.length} traced transitions, fastest first`);
console.log('  paint   GPUTask  RunTask  Layout  Paint  Raster  Commit  FnCall');
for (const r of rows) {
  console.log(
    `  ${String(r.ms).padStart(5)}  ${String(r.gpu).padStart(8)}  ${String(r.run).padStart(7)}`
    + `  ${String(r.layout).padStart(6)}  ${String(r.paint).padStart(5)}  ${String(r.raster).padStart(6)}`
    + `  ${String(r.commit).padStart(6)}  ${String(r.fn).padStart(6)}`,
  );
}
await browser.close();
