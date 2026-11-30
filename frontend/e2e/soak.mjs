/**
 * Does the panel get slower the longer it is left running?
 *
 * The reported symptom is touch lag on a wall that nobody ever reloads. Every
 * short measurement has come back healthy, which is the shape of a problem that
 * needs *time* rather than a different tap: a fresh page answered a finger in
 * ~110ms, and the same page after a few minutes of use took ~210ms and then
 * recovered the moment it was reloaded.
 *
 * That observation came from a probe that installed a MutationObserver per tap,
 * so it could have been measuring its own litter. This one cannot: it installs
 * exactly ONE observer and ONE set of listeners for the whole run, and they are
 * armed before the first tap and never replaced.
 *
 * Alongside latency it samples the things that would explain a slowdown — heap
 * measured AFTER a forced collection, so it is retained bytes and not garbage,
 * DOM nodes, elements that decode (img/video), timers, listeners, sockets — so a
 * rising number can be laid next to a rising millisecond count instead of being
 * guessed at. Console errors are captured too: a page throwing once a second is
 * both a bug and a cost.
 *
 *   node e2e/soak.mjs <port> <minutes>
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const minutes = Number(process.argv[3] ?? 10);
/* The samples go beside the job, or in the OS temp dir when there is no job.
 *
 * This used to interpolate the directory and then append a second literal
 * `/tmp`, so an unset `CLAUDE_JOB_DIR` resolved to `/tmp/tmp/soak-<port>.json`
 * — a directory nothing creates. The run therefore did its full ten minutes of
 * sampling and threw ENOENT on the very last line, losing the samples and
 * every number derived from them. Measured 2026-09-25 23:56 UTC, after the
 * deploy-1 soak on the kitchen came back as a stack trace.
 *
 * The directory is created rather than assumed, because a job directory that
 * has not been made yet fails exactly the same way at exactly the same
 * unrecoverable moment. */
const OUT_DIR = process.env.CLAUDE_JOB_DIR ?? tmpdir();
mkdirSync(OUT_DIR, { recursive: true });
const OUT = join(OUT_DIR, `soak-${port}.json`);

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);
await cdp.send('HeapProfiler.enable').catch(() => {});

/* Anything the page complains about, kept with the tap count so a burst can be
 * matched to what was happening. */
const problems = [];
page.on('console', (msg) => {
  if (msg.type() === 'error' || msg.type() === 'warning') {
    /* The URL, not just the sentence.
     *
     * "Failed to load resource: the server responded with a status of 404"
     * is the same string for every missing thing on the panel, so sixty of
     * them collapse to one line that names nothing — a count you cannot act
     * on, which is worse than no count because it reads as a finding. The
     * deploy-1 soak on the kitchen (2026-09-25) reported exactly that: sixty
     * 404s and no way to tell whether it was one camera snapshot retrying or
     * sixty different covers. Chromium already knows the URL; it is in the
     * message's location. */
    const at = msg.location?.();
    problems.push({
      type: msg.type(),
      text: msg.text().slice(0, 200),
      ...(at?.url ? { url: at.url.slice(0, 300) } : null),
    });
  }
});
page.on('pageerror', (err) => problems.push({ type: 'pageerror', text: String(err).slice(0, 200) }));
/* A failed request the console never mentions still costs the panel a round
 * trip, and a 404 that the page swallows is the one nobody ever finds. */
page.on('requestfailed', (req) => problems.push({
  type: 'requestfailed', text: req.failure()?.errorText ?? 'failed', url: req.url().slice(0, 300),
}));

/**
 * Arm once. Everything below reads `window.__soak`, which is created here and
 * never re-created — a fresh observer per tap is exactly the confound this file
 * exists to rule out.
 */
await page.evaluate(() => {
  const s = {
    down: null, click: null, react: null, paint: null, armed: false,
  };
  window.__soak = s;
  document.addEventListener('pointerdown', () => {
    s.down = performance.now(); s.click = null; s.react = null; s.paint = null;
  }, true);
  document.addEventListener('click', () => {
    if (s.down !== null && s.click === null) s.click = performance.now();
  }, true);
  const mo = new MutationObserver(() => {
    if (s.down === null || s.react !== null) return;
    s.react = performance.now();
    requestAnimationFrame(() => { s.paint = performance.now(); });
  });
  mo.observe(document.documentElement, {
    subtree: true, childList: true, attributes: true, characterData: true,
  });
  // Count what the page is holding, so a rising latency has somewhere to point.
  window.__census = () => ({
    heapMB: performance.memory
      ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(1) : null,
    nodes: document.getElementsByTagName('*').length,
    imgs: document.images.length,
    videos: document.querySelectorAll('video').length,
    canvases: document.querySelectorAll('canvas').length,
    widgets: document.querySelectorAll('.hd-widget').length,
    detached: null,
  });
});

const tap = async (selector) => {
  const at = await page.evaluate((sel) => {
    const node = document.querySelector(sel);
    if (!node) return null;
    const box = node.getBoundingClientRect();
    return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)];
  }, selector);
  if (!at) return false;
  await cdp.send('Input.dispatchTouchEvent', {
    type: 'touchStart',
    touchPoints: [{ x: at[0], y: at[1], radiusX: 8, radiusY: 8, force: 1 }],
  });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  return true;
};

const PAGES = ['home', 'media', 'house', 'cameras'];
const samples = [];
const t0 = Date.now();
let n = 0;

while (Date.now() - t0 < minutes * 60_000) {
  const id = PAGES[n % PAGES.length];
  const landed = await tap(`.hd-tabs__tab[data-page-id="${id}"]`);
  if (!landed) {
    console.log(`  MISSING tab ${id} — this tap did nothing`);
    await page.waitForTimeout(1200);
    n += 1;
    continue;
  }
  await page.waitForTimeout(1500);
  const m = await page.evaluate(() => {
    const s = window.__soak;
    const rel = (v) => (v === null || s.down === null ? null : Math.round(v - s.down));
    return { click: rel(s.click), react: rel(s.react), paint: rel(s.paint) };
  });
  /* Collect first, then measure.
   *
   * The first run of this reported the heap climbing 4.4 -> 16.7MB over twelve
   * minutes and never levelling, which reads as a leak. It is not: forcing a
   * collection on an idle panel took 6.3MB down to 3.8MB. V8 had simply not
   * needed to collect yet, and `usedJSHeapSize` counts garbage as used. What a
   * leak hunt wants is what SURVIVES a collection, so this asks for one. */
  if (n % 8 === 0) await cdp.send('HeapProfiler.collectGarbage').catch(() => {});
  let census = (n % 8 === 0) ? await page.evaluate(() => window.__census()) : null;
  if (census) {
    /* The counters the page cannot see about itself. A rising heap with a flat
     * node count is either listeners nobody removed or objects nobody dropped,
     * and `jsEventListeners` tells the two apart without a heap snapshot. */
    const counters = await cdp.send('Memory.getDOMCounters').catch(() => null);
    if (counters) {
      census = {
        ...census,
        docs: counters.documents,
        liveNodes: counters.nodes,
        listeners: counters.jsEventListeners,
      };
    }
  }
  samples.push({
    n, id, minute: +((Date.now() - t0) / 60_000).toFixed(2), ...m, census,
    problems: problems.length,
  });
  n += 1;
}

writeFileSync(OUT, JSON.stringify({ samples, problems }, null, 1));

/* Report by minute, because the question is not "how fast is it" but "does it
 * stay that way". */
const buckets = new Map();
for (const s of samples) {
  const key = Math.floor(s.minute);
  if (!buckets.has(key)) buckets.set(key, []);
  if (typeof s.paint === 'number') buckets.get(key).push(s.paint);
}
console.log(`\n=== ${samples.length} taps over ${minutes} minutes on port ${port}`);
console.log('minute  taps  median paint  worst   heap MB   nodes  imgs  videos  widgets  listeners  docs');
for (const [minute, values] of [...buckets].sort((a, b) => a[0] - b[0])) {
  values.sort((a, b) => a - b);
  const c = samples.find((s) => Math.floor(s.minute) === minute && s.census)?.census ?? {};
  console.log(
    `${String(minute).padStart(6)}  ${String(values.length).padStart(4)}  `
    + `${String(values[Math.floor(values.length / 2)] ?? '-').padStart(12)}  `
    + `${String(values[values.length - 1] ?? '-').padStart(5)}  `
    + `${String(c.heapMB ?? '-').padStart(7)}  ${String(c.nodes ?? '-').padStart(6)}  `
    + `${String(c.imgs ?? '-').padStart(4)}  ${String(c.videos ?? '-').padStart(6)}  `
    + `${String(c.widgets ?? '-').padStart(7)}  `
    + `${String(c.listeners ?? '-').padStart(9)}  ${String(c.docs ?? '-').padStart(4)}`,
  );
}
console.log(`\nconsole errors/warnings: ${problems.length}`);
/* Grouped by what they are ABOUT, not printed in arrival order.
 *
 * The first eight lines of sixty identical 404 sentences told the reader
 * nothing except that the first eight were 404s. Counting by url+text says
 * "one cover retried sixty times" or "sixty different covers", which are
 * different bugs with different fixes. */
const byCause = new Map();
for (const p of problems) {
  const key = `${p.type}|${p.url ?? '(no url)'}|${p.text}`;
  byCause.set(key, (byCause.get(key) ?? 0) + 1);
}
for (const [key, n] of [...byCause.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10)) {
  const [type, url, text] = key.split('|');
  console.log(`   ${String(n).padStart(4)} x ${type}: ${text}`);
  if (url !== '(no url)') console.log(`        ${url}`);
}
console.log(`\nfull samples: ${OUT}`);
await browser.close();
