/**
 * Read a panel's resting-screen timeline, and say what it means.
 *
 * USER-REPORTED: "kitchen is flapping when it's in idle to main dash, it's a
 * full on strobe… can we log and determine why automatically?"
 *
 * Yes — and it has to be automatic, because I have measured that surface twice
 * mid-flicker and found a perfectly stable DOM both times. The event is over
 * before anything can look at it. `noteIdleEvent` records enter/re-enter/exit/
 * render with timestamps as they happen; this reads them back and names the
 * shape rather than printing a list for somebody to squint at.
 *
 *   node e2e/idle-log.mjs 9223
 */
import { chromium } from '@playwright/test';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? 9223}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!page) { console.error('no dashboard page on that endpoint'); process.exit(1); }

const log = await page.evaluate(() => window.__hdIdleLog ?? null);
if (!log) {
  console.log('no timeline yet — this build predates the instrumentation, or the '
    + 'panel has not rested since it loaded.');
  await browser.close();
  process.exit(0);
}

console.log(`${log.length} events`);
for (const entry of log.slice(-24)) {
  console.log(`  ${String(entry.at).padStart(9)}ms  ${entry.event.padEnd(9)} ${entry.mode ?? ''}`
    + (entry.asked && entry.asked !== entry.mode ? `  (asked: ${entry.asked})` : '')
    // Why it left: the waking event's type, `directive` for a server off.
    // A touch and a scheduler wake used to read the same.
    + (entry.via ? `  via ${entry.via}` : ''));
}
const exitsBy = new Map();
for (const entry of log) {
  if (entry.event !== 'exit') continue;
  const via = entry.via ?? 'unrecorded';
  exitsBy.set(via, (exitsBy.get(via) ?? 0) + 1);
}
if (exitsBy.size) {
  console.log(`exits: ${[...exitsBy].map(([via, n]) => `${n} via ${via}`).join(', ')}`);
}

/* The diagnosis, rather than the data.
 *
 * A strobe is not one event, it is a *rate* — so the thing worth reporting is
 * how close together the transitions are, and whether they alternate. */
const RAPID_MS = 1500;
const transitions = log.filter((e) => e.event !== 'render');
const rapid = [];
for (let i = 1; i < transitions.length; i += 1) {
  const gap = transitions[i].at - transitions[i - 1].at;
  if (gap < RAPID_MS) {
    rapid.push(`${transitions[i - 1].event} -> ${transitions[i].event} in ${gap}ms`);
  }
}
const renders = log.filter((e) => e.event === 'render').length;

console.log('\n--- reading ---');
if (rapid.length) {
  console.log(`FLAPPING: ${rapid.length} transitions under ${RAPID_MS}ms apart`);
  for (const line of rapid.slice(-8)) console.log('   ', line);
  console.log('\n  enter->exit pairs mean something is waking the panel as fast as the');
  console.log('  policy rests it — look at wake_on and the activity path, not at CSS.');
  console.log('  enter->enter or re-enter pairs mean the directive is being resent with');
  console.log('  a changing mode — look at the screen scheduler.');
} else if (renders > transitions.length * 3) {
  console.log(`REPAINTING: ${renders} renders across ${transitions.length} transitions.`);
  console.log('  The face is rebuilding itself without being asked to enter again —');
  console.log('  a re-render loop inside the mounted face rather than a policy fight.');
} else {
  console.log('Steady. No transition pair closer than'
    + ` ${RAPID_MS}ms, and renders are proportionate to entries.`);
  console.log('  If the strobe is visible anyway it is below this layer —'
    + ' compositing, not state. See #156.');
}
await browser.close();
