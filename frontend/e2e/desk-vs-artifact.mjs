/**
 * The live desk against the artifact itself — not against my notes about it.
 *
 * Every other probe in this directory checks the panel against a written
 * build spec, which is a *transcription* of the signed-off prototype. That is circular: if the transcription lost the visual character
 * — type scale, spacing rhythm, how a card is composed — the board passes
 * every check and still does not look like the artifact. Which is exactly what
 * the user reports while the probes report 46/46.
 *
 * So this loads docs/north-star/v2-prototype.html at the desk's own CSS size,
 * puts it on the desk device, and compares what the two actually render:
 * the tokens they resolve, and the type, spacing and shape of equivalent
 * elements. Differences here are the gap between "matches my spec" and
 * "matches the artifact".
 *
 *   node e2e/desk-vs-artifact.mjs 9225
 */
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

import { chromium } from '@playwright/test';

import { openTab, putOnDevice } from './proto-device.mjs';

/* Any panel, not only the desk.
 *
 * This started desk-only and the pairing was hard-coded, which meant the two
 * walls — the screens somebody actually stands in front of — were never once
 * compared against the artifact. The device name has to travel with the port
 * because the prototype draws a different board for each.
 *
 *   node e2e/desk-vs-artifact.mjs 9223 Kitchen
 */
const port = process.argv[2] ?? '9225';
const device = process.argv[3] ?? 'Desk';
const TAB = process.argv[4] ?? 'Office';

/* The desk's own CSS viewport: 1920x1080 at scale 2.2. The prototype is
 * measured at the same size so a difference in a font size is a real
 * difference and not a consequence of measuring two different screens. */
const VIEWPORTS = {
  Desk: { width: 873, height: 491 },
  Kitchen: { width: 1920, height: 1080 },
  Bedroom: { width: 1920, height: 1080 },
  Tablet: { width: 1280, height: 800 },
};
const DESK = VIEWPORTS[device] ?? VIEWPORTS.Desk;

/* The same value under two names.
 *
 * The runtime never adopted the artifact's token names — it has its own
 * `--hd-*` set — so the first run of this reported all 23 as "(unset)" on the
 * panel and told me nothing. That is a probe bug, but it exposes a real one:
 * §1 of the spec lists the artifact's palette as "the whole palette; nothing
 * else may introduce a colour", and there is no mechanical link between the
 * two vocabularies. Nothing stops them drifting apart. This pairing is that
 * link, checked. */
const TOKENS = [
  ['--paper', '--hd-bg'],
  ['--card', '--hd-surface'],
  ['--ink', '--hd-text'],
  ['--dim', '--hd-text-dim'],
  ['--accent', '--hd-accent'],
  ['--accent-ink', '--hd-accent-ink'],
  ['--alert', '--hd-alert'],
  ['--ok', '--hd-ok'],
  ['--line', '--hd-border'],
  ['--hue-light', '--hue-light'],
  ['--hue-cover', '--hue-cover'],
  ['--hue-presence', '--hue-presence'],
  ['--hue-camera', '--hue-camera'],
  ['--hue-climate', '--hue-climate'],
  ['--hue-media', '--hue-media'],
];
const ARTIFACT_TOKENS = TOKENS.map(([a]) => a);
const PANEL_TOKENS = TOKENS.map(([, b]) => b);

/** The properties that decide whether two cards look like the same design. */
const SHAPE = [
  'fontSize', 'fontWeight', 'letterSpacing', 'lineHeight',
  'padding', 'borderRadius', 'gap', 'color', 'backgroundColor',
];

// --- the artifact -----------------------------------------------------------
const browser = await chromium.launch();
const proto = await browser.newPage({ viewport: DESK });
await proto.goto(pathToFileURL(resolve(process.cwd(), '../docs/north-star/v2-prototype.html')).href,
  { waitUntil: 'load' });
await proto.waitForTimeout(2500);
// Put the prototype on the desk, in its day phase, dark theme off — whatever
// the controls default to is not necessarily the desk.
/* The panel's phase decides the palette, so the prototype has to be put in the
 * same one before a single colour is compared.
 *
 * Pinned to 'day' this reported fourteen of fifteen tokens as differing, every
 * one of them the light palette against the dark — at a quarter to midnight,
 * with the kitchen correctly in its evening phase. A probe that calls the
 * theme working as designed a defect is worse than no probe, because the real
 * differences are then buried under a wall of noise.
 *
 * Read from the panel first; the artifact follows it. */
const panelBoot = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const panelPhase = await (async () => {
  const page = panelBoot.contexts().flatMap((c) => c.pages())
    .find((p) => p.url().includes('/dashboards/'));
  if (!page) return 'day';
  const phase = await page.evaluate(() =>
    document.querySelector('.hd-root')?.dataset.phase
    || document.documentElement.dataset.phase
    || (document.documentElement.dataset.theme === 'dark' ? 'evening' : 'day'));
  return phase || 'day';
})();
await panelBoot.close();

const onDevice = await putOnDevice(proto, device, panelPhase);
await openTab(proto, TAB).catch(() => {});

const artifact = await proto.evaluate((tokenNames) => {
  /* Tokens off the SCREEN, not off `:root`.
   *
   * The prototype's phase palette is declared on `.screen[data-phase]`; the
   * document element carries the palette of the page *around* the device
   * mock-up, which is always light. Reading tokens from `documentElement`
   * compared the artifact's page chrome against the panel's board and reported
   * fourteen of fifteen as differing — with the phase switch correctly on
   * Evening and the screen itself correctly dark. */
  const root = getComputedStyle(document.querySelector('.screen') ?? document.documentElement);
  const tokens = {};
  for (const name of tokenNames) tokens[name] = root.getPropertyValue(name).trim();
  const shape = (element) => {
    if (!element) return null;
    const cs = getComputedStyle(element);
    const out = {};
    for (const prop of ['fontSize', 'fontWeight', 'letterSpacing', 'lineHeight',
      'padding', 'borderRadius', 'gap', 'color', 'backgroundColor']) out[prop] = cs[prop];
    const r = element.getBoundingClientRect();
    out.box = `${Math.round(r.width)}x${Math.round(r.height)}`;
    return out;
  };
  /* Like for like: the *lights* card on both sides.
   *
   * Comparing "the first tile" on each picked a plain artifact tile against
   * the panel's active group tile, and dutifully reported their backgrounds as
   * different — one wears the amber wash because it is on. That is a
   * difference between two cards, not between two designs. */
  const tile = [...document.querySelectorAll('.tile')]
    .find((t) => /lights/i.test(t.textContent)) ?? document.querySelector('.tile');
  return {
    device: document.querySelector('#devsw')?.value,
    tokens,
    tile: shape(tile),
    name: shape(tile?.querySelector('.nm')),
    value: shape(tile?.querySelector('.val')),
    icon: shape(tile?.querySelector('.ic')),
    grid: shape(document.querySelector('.grid')),
    strip: shape(document.querySelector('.strip')),
    chip: shape(document.querySelector('.chip')),
  };
}, ARTIFACT_TOKENS);

// --- the panel --------------------------------------------------------------
const panel = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const live = panel.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));
if (!live) { console.error('no dashboard page on that port'); process.exit(1); }
await live.evaluate(() => { document.querySelector('.hd-screensaver') && document.body.click(); });
await live.click(`.hd-tabs__tab:has-text("${TAB}")`).catch(() => {});
await live.waitForTimeout(1200);

const board = await live.evaluate((tokenNames) => {
  const root = getComputedStyle(document.documentElement);
  const canvas = getComputedStyle(document.querySelector('.hd-canvas'));
  const tokens = {};
  for (const name of tokenNames) {
    tokens[name] = (root.getPropertyValue(name) || canvas.getPropertyValue(name)).trim();
  }
  const shape = (element) => {
    if (!element) return null;
    const cs = getComputedStyle(element);
    const out = {};
    /* Every length divided by the scale, not just the box.
     *
     * The desk renders at 1920x1080 with --hd-scale 2.2, so its 35.2px type is
     * the artifact's 16px and its 30.8px padding is the artifact's 14. The
     * first run compared them raw and reported six "differences" that were all
     * the same multiplication. */
    const scale = Number(getComputedStyle(document.querySelector('.hd-canvas'))
      .getPropertyValue('--hd-scale')) || 1;
    const down = (value) => String(value).replace(/-?[\d.]+px/g,
      (px) => `${Math.round((parseFloat(px) / scale) * 100) / 100}px`);
    for (const prop of ['fontSize', 'letterSpacing', 'lineHeight', 'padding', 'borderRadius', 'gap']) {
      out[prop] = down(cs[prop]);
    }
    for (const prop of ['fontWeight', 'color', 'backgroundColor']) out[prop] = cs[prop];
    const r = element.getBoundingClientRect();
    out.box = `${Math.round(r.width / scale)}x${Math.round(r.height / scale)}`;
    return out;
  };
  const tile = document.querySelector('.hd-tile--group') ?? document.querySelector('.hd-tile');
  return {
    scale: getComputedStyle(document.querySelector('.hd-canvas')).getPropertyValue('--hd-scale').trim(),
    tokens,
    tile: shape(tile),
    name: shape(tile?.querySelector('.hd-tile__name')),
    value: shape(tile?.querySelector('.hd-tile__value')),
    icon: shape(tile?.querySelector('.hd-tile__icon')),
    grid: shape(document.querySelector('.hd-surface')),
    strip: shape(document.querySelector('.hd-summary__chips') ?? document.querySelector('.hd-status')),
    chip: shape(document.querySelector('.hd-summary__chip')),
  };
}, PANEL_TOKENS);

// --- report -----------------------------------------------------------------
console.log(`\nartifact device=${onDevice} phase=${panelPhase}   panel scale=${board.scale}\n`);

console.log('### tokens');
let tokenDiffs = 0;
for (const [name, panelName] of TOKENS) {
  const a = artifact.tokens[name];
  const b = board.tokens[panelName];
  const same = a && b && a.replace(/\s/g, '') === b.replace(/\s/g, '');
  if (!same) {
    tokenDiffs += 1;
    console.log(`  DIFF ${name.padEnd(16)} artifact=${a || '(unset)'}   panel=${b || '(unset)'}`);
  }
}
console.log(tokenDiffs ? `  ${tokenDiffs} of ${TOKENS.length} differ` : `  all ${TOKENS.length} match`);

console.log('\n### composition');
for (const part of ['tile', 'name', 'value', 'icon', 'grid', 'strip', 'chip']) {
  const a = artifact[part];
  const b = board[part];
  if (!a || !b) {
    console.log(`  ${part}: ${!a ? 'not found in artifact' : ''}${!b ? 'not found on panel' : ''}`);
    continue;
  }
  const diffs = ['box', ...SHAPE].filter((prop) => a[prop] !== b[prop]);
  if (!diffs.length) { console.log(`  ${part}: identical`); continue; }
  console.log(`  ${part}:`);
  for (const prop of diffs) {
    console.log(`      ${prop.padEnd(16)} artifact=${a[prop]}   panel=${b[prop]}`);
  }
}

await browser.close();
await panel.close();
