/**
 * What is actually repainting, per element, and what is throwing.
 *
 * The runtime half of "can we write code to determine how why or what" — the
 * static pass reads the cascade, and this watches the paint, because a flicker
 * is two answers to one question and only one of them survives the frame.
 *
 * Four signals, each naming a culprit rather than a moment:
 *
 *   RETRIGGER  transitions or animations starting over and over on one element.
 *              A transition that restarts while it is still running is the
 *              literal shape of a flicker.
 *   CHURN      a class added and removed repeatedly on one element. Two pieces
 *              of code disagreeing about state, at whatever rate they argue.
 *   RESTYLE    an element whose inline style is rewritten again and again.
 *   ERRORS     pageerrors, console errors, failed requests. Cheap, and the
 *              first thing to rule out.
 *
 * It reports what it WATCHED as well as what it found. board-fit passed for
 * weeks while examining sixteen of sixty-one boxes, and a probe that cannot
 * say what it looked at is not evidence.
 *
 *   node e2e/flash-detector.mjs <cdp-port> [seconds] [--click]
 *
 * `--click` drives the board — every tab, then a hold on the first tile — so
 * the measurement covers interaction and not only rest. Without it the page is
 * left alone, which is the right way to ask "does it flicker when untouched".
 */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const seconds = Number(process.argv.find((a) => /^\d+$/.test(a) && a !== port) ?? 15);
const drive = process.argv.includes('--click');

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const context = browser.contexts()[0];
const page = context.pages().find((p) => p.url().includes('/dashboards/')) ?? context.pages()[0];

const errors = [];
page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));
page.on('console', (message) => {
  if (message.type() === 'error') errors.push(`console: ${message.text().slice(0, 160)}`);
});
page.on('requestfailed', (request) => {
  errors.push(`request failed: ${request.url().slice(0, 110)} — ${request.failure()?.errorText}`);
});
/* A 502 is not a failed request — it completes, with a status. The console says
 * "Failed to load resource" and names nothing, so without this the finding is
 * a fact you cannot act on. */
page.on('response', async (response) => {
  if (response.status() < 400) return;
  // The body carries the reason. A status without it names a symptom and
  // leaves you guessing at the cause.
  let detail = '';
  try {
    const text = await response.text();
    detail = ` — ${text.slice(0, 200)}`;
  } catch { /* a body that cannot be read is still worth the status */ }
  errors.push(`HTTP ${response.status()}: ${response.url().slice(0, 100)}${detail}`);
});

// Wake first. The first touch on an idle panel only wakes it, and a run that
// measured a wake tap has measured nothing.
await page.mouse.click(5, 5);
await page.waitForTimeout(1500);

await page.evaluate(() => {
  const named = (node) => {
    if (!(node instanceof Element)) return null;
    const cls = String(node.className || '').split(' ').filter(Boolean)[0];
    return `${node.tagName.toLowerCase()}${cls ? `.${cls}` : ''}`;
  };
  const log = { retrigger: {}, churn: {}, restyle: {}, watched: 0, since: performance.now() };
  window.__hdFlash = log;
  const bump = (bucket, key) => { bucket[key] = (bucket[key] ?? 0) + 1; };

  for (const type of ['transitionstart', 'animationstart']) {
    document.addEventListener(type, (event) => {
      const name = named(event.target);
      if (name) bump(log.retrigger, `${name} ${event.propertyName ?? event.animationName ?? ''}`.trim());
    }, true);
  }

  /* SHIFT — boxes that move or resize after they are painted.
   *
   * "It like resizes or moves or whatever" is not a paint problem, and none of
   * the signals above can see it: an element changes size and position without
   * its class or its style attribute changing at all — content arrives, a font
   * settles, a grid track recomputes, a fit pass sheds a row. The browser
   * already measures exactly this and calls it layout shift, and the entry
   * names the sources with their previous and current rects.
   *
   * `hadRecentInput` is dropped: a card growing because you pressed it is the
   * interface working. What is left is the board rearranging itself under a
   * hand that did nothing. */
  log.shift = {};
  log.shiftScore = 0;
  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (entry.hadRecentInput) continue;
        log.shiftScore += entry.value;
        for (const source of entry.sources ?? []) {
          const name = named(source.node);
          if (!name) continue;
          const from = source.previousRect;
          const to = source.currentRect;
          const moved = Math.round(Math.hypot(to.x - from.x, to.y - from.y));
          const resized = Math.round(Math.abs(to.width - from.width)
            + Math.abs(to.height - from.height));
          const how = resized > moved ? `resized ${resized}px` : `moved ${moved}px`;
          const key = `${name} ${how}`;
          log.shift[key] = (log.shift[key] ?? 0) + 1;
        }
      }
    }).observe({ type: 'layout-shift', buffered: true });
  } catch { /* older engines have no layout-shift; the rest still measures */ }

  /* Attribute mutations across the whole board.
   *
   * `attributeOldValue` is what makes a class *change* distinguishable from a
   * class merely being written again with the same content — the second is
   * free, the first is a repaint. */
  const root = document.querySelector('.hd-root') ?? document.body;
  log.watched = root.querySelectorAll('*').length;
  new MutationObserver((records) => {
    for (const record of records) {
      const name = named(record.target);
      if (!name) continue;
      const now = record.target.getAttribute(record.attributeName) ?? '';
      if (now === record.oldValue) continue;
      if (record.attributeName === 'class') bump(log.churn, name);
      else if (record.attributeName === 'style') bump(log.restyle, name);
    }
  }).observe(root, {
    subtree: true, attributes: true, attributeOldValue: true,
    attributeFilter: ['class', 'style'],
  });
});

let drove = 0;
if (drive) {
  const tabs = await page.$$('.hd-tabs__tab');
  for (const tab of tabs) {
    await tab.click().catch(() => {});
    await page.waitForTimeout(1400);
    drove += 1;
  }
  const tile = await page.$('.hd-tile');
  if (tile) {
    const box = await tile.boundingBox();
    if (box) {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.down();
      await page.waitForTimeout(700);
      await page.mouse.up();
      await page.waitForTimeout(1200);
      await page.keyboard.press('Escape');
      drove += 1;
    }
  }
}

await page.waitForTimeout(seconds * 1000);

const found = await page.evaluate(() => {
  const log = window.__hdFlash;
  const top = (bucket) => Object.entries(bucket).sort((a, b) => b[1] - a[1]).slice(0, 8);
  return {
    elapsed: Math.round((performance.now() - log.since) / 100) / 10,
    watched: log.watched,
    retrigger: top(log.retrigger),
    churn: top(log.churn),
    restyle: top(log.restyle),
    shift: top(log.shift ?? {}),
    shiftScore: Math.round((log.shiftScore ?? 0) * 1000) / 1000,
  };
});

console.log(`port ${port} — watched ${found.watched} elements for ${found.elapsed}s`
  + `${drive ? `, driving ${drove} interactions` : ', untouched'}`);

const show = (label, rows, note) => {
  console.log(`\n${label}  [${rows.length ? rows.reduce((n, r) => n + r[1], 0) : 0}]`);
  if (!rows.length) { console.log('  none'); return; }
  for (const [name, count] of rows) console.log(`  ${String(count).padStart(4)}  ${name}`);
  if (note) console.log(`  ${note}`);
};

/* Shift first, because it is the one a person describes as "it moves". */
show(`SHIFT — boxes that moved or resized unprompted (score ${found.shiftScore})`, found.shift);
show('RETRIGGER — transitions/animations started', found.retrigger);
show('CHURN — class actually changed', found.churn);
show('RESTYLE — inline style rewritten', found.restyle);

console.log(`\nERRORS  [${errors.length}]`);
for (const line of [...new Set(errors)].slice(0, 12)) console.log(`  ${line}`);
if (!errors.length) console.log('  none');

/* A rate, because a count without a window is not a number.
 *
 * Anything repainting faster than about twice a second, unprompted, is a
 * candidate: that is fast enough to read as a flicker rather than as a state
 * change you asked for. */
const perSecond = (rows) => rows.map(([name, n]) => [name, n / found.elapsed])
  .filter(([, rate]) => rate > 2);
const hot = [...perSecond(found.retrigger), ...perSecond(found.churn),
  ...perSecond(found.restyle), ...perSecond(found.shift)];
console.log(`\n${hot.length ? 'HOT — more than twice a second:' : 'Nothing repainting faster than twice a second.'}`);
for (const [name, rate] of hot) console.log(`  ${rate.toFixed(1)}/s  ${name}`);

await browser.close();
