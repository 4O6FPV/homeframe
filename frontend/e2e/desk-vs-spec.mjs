/**
 * The desk, item by item, against the v2 build spec's desk section (§5.3).
 *
 * Written because I kept guessing. Four times in one afternoon I set out to
 * build something on this board that turned out to already exist — the TV
 * remote, the indoor temperature, the idle screen, the shopping add — and once
 * I reported a whole board clean while its status strip was missing entirely.
 * Neither "it looks wrong" nor "I read the code" has been a reliable way to
 * know what is actually on this screen.
 *
 * So this asks the panel. Every line is a claim the spec makes about the desk,
 * checked against the DOM, with the answer printed either way. A PASS here is
 * worth something; a FAIL names the thing to go and fix.
 *
 *   node e2e/desk-vs-spec.mjs 9225
 */
import { chromium } from '@playwright/test';

const port = process.argv[2] ?? '9225';
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!page) {
  console.error('no dashboard page on that DevTools endpoint');
  process.exit(1);
}

const errors = [];
page.on('pageerror', (error) => errors.push(String(error)));

const results = [];
const check = (label, ok, detail = '') => {
  results.push({ label, ok, detail });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? ` — ${detail}` : ''}`);
};

/**
 * Wake the panel, and prove it woke.
 *
 * A panel at rest wears its ambient face over the whole page, so every click
 * lands on the screensaver instead of a tab. This probe ran without this step
 * for a day and produced five FAILs against a music window that was fine — the
 * Media tab click died against the screensaver, the `.catch(() => {})` below
 * ate the failure, and every music check measured the Office tab.
 */
const wake = async () => {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const resting = await page.evaluate(() => Boolean(document.querySelector('.hd-screensaver')));
    if (!resting) return;
    await page.mouse.click(20, 20);
    await page.waitForTimeout(1200);
  }
  if (await page.evaluate(() => Boolean(document.querySelector('.hd-screensaver')))) {
    throw new Error('the panel would not wake — every measurement below would be of the screensaver');
  }
};

/* Fail loudly, not quietly: a tab this probe cannot reach is a broken probe
 * run, not a broken board, and the two must not read the same. */
const tab = async (name) => {
  await wake();
  /* The desk is a Pi 3B: the click itself can take seconds to settle. The
   * proof of arrival is the assertion below, not the click's own plumbing. */
  await page.click(`.hd-tabs__tab:has-text("${name}")`, { timeout: 20000 });
  await page.waitForTimeout(1400);
  const current = await page.evaluate(() =>
    [...document.querySelectorAll('.hd-tabs__tab')]
      .find((t) => t.className.includes('current'))?.textContent.trim() ?? null);
  if (current !== name) {
    throw new Error(`clicked "${name}" but the board is showing "${current}"`);
  }
};

// --- the tabs the spec names ------------------------------------------------
const tabs = await page.$$eval('.hd-tabs__tab', (n) => n.map((x) => x.textContent.trim()));
console.log('\n### tabs');
check('four tabs: Office, Media, House, Cameras',
  ['Office', 'Media', 'House', 'Cameras'].every((t) => tabs.includes(t)),
  tabs.join(' · '));

// --- Office -----------------------------------------------------------------
console.log('\n### Office (12x3)');
await tab('Office');
const office = await page.evaluate(() => {
  const cards = [...document.querySelectorAll('.hd-surface > .hd-widget')]
    .map((w) => ({
      area: getComputedStyle(w).gridArea,
      cls: (w.querySelector('.hd-tile')?.className ?? w.firstElementChild?.className ?? '')
        .split(' ').slice(0, 2).join('.'),
      name: w.querySelector('.hd-tile__name')?.textContent.trim() ?? '',
      value: w.querySelector('.hd-tile__value')?.textContent.trim() ?? '',
    }));
  const canvas = document.querySelector('.hd-canvas');
  const surface = document.querySelector('.hd-surface');
  const bottom = [...surface.querySelectorAll(':scope > .hd-widget')]
    .reduce((m, w) => Math.max(m, w.getBoundingClientRect().bottom), 0);
  return {
    cards,
    rows: canvas.style.getPropertyValue('--hd-rows'),
    columns: canvas.style.getPropertyValue('--hd-columns'),
    slack: Math.round(surface.getBoundingClientRect().bottom - bottom),
    tvApps: [...document.querySelectorAll('.hd-media__apps .hd-btn')].map((b) => b.textContent.trim()),
    tvPower: Boolean(document.querySelector('.hd-media__turnon')),
    insideRoom: document.querySelector('.hd-weather__block.is-inside .hd-weather__k')
      ?.textContent.trim() ?? null,
    insideTemp: document.querySelector('.hd-weather__block.is-inside .hd-weather__big')
      ?.textContent.trim() ?? null,
    forecastDays: document.querySelectorAll('.hd-weather__period').length,
  };
});
const named = (n) => office.cards.find((c) => c.name === n);
check('12 columns by 3 rows', office.columns === '12' && office.rows === '3',
  `${office.columns}x${office.rows}`);
check('fills the screen', office.slack === 0, `slack ${office.slack}px`);
check('Office Lights, 5 wide by 3', Boolean(named('Office Lights')?.area.includes('span 3 / span 5')),
  named('Office Lights')?.area ?? 'missing');
check('  …and reads "N of 4 on · N%"', /^\d of \d on( · \d+%)?$/.test(named('Office Lights')?.value ?? ''),
  named('Office Lights')?.value ?? '');
/* By class, not by name: the tile's face says "Home" (the prototype's label —
 * §10.11 is about that very word) while the room lives in the inside block. */
const weather = office.cards.find((c) => c.cls.includes('hd-tile--weather'));
check('Office weather, 4 wide by 3', Boolean(weather?.area.includes('span 3 / span 4')),
  weather?.area ?? 'missing');
/* The label is the rung: "Office" proves the board named its own room's
 * thermometer (B6), where a bare number could be any default. */
check('  …shows the room thermometer',
  office.insideRoom === 'Office' && /\d/.test(office.insideTemp ?? ''),
  office.insideRoom ? `${office.insideRoom} ${office.insideTemp}` : 'absent');
check('  …shows a forecast', office.forecastDays >= 3, `${office.forecastDays} periods`);
check('Office TV, 3 wide by 2', Boolean(named('Office TV')?.area.includes('span 2 / span 3')),
  named('Office TV')?.area ?? 'missing');
check('  …is a remote: power + app chips', office.tvPower && office.tvApps.length >= 2,
  `power=${office.tvPower} apps=${office.tvApps.join(',') || 'none'}`);
check('Doors row, 3 wide by 1', Boolean(named('Doors')?.area.includes('span 1 / span 3')),
  named('Doors')?.area ?? 'missing');

// --- Media ------------------------------------------------------------------
console.log('\n### Media (the shared music surface)');
await tab('Media');
const media = await page.evaluate(() => ({
  face: Boolean(document.querySelector('.hd-musicface')),
  search: Boolean(document.querySelector('.hd-search__field')),
  rooms: [...document.querySelectorAll('.hd-roomchip')].map((c) => c.textContent.trim()),
  shelves: [...document.querySelectorAll('.hd-musicface__section .hd-musicface__label')]
    .map((n) => n.textContent.trim()),
  walls: document.querySelectorAll('.hd-results__list--wall').length,
  items: document.querySelectorAll('.hd-result').length,
}));
check('is the music window, not a bespoke desk player', media.face);
check('has a search field', media.search);
check('scoped to the office speakers', media.rooms.length > 0, media.rooms.join(' · '));
check('opens with the library loaded', media.items > 0,
  `${media.items} items across ${media.shelves.join(', ') || 'no shelves'}`);
check('playlists and albums are walls of art', media.walls >= 1, `${media.walls} walls`);

// --- House ------------------------------------------------------------------
console.log('\n### House (12x3)');
await tab('House');
const house = await page.evaluate(() => {
  const cards = [...document.querySelectorAll('.hd-surface > .hd-widget')].map((w) => ({
    area: getComputedStyle(w).gridArea,
    name: w.querySelector('.hd-tile__name')?.textContent.trim() ?? '',
    value: w.querySelector('.hd-tile__value')?.textContent.trim() ?? '',
  }));
  const surface = document.querySelector('.hd-surface');
  const bottom = [...surface.querySelectorAll(':scope > .hd-widget')]
    .reduce((m, w) => Math.max(m, w.getBoundingClientRect().bottom), 0);
  return {
    cards,
    slack: Math.round(surface.getBoundingClientRect().bottom - bottom),
    types: [...document.querySelectorAll('.hd-surface .hd-tile')].map((t) => t.className),
    rosters: [...document.querySelectorAll('.hd-glance__s')].map((n) => n.textContent.trim()),
  };
});
const hnamed = (n) => house.cards.find((c) => c.name === n);
check('fills the screen', house.slack === 0, `slack ${house.slack}px`);
check('thermostat, 5 wide by 2', Boolean(hnamed('Main Floor')?.area.includes('span 2 / span 5')),
  hnamed('Main Floor')?.area ?? 'missing');
check('"Next up" calendar, 7 wide by 2', Boolean(hnamed('Next up')?.area.includes('span 2 / span 7')),
  hnamed('Next up')?.area ?? 'missing');
check('Locks row, 5 wide', Boolean(hnamed('Locks')?.area.includes('span 1 / span 5')),
  hnamed('Locks')?.area ?? 'missing');
check('Doors row, 7 wide', Boolean(hnamed('Doors')?.area.includes('span 1 / span 7')),
  hnamed('Doors')?.area ?? 'missing');
check('no history on this tab', !house.types.some((c) => /logbook|graph/.test(c)));
check('rows speak their domain, not On/Off',
  house.rosters.length > 0 && !house.rosters.some((r) => r === 'On' || r === 'Off'),
  house.rosters.join(', ') || 'no rows');

// --- Cameras ----------------------------------------------------------------
console.log('\n### Cameras');
await tab('Cameras');
const cams = await page.evaluate(() => {
  const surface = document.querySelector('.hd-surface');
  const bottom = [...surface.querySelectorAll(':scope > .hd-widget')]
    .reduce((m, w) => Math.max(m, w.getBoundingClientRect().bottom), 0);
  return {
    count: document.querySelectorAll('.hd-tile--camera').length,
    slack: Math.round(surface.getBoundingClientRect().bottom - bottom),
  };
});
check('six cameras', cams.count === 6, `${cams.count}`);
check('fills the screen', cams.slack === 0, `slack ${cams.slack}px`);

// --- chrome, on every tab ---------------------------------------------------
console.log('\n### chrome');
await tab('Office');
const chrome = await page.evaluate(() => ({
  clock: document.querySelector('.hd-status__clock, .hd-summary__clock')?.textContent.trim() ?? null,
  chips: [...document.querySelectorAll('.hd-summary__chip')].map((c) => ({
    text: c.textContent.trim(),
    report: c.dataset.report === 'true',
    chevron: Boolean(c.querySelector('.hd-summary__chip-go')),
  })),
  tabs: document.querySelectorAll('.hd-tabs__tab').length,
}));
check('the strip carries a clock', Boolean(chrome.clock), chrome.clock ?? 'MISSING');
check('every chip either reports or promises a destination',
  chrome.chips.every((c) => c.report !== c.chevron || c.text.includes('more')),
  chrome.chips.map((c) => `${c.text}[${c.report ? 'report' : 'go'}]`).join(' · ') || 'none');

// --- depth: what a long press actually opens --------------------------------
//
// The half a layout probe cannot see. "Face states, hold controls" is the whole
// grammar (§2), and a card whose hold opens nothing looks identical to one
// whose hold opens the right thing until you press it.
console.log('\n### depth (hold each card)');
const holdSheet = async (selector, label) => {
  await page.keyboard.press('Escape').catch(() => {});
  await page.waitForTimeout(400);
  const box = await page.locator(selector).first().boundingBox().catch(() => null);
  if (!box) { check(`hold ${label}`, false, 'card not found'); return null; }
  /* Press the header, not the middle of the card.
   *
   * A tall group tile grows its roster into the same column, and a roster row
   * is its own control — holding one opens *that light*, which is correct and
   * is what the first version of this measured. It then reported the group
   * screen as having no scenes, because it was looking at a light. The card's
   * own gesture lives everywhere the roster does not, and the header is the
   * part guaranteed to be the card. */
  await page.mouse.move(box.x + box.width / 2, box.y + 28);
  await page.mouse.down();
  await page.waitForTimeout(700);
  await page.mouse.up();
  await page.waitForTimeout(1100);
  const sheet = await page.evaluate(() => {
    const s = document.querySelector('.hd-detail');
    if (!s) return null;
    /* Centring is measured *inside the body*, not against the whole screen.
     *
     * The first cut of this compared the body's box to the screen's and
     * reported every sheet as off-centre by 140px — which is the header, doing
     * exactly its job. The body is `flex: 1` and fills what is left below it
     * by design. What §4 actually promises is that the *content* sits in the
     * middle of that space rather than pinned to its top edge, which is the
     * thing the user reported ("shoved up into the corner"). */
    const body = s.querySelector('.hd-detail__body');
    const content = s.querySelector('.hd-sheetbody') ?? s.querySelector('.hd-detail__split')
      ?? body?.firstElementChild;
    const br = body?.getBoundingClientRect();
    const cr = content?.getBoundingClientRect();
    return {
      title: s.querySelector('.hd-detail__title h2')?.textContent.trim() ?? '',
      above: br && cr ? Math.round(cr.top - br.top) : null,
      below: br && cr ? Math.round(br.bottom - cr.bottom) : null,
      controls: s.querySelectorAll('button, input, [role="slider"]').length,
    };
  });
  return sheet;
};

await tab('Office');
for (const [selector, label, wants] of [
  ['.hd-tile--group', 'Office Lights', 'members + scenes'],
  ['.hd-tile--weather', 'weather', 'forecast'],
]) {
  const sheet = await holdSheet(selector, label);
  check(`hold ${label} opens a screen`, Boolean(sheet), sheet ? sheet.title : 'nothing opened');
  if (sheet) {
    check(`  …${label} has controls (${wants})`, sheet.controls > 1, `${sheet.controls} controls`);
    // The §4 rule: overlays centre rather than pinning to a corner.
    const centred = sheet.above !== null && Math.abs(sheet.above - sheet.below) <= 24;
    check(`  …${label} centres in the screen`, centred, `${sheet.above}px above, ${sheet.below}px below`);
  }
  if (label === 'Office Lights') {
    /* §5.3 lists the desk's scenes as Focus, Concentrate, Dimmed and Off, and
     * #122 put them *inside* this screen rather than on the board — a 7in
     * panel's rows are too dear for buttons pressed a few times a day. So the
     * board is right to have no scene capsules, and this is where that
     * decision has to pay off: if they are not here they are nowhere. */
    const scenes = await page.evaluate(() =>
      [...document.querySelectorAll('.hd-detail .hd-members--scenes button, .hd-detail .hd-scene')]
        .map((n) => n.textContent.trim()).filter(Boolean));
    // Case-insensitively: Home Assistant names these "Office focus", not
    // "Office Focus", and an assertion that cared reported four present scenes
    // as none — which sent me reading the renderer for a bug that was in the
    // capital F.
    const wantScenes = ['focus', 'concentrate', 'dimmed', 'off'];
    const got = scenes.map((t) => t.toLowerCase());
    check('  …and carries the room\'s scenes (they are on no board)',
      wantScenes.every((s) => got.some((t) => t.includes(s))),
      scenes.join(' · ') || 'none found');
  }
}
await page.keyboard.press('Escape').catch(() => {});
await page.waitForTimeout(500);

// --- every phase this board declares ----------------------------------------
//
// The desk is authored day/evening and its theme is `auto`, so the phase *is*
// the palette: checking both phases is checking both looks. A board that reads
// perfectly at 2pm and puts grey text on grey at 8pm has been half-checked,
// and until now every measurement in this session was taken at whatever time
// of day I happened to run it.
console.log('\n### phases (the desk is authored day/evening)');
const home = new URL(page.url());
/* A phase in the entry URL is residue from a probe that died mid-sweep — a
 * real panel follows the clock. Restoring it faithfully would leave the desk
 * pinned to that phase for good, which is exactly what happened once. */
home.searchParams.delete('phase');
for (const phase of ['day', 'evening']) {
  const url = new URL(home);
  url.searchParams.set('phase', phase);
  await page.goto(url.toString(), { waitUntil: 'load' });
  await page.waitForTimeout(6000);

  const seen = await page.evaluate(() => {
    /* Parsing is the whole difficulty here, and getting it wrong reported the
     * desk as 1:1 in both palettes — text the exact colour of its background,
     * on a board that reads perfectly well.
     *
     * Two traps. Chromium serialises `color-mix()` results as
     * `color(srgb 0.36 0.25 0.07)` with components in 0–1, not the 0–255 of
     * `rgb()`; dividing those by 255 collapses everything to near-black and
     * every ratio to 1. And these tiles wash their ground with the domain hue
     * at 14% alpha, so the painted background is a composite, not the topmost
     * declaration. */
    const parse = (value) => {
      if (!value) return null;
      const nums = value.match(/-?\d*\.?\d+(e-?\d+)?/gi)?.map(Number) ?? [];
      if (nums.length < 3) return null;
      const scale = /^color\(/i.test(value) ? 255 : 1;
      const alpha = /^(rgba|color)\(/i.test(value) && nums.length > 3 ? nums[3] : 1;
      return { r: nums[0] * scale, g: nums[1] * scale, b: nums[2] * scale, a: alpha };
    };
    const over = (top, bottom) => ({
      r: top.r * top.a + bottom.r * (1 - top.a),
      g: top.g * top.a + bottom.g * (1 - top.a),
      b: top.b * top.a + bottom.b * (1 - top.a),
      a: 1,
    });
    const lum = ({ r, g, b }) => {
      const f = (v) => {
        const s = Math.min(255, Math.max(0, v)) / 255;
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    // Every painted layer from the node upward, composited bottom-up — so a
    // 14% amber wash over a white card is measured as what the eye sees.
    const ground = (node) => {
      const layers = [];
      for (let el = node; el; el = el.parentElement) {
        const parsed = parse(getComputedStyle(el).backgroundColor);
        if (parsed && parsed.a > 0) {
          layers.push(parsed);
          if (parsed.a >= 1) break;
        }
      }
      if (!layers.length) return { r: 255, g: 255, b: 255, a: 1 };
      return layers.reduceRight((bottom, top) => over(top, bottom));
    };

    let worst = { ratio: 99, text: '' };
    for (const node of document.querySelectorAll('.hd-tile__name, .hd-tile__value')) {
      const text = node.textContent.trim();
      if (!text) continue;
      const fg = parse(getComputedStyle(node).color);
      if (!fg) continue;
      const bg = ground(node);
      // Text can be translucent too; composite it over what it sits on.
      const a = lum(fg.a < 1 ? over(fg, bg) : fg);
      const b = lum(bg);
      const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      if (ratio < worst.ratio) worst = { ratio: Math.round(ratio * 10) / 10, text };
    }

    const surface = document.querySelector('.hd-surface');
    const bottom = [...surface.querySelectorAll(':scope > .hd-widget')]
      .reduce((m, w) => Math.max(m, w.getBoundingClientRect().bottom), 0);
    let clipped = 0;
    for (const node of document.querySelectorAll('.hd-tile *')) {
      if (node.children.length || !node.textContent.trim()) continue;
      const cs = getComputedStyle(node);
      if (cs.textOverflow === 'ellipsis') continue;
      if (node.scrollWidth > node.clientWidth + 1) clipped += 1;
    }
    return {
      phase: document.documentElement.dataset.phase,
      palette: document.documentElement.dataset.theme,
      slack: Math.round(surface.getBoundingClientRect().bottom - bottom),
      clipped,
      worst,
    };
  });

  check(`${phase}: fills the screen`, seen.slack === 0, `slack ${seen.slack}px`);
  check(`${phase}: nothing clipped`, seen.clipped === 0, `${seen.clipped} clipped`);
  // …and on the other three tabs, not just whichever one the reload landed on.
  //
  // §10 names the desk's House tab specifically — "the closed is cut off on
  // everything and doesnt fit" — and a sweep that only ever measured Office
  // would report that tab clean without having looked at it.
  for (const other of ['Media', 'House', 'Cameras']) {
    await tab(other);
    const tabSeen = await page.evaluate(() => {
      const surface = document.querySelector('.hd-surface');
      const bottom = [...surface.querySelectorAll(':scope > .hd-widget')]
        .reduce((m, w) => Math.max(m, w.getBoundingClientRect().bottom), 0);
      const cut = [];
      for (const node of document.querySelectorAll('.hd-tile *')) {
        if (node.children.length || !node.textContent.trim()) continue;
        if (getComputedStyle(node).textOverflow === 'ellipsis') continue;
        if (node.scrollWidth > node.clientWidth + 1) cut.push(node.textContent.trim().slice(0, 24));
      }
      return {
        slack: Math.round(surface.getBoundingClientRect().bottom - bottom),
        cut,
      };
    });
    check(`${phase}/${other}: fills and nothing cut off`,
      tabSeen.slack === 0 && tabSeen.cut.length === 0,
      `slack ${tabSeen.slack}px, ${tabSeen.cut.length} cut${tabSeen.cut.length ? `: ${tabSeen.cut.slice(0, 3).join(' | ')}` : ''}`);
  }
  await tab('Office');
  // 4.5:1 is WCAG AA for body text, which is the bar the design language sets.
  check(`${phase}: text clears AA on the worst tile`, seen.worst.ratio >= 4.5,
    `${seen.worst.ratio}:1 on "${seen.worst.text}" (palette ${seen.palette})`);
}
// Leave the panel where it was found.
await page.goto(home.toString(), { waitUntil: 'load' });
await page.waitForTimeout(4000);

console.log(`\n### page errors: ${errors.length || 'none'}`);
for (const e of errors) console.log('  ' + e);

const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} spec items pass` +
  (failed.length ? `\nstill to fix:\n${failed.map((f) => `  - ${f.label} (${f.detail})`).join('\n')}` : ''));
await browser.close();
