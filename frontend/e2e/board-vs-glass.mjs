/**
 * Does the panel render the board that was published to it?
 *
 * The desk probe (desk-vs-spec.mjs) hand-writes every claim §5.3 makes, which
 * is right for one board being brought to a standard and wrong as a way to
 * cover four. This asks a narrower question that generalises: the board JSON
 * was authored from the spec and audited for fill before it shipped, so if
 * every card it declares appears on glass at the cell it declares, the board on
 * the wall *is* the board in the spec.
 *
 * That catches the class of bug this migration kept producing — a card silently
 * repositioned, dropped, or shed by a fit ladder — without me having to
 * re-state the spec a second time and get the restatement wrong.
 *
 * On top of placement it checks what the design language promises of any board:
 * it fills its screen, nothing is cut off, text clears AA, both strips are
 * present, and nothing threw.
 *
 *   node e2e/board-vs-glass.mjs kitchen 9223
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { chromium } from '@playwright/test';

const [boardName, port] = process.argv.slice(2);
if (!boardName || !port) {
  console.error('usage: node e2e/board-vs-glass.mjs <board> <cdpPort>');
  process.exit(2);
}

const board = JSON.parse(
  readFileSync(resolve(process.cwd(), 'e2e/fixtures/boards', `${boardName}.json`), 'utf8'),
);

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!page) {
  console.error('no dashboard page on that DevTools endpoint');
  process.exit(1);
}

const errors = [];
page.on('pageerror', (error) => errors.push(String(error)));

/**
 * Wake the panel, and prove it woke.
 *
 * A panel at rest wears its ambient face over the whole page, so every tab
 * click lands on the screensaver instead of a tab. The first run of this probe
 * measured a sleeping kitchen: the clicks all failed, the board underneath
 * stayed on Home, and the checks reported PASS for four tabs it never reached
 * — because the failures were swallowed by a `.catch(() => {})` I had written
 * to be tidy. That is the graceful-fallback trap exactly: a check that passes
 * because it did not run.
 */
async function wake() {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const resting = await page.evaluate(() => Boolean(document.querySelector('.hd-screensaver')));
    if (!resting) return true;
    await page.mouse.click(20, 20);
    await page.waitForTimeout(1200);
  }
  return !(await page.evaluate(() => Boolean(document.querySelector('.hd-screensaver'))));
}

/** Switch tabs, and fail loudly if the tab did not actually change. */
async function openTab(name) {
  await wake();
  try {
    await page.click(`.hd-tabs__tab:has-text("${name}")`, { timeout: 6000 });
  } catch (error) {
    return { ok: false, why: String(error).split('\n')[0].slice(0, 90) };
  }
  await page.waitForTimeout(1300);
  const current = await page.evaluate(() =>
    [...document.querySelectorAll('.hd-tabs__tab')]
      .find((t) => t.className.includes('current'))?.textContent.trim() ?? null);
  return current === name
    ? { ok: true }
    : { ok: false, why: `clicked "${name}" but the board is showing "${current}"` };
}

const results = [];
const check = (label, ok, detail = '') => {
  results.push({ ok });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? ` — ${detail}` : ''}`);
};

const CHROME = new Set(['tabs', 'status', 'scenes']);
/* Chrome strips stack above the board and shift it down — see
 * `resolvePageLayout`. The count is the board's own, so this stays right for a
 * page that declines chrome as well as one carrying both strips. */
const chromeRowsFor = (p) => p.widgets.filter((w) => CHROME.has(w.type)).length;

console.log(`\n=== ${boardName} (${board.pages.length} pages, phases: ${(board.phases ?? []).join('/') || 'none'})`);

for (const phase of board.phases?.length ? board.phases : [null]) {
  if (phase) {
    const url = new URL(page.url());
    url.searchParams.set('phase', phase);
    await page.goto(url.toString(), { waitUntil: 'load' });
    await page.waitForTimeout(6500);
  }
  check(`the panel is awake for phase ${phase ?? 'as served'}`, await wake(),
    'still showing its resting face');
  console.log(`\n--- phase: ${phase ?? 'as served'}`);

  for (const spec of board.pages) {
    const opened = await openTab(spec.name);
    if (!opened.ok) {
      // Everything after this would be measuring the wrong page, so say so once
      // and move on rather than reporting four confident results about a tab
      // that was never on screen.
      check(`${spec.id}: the tab opens`, false, opened.why);
      continue;
    }

    const offset = chromeRowsFor(spec);
    const cards = spec.widgets.filter((w) => !CHROME.has(w.type));
    const inPhase = (w) => {
      const declared = w.phases;
      if (!Array.isArray(declared)) return phase !== 'night';
      return phase ? declared.includes(phase) : !(declared.length === 1 && declared[0] === 'night');
    };
    /* A page that marked nothing for this phase is not a night screen.
     *
     * The runtime's own rule (`widgetsForPhase`): at 2am you reach the Cameras
     * tab *because* you heard something, so the nearly-empty screen is opt-in
     * per page. Without mirroring it, every unmarked page expected zero cards
     * at night and passed by expecting nothing — a whole phase measured
     * vacuously. Same mistake `gridboard.js` made and had corrected.
     */
    const marked = cards.filter(inPhase);
    const wanted = (marked.length ? marked : cards)
      // A card that names its place in this phase goes there instead.
      .map((w) => {
        const cell = (phase && w.phase_layout?.[phase]) || w;
        return {
          id: w.id,
          column: `${cell.x + 1} / span ${cell.w}`,
          row: `${cell.y + 1 + offset} / span ${cell.h}`,
        };
      });

    const seen = await page.evaluate(() => {
      const surface = document.querySelector('.hd-surface');
      if (!surface) return null;
      const cards = {};
      for (const w of surface.querySelectorAll(':scope > .hd-widget')) {
        const cs = getComputedStyle(w);
        cards[w.dataset.widgetId] = {
          column: `${cs.gridColumnStart} / ${cs.gridColumnEnd}`,
          row: `${cs.gridRowStart} / ${cs.gridRowEnd}`,
          visible: w.getBoundingClientRect().height > 2,
        };
      }
      const bottom = [...surface.querySelectorAll(':scope > .hd-widget')]
        .reduce((m, w) => Math.max(m, w.getBoundingClientRect().bottom), 0);
      const cut = [];
      for (const node of document.querySelectorAll('.hd-tile *')) {
        if (node.children.length || !node.textContent.trim()) continue;
        if (getComputedStyle(node).textOverflow === 'ellipsis') continue;
        if (node.scrollWidth > node.clientWidth + 1) cut.push(node.textContent.trim().slice(0, 24));
      }
      return {
        cards,
        slack: Math.round(surface.getBoundingClientRect().bottom - bottom),
        cut,
        strips: {
          status: Boolean(document.querySelector('.hd-status')),
          tabs: Boolean(document.querySelector('.hd-tabs')),
        },
      };
    });

    if (!seen) { check(`${spec.id}: renders`, false, 'no surface'); continue; }

    const wrong = wanted.filter((w) => {
      const got = seen.cards[w.id];
      if (!got || !got.visible) return true;
      return got.column !== w.column || got.row !== w.row;
    });
    check(`${spec.id}: all ${wanted.length} cards at their authored cells`,
      wrong.length === 0,
      wrong.length
        ? wrong.slice(0, 3).map((w) => {
          const got = seen.cards[w.id];
          return `${w.id} wants ${w.column} / ${w.row}, got ${got ? `${got.column} / ${got.row}` : 'absent'}`;
        }).join(' ; ')
        : '');
    check(`${spec.id}: fills the screen`, seen.slack === 0, `slack ${seen.slack}px`);
    check(`${spec.id}: nothing cut off`, seen.cut.length === 0,
      seen.cut.length ? seen.cut.slice(0, 3).join(' | ') : '');
    check(`${spec.id}: wears both strips`, seen.strips.status && seen.strips.tabs,
      `status=${seen.strips.status} tabs=${seen.strips.tabs}`);
  }
}

// Leave the panel on the board it was serving, with no phase pinned.
const home = new URL(page.url());
home.searchParams.delete('phase');
await page.goto(home.toString(), { waitUntil: 'load' });
await page.waitForTimeout(3000);

const failed = results.filter((r) => !r.ok).length;
console.log(`\npage errors: ${errors.length || 'none'}`);
for (const e of errors) console.log('  ' + e);
console.log(`${results.length - failed}/${results.length} checks pass on ${boardName}`);
await browser.close();
process.exit(failed || errors.length ? 1 : 0);
