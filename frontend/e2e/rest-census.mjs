/**
 * What the board is doing under the resting face — a census, on the wall.
 *
 * MEASURED on the kitchen (2026-09-15), before any of this could be seen:
 * `document.getAnimations()` under the ambient face listed four running CSS
 * animations on weather-glyph SVG transforms — main-thread animations, so
 * ~180 BeginMainFrame/Commit a second, the renderer at 20-28% of a core and
 * the GPU at 13% for seven hours, for a picture nobody could see. Every one
 * of those frames kept the swapchain rotating, which is what let the resting
 * clock's stale minute keep coming back, and the ambient tick ran on a phase
 * of its own so the minute turned up to twenty seconds late.
 *
 * This says what is true now, by name rather than by count: the face that is
 * up, whether the board under it is hidden, every animation still running
 * outside the saver layer (an empty list is the pass), the drift's translate
 * in pixels, N seconds of compositor trace, and how many milliseconds after
 * :00.000 the resting clock actually turned.
 *
 * Touches nothing. The saver arrives from the server's screen rules after
 * `idle_seconds`, and a probe that tapped to set up would be the thing that
 * reset the timer — so this reads whatever is on the glass and says plainly
 * when that is the awake board.
 *
 *   node e2e/rest-census.mjs [cdpPort=9223] [seconds=6] [--no-boundary]
 *
 * Over the usual tunnel: ssh -i ~/.ssh/hadash_pi -N -L 9223:127.0.0.1:9222 <panel>
 */
import { chromium } from '@playwright/test';

const args = process.argv.slice(2);
const flags = new Set(args.filter((a) => a.startsWith('--')));
const positional = args.filter((a) => !a.startsWith('--'));
const port = positional[0] ?? '9223';
const seconds = Number(positional[1] ?? 6);

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'));
if (!page) {
  console.error('no dashboard page on that endpoint');
  process.exit(1);
}
page.on('pageerror', (e) => console.error('[pageerror]', e.stack ?? String(e)));

const CLOCKS = '.hd-ambient__time, .hd-screensaver__time, .hd-night__time, .hd-photoframe__time';

/* The census. Animations are listed by keyframe name and target class so
 * the reader knows WHAT still moves, not how many things do. */
const census = () => page.evaluate((clocks) => {
  const describe = (a) => {
    const target = a.effect?.target;
    const cls = target ? String(target.className?.baseVal ?? target.className ?? '') : '';
    return {
      keyframe: a.animationName ?? a.transitionProperty ?? a.constructor.name,
      target: cls.split(' ').slice(0, 2).join(' ') || target?.tagName?.toLowerCase() || '?',
      state: a.playState,
    };
  };
  const all = document.getAnimations();
  const inSaver = (a) => Boolean(a.effect?.target?.closest?.('.hd-screensaver'));
  const canvas = document.querySelector('.hd-canvas');
  const backdrop = document.querySelector('.hd-backdrop');
  const wrapNode = document.querySelector('.hd-ambient__wrap');
  const matrix = wrapNode ? new DOMMatrix(getComputedStyle(wrapNode).transform) : null;
  const clockNode = document.querySelector(clocks);
  const rect = clockNode?.getBoundingClientRect();
  return {
    saver: document.querySelector('[data-saver]')?.dataset.saver ?? null,
    hasIdle: document.documentElement.classList.contains('hd-has-idle'),
    canvasVisibility: canvas ? getComputedStyle(canvas).visibility : null,
    backdropVisibility: backdrop ? getComputedStyle(backdrop).visibility : null,
    running: all.filter((a) => a.playState === 'running' && !inSaver(a)).map(describe),
    savers: all.filter((a) => inSaver(a)).map(describe),
    wrap: matrix
      ? { e: Math.round(matrix.e * 10) / 10, f: Math.round(matrix.f * 10) / 10,
          style: wrapNode.style.transform }
      : null,
    clock: clockNode
      ? { text: clockNode.textContent,
          rect: rect && { x: Math.round(rect.x), y: Math.round(rect.y),
            w: Math.round(rect.width), h: Math.round(rect.height) } }
      : null,
    dpr: window.devicePixelRatio,
    idleLog: (window.__hdIdleLog ?? []).slice(-3),
  };
}, CLOCKS);

/* N seconds of the compositor's own account. The wall's Chromium spells the
 * events one way (ProxyMain::BeginMainFrame, Commit) and headless another
 * (BeginImplFrameToSendBeginMainFrame, MainFrame.Draw); the families are
 * matched and the raw top names printed so the reader can see which. */
async function trace(ms) {
  const cdp = await context.newCDPSession(page);
  const events = [];
  cdp.on('Tracing.dataCollected', ({ value }) => events.push(...value));
  await cdp.send('Tracing.start', {
    traceConfig: {
      includedCategories: [
        'devtools.timeline', 'disabled-by-default-devtools.timeline', 'cc', 'viz', 'benchmark',
      ],
    },
    transferMode: 'ReportEvents',
  });
  await page.waitForTimeout(ms);
  const done = new Promise((resolve) => cdp.once('Tracing.tracingComplete', resolve));
  await cdp.send('Tracing.end');
  await done;
  await cdp.detach();

  const hist = new Map();
  const bump = (key) => hist.set(key, (hist.get(key) ?? 0) + 1);
  for (const e of events) {
    if (e.ph === 'E') continue; // the begin half already counted
    if (e.name === 'Graphics.Pipeline') {
      bump(`Graphics.Pipeline:${e.args?.step ?? e.args?.data?.step ?? '?'}`);
      continue;
    }
    bump(e.name);
  }
  const count = (re) => [...hist].filter(([k]) => re.test(k)).reduce((sum, [, n]) => sum + n, 0);
  return {
    seconds: ms / 1000,
    events: events.length,
    beginMainFrame: count(/^(?:ProxyMain::BeginMainFrame|BeginImplFrameToSendBeginMainFrame|BeginMainThreadFrame)$/),
    commit: count(/^(?:Commit|ProxyMain::BeginMainFrame::commit)$/),
    draw: count(/^(?:MainFrame\.Draw|DrawFrame|Graphics\.Pipeline:Draw(?:AndSwap)?)$/),
    swap: count(/^(?:Graphics\.Pipeline:Swap(?:Buffers)?|SwapBuffers|Display::DrawAndSwap)$/),
    top: [...hist].sort((a, b) => b[1] - a[1]).slice(0, 15).map(([k, n]) => `${n} ${k}`),
  };
}

/* Poll the resting clock's text across the next :00 and say how late it was.
 * Waits up to a minute for the boundary, then thirty seconds past it. */
const boundaryWatch = () => page.evaluate((clocks) => new Promise((resolve) => {
  const node = document.querySelector(clocks);
  if (!node) return resolve(null);
  const before = node.textContent;
  const boundary = Math.ceil((Date.now() + 1) / 60_000) * 60_000;
  const timer = setInterval(() => {
    const now = Date.now();
    if (node.textContent !== before) {
      clearInterval(timer);
      resolve({ boundary: new Date(boundary).toISOString(), before, after: node.textContent,
        lagMs: now - boundary });
    } else if (now > boundary + 30_000) {
      clearInterval(timer);
      resolve({ boundary: new Date(boundary).toISOString(), before, after: null, lagMs: null,
        note: 'no change within 30s of the boundary' });
    }
  }, 50);
}), CLOCKS);

const before = await census();
console.log(JSON.stringify({ census: before }, null, 1));

if (!before.saver) {
  console.log('\nAWAKE — the dashboard is up, so nothing here is a rest measurement.');
  console.log('Nothing was touched; wait out idle_seconds and run again.');
  await browser.close();
  process.exit(0);
}

const traced = await trace(seconds * 1000);
console.log(JSON.stringify({ trace: traced }, null, 1));

let boundary = null;
if (!flags.has('--no-boundary')) {
  console.log(`\nwatching ${CLOCKS.split(',')[0]} across the next :00 (up to 90s)…`);
  boundary = await boundaryWatch();
  console.log(JSON.stringify({ boundary }, null, 1));
}
const after = await census();

/* The reading. Each line is one of the plan's rest criteria, pass or fail,
 * with the number that decided it. */
console.log('\n--- reading ---');
const verdict = (ok, text) => console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${text}`);
verdict(before.canvasVisibility === 'hidden', `canvas visibility: ${before.canvasVisibility} (under ${before.saver})`);
verdict(before.backdropVisibility !== 'visible', `backdrop visibility: ${before.backdropVisibility ?? 'no backdrop'}`);
verdict(before.running.length === 0,
  `running animations outside the saver: ${before.running.length ? JSON.stringify(before.running) : '[]'}`);
verdict(traced.beginMainFrame <= seconds,
  `main-thread frames in ${seconds}s: ${traced.beginMainFrame} (≤ ${seconds} at rest)`);
verdict(traced.commit <= seconds, `commits in ${seconds}s: ${traced.commit}`);
if (before.wrap) {
  verdict(Math.abs(before.wrap.e) <= 24 && Math.abs(before.wrap.f) <= 24,
    `ambient wrap translate: e=${before.wrap.e}px f=${before.wrap.f}px (|e|,|f| ≤ 24)`);
  const hop = Math.hypot(after.wrap.e - before.wrap.e, after.wrap.f - before.wrap.f);
  if (hop > 0) verdict(hop <= 48, `drift hop during the probe: ${hop.toFixed(1)}px (≤ 48)`);
}
if (boundary) {
  verdict(boundary.lagMs !== null && boundary.lagMs < 300,
    `minute turned ${boundary.lagMs ?? '—'}ms after ${boundary.boundary}: ${boundary.before} → ${boundary.after ?? '(no change)'}`);
}
console.log('  trace top events:');
for (const line of traced.top) console.log(`    ${line}`);
await browser.close();
