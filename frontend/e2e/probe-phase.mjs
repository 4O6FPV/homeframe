/**
 * What phase is a panel actually in, and what is on its screen because of it?
 *
 * The night screen is the one surface that cannot be checked by looking, because
 * by the time it applies the room is dark and asleep. So this reads it the same
 * way `audit-attached.mjs` reads a layout: through the panel's own chromium over
 * CDP, with no credential and no change to what it is showing.
 *
 * It reports the rung as well as the outcome — which phase resolved, what the
 * night window was, and whether the filter or its whole-page fallback decided the
 * card list. A screen that is nearly empty for the right reason and one that is
 * nearly empty because the phase never resolved look identical in a screenshot.
 *
 *   ssh -N -L 9223:127.0.0.1:9222 piuser@192.0.2.98
 *   node e2e/probe-phase.mjs 9223
 */

import { chromium } from '@playwright/test';

const port = Number(process.argv[2]);
if (!port) {
  console.error('usage: node e2e/probe-phase.mjs <cdpPort>');
  process.exit(2);
}

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const pages = browser.contexts().flatMap((c) => c.pages());
const page = pages.find((p) => p.url().includes('/dashboards/')) ?? pages[0];
if (!page) {
  console.error('no page on that DevTools endpoint');
  process.exit(1);
}

const state = await page.evaluate(() => {
  const root = document.documentElement;
  const grid = document.querySelector('.hd-grid') ?? document.querySelector('#hd-root');
  const cards = [...(grid?.querySelectorAll('[data-widget-id]') ?? [])].map((el) => ({
    id: el.dataset.widgetId,
    type: el.dataset.widgetType,
    // A card can be mounted and painted nowhere; the box is what somebody sees.
    box: (({ x, y, width, height }) => ({ x, y, width, height }))(
      el.getBoundingClientRect(),
    ),
  }));
  const ink = getComputedStyle(root);
  return {
    url: location.pathname,
    phase: root.dataset.phase ?? null,
    night: root.dataset.night ?? null,
    theme: root.dataset.theme ?? null,
    accent: ink.getPropertyValue('--hd-accent').trim(),
    bg: ink.getPropertyValue('--hd-bg').trim(),
    clock: document.querySelector('.hd-clock__time')?.textContent?.trim() ?? null,
    cards,
    hidden: cards.filter((c) => c.box.width === 0 || c.box.height === 0).map((c) => c.id),
  };
});

const now = new Date();
console.log(`local time      ${now.toTimeString().slice(0, 8)}`);
console.log(`page            ${state.url}`);
console.log(`data-phase      ${state.phase ?? '(unset — the phase never resolved)'}`);
console.log(`data-night      ${state.night ?? '(unset)'}`);
console.log(`data-theme      ${state.theme ?? '(unset)'}`);
console.log(`accent / bg      ${state.accent} / ${state.bg}`);
console.log(`clock reads     ${state.clock ?? '(no clock widget)'}`);
console.log(`cards mounted   ${state.cards.length}`);
for (const card of state.cards) {
  const { width, height, x, y } = card.box;
  console.log(
    `  ${String(card.id).padEnd(18)} ${String(card.type).padEnd(14)}` +
      ` ${Math.round(width)}x${Math.round(height)} at ${Math.round(x)},${Math.round(y)}`,
  );
}
if (state.hidden.length) console.log(`zero-sized      ${state.hidden.join(', ')}`);

await browser.close();
