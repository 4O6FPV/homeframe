/**
 * Does the status strip clip because the *house* got busier?
 *
 * board-fit measures real boards against the real Home Assistant. Its inputs
 * are therefore not fixed: the strip carries a chip per thing worth saying, so
 * an unlocked door, a second speaker starting, or a light coming on all widen
 * its contents between one run and the next. That is the only difference I can
 * find between a green run and a red one on identical code — 13/25 failing at
 * one moment tonight and 25/25 passing an hour later, with nothing rebuilt.
 *
 * Correlation is not enough to act on, so this forces the variable. It loads a
 * board, measures the strip, then injects chips one at a time and re-measures.
 * If overflow appears as chips are added, the count is the cause and the suite
 * was telling the truth on both runs.
 *
 *   node e2e/strip-pressure.mjs http://127.0.0.1:8080 kitchen
 */
import { chromium } from '@playwright/test';

const base = process.argv[2] ?? 'http://127.0.0.1:8080';
const board = process.argv[3] ?? 'kitchen';

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto(`${base}/dashboards/${board}`);
await page.waitForSelector('.hd-canvas', { timeout: 20_000 });
await page.evaluate(() => document.fonts?.ready);
await page.waitForTimeout(2000);

const measure = () =>
  page.evaluate(() => {
    const strip = document.querySelector('.hd-summary, .hd-strip, [class*="summary"]');
    if (!strip) return { error: 'no status strip on this board' };
    const chips = [...strip.querySelectorAll('[class*="chip"]')];
    // Overflow of the strip itself, and of any chip whose text no longer fits.
    const stripOver = Math.round(strip.scrollWidth - strip.clientWidth);
    const truncated = chips.filter((c) => c.scrollWidth - c.clientWidth > 1).length;
    const clock = document.querySelector('.hd-clock, [class*="clock"]');
    const clockOver = clock ? Math.round(clock.scrollHeight - clock.clientHeight) : null;
    return { chips: chips.length, stripOver, truncated, clockOver };
  });

console.log(`board: ${board}`);
const start = await measure();
if (start.error) {
  console.error(start.error);
  await browser.close();
  process.exit(2);
}
console.log(`  as-is           chips=${start.chips} stripOverflow=${start.stripOver}px truncatedChips=${start.truncated} clockOverflow=${start.clockOver}px`);

// Add chips that look exactly like the real ones, so the strip lays them out
// the way it would for a genuinely busier house.
for (const n of [1, 2, 3, 4]) {
  await page.evaluate(() => {
    const strip = document.querySelector('.hd-summary, .hd-strip, [class*="summary"]');
    const model = strip.querySelector('[class*="chip"]');
    if (!model) return;
    const clone = model.cloneNode(true);
    clone.dataset.injected = '1';
    model.parentElement.append(clone);
  });
  await page.waitForTimeout(400);
  const m = await measure();
  console.log(`  +${n} chip(s)      chips=${m.chips} stripOverflow=${m.stripOver}px truncatedChips=${m.truncated} clockOverflow=${m.clockOver}px`);
}

await browser.close();
console.log(
  '\nIf overflow/truncation rises with the chip count, board-fit\'s red run was a\n' +
  'busier house rather than a regression — and the suite needs pinned state to be\n' +
  'a regression test rather than a live canary.',
);
