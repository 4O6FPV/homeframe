/**
 * What the screen actually showed, frame by frame, while something was driven.
 *
 * Every probe in this directory measures the DOM — boxes, classes, timings —
 * and every one of them has come back clean while the panel visibly misbehaves.
 * That gap is the point of this file. `Page.startScreencast` hands over the
 * frames the RENDERER produced, which is downstream of layout, paint and the
 * GPU — everything the browser is responsible for.
 *
 * It is NOT downstream of cage, wlroots or the DRM page flip, which this file
 * originally claimed. That claim was wrong and it mattered: three journeys came
 * back with zero flashes here, and "the browser is innocent" is a different
 * conclusion from "nothing flashed". `panelcast.mjs` is the same measurement
 * taken on the panel itself, below all of that, and the two together say which
 * layer to blame.
 *
 * Flashing is detected as a large change between consecutive frames followed by
 * a change back — a spike, not a transition. A page that legitimately changes
 * (a tab, a sheet opening) moves once and stays; a flash goes and returns, which
 * is exactly what "it flashed a ton" describes and exactly what a settle does
 * not do.
 *
 * Frames are compared by their compressed size, which is a coarse but honest
 * proxy for how much of the picture changed — a JPEG of a mostly-dark camera
 * page and a JPEG of a bright sheet differ enormously, and a repaint of the
 * same picture barely differs at all. Suspicious frames are written to disk so
 * they can be looked at rather than argued about.
 *
 * That last part is not optional, because size cannot tell "came back to the
 * same picture" from "moved on to a different picture of similar density". The
 * recipes run tripped on exactly this: board -> loading skeleton -> loaded
 * grid, where the board and the grid both compress to about 20kB, so a correct
 * three-step transition was reported as a spike. A reported flash is a frame to
 * OPEN, not a number to quote.
 *
 *   node e2e/screencast.mjs <port> <scenario>
 *
 * Scenarios are the user's own words, one function each — see SCENARIOS.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from 'playwright';
import { makeScenarios } from './scenarios.mjs';

const port = process.argv[2] ?? '9223';
const wanted = process.argv[3] ?? 'all';
const OUT = process.env.OUT ?? '/tmp/screencast-frames';
mkdirSync(OUT, { recursive: true });

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/'))
  ?? context.pages()[0];
const cdp = await context.newCDPSession(page);

const SCENARIOS = makeScenarios(page, cdp);

async function record(name, drive) {
  const frames = [];
  const onFrame = ({ data, sessionId, metadata }) => {
    frames.push({ at: Date.now(), bytes: data.length, data, ts: metadata?.timestamp });
    cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
  };
  cdp.on('Page.screencastFrame', onFrame);
  await cdp.send('Page.startScreencast', {
    format: 'jpeg', quality: 60, maxWidth: 640, maxHeight: 360, everyNthFrame: 1,
  });

  const notes = [];
  const note = (line) => { notes.push({ at: Date.now(), line }); };
  const t0 = Date.now();
  await drive(note);
  await page.waitForTimeout(600);
  await cdp.send('Page.stopScreencast').catch(() => {});
  cdp.off('Page.screencastFrame', onFrame);

  /* A flash is a spike: the picture changes a lot, then changes back. A real
   * transition changes once and stays changed. */
  const sizes = frames.map((f) => f.bytes);
  const spikes = [];
  for (let i = 1; i < sizes.length - 1; i += 1) {
    const before = sizes[i - 1];
    const here = sizes[i];
    const after = sizes[i + 1];
    const jump = Math.abs(here - before) / Math.max(before, 1);
    const back = Math.abs(after - here) / Math.max(here, 1);
    const returned = Math.abs(after - before) / Math.max(before, 1);
    // Big move out, big move back, and it ends up roughly where it started.
    if (jump > 0.25 && back > 0.25 && returned < 0.12) {
      spikes.push({ index: i, ms: frames[i].at - t0, from: before, to: here });
    }
  }

  console.log(`\n=== ${name} — ${frames.length} frames over ${((Date.now() - t0) / 1000).toFixed(1)}s`);
  for (const n of notes) console.log(`    +${String(n.at - t0).padStart(5)}ms  ${n.line}`);
  if (!frames.length) {
    console.log('    NO FRAMES CAPTURED — this run measured nothing');
    return;
  }
  const gaps = frames.slice(1).map((f, i) => f.at - frames[i].at);
  gaps.sort((a, b) => a - b);
  console.log(`    frame gaps: median ${gaps[Math.floor(gaps.length / 2)]}ms,`
    + ` worst ${gaps[gaps.length - 1]}ms`);
  console.log(`    FLASHES (out and straight back): ${spikes.length}`);
  for (const s of spikes.slice(0, 10)) {
    console.log(`      +${String(s.ms).padStart(5)}ms  ${s.from} -> ${s.to} bytes`);
  }
  // Keep the evidence: the spike frames and their neighbours.
  for (const s of spikes.slice(0, 6)) {
    for (const [tag, idx] of [['before', s.index - 1], ['flash', s.index], ['after', s.index + 1]]) {
      const f = frames[idx];
      if (f) writeFileSync(`${OUT}/${name}-${s.ms}-${tag}.jpg`, Buffer.from(f.data, 'base64'));
    }
  }
}

await page.mouse.click(5, 5);           // wake; never part of a measurement
await page.waitForTimeout(1500);

for (const [name, drive] of Object.entries(SCENARIOS)) {
  if (wanted !== 'all' && wanted !== name) continue;
  await record(name, drive);
  await page.waitForTimeout(1200);
}

await browser.close();
