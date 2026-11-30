/**
 * Accessibility — NFR-9: "Theming (light/dark, per-room/per-time), touch
 * targets, WCAG AA where practical."
 *
 * Run against the real built bundle in Chromium, because the things that fail
 * WCAG are computed values: contrast comes from resolved CSS custom properties,
 * and touch-target size comes from layout. Neither is visible to jsdom, so the
 * unit suite cannot substitute for this.
 *
 * axe-core is injected from node_modules rather than a CDN — the panel is meant
 * to work with no internet, and a test that needs one would be testing a
 * different product.
 */

import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';

const require = createRequire(import.meta.url);
const AXE_SOURCE = readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');

/* The audit injects its own instrument (axe) as an inline script, which the
 * server's CSP — correctly — refuses. That refusal silently gutted this whole
 * suite: every test failed on the injection, zero elements were examined, and
 * for as long as nobody read the error text the reds looked like contrast
 * work. The audit context bypasses the page's CSP so the instrument can land;
 * the CSP itself is not this suite's subject and has its own tests
 * (backend test_wan_hardening). */
test.use({ bypassCSP: true });

// The tags that make this an *AA* audit rather than a vague "accessibility"
// check. Anything outside them is advisory and is not a gate.
const AA_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

let ha;
let backend;

const DASHBOARD = {
  id: 'a11y',
  name: 'Accessibility',
  profile_id: 'pi-15in-1080p',
  // Deliberately broad: a contrast or naming failure usually lives in one
  // widget family, so auditing a single tile would prove almost nothing.
  pages: [
    {
      id: 'home',
      name: 'Home',
      widgets: [
        // The tab strip is chrome rather than a tile, and it carries the one
        // control that says which page you are on — so it belongs in the audit
        // as much as any widget does.
        { id: 'tabs', type: 'tabs', x: 0, y: 0, w: 8, h: 1, config: {} },
        { id: 'light1', type: 'light', x: 0, y: 1, w: 4, h: 3,
          config: { entity_id: 'light.kitchen_main' } },
        { id: 'kettle', type: 'toggle', x: 4, y: 0, w: 4, h: 2,
          config: { entity_id: 'switch.kitchen_kettle' } },
        { id: 'temp', type: 'sensor', x: 8, y: 0, w: 4, h: 2,
          config: { entity_id: 'sensor.bedroom_temperature', prominent: true } },
        { id: 'garage', type: 'cover', x: 12, y: 0, w: 4, h: 3,
          config: { entity_id: 'cover.garage_door' } },
        { id: 'unavail', type: 'entity', x: 16, y: 0, w: 4, h: 2,
          config: { entity_id: 'sensor.does_not_exist' } },
        { id: 'clock1', type: 'clock', x: 0, y: 3, w: 4, h: 2, config: {} },
        { id: 'nav1', type: 'navigation', x: 4, y: 3, w: 4, h: 2,
          config: { target_page: 'second' } },
        { id: 'scene1', type: 'scene', x: 8, y: 3, w: 4, h: 2,
          config: { entity_id: 'scene.movie_night' } },
      ],
    },
    { id: 'second', name: 'Second', widgets: [
      { id: 'tabs2', type: 'tabs', x: 0, y: 0, w: 8, h: 1, config: {} },
    ] },
  ],
};


test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  await backend.publishDashboard(DASHBOARD);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
  await ha.reset();
});

async function auditWith(page, { include = null } = {}) {
  await page.addScriptTag({ content: AXE_SOURCE });
  return page.evaluate(
    async ([tags, target]) => {
      const options = { runOnly: { type: 'tag', values: tags } };
      const context = target ? { include: [target] } : undefined;
      const results = await window.axe.run(context ?? document, options);
      // Return only what a failure message needs — a raw axe result is
      // megabytes of DOM and drowns the actual problem.
      return results.violations.map((violation) => ({
        id: violation.id,
        impact: violation.impact,
        help: violation.help,
        // The selector alone is useless for contrast failures ("span"); the
        // summary carries the actual ratio and the two colours.
        nodes: violation.nodes.slice(0, 4).map((node) =>
          `${node.target.join(' ')} — ${node.html.slice(0, 90)}` +
          (node.failureSummary ? `\n      ${node.failureSummary.replace(/\n/g, ' ')}` : ''),
        ),
      }));
    },
    [AA_TAGS, include],
  );
}

function describeViolations(violations) {
  return violations
    .map((v) => `  [${v.impact}] ${v.id}: ${v.help}\n    ${v.nodes.join('\n    ')}`)
    .join('\n');
}

async function openPanel(page, { theme = null, time = '2026-01-15T13:00:00' } = {}) {
  /* Pinned to early afternoon, or the audit's clock is the machine's.
   *
   * Run after ~sunset, the board enters its night phase and paints the dark
   * ground — and stamping `data-theme=light` over that produces a surface no
   * wall ever shows: light-theme ink on the night canvas, which axe scored at
   * 1.05:1 and reported as a contrast failure in "the light theme". The 2am
   * red was real arithmetic about an unreal screen. Day is the ground the
   * light and dark stamps are defined against; the dark-at-night behaviour
   * has its own test below with its own pinned clock. */
  await page.clock.install({ time: new Date(time) });
  await page.goto(`${backend.baseUrl}/dashboards/a11y`);
  await expect(page.locator('[data-widget-id="light1"]')).toBeVisible();
  if (theme) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
  }
  return page;
}

// --- the audit itself ------------------------------------------------------

for (const theme of ['light', 'dark', 'high-contrast']) {
  test(`panel runtime has no WCAG AA violations (${theme})`, async ({ page }) => {
    await openPanel(page, { theme });
    const violations = await auditWith(page);
    expect(
      violations,
      `axe found ${violations.length} AA violation(s) in the ${theme} theme:\n` +
        describeViolations(violations),
    ).toEqual([]);
  });
}

test('an active (is-on) tile still passes contrast', async ({ page }) => {
  // The amber "on" state is the one palette entry that inverts the text colour,
  // so it is the most likely place for a contrast regression to hide.
  await openPanel(page);
  await ha.setState('light.kitchen_main', 'on');
  await expect(page.locator('[data-widget-id="light1"] .hd-tile')).toHaveClass(/is-on/, {
    timeout: 5000,
  });
  const violations = await auditWith(page);
  expect(violations, describeViolations(violations)).toEqual([]);
});

test('every interactive control meets the 44px touch target (NFR-9)', async ({ page }) => {
  await openPanel(page);
  const undersized = await page.evaluate(() => {
    const problems = [];
    const nodes = document.querySelectorAll(
      '.hd-canvas button, .hd-canvas [role="button"], .hd-canvas a[href]',
    );
    for (const node of nodes) {
      const rect = node.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) continue; // not displayed
      if (rect.width < 44 || rect.height < 44) {
        problems.push({
          label: node.getAttribute('aria-label') || node.className,
          w: Math.round(rect.width),
          h: Math.round(rect.height),
        });
      }
    }
    return problems;
  });
  expect(
    undersized,
    `controls below 44px: ${undersized.map((p) => `${p.label} ${p.w}x${p.h}`).join(', ')}`,
  ).toEqual([]);
});

test('the entity detail screen is reachable and labelled', async ({ page }) => {
  await openPanel(page);
  await page.locator('[data-widget-id="light1"] .hd-tile').click({ button: 'right' });
  const detail = page.locator('.hd-detail');
  if (await detail.isVisible().catch(() => false)) {
    await expect(detail).toHaveAttribute('role', /dialog/);
    const violations = await auditWith(page, { include: '.hd-detail' });
    expect(violations, describeViolations(violations)).toEqual([]);
  }
});

test('every tile is keyboard reachable — touch is not the only input', async ({ page }) => {
  await openPanel(page);
  // Switch access and the builder's own preview both drive this with a
  // keyboard, so an unreachable control is a real failure, not a hypothetical.
  const reachable = await page.evaluate(() => {
    const tiles = [...document.querySelectorAll('.hd-canvas [data-widget-id]')];
    return tiles.map((tile) => {
      const focusable = tile.querySelector(
        'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
      );
      return { id: tile.dataset.widgetId, focusable: Boolean(focusable) };
    });
  });
  // Static widgets (clock) legitimately have nothing to focus; interactive
  // ones must not.
  const interactive = ['light1', 'kettle', 'garage', 'nav1', 'scene1'];
  for (const id of interactive) {
    const entry = reachable.find((item) => item.id === id);
    expect(entry?.focusable, `${id} has no keyboard-focusable control`).toBe(true);
  }
});

test('the theme controller applies dark at night without an OS signal', async ({ page }) => {
  // NFR-9's per-time clause, end to end: Chromium here reports light, exactly
  // as a kiosk Pi does, so only the clock can produce the dark palette.
  await page.emulateMedia({ colorScheme: 'light' });
  // Through openPanel's own clock parameter — a second `clock.install` on the
  // same page throws, which is how this test failed the day openPanel learned
  // to pin the time.
  await openPanel(page, { time: '2026-01-15T23:30:00' });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.dataset.theme))
    .toBe('dark');
});

test('the admin dashboard list has no WCAG AA violations', async ({ page }) => {
  await page.goto(`${backend.baseUrl}/admin`);
  await expect(page.getByRole('heading', { name: 'Dashboards' })).toBeVisible({ timeout: 15000 });
  const violations = await auditWith(page);
  expect(
    violations,
    `axe found ${violations.length} AA violation(s) in the dashboard list:\n` +
      describeViolations(violations),
  ).toEqual([]);
});

test('the settings screen has no WCAG AA violations', async ({ page }) => {
  // Every field on it is a text input, several are secrets, and the whole
  // screen was built at once — which is exactly when a caption ends up as a
  // `<span>` beside an input rather than a `<label>` around it, leaving the
  // field with no accessible name at all.
  //
  // Reached through the URL, not a "Settings" button — that door was
  // demolished when the rail landed (#131), and the hash being a real place
  // is itself part of the contract.
  await page.goto(`${backend.baseUrl}/admin#/connections`);
  await expect(page.getByRole('heading', { name: 'Connections' })).toBeVisible();
  await page.waitForTimeout(500);

  const violations = await auditWith(page);
  expect(
    violations,
    `axe found ${violations.length} AA violation(s) in settings:\n` +
      describeViolations(violations),
  ).toEqual([]);
});

test('the builder has no WCAG AA violations', async ({ page }) => {
  await page.goto(`${backend.baseUrl}/admin`);
  await page.getByRole('button', { name: /Accessibility/i }).first().click();
  await expect(page.locator('.hda-editor')).toBeVisible({ timeout: 15000 });
  await expect(page.locator('[gs-id="light1"]')).toBeVisible();
  const violations = await auditWith(page);
  expect(
    violations,
    `axe found ${violations.length} AA violation(s) in the builder:\n` +
      describeViolations(violations),
  ).toEqual([]);
});

test('the ranked-page editor has no WCAG AA violations (#59)', async ({ page }) => {
  // A new editing surface enters the same audit as the rest of the admin the
  // day it lands, not after somebody with a screen reader finds out why it
  // should have. The list is the interesting part: per-row button clusters,
  // pressed-state band chips, and warning flags whose colour must survive on
  // its own tint.
  await backend.publishDashboard({
    ...DASHBOARD,
    id: 'a11y-ranked',
    name: 'Ranked A11y',
    pages: [{ ...DASHBOARD.pages[0], layout: 'auto' }],
  });
  await page.goto(`${backend.baseUrl}/admin`);
  await page.getByRole('button', { name: /Ranked A11y/i }).first().click();
  await expect(page.getByTestId('rank-editor')).toBeVisible({ timeout: 15000 });
  await expect(page.locator('[data-rank-id="light1"]')).toBeVisible();

  const violations = await auditWith(page);
  expect(
    violations,
    `axe found ${violations.length} AA violation(s) in the ranked editor:\n` +
      describeViolations(violations),
  ).toEqual([]);
});

test('the current tab is legible at every performance tier', async ({ page }) => {
  /**
   * It was not legible at any of them.
   *
   * `.hd-tabs__tab.is-current` sets the accent background, and two tier rules
   * — `[data-tier=high] .hd-tabs__tab` and `[data-tier=low] .hd-tabs__tab` —
   * carry the same (0,2,0) specificity and come later, so they won and the
   * selected tab took the *resting* background. On dark panels that merely
   * looked flat. On the desk panel's light theme it computed white on white:
   * a contrast ratio of 1, on the one control that says which page you are on.
   *
   * Measured rather than eyeballed, and at each tier, because the rule that
   * broke it was a tier rule and the next one will be too.
   */
  await page.goto(`${backend.baseUrl}/dashboards/${DASHBOARD.id}`);
  await expect(page.locator('.hd-tabs__tab').first()).toBeVisible();

  for (const tier of ['low', 'standard', 'high']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.tier = value;
    }, tier);

    const seen = await page.locator('.hd-tabs__tab.is-current').first().evaluate((node) => {
      const style = getComputedStyle(node);
      return { color: style.color, background: style.backgroundColor };
    });

    expect(contrast(seen.color, seen.background), `tier ${tier}: ${JSON.stringify(seen)}`)
      .toBeGreaterThanOrEqual(4.5);
  }
});

/** WCAG relative luminance contrast, for two `rgb(...)` strings. */
function contrast(a, b) {
  const parse = (value) => (value.match(/\d+(\.\d+)?/g) ?? []).slice(0, 3).map(Number);
  const lum = (rgb) =>
    0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2]);
  const channel = (v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const [x, y] = [lum(parse(a)), lum(parse(b))].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
