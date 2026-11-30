/**
 * Which browser phase owns a page change — layout, paint, decode, or style.
 *
 * The sampling profiler already said the answer is not JavaScript (97.8% idle
 * across the transition). That narrows it to the browser's own work but does
 * not name which part, and guessing cost a deploy: halving the decoded pixels
 * of every camera tile — 1280x720 down to 853x480, six of them — moved the
 * leaving-Cameras transition not at all (318/343/414ms before, 318/321/323ms
 * after). Decode was the wrong suspect.
 *
 * So this asks for the timeline itself. `Tracing` with the devtools categories
 * emits a duration event for every phase the renderer runs, and summing them by
 * name over the window of one tap says where 320ms goes without a theory in
 * the middle.
 *
 *   node e2e/trace-tap.mjs <port> <from> <to>
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const from = process.argv[3] ?? 'cameras';
const to = process.argv[4] ?? 'media';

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

await tap(from);
await page.waitForTimeout(2500);

const events = [];
cdp.on('Tracing.dataCollected', ({ value }) => events.push(...value));

await cdp.send('Tracing.start', {
  traceConfig: {
    includedCategories: [
      'devtools.timeline',
      'disabled-by-default-devtools.timeline',
      'blink.user_timing',
    ],
  },
  transferMode: 'ReportEvents',
});

await tap(to);
await page.waitForTimeout(2200);

const done = new Promise((resolve) => cdp.once('Tracing.tracingComplete', resolve));
await cdp.send('Tracing.end');
await done;

/* Complete events carry their own duration; begin/end pairs have to be matched.
 * Only 'X' (complete) and 'B'/'E' pairs are timed work — everything else is an
 * instant marker and would inflate the totals if counted. */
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
    if (stack?.length) {
      totals.set(e.name, (totals.get(e.name) ?? 0) + (e.ts - stack.pop()) / 1000);
    }
  }
}

const rows = [...totals].sort((a, b) => b[1] - a[1]);
console.log(`=== ${from} -> ${to}: ${events.length} trace events`);
console.log('    total ms  phase');
for (const [name, ms] of rows.slice(0, 20)) {
  if (ms < 1) break;
  console.log(`    ${ms.toFixed(1).padStart(8)}  ${name}`);
}
await browser.close();
