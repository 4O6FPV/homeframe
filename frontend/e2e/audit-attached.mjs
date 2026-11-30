/**
 * Measure a panel through its OWN browser, over CDP.
 *
 * The sibling `audit-live.mjs` opens a fresh browser at a dashboard URL, which
 * needs that panel's device token. This one attaches to the chromium already
 * running on the panel and reads the page it is really showing — so it needs no
 * credential at all, and it measures the actual screen rather than a faithful
 * copy of it. That difference has mattered: the desk's `scale`, its tier and its
 * theme all reach the page through the profile, and a local reproduction is only
 * as good as the assumption that nothing else differs.
 *
 * Point it at an SSH tunnel to the panel's DevTools port:
 *   ssh -N -L 9223:127.0.0.1:9222 piuser@<panel>
 *   node e2e/audit-attached.mjs 9223 kitchen <outDir>
 *
 * It does not click anything by default. A panel on a wall is in use, and
 * flipping through its tabs from a script is a change somebody is looking at —
 * pass `--tabs` when that is wanted.
 *
 * `--dock` measures the now-playing bar instead, with `DOCK_MEASURE` from
 * `audit-shared.mjs` — the probe the dock spec runs against the fixture boards,
 * here run against the glass — and prints, for whatever page the panel is on:
 * the bar's left and right inset against the canvas gutter (`--hd-gap` as the
 * canvas carries it and as the root carries it, which is what the bar reads);
 * the band itself (`--hd-dock-h` and its gutter on the canvas, the held
 * reservation on the root, and whether this panel's Chromium can ANIMATE the
 * registered property at all — one without `CSS.registerProperty` snaps the
 * board and says nothing about it); the strip's playing chip, which is a
 * dismissed bar's only way back (D1); every dock control's box against
 * `--hd-touch-min`, the volume included; and the title and progress-line
 * widths. A pill found on the glass is printed as a regression line: it
 * means the panel is serving a bundle from before the band landed. Read-only: no click, no tab change, no screenshot.
 * Flags may sit anywhere on the line:
 *   node e2e/audit-attached.mjs --dock 9223
 */

import { chromium } from '@playwright/test';
import { mkdirSync } from 'node:fs';

import { DOCK_MEASURE, MEASURE, defectsFrom } from './audit-shared.mjs';

const args = process.argv.slice(2);
const flags = args.filter((arg) => arg.startsWith('--'));
const [portArg, label = 'panel', outArg] = args.filter((arg) => !arg.startsWith('--'));
const port = Number(portArg);
if (!port) {
  console.error('usage: node e2e/audit-attached.mjs <cdpPort> [label] [outDir] [--tabs] [--dock]');
  process.exit(2);
}
const out = outArg || '/tmp/homeframe-audit';
const walkTabs = flags.includes('--tabs');
const measureDock = flags.includes('--dock');
if (!measureDock) mkdirSync(out, { recursive: true });

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const contexts = browser.contexts();
const pages = contexts.flatMap((c) => c.pages());
const page = pages.find((p) => p.url().includes('/dashboards/')) ?? pages[0];
if (!page) {
  console.error('no page found on that DevTools endpoint');
  process.exit(1);
}

// The panel's real viewport, whatever it is. Never set it: resizing somebody's
// wall panel to measure it would change the very thing being measured.
const viewport = await page.evaluate(() => ({
  width: window.innerWidth,
  height: window.innerHeight,
  dpr: window.devicePixelRatio,
}));

/**
 * The dock as the glass shows it, reduced to the numbers deploy 2 is judged
 * on. Every comparison prints both sides, so a reader sees the miss and not
 * only that there was one.
 */
function dockReport(m) {
  const canvas = m.canvas;
  // The bar is `left/right: var(--hd-gap)` off the root; the canvas pads by
  // its own gap plus the safe inset. Equal on a wall, where the insets are 0.
  const barInset = m.dockBox && canvas?.box ? {
    left: m.dockBox.l - canvas.box.l,
    right: canvas.box.r - m.dockBox.r,
    gutter: {
      canvasGap: m.gapVar,
      rootGap: m.rootGap,
      paddingLeft: canvas.paddingLeft,
      paddingRight: canvas.paddingRight,
    },
  } : null;
  const controls = [];
  const check = (name, box, visible) => {
    controls.push({
      name,
      visible,
      w: box.w,
      h: box.h,
      short: visible && (box.w + 0.5 < m.touchMin || box.h + 0.5 < m.touchMin),
    });
  };
  for (const name of ['prev', 'play', 'next', 'vol', 'dismiss']) {
    const part = m.inner?.[name];
    if (part) check(name, part.box, part.visible);
  }
  for (const chip of m.inner?.roomChips ?? []) check(`room:${chip.text}`, chip.box, chip.visible);
  /* The band, which is the whole of the reservation now: what the canvas
   * holds, what the root holds for the held devices and the toasts, and
   * whether it can move at all. */
  const band = {
    animates: m.bandAnimates,
    canvasDockH: m.dockH,
    canvasGap: m.dockGap,
    rootReserve: m.rootDockReserve,
    held: m.hasDockReserve,
  };
  /* There is no pill any more (D1). One on the glass means the panel is
   * running an old bundle — worth its own line, because every other number
   * here would still look plausible. */
  const stalePill = m.handle
    ? `pill on the glass: stale bundle (${Math.round(m.handle.box.w)}x${Math.round(m.handle.box.h)} at ${Math.round(m.handle.box.t)}, over ${m.handleOverlaps.length} tiles)`
    : null;
  return {
    touchMin: m.touchMin,
    scale: m.scale,
    barUp: m.dockVisible,
    barBox: m.dockBox,
    barInset,
    overTiles: m.overlapsDock,
    band,
    chip: m.chip,
    ...(stalePill ? { stalePill } : {}),
    controls,
    short: controls.filter((c) => c.short).map((c) => `${c.name}:${c.w}x${c.h}`),
    title: m.inner?.title ? { w: m.inner.title.box.w, text: m.inner.title.text } : null,
    line: m.inner?.bar ? { w: m.inner.bar.box.w, visible: m.inner.bar.visible } : null,
    lowestWidgetBottom: m.lowestWidgetBottom,
  };
}

const report = [];

async function record(name) {
  const m = await page.evaluate(MEASURE);
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-') || 'tab';
  await page.screenshot({ path: `${out}/${label}-${slug}.png` });
  report.push({
    tab: name,
    ...defectsFrom(m, viewport.width, viewport.height),
    shot: `${out}/${label}-${slug}.png`,
  });
}

if (measureDock) {
  const m = await page.evaluate(DOCK_MEASURE);
  console.log(JSON.stringify({
    label, url: page.url().split('?')[0], viewport, dock: dockReport(m),
  }, null, 2));
} else if (walkTabs) {
  const tabs = (await page.evaluate(MEASURE)).tabs.map((t) => t.text);
  const started = tabs.findIndex((_, i) => i === 0);
  for (let i = 0; i < Math.max(tabs.length, 1); i += 1) {
    if (tabs.length) {
      await page.evaluate((idx) => {
        document.querySelectorAll('.hd-tabs__tab')[idx]?.click();
      }, i);
      // Settle, don't sleep. A fixed 1.5s measured mid-mount twice tonight: the
      // bedroom read as 5 cards (its night set) while actually showing 10, and
      // the Recipes iframe read as 0 cards while mounted at full size — both
      // "defects" that were this harness racing the renderer. Stable-for-two-
      // reads is the honest signal that the page has finished arriving.
      await page.waitForTimeout(400);
      let previous = -1;
      for (let settle = 0; settle < 12; settle += 1) {
        const count = await page.evaluate(
          () => document.querySelectorAll('[data-widget-id]').length,
        );
        if (count === previous && count > 0) break;
        previous = count;
        await page.waitForTimeout(500);
      }
    }
    await record(tabs[i] || 'single');
  }
  // Put the panel back where it was found. Leaving somebody's kitchen wall on
  // the Cameras tab because a script walked past is rude.
  if (tabs.length && started >= 0) {
    await page.evaluate(() => document.querySelectorAll('.hd-tabs__tab')[0]?.click());
  }
} else {
  await record((await page.evaluate(MEASURE)).tabs.find((t) => t.current)?.text ?? 'current');
}

if (!measureDock) {
  console.log(JSON.stringify({ label, url: page.url().split('?')[0], viewport, report }, null, 2));
}
// Detach without closing: this is the panel's own browser, and closing it would
// take the screen down.
await browser.close();
