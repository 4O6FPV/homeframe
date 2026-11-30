/**
 * Does the rail hold together as a layout, in both themes and at both widths?
 *
 * The unit tests prove the routing and the roles; they say nothing about whether
 * anything is readable, whether the rail overlaps the content, or whether a laptop
 * in portrait loses the navigation entirely — which is the failure the rail exists
 * to fix, and would be embarrassing to reintroduce at a breakpoint.
 *
 * Uses the *built* stylesheet, so what is measured is what is served.
 */
import { chromium } from '@playwright/test';
import { readFileSync, readdirSync } from 'node:fs';

const dir = new URL('../../backend/homeframe/web/admin/admin-assets/', import.meta.url);
const cssName = readdirSync(dir).find((name) => name.startsWith('admin-') && name.endsWith('.css'));
if (!cssName) {
  console.error('no built admin stylesheet — run `npm run build` first');
  process.exit(1);
}
const css = readFileSync(new URL(cssName, dir), 'utf8');
console.log(`stylesheet ${cssName}`);

const SECTIONS = [
  ['The house', ['Dashboards', 'Panels', 'Alerts', 'People & rooms', 'Appearance']],
  ['Setup', ['Connections', 'Pictures', 'Hidden entities']],
  ['This account', ['Account']],
];

const markup = `<div class="ui-shell">
  <nav class="ui-rail" aria-label="Sections">
    <div class="ui-rail__brand">Homeframe<small>admin</small></div>
    ${SECTIONS.map(([group, items]) => `
      <div class="ui-rail__group"><h2>${group}</h2><ul>
        ${items.map((label, i) => `<li><a href="#/x"${group === 'The house' && i === 1 ? ' aria-current="page"' : ''}>
          <span>${label}</span>${label === 'Panels' ? '<b>1</b>' : ''}</a></li>`).join('')}
      </ul></div>`).join('')}
  </nav>
  <main class="ui-main">
    <header class="ui-pagehead">
      <div><h1>Panels</h1><p>The screens themselves, and what is running on them.</p></div>
      <div class="ui-pagehead__actions"><button class="hd-btn hd-btn--primary">Add a panel</button></div>
    </header>
    <div style="height:1400px">tall content, so the rail's stickiness is exercised</div>
  </main>
</div>`;

const browser = await chromium.launch();
let bad = 0;

for (const [label, width, height, theme] of [
  ['desktop light', 1600, 1000, 'light'],
  ['desktop dark', 1600, 1000, 'dark'],
  ['laptop portrait', 820, 1180, 'light'],
]) {
  const page = await browser.newPage({ viewport: { width, height }, colorScheme: theme });
  await page.setContent(`<style>${css}</style>${markup}`);
  const m = await page.evaluate(() => {
    const box = (selector) => {
      const el = document.querySelector(selector);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const links = [...document.querySelectorAll('.ui-rail a')].map((a) => {
      const r = a.getBoundingClientRect();
        // Unrounded: two adjacent boxes rounded to whole pixels can appear to
      // overlap by one, which is a checker inventing a defect out of arithmetic.
      return { text: a.textContent.trim(), w: r.width, h: r.height, x: r.x, y: r.y };
    });
    return {
      rail: box('.ui-rail'),
      main: box('.ui-main'),
      head: box('.ui-pagehead'),
      action: box('.ui-pagehead__actions button'),
      links,
      scrollsX: document.documentElement.scrollWidth > window.innerWidth + 1,
    };
  });

  // The rail and the content must not overlap, every link must be a real target,
  // and the page must never scroll sideways.
  const overlap = m.rail.x < m.main.x + m.main.w && m.main.x < m.rail.x + m.rail.w
    && m.rail.y < m.main.y + m.main.h && m.main.y < m.rail.y + m.rail.h;
  const tiny = m.links.filter((l) => l.h < 30 || l.w < 40);
  const invisible = m.links.filter((l) => !l.w || !l.h);
  const overlappingLinks = m.links.filter((a, i) =>
    m.links.slice(i + 1).some((b) =>
      a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h));

  const ok = !overlap && !tiny.length && !invisible.length && !overlappingLinks.length && !m.scrollsX;
  console.log(
    `${label.padEnd(16)} rail=${m.rail.w}x${m.rail.h} main.x=${m.main.x}` +
    ` links=${m.links.length} action=${m.action ? `${m.action.w}x${m.action.h}` : 'missing'}` +
    ` x-scroll=${m.scrollsX} ${ok ? 'ok' : '←'}`,
  );
  if (overlap) { console.log('    rail and content overlap'); bad += 1; }
  for (const l of tiny) { console.log(`    small target "${l.text}" ${l.w}x${l.h}`); bad += 1; }
  for (const l of invisible) { console.log(`    invisible "${l.text}"`); bad += 1; }
  for (const l of overlappingLinks) {
    console.log(`    overlapping link "${l.text}" at ${l.x},${l.y} ${l.w}x${l.h}`);
    bad += 1;
  }
  if (m.scrollsX) { console.log('    the page scrolls sideways'); bad += 1; }
  if (!m.action || m.action.h < 30) { console.log('    the primary action is missing or too small'); bad += 1; }

  await page.screenshot({ path: `/tmp/homeframe-shots/admin/shell-${label.replace(/\W+/g, '-')}.png` });
  await page.close();
}

await browser.close();
if (bad) {
  console.error(`\n${bad} problem(s) with the shell`);
  process.exit(1);
}
console.log('\nthe rail holds at every width, in both themes');
