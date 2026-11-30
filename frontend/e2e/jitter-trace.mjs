/**
 * Does it settle, or does it argue? Per-frame positions, with direction.
 *
 * USER-REPORTED, after the entrance replay was fixed: "touching tabs and things
 * on kitchen still like 'jitters' it's clearly still not fully solved".
 *
 * `motion-trace.mjs` answers "what moved and by how much" by summing the
 * absolute change per frame. That is the wrong shape of number for this
 * question, and it flattered the board: a card sliding 36px smoothly into place
 * and a card twitching 4px back and forth nine times both report `36px`. The
 * first is an animation. The second is the thing being complained about, and
 * only one of them is a bug.
 *
 * So this records the actual position every frame and looks for REVERSALS — the
 * number of times an element changes direction. A settle moves one way and
 * stops: zero or one reversal. A fight oscillates, and every reversal is a frame
 * where two pieces of code gave different answers and the later one won.
 *
 * It also samples what DRIVES the geometry each frame, because on this board the
 * chrome moving means the grid was recomputed underneath it:
 *
 *   --hd-dock-h / --hd-dock-gap   the now-playing bar's reservation, measured
 *                                 from the live element and written back as a
 *                                 property the surface subtracts. Measured late,
 *                                 or measured twice with different answers, and
 *                                 every row in the grid moves. Since D1 both
 *                                 are registered lengths that TRANSITION over
 *                                 220 ms, so the band arriving is a monotonic
 *                                 ramp — one settle, zero reversals, which is
 *                                 exactly what the metric below already
 *                                 distinguishes from a fight. A reversal here
 *                                 is still two pieces of code disagreeing.
 *   --hd-chrome-rows              how many rows are pinned as chrome.
 *   --hd-row-height / --hd-gap    the fit ladder's output.
 *
 * A variable that changes value mid-recording is named with the frame it changed
 * on, so the geometry can be lined up against the movement rather than guessed
 * at.
 *
 *   node e2e/jitter-trace.mjs <cdp-port> [--tab] [--hold] [seconds]
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const seconds = Number(process.argv.find((a, i) => i > 2 && /^\d+$/.test(a)) ?? 6);
const doTab = process.argv.includes('--tab');
const doHold = process.argv.includes('--hold');

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];

await page.mouse.click(5, 5);           // wake, never measure the wake
await page.waitForTimeout(1200);

const VARS = ['--hd-dock-h', '--hd-dock-gap', '--hd-chrome-rows', '--hd-row-height', '--hd-gap'];

await page.evaluate(({ limit, vars }) => {
  /* Identity has to survive the thing being measured.
   *
   * The first version of this keyed on class + DOM index + the element's first
   * line of text, and it measured almost nothing. Every part of that key moves:
   * the clock's text changes on the minute so it read as a different element,
   * the index shifts when a page has a different number of widgets, and a
   * widget that appeared AFTER the first frame was never tracked at all because
   * the key list was taken from frame 0.
   *
   * A WeakMap keyed on the node itself is the only identity that holds: an
   * element keeps its id from the first frame it is seen in, whatever it later
   * says or where it later sits, and anything mounted mid-recording gets one the
   * moment it appears. */
  const ids = new WeakMap();
  let nextId = 0;
  const named = (node) => {
    if (!ids.has(node)) {
      const cls = String(node.className || '').split(' ').filter(Boolean)[0]
        || node.tagName.toLowerCase();
      ids.set(node, `${cls}#${nextId += 1}`);
    }
    return ids.get(node);
  };
  const rec = { frames: [], t0: performance.now(), stop: false, marks: [], born: {} };
  window.__hdJitter = rec;

  const sample = () => {
    if (rec.stop || performance.now() - rec.t0 > limit) return;
    const surface = document.querySelector('.hd-surface');
    const nodes = document.querySelectorAll('.hd-widget, .hd-summary, .hd-tabs, .hd-dock');
    const frame = { t: Math.round(performance.now() - rec.t0), y: {}, h: {}, x: {}, w: {}, vars: {} };
    for (const node of nodes) {
      const r = node.getBoundingClientRect();
      const key = named(node);
      if (rec.born[key] === undefined) rec.born[key] = frame.t;
      frame.y[key] = Math.round(r.y * 10) / 10;
      frame.h[key] = Math.round(r.height * 10) / 10;
      frame.x[key] = Math.round(r.x * 10) / 10;
      frame.w[key] = Math.round(r.width * 10) / 10;
    }
    if (surface) {
      const cs = getComputedStyle(surface);
      for (const v of vars) frame.vars[v] = cs.getPropertyValue(v).trim();
      frame.vars['surface.h'] = String(Math.round(surface.getBoundingClientRect().height));
    }
    rec.frames.push(frame);
    requestAnimationFrame(sample);
  };
  requestAnimationFrame(sample);
}, { limit: seconds * 1000, vars: VARS });

const mark = (what) => page.evaluate((w) => {
  window.__hdJitter?.marks.push({ t: Math.round(performance.now() - window.__hdJitter.t0), what: w });
}, what);

let acted = '';
if (doTab) {
  await page.waitForTimeout(500);
  /* A tab that is ALREADY current is not a page change.
   *
   * This bit me: the run before this one left the panel on tabs[1], so clicking
   * tabs[1] again changed nothing and the trace reported a perfectly still
   * board. That is the third time a probe here has been calm about an action
   * that never happened, so the tab is chosen by what is NOT current, and a run
   * that cannot find one says so instead of measuring rest and calling it
   * motion. */
  const tabs = await page.$$('.hd-tabs__tab');
  let target = null;
  for (const tab of tabs) {
    const current = await tab.evaluate((n) => n.classList.contains('is-current')
      || n.getAttribute('aria-current') === 'page' || n.getAttribute('aria-current') === 'true');
    if (!current) { target = tab; break; }
  }
  if (target) {
    const to = await target.evaluate((n) => n.textContent.trim());
    await mark(`tab click -> ${to}`);
    await target.click().catch(() => {});
    acted = `tab -> ${to}`;
  } else {
    console.log(`!! no non-current tab among ${tabs.length} — THIS RUN PROVOKED NOTHING`);
  }
}
if (doHold) {
  const home = page.locator('.hd-tabs__tab[data-page-id="home"]');
  if (await home.count()) { await home.click().catch(() => {}); await page.waitForTimeout(1500); }
  const tile = await page.$('.hd-tile');
  const box = tile && (await tile.boundingBox());
  if (box) {
    await mark('hold');
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.waitForTimeout(700);
    await page.mouse.up();
    acted = acted ? `${acted}+hold` : 'hold';
  } else {
    console.log('!! no tile to hold — this run measured nothing about holds');
  }
}

await page.waitForTimeout(seconds * 1000 + 600);

const { frames, marks, born } = await page.evaluate(() => {
  const rec = window.__hdJitter;
  rec.stop = true;
  return { frames: rec.frames, marks: rec.marks, born: rec.born };
});

/* Reversals per element.
 *
 * A change of sign in dy is a frame where the element was asked to go the other
 * way. Sub-pixel noise is ignored — sampling a fractional rect can flip the
 * rounded value by 0.1px without anything actually having moved. */
const EPS = 0.6;
// Every element seen in ANY frame. Taking frame 0's list meant a widget mounted
// by the tab change — which is most of them — was never examined.
const keys = Object.keys(born ?? {});
/* Per axis, because "it resizes or moves" is two different faults.
 *
 * A card that slides is a layout settling late; a card that changes HEIGHT is
 * the grid itself being recomputed, and they want different fixes. Summing them
 * into one number — which is what the first pass at this did — hides which one
 * is happening. */
const AXES = [['y', 'moves down'], ['x', 'moves across'], ['h', 'changes height'], ['w', 'changes width']];
const rows = [];
for (const key of keys) {
  for (const [axis, how] of AXES) {
    let dir = 0;
    let reversals = 0;
    let travel = 0;
    let net = 0;
    const at = [];
    for (let i = 1; i < frames.length; i += 1) {
      const a = frames[i - 1][axis][key];
      const b = frames[i][axis][key];
      if (a === undefined || b === undefined) continue;
      const d = b - a;
      if (Math.abs(d) < EPS) continue;
      travel += Math.abs(d);
      net += d;
      const sign = Math.sign(d);
      if (dir !== 0 && sign !== dir) { reversals += 1; if (at.length < 6) at.push(frames[i].t); }
      dir = sign;
    }
    if (travel > 0) {
      rows.push({ key: `${key} ${how}`, reversals, travel: Math.round(travel), net: Math.round(net), at });
    }
  }
}
rows.sort((a, b) => b.reversals - a.reversals || b.travel - a.travel);

/* Say what was watched, not only what was found.
 *
 * board-fit passed for weeks while examining sixteen of sixty-one boxes, and
 * the first version of THIS file reported "nothing moved" while tracking six
 * elements out of seventeen. A probe that cannot say what it looked at is not
 * evidence, so the count and the late arrivals are part of the result. */
// Against the FIRST frame's timestamp, not zero: the first rAF lands a few ms
// after the recorder starts, so everything present from the outset is "born" at
// ~16ms and comparing against 0 called every element a late arrival.
const t0 = frames[0]?.t ?? 0;
const late = keys.filter((k) => born[k] > t0);
console.log(`port ${port} — ${frames.length} frames over ${seconds}s, ${keys.length} boxes tracked`
  + ` (${late.length} mounted mid-recording)`
  + `${acted ? `, provoked: ${acted}` : ', untouched'}`);
if (!keys.length) console.log('!! NOTHING WAS TRACKED — this run is not evidence of calm');
for (const m of marks) console.log(`  mark: ${m.what} at ${m.t}ms`);

if (!rows.length) {
  console.log('\nNothing moved. The board is still.');
} else {
  console.log('\n  reversals  travel   net   when reversed        element');
  for (const r of rows.slice(0, 14)) {
    console.log(`  ${String(r.reversals).padStart(9)} ${String(r.travel).padStart(6)}px`
      + ` ${String(r.net).padStart(5)}px   ${(r.at.join(',') || '—').padEnd(18)}  ${r.key}`);
  }
  const fighting = rows.filter((r) => r.reversals >= 2);
  console.log(fighting.length
    ? `\n${fighting.length} element(s) changed direction 2+ times — that is a fight, not a settle.`
    : '\nNo element changed direction more than once: everything settled in one move.');
}

/* What the geometry was doing while that happened. */
console.log('\nGEOMETRY — a value that changes here moved every row that depends on it');
const varKeys = Object.keys(frames[0]?.vars ?? {});
for (const v of varKeys) {
  const changes = [];
  for (let i = 1; i < frames.length; i += 1) {
    if (frames[i].vars[v] !== frames[i - 1].vars[v]) {
      changes.push(`${frames[i].t}ms: ${frames[i - 1].vars[v] || '(unset)'} -> ${frames[i].vars[v] || '(unset)'}`);
    }
  }
  if (!changes.length) console.log(`  ${v.padEnd(18)} steady at ${frames[0].vars[v] || '(unset)'}`);
  else {
    console.log(`  ${v.padEnd(18)} CHANGED ${changes.length}x`);
    for (const c of changes.slice(0, 6)) console.log(`      ${c}`);
  }
}

await browser.close();
