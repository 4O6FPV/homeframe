/**
 * The phone-fit audit, re-run against the fix — task #4.
 *
 * Boots the real backend + mock HA (fixtures/server.mjs), renders the two
 * phone boards at real phone viewports (390x844 and 360x800, dpr 3, mobile,
 * touch), and measures the four findings that were verified on the live
 * audit:
 *
 *   1. the document must not overflow horizontally;
 *   2. the room rail must actually scroll (scrollLeft moves) and every page
 *      must be reachable;
 *   3. the canvas must reserve the dock's whole column while music plays;
 *   4. glance rows land near the artifact's 71px (<= ~80 rendered), and the
 *      Away board fits its screen with no more than minimal scroll.
 *
 * "Before" is rendered from the same build by removing exactly what the fix
 * added — the `data-held` attribute and the env()-based insets — which is
 * faithful because every stylesheet change is scoped under `data-held`. The
 * wall render proves the scoping: a kitchen board must carry none of it.
 *
 *   node e2e/phone-fit.mjs
 */
import { mkdirSync } from 'node:fs';

import { chromium } from '@playwright/test';

import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const OUT = process.env.PHONEFIX_OUT
  ?? '/tmp/homeframe-shots';
mkdirSync(OUT, { recursive: true });

const PROFILES = JSON.parse(readFileSync(join(here, 'fixtures', 'profiles.json'), 'utf8'));
const boards = readdirSync(join(here, 'fixtures', 'boards'))
  .filter((name) => name.endsWith('.json'))
  .map((name) => JSON.parse(readFileSync(join(here, 'fixtures', 'boards', name), 'utf8')));

const failures = [];
function check(label, ok, detail) {
  const line = `${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? ` — ${detail}` : ''}`;
  console.log(line);
  if (!ok) failures.push(line);
}

const ha = await new MockHaProcess().start();
const backend = await new BackendProcess().start(ha.wsBase);
for (const profile of PROFILES) {
  const saved = await backend.api('PUT', `/api/profiles/${profile.id}`, profile);
  if (!saved.ok) throw new Error(`profile ${profile.id}: ${await saved.text()}`);
}
for (const board of boards) await backend.publishDashboard(board);

const browser = await chromium.launch();

async function phonePage({ width, height }) {
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: 3,
    isMobile: true,
    hasTouch: true,
  });
  await context.addCookies(backend.playwrightCookies());
  const page = await context.newPage();
  page.on('pageerror', (error) => check('no page errors', false, String(error)));
  return page;
}

async function render(page, board) {
  await page.goto(`${backend.baseUrl}/dashboards/${board}`, { waitUntil: 'load' });
  await page.waitForSelector('.hd-tile', { timeout: 20000 });
  await page.waitForTimeout(2500);
}

/** Undo exactly what the fix added, so the same build renders the "before". */
async function undoFix(page, safe) {
  await page.evaluate((authored) => {
    const canvas = document.querySelector('.hd-canvas');
    delete canvas.dataset.held;
    for (const [side, value] of Object.entries(authored)) {
      canvas.style.setProperty(`--hd-safe-${side}`, `${value}px`);
      document.querySelector('.hd-root').style.removeProperty(`--hd-safe-${side}`);
    }
  }, safe);
  await page.waitForTimeout(300);
}

const IPHONE_SAFE = { top: 59, right: 0, bottom: 34, left: 0 };

const measurements = {
  overflow: () => ({
    doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }),
  rail: () => {
    const rail = document.querySelector('.hd-tabs');
    if (!rail) return null;
    const before = rail.scrollLeft;
    rail.scrollLeft = 99999;
    const moved = rail.scrollLeft;
    rail.scrollLeft = before;
    return {
      overflows: rail.scrollWidth > rail.clientWidth,
      scrollable: moved > 0,
      tabs: rail.children.length,
    };
  },
  board: () => {
    const canvas = document.querySelector('.hd-canvas');
    /* The rows of a short board stretch to fill the glass by doctrine, so a
     * rendered row's height is its share of the surplus, not what the card
     * demands. What the audit measured — and what decides whether the board
     * fits — is the intrinsic height: the height the card takes when nothing
     * is handing it spare room. Measured on a clone at natural height, inside
     * the canvas so every token and scope still applies. */
    const glance = [...document.querySelectorAll('.hd-tile--glance')].map((tile) => {
      const stage = document.createElement('div');
      stage.style.cssText =
        `position:absolute;left:-9999px;top:0;width:${tile.getBoundingClientRect().width}px;`;
      const clone = tile.cloneNode(true);
      clone.style.height = 'auto';
      stage.append(clone);
      canvas.append(stage);
      const height = Math.round(clone.getBoundingClientRect().height * 10) / 10;
      stage.remove();
      return height;
    });
    return {
      scrollBeyond: Math.max(0, canvas.scrollHeight - canvas.clientHeight),
      glance,
      safeTop: canvas.style.getPropertyValue('--hd-safe-top'),
      held: canvas.dataset.held ?? null,
      paddingBottom: getComputedStyle(canvas).paddingBottom,
    };
  },
};

const PLAYERS = [
  'media_player.living_room', 'media_player.kitchen',
  'media_player.office_sonos', 'media_player.bedroom',
];
/** The mock house wakes up with music on; the fit is measured in silence. */
async function silence() {
  for (const player of PLAYERS) {
    await ha.setState(player, 'idle', { friendly_name: player.split('.')[1] });
  }
}

// --- the Away board: glance rows and screen fit -----------------------------
for (const viewport of [{ width: 390, height: 844 }, { width: 360, height: 800 }]) {
  const tag = `${viewport.width}x${viewport.height}`;
  await silence();
  const page = await phonePage(viewport);
  await render(page, 'phone');
  await page.waitForSelector('.hd-root.has-dock', { state: 'detached', timeout: 10000 })
    .catch(() => check(`[${tag}] away: dock cleared before measuring`, false));

  const after = await page.evaluate(measurements.board);
  const overflow = await page.evaluate(measurements.overflow);
  await page.screenshot({ path: join(OUT, `phonefix-away-${tag}-after.jpg`), quality: 80 });

  check(`[${tag}] away: no horizontal document overflow`, overflow.doc <= 0, `${overflow.doc}px over`);
  check(`[${tag}] away: canvas is marked held`, after.held === 'phone', String(after.held));
  check(`[${tag}] away: insets are the device's own`,
    after.safeTop === 'env(safe-area-inset-top, 0px)', after.safeTop);
  check(`[${tag}] away: glance rows near the artifact's 71px`,
    after.glance.length > 0 && after.glance.every((h) => h <= 78),
    `heights ${after.glance.join(', ')}`);
  check(`[${tag}] away: board fits with minimal scroll`, after.scrollBeyond <= 40,
    `${after.scrollBeyond}px beyond the fold`);

  // The dock: start something playing and the canvas must make room.
  await ha.setState('media_player.living_room', 'playing', {
    friendly_name: 'Living Room',
    media_title: 'A Song',
    media_artist: 'A Band',
    volume_level: 0.4,
  });
  await page.waitForSelector('.hd-root.has-dock', { timeout: 10000 });
  await page.waitForTimeout(400);
  const docked = await page.evaluate(() => {
    const canvas = document.querySelector('.hd-canvas');
    const dock = document.querySelector('.hd-dock');
    return {
      paddingBottom: Number.parseFloat(getComputedStyle(canvas).paddingBottom),
      dockHeight: dock ? dock.getBoundingClientRect().height : 0,
    };
  });
  await page.screenshot({ path: join(OUT, `phonefix-away-${tag}-dock.jpg`), quality: 80 });
  check(`[${tag}] away: canvas reserves the dock column`,
    docked.paddingBottom >= docked.dockHeight + 10,
    `padding ${docked.paddingBottom}px for a ${docked.dockHeight}px bar`);
  await ha.setState('media_player.living_room', 'idle', { friendly_name: 'Living Room' });

  // The "before", from the same build: drop what the fix added.
  await silence();
  const beforePage = await phonePage(viewport);
  await render(beforePage, 'phone');
  await beforePage.waitForSelector('.hd-root.has-dock', { state: 'detached', timeout: 10000 })
    .catch(() => {});
  await undoFix(beforePage, IPHONE_SAFE);
  const before = await beforePage.evaluate(measurements.board);
  await beforePage.screenshot({ path: join(OUT, `phonefix-away-${tag}-before.jpg`), quality: 80 });
  check(`[${tag}] away: the fix is what changed it`,
    before.glance.every((h) => h > 80) && before.scrollBeyond > after.scrollBeyond,
    `before glance ${before.glance.join(', ')}, before scroll ${before.scrollBeyond}px`);
  await beforePage.context().close();
  await page.context().close();
}

// --- the Home board: five pages on one rail ---------------------------------
{
  const page = await phonePage({ width: 390, height: 844 });
  await render(page, 'phone-home');
  const rail = await page.evaluate(measurements.rail);
  const overflow = await page.evaluate(measurements.overflow);
  await page.screenshot({ path: join(OUT, 'phonefix-home-390x844-after.jpg'), quality: 80 });

  check('[390x844] home: no horizontal document overflow', overflow.doc <= 0, `${overflow.doc}px over`);
  check('[390x844] home: rail carries all five pages', rail?.tabs === 5, `${rail?.tabs} tabs`);
  check('[390x844] home: rail overflows its box', rail?.overflows === true);
  check('[390x844] home: rail scrolls (scrollLeft moves)', rail?.scrollable === true);

  // Every page reachable: tap the last tab (after scrolling it into view the
  // way a thumb would) and the page must change.
  const reached = await page.evaluate(async () => {
    const rail = document.querySelector('.hd-tabs');
    const last = rail.querySelector('.hd-tabs__tab:last-child');
    last.scrollIntoView({ inline: 'nearest', block: 'nearest' });
    await new Promise((r) => setTimeout(r, 300));
    const rect = last.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
    return { hittable: last.contains(hit) || hit === last, page: last.dataset.pageId };
  });
  check('[390x844] home: the last room is hittable after the rail scrolls',
    reached.hittable === true, `elementFromPoint on ${reached.page}`);

  const beforePage = await phonePage({ width: 390, height: 844 });
  await render(beforePage, 'phone-home');
  await undoFix(beforePage, IPHONE_SAFE);
  const beforeRail = await beforePage.evaluate(measurements.rail);
  await beforePage.screenshot({ path: join(OUT, 'phonefix-home-390x844-before.jpg'), quality: 80 });
  check('[390x844] home: before, the rail could not move',
    beforeRail?.scrollable === false, `scrollable ${beforeRail?.scrollable}`);
  await beforePage.context().close();
  await page.context().close();
}

// --- the wall: byte-identical, proven by absence ----------------------------
{
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  await context.addCookies(backend.playwrightCookies());
  const page = await context.newPage();
  await page.goto(`${backend.baseUrl}/dashboards/kitchen`, { waitUntil: 'load' });
  await page.waitForSelector('.hd-tile', { timeout: 20000 });
  await page.waitForTimeout(2500);

  const wall = await page.evaluate(() => {
    const canvas = document.querySelector('.hd-canvas');
    const rail = document.querySelector('.hd-tabs');
    return {
      held: canvas.dataset.held ?? null,
      safeTop: canvas.style.getPropertyValue('--hd-safe-top'),
      rootSafe: document.querySelector('.hd-root').style.getPropertyValue('--hd-safe-bottom'),
      railOverflowX: rail ? getComputedStyle(rail).overflowX : null,
    };
  });
  await page.screenshot({ path: join(OUT, 'phonefix-wall-kitchen-1920.jpg'), quality: 80 });
  check('wall: never marked held', wall.held === null, String(wall.held));
  check('wall: authored insets, verbatim pixels', wall.safeTop === '0px', wall.safeTop);
  check('wall: root carries no injected insets', wall.rootSafe === '', wall.rootSafe);
  check('wall: the rail is still a plain flex row', wall.railOverflowX === 'visible',
    String(wall.railOverflowX));
  await context.close();
}

await browser.close();
backend.stop();
ha.stop();

console.log(failures.length ? `\n${failures.length} FAILURE(S)` : '\nALL CHECKS PASSED');
process.exit(failures.length ? 1 : 0);
