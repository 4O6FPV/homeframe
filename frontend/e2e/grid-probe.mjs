/**
 * Does the board actually fill its screen, and does anything clip?
 *
 * Measured against the DOM, never a screenshot. Two rounds of this migration
 * were wasted chasing "overlaps" that turned out to be artifacts of
 * screenshotting a transform-scaled element, and one round was wasted reporting
 * "zero overflow" from a probe that only ever compared scrollHeight to
 * clientHeight and so could not see text running out the side of a card.
 *
 * Four checks, because clipping has four shapes:
 *   1. the card's own scroll box overflows
 *   2. a text node is wider than the box holding it
 *   3. a text node is taller than the box holding it
 *   4. a descendant's rect escapes its card's rect
 *
 * Plus the fill check the v2 boards are authored against: the grid's last row
 * must reach the bottom of the surface, or the board has dead space nobody
 * asked for.
 *
 *   node e2e/grid-probe.mjs 9223
 */
import { chromium } from '@playwright/test';

const port = process.argv[2];
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!page) {
  console.error('no dashboard page on that DevTools endpoint');
  process.exit(1);
}

const errors = [];
page.on('pageerror', (error) => errors.push(String(error)));

const tabs = await page.$$eval('.hd-tabs__tab', (nodes) => nodes.map((n) => n.textContent.trim()));
console.log(`tabs: ${tabs.join(' · ') || '(none)'}`);

for (const tab of tabs.length ? tabs : ['(single)']) {
  if (tabs.length) {
    await page.click(`.hd-tabs__tab:has-text("${tab}")`).catch(() => {});
    await page.waitForTimeout(1200);
  }

  const report = await page.evaluate(() => {
    const out = { clipped: [], overflowing: [], escaped: [], fill: null };
    const surface = document.querySelector('.hd-surface');
    const canvas = document.querySelector('.hd-canvas');

    if (surface && canvas) {
      const sr = surface.getBoundingClientRect();
      const widgets = [...surface.querySelectorAll(':scope > .hd-widget')]
        .filter((w) => !w.hidden && w.getBoundingClientRect().height > 0);
      const bottom = widgets.reduce((max, w) => Math.max(max, w.getBoundingClientRect().bottom), 0);
      out.fill = {
        surfaceBottom: Math.round(sr.bottom),
        boardBottom: Math.round(bottom),
        // Positive means dead space under the last row.
        slackPx: Math.round(sr.bottom - bottom),
        widgets: widgets.length,
        rows: getComputedStyle(canvas).getPropertyValue('--hd-rows').trim() || '(none)',
        gridRows: canvas.dataset.gridRows ?? '(none)',
        fit: canvas.dataset.fit,
      };
    }

    for (const card of document.querySelectorAll('.hd-tile, .hd-widget')) {
      const rect = card.getBoundingClientRect();
      if (rect.width < 2 || rect.height < 2) continue;
      const name = card.className.split(' ').slice(0, 2).join('.');

      if (card.scrollHeight > card.clientHeight + 2 || card.scrollWidth > card.clientWidth + 2) {
        out.overflowing.push({ name, text: card.textContent.trim().slice(0, 40) });
      }

      /* Overflowing a box is not the same as being cut off by it.
       *
       * `scrollHeight > clientHeight` on an `overflow: visible` element is
       * completely normal: a 26px font in a 26px line box has a glyph box
       * around 29px tall, so every large number on every panel "overflows" and
       * every one of them renders perfectly. Reporting those as clipping is how
       * a probe produces six findings on a board with none — which is exactly
       * what this one did on its first run, and what a screenshot would have
       * confirmed for the wrong reason.
       *
       * So the question is not "does the text exceed its box" but "does
       * anything between the text and the card actually cut it off". Only a
       * clipping ancestor can, and only where the text genuinely lies outside
       * that ancestor's box. */
      const clipper = (node) => {
        for (let el = node; el && el !== document.body; el = el.parentElement) {
          const cs = getComputedStyle(el);
          const clips = (v) => v === 'hidden' || v === 'clip' || v === 'auto' || v === 'scroll';
          if (clips(cs.overflowX) || clips(cs.overflowY)) return el;
          if (el === card) return null;
        }
        return null;
      };

      for (const node of card.querySelectorAll('*')) {
        if (!node.textContent.trim()) continue;
        if (node.children.length) continue;

        /* Two checks, both deliberately conservative.
         *
         * Horizontal is the reliable one and the one that matters: text wider
         * than the box holding it, not ellipsised, under something that clips.
         * That is "closed is cut off on everything" and "text escapes the
         * widgets for front door and gate" — the shape the user keeps reporting.
         *
         * Vertical is kept, because a forecast strip cut in half is real, but
         * it demands the node clip *itself* and overflow by more than a line's
         * worth of glyph box. Comparing rects against a clipping ancestor was
         * tried and produced 58 findings on a board with none: a tile's own
         * `overflow: hidden` made every tile its own clipper, and the ±1px
         * tolerance did the rest. A probe that cries wolf is worse than no
         * probe, because the next real finding gets waved through with it. */
        const cs = getComputedStyle(node);
        const clips = (v) => v === 'hidden' || v === 'clip' || v === 'auto' || v === 'scroll';
        const ellipsised = cs.textOverflow === 'ellipsis';

        if (!ellipsised && node.scrollWidth > node.clientWidth + 1 && clipper(node)) {
          out.clipped.push({
            name,
            text: node.textContent.trim().slice(0, 40),
            why: `text ${node.scrollWidth}px in ${node.clientWidth}px`,
          });
        } else if (clips(cs.overflowY) && node.scrollHeight > node.clientHeight + 4) {
          out.clipped.push({
            name,
            text: node.textContent.trim().slice(0, 40),
            why: `${node.scrollHeight}px of text in ${node.clientHeight}px`,
          });
        }

        const nr = node.getBoundingClientRect();
        if (nr.width < 1 || !node.offsetParent) continue;

        /* An escape means "this text belongs to that card and hangs off it".
         *
         * A node whose rect does not even *touch* its card is not escaping it;
         * it is somewhere else entirely — a camera's expanded-view close button
         * parked at the viewport origin, which is how this check first reported
         * 27 escapes on a Cameras tab where nothing was wrong. Requiring an
         * overlap first is what tells the two apart. */
        const touches = nr.left < rect.right && nr.right > rect.left &&
                        nr.top < rect.bottom && nr.bottom > rect.top;

        /* Content below the fold of a deliberate scroller is not an escape.
         *
         * A shelf that scrolls is *supposed* to have items past its own bottom
         * edge — that is what scrolling is. Measured against the card, every
         * one of them looks like text hanging off it, and the kitchen's music
         * library duly reported twelve escapes ("RÜFÜS DU SOL", "Daft Punk",
         * …) for a wall that was working exactly as designed and was not
         * clipping anything.
         *
         * So the question is not "is this past the card" but "is anything
         * between it and the card willing to scroll to reach it". If some
         * ancestor scrolls, the item is reachable and the layout is honest. */
        let scroller = null;
        for (let up = node.parentElement; up && up !== card; up = up.parentElement) {
          const flow = getComputedStyle(up);
          if (/(auto|scroll)/.test(`${flow.overflowY}${flow.overflowX}`)
              && (up.scrollHeight > up.clientHeight + 1 || up.scrollWidth > up.clientWidth + 1)) {
            scroller = up;
            break;
          }
        }

        if (
          touches &&
          !scroller &&
          getComputedStyle(card).overflow !== 'visible' &&
          (nr.right > rect.right + 2 || nr.bottom > rect.bottom + 2 || nr.left < rect.left - 2)
        ) {
          out.escaped.push({ name, text: node.textContent.trim().slice(0, 40) });
        }
      }
    }
    return out;
  });

  const bad = report.clipped.length + report.overflowing.length + report.escaped.length;
  console.log(`\n--- ${tab} ---`);
  if (report.fill) {
    const f = report.fill;
    console.log(
      `  grid ${f.gridRows} rows (--hd-rows ${f.rows}), fit=${f.fit}, ` +
      `${f.widgets} widgets, slack ${f.slackPx}px`,
    );
  }
  console.log(`  clipped text ${report.clipped.length} · overflowing ${report.overflowing.length} · escaped ${report.escaped.length}`);
  for (const c of report.clipped.slice(0, 6)) console.log(`    CLIP ${c.name}: "${c.text}" ${c.why}`);
  for (const c of report.overflowing.slice(0, 6)) console.log(`    OVER ${c.name}: "${c.text}"`);
  for (const c of report.escaped.slice(0, 6)) console.log(`    ESC  ${c.name}: "${c.text}"`);
  if (!bad) console.log('  clean');
}

if (errors.length) {
  console.log('\npage errors:');
  for (const e of errors) console.log('  ' + e);
} else {
  console.log('\nno page errors');
}
await browser.close();
