/**
 * How the panels table reads, at every state, against the built stylesheet.
 *
 * The states themselves are unit-tested. What cannot be tested in jsdom is whether
 * a row of them is scannable: whether the pills line up, whether the numbers are
 * right-aligned and tabular, whether the id is set as code, and whether a wide table
 * scrolls inside its own container rather than pushing the page sideways.
 */
import { chromium } from '@playwright/test';
import { readFileSync, readdirSync } from 'node:fs';

const dir = new URL('../../backend/homeframe/web/admin/admin-assets/', import.meta.url);
const cssName = readdirSync(dir).find((n) => n.startsWith('admin-') && n.endsWith('.css'));
const css = readFileSync(new URL(cssName, dir), 'utf8');

const ROWS = [
  ['Kitchen', 'kitchen', 'ok', 'Online', 61, 240, '4s', '0.1.0'],
  ['Bedroom', 'bedroom', 'ok', 'Asleep', 60, 232, '6s', '0.1.0'],
  ['Desk', 'desk', 'danger', 'No screen', 58, 118, '9s', '0.1.0'],
  ['Hallway', 'hallway', 'warn', 'No dashboard', null, null, '12s', '0.1.0'],
  ['Garage', 'garage', 'danger', 'Silent 6m', null, null, '6m', '0.1.0'],
  ['Spare', 'spare', 'warn', 'Not set up', null, null, 'never', null],
];

const markup = `<div class="ui-shell"><nav class="ui-rail"></nav><main class="ui-main">
  <header class="ui-pagehead"><div><h1>Panels</h1><p>Six registered.</p></div>
    <div class="ui-pagehead__actions"><button class="hd-btn hd-btn--primary">Add a panel</button></div>
  </header>
  <section class="hd-settings__card"><div class="hd-settings__scroller">
  <table class="hd-settings__table"><thead><tr>
    <th>Panel</th><th>State</th><th>Dashboard</th>
    <th class="ui-num">fps</th><th class="ui-num">Memory</th><th class="ui-num">Seen</th><th>Agent</th><th></th>
  </tr></thead><tbody>
  ${ROWS.map(([name, id, level, label, fps, mem, seen, agent]) => `<tr>
    <td>${name}<span class="ui-id"> ${id}</span></td>
    <td><span class="ui-pill ui-pill--${level}" title="detail">${label}</span></td>
    <td><select class="hd-select"><option>Kitchen</option></select></td>
    <td class="ui-num">${fps ?? '—'}</td>
    <td class="ui-num">${mem ? `${mem} MB` : '—'}</td>
    <td class="ui-num">${seen}</td>
    <td class="ui-id">${agent ?? '—'}</td>
    <td><button class="hd-btn hd-btn--tiny">New token</button></td>
  </tr>`).join('')}
  </tbody></table></div></section>
</main></div>`;

const browser = await chromium.launch();
let bad = 0;

for (const [label, width, theme] of [['light', 1600, 'light'], ['dark', 1600, 'dark'], ['narrow', 900, 'light']]) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, colorScheme: theme });
  await page.setContent(`<style>${css}</style>${markup}`);
  const m = await page.evaluate(() => {
    const cell = (selector) => [...document.querySelectorAll(selector)].map((el) => {
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return {
        text: el.textContent.trim(), right: r.right, w: r.width, h: r.height,
        align: s.textAlign, numeric: s.fontVariantNumeric, family: s.fontFamily.split(',')[0],
      };
    });
    return {
      pills: cell('.ui-pill'),
      nums: cell('td.ui-num'),
      ids: cell('.ui-id'),
      pageScrollsX: document.documentElement.scrollWidth > window.innerWidth + 1,
      tableScrolls: (() => {
        const box = document.querySelector('.hd-settings__scroller');
        return box ? box.scrollWidth > box.clientWidth : null;
      })(),
    };
  });

  // Every pill must be visible; the numeric columns must be right-aligned and
  // tabular; the ids must be mono. A column of digits that is not tabular shimmers
  // as it updates, which is the whole reason to say so.
  const blankPills = m.pills.filter((p) => !p.w || !p.h || !p.text);
  const ragged = m.nums.filter((n) => n.align !== 'right');
  const proportional = m.nums.filter((n) => !n.numeric.includes('tabular-nums'));
  const notMono = m.ids.filter((i) => !/mono|Mono|SF Mono|Menlo|Consolas/.test(i.family));
  // Right edges of one numeric column should agree, which is what makes it scannable.
  const seenColumn = m.nums.filter((_, i) => i % 3 === 2).map((n) => Math.round(n.right));
  const alignedColumn = new Set(seenColumn).size === 1;

  const ok = !blankPills.length && !ragged.length && !proportional.length
    && !notMono.length && alignedColumn && !m.pageScrollsX;
  console.log(
    `${label.padEnd(7)} pills=${m.pills.length} nums=${m.nums.length}` +
    ` column-aligned=${alignedColumn} page-x-scroll=${m.pageScrollsX}` +
    ` table-scrolls=${m.tableScrolls} ${ok ? 'ok' : '←'}`,
  );
  for (const p of blankPills) console.log(`    blank pill "${p.text}"`);
  for (const n of ragged) console.log(`    not right-aligned "${n.text}" (${n.align})`);
  for (const n of proportional) console.log(`    not tabular "${n.text}" (${n.numeric})`);
  for (const i of notMono) console.log(`    id not mono "${i.text}" (${i.family})`);
  if (!alignedColumn) console.log(`    ragged column right edges: ${seenColumn.join(', ')}`);
  if (m.pageScrollsX) console.log('    the page scrolls sideways');
  if (!ok) bad += 1;

  await page.screenshot({ path: `/tmp/homeframe-shots/admin/panels-${label}.png`, fullPage: true });
  await page.close();
}

await browser.close();
if (bad) { console.error(`\n${bad} view(s) with problems`); process.exit(1); }
console.log('\nthe panels table is scannable in both themes and at both widths');
