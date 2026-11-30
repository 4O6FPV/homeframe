/**
 * Frame-by-frame: what moves, when, and by how much.
 *
 * "I can't really tell what's going on … it's far too rapid to send pictures of
 * it." So this films it instead. Every animation frame it measures the box and
 * the opacity of every card, tile and chrome strip, and afterwards it prints a
 * timeline of what actually changed — element by element, frame by frame, in
 * milliseconds.
 *
 * Layout shift cannot see this and neither can a mutation observer: a transform
 * moves an element without changing its class, its style attribute, or its
 * layout position. That is the whole point — a transform is exactly what an
 * entrance animation uses, and an entrance animation replaying is exactly what
 * "it resizes or moves" looks like.
 *
 *   node e2e/motion-trace.mjs <cdp-port> [--tab] [--hold] [seconds]
 *
 * With no action it records the panel sitting still, which answers "does it do
 * this on its own". `--tab` changes page in the middle of the recording and
 * `--hold` opens a sheet, so the trace brackets the thing that provoked it.
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const seconds = Number(process.argv.find((a, i) => i > 2 && /^\d+$/.test(a)) ?? 4);
const doTab = process.argv.includes('--tab');
const doHold = process.argv.includes('--hold');

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];

await page.mouse.click(5, 5);          // wake, never measure the wake
await page.waitForTimeout(1200);

await page.evaluate((limit) => {
  const named = (node, index) => {
    const cls = String(node.className || '').split(' ').filter(Boolean)[0] || node.tagName.toLowerCase();
    const label = node.innerText?.trim().split('\n')[0]?.slice(0, 18) ?? '';
    return `${cls}#${index}${label ? ` "${label}"` : ''}`;
  };
  const rec = { frames: [], t0: performance.now(), stop: false };
  window.__hdTrace = rec;

  const sample = () => {
    if (rec.stop || performance.now() - rec.t0 > limit) return;
    const nodes = document.querySelectorAll('.hd-widget, .hd-summary, .hd-tabs, .hd-dock');
    const frame = { t: Math.round(performance.now() - rec.t0), boxes: {} };
    for (const [index, node] of nodes.entries()) {
      const r = node.getBoundingClientRect();
      const style = getComputedStyle(node);
      frame.boxes[named(node, index)] = [
        Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height),
        Math.round(parseFloat(style.opacity) * 100),
        style.transform === 'none' ? 0 : 1,
      ];
    }
    rec.frames.push(frame);
    requestAnimationFrame(sample);
  };
  requestAnimationFrame(sample);
}, seconds * 1000);

if (doTab) {
  await page.waitForTimeout(400);
  const tabs = await page.$$('.hd-tabs__tab');
  if (tabs.length > 1) await tabs[1].click().catch(() => {});
}
let held = false;
if (doHold) {
  /* Hold a tile on a page that has one.
   *
   * A previous run can leave the panel on Media, which has no tiles at all —
   * and then "nothing moved" is a fact about a hold that never happened rather
   * than about the panel. Go to a page with tiles first, and say plainly if
   * there were none. */
  const home = page.locator('.hd-tabs__tab[data-page-id="home"]');
  if (await home.count()) {
    await home.click().catch(() => {});
    await page.waitForTimeout(1600);
  }
  const tile = await page.$('.hd-tile');
  const box = tile && (await tile.boundingBox());
  if (box) {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.waitForTimeout(700);
    await page.mouse.up();
    held = true;
  }
}

await page.waitForTimeout(seconds * 1000 + 600);

const trace = await page.evaluate(() => {
  const rec = window.__hdTrace;
  rec.stop = true;
  return { frames: rec.frames };
});

/* Which elements changed, and when.
 *
 * Reported per element with the frames it was in motion, because "something
 * moved at 240ms" is a fact nobody can act on and "every card rose 8px over the
 * first 300ms" is a cause. */
const first = trace.frames[0]?.boxes ?? {};
const motion = new Map();
for (let i = 1; i < trace.frames.length; i += 1) {
  const prev = trace.frames[i - 1].boxes;
  const now = trace.frames[i].boxes;
  for (const key of Object.keys(now)) {
    const a = prev[key];
    const b = now[key];
    if (!a) continue;
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const dw = b[2] - a[2];
    const dh = b[3] - a[3];
    const dopacity = b[4] - a[4];
    if (!dx && !dy && !dw && !dh && !dopacity) continue;
    const entry = motion.get(key) ?? { frames: 0, move: 0, resize: 0, fade: 0, at: [] };
    entry.frames += 1;
    entry.move += Math.abs(dx) + Math.abs(dy);
    entry.resize += Math.abs(dw) + Math.abs(dh);
    entry.fade += Math.abs(dopacity);
    if (entry.at.length < 2) entry.at.push(trace.frames[i].t);
    entry.last = trace.frames[i].t;
    motion.set(key, entry);
  }
}

console.log(`port ${port} — ${trace.frames.length} frames over ${seconds}s`
  + `, ${Object.keys(first).length} boxes tracked`
  + `${doTab ? ', with a tab change' : ''}`
  + `${doHold ? (held ? ', with a hold' : ', BUT NO TILE TO HOLD — this run measured nothing') : ''}`);

const rows = [...motion.entries()].sort((a, b) =>
  (b[1].move + b[1].resize + b[1].fade) - (a[1].move + a[1].resize + a[1].fade));

if (!rows.length) {
  console.log('\nNothing moved, resized or faded. The panel is still.');
} else {
  console.log(`\n${rows.length} of ${Object.keys(first).length} boxes were in motion:\n`);
  console.log('  frames   move  resize  fade   window        element');
  for (const [key, m] of rows.slice(0, 18)) {
    console.log(`  ${String(m.frames).padStart(6)} ${String(m.move).padStart(6)}px`
      + ` ${String(m.resize).padStart(6)}px ${String(m.fade).padStart(5)}`
      + `   ${String(m.at[0]).padStart(4)}–${String(m.last).padStart(4)}ms   ${key}`);
  }
}
await browser.close();
