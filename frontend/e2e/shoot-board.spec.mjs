/* Screenshots of every page of one board at its own device's size.
 * BOARD=livingroom npx playwright test e2e/shoot-board.spec.mjs
 *
 * DOCK=up,dismissed,gone shoots the same page once per dock state instead of
 * once flat, named `<board>-<page>-<state>.png`. That is what a before/after
 * of the band is looked at through: the bar up, the bar dismissed by hand,
 * and the music stopped — the three shapes the board takes, from the one
 * mount, in the order the wall takes them. The moves are the mock-HA moves
 * `visual-matrix.spec.mjs` makes (play the board's own `media_players`, then
 * idle every player the house knows), so a render and a measurement are of
 * the same board in the same state.
 */
import { readFileSync, readdirSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { panelViewport, pinAfternoon } from './fixtures/clock.mjs';
import { idle, playingLongTitle } from './fixtures/media-states.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const BOARDS = join(here, 'fixtures', 'boards');
const OUT = process.env.SHOT_DIR ?? join(here, '..', '.shots');
const PROFILES = JSON.parse(readFileSync(join(here, 'fixtures', 'profiles.json'), 'utf8'));
const boards = readdirSync(BOARDS).filter((n) => n.endsWith('.json'))
  .map((n) => JSON.parse(readFileSync(join(BOARDS, n), 'utf8')));
const target = boards.find((b) => b.id === (process.env.BOARD ?? 'livingroom'));

/* The states, always walked in the order the board actually moves through
 * them; DOCK only says which of them are worth a PNG. Asking for `gone`
 * alone still plays first, because a board that never had a bar up has never
 * given anything back. */
const DOCK_ORDER = ['up', 'dismissed', 'gone'];
const wanted = new Set(
  (process.env.DOCK ?? '').split(',').map((s) => s.trim()).filter(Boolean),
);
const unknown = [...wanted].filter((s) => !DOCK_ORDER.includes(s));
if (unknown.length) throw new Error(`DOCK: unknown state(s) ${unknown.join(', ')}`);
const states = DOCK_ORDER.filter((s) => wanted.has(s));

/* Every player the house knows, not only this board's: the mock ships the
 * living-room player PLAYING, so "nothing playing" has to stop that one too
 * or the fallback docks a bar on a board that names no speaker at all. */
const EVERY_PLAYER = [...new Set([
  ...boards.flatMap((board) => board.media_players ?? []),
  'media_player.living_room',
])];
const SCOPE = target.media_players ?? [];
const BAR_UP = /(^|\s)has-dock(\s|$)/;

let ha, backend;
test.beforeAll(async () => {
  mkdirSync(OUT, { recursive: true });
  ha = await new MockHaProcess().start(states.length ? {
    seed: EVERY_PLAYER.map((id) => {
      const [state, attributes] = idle(id);
      return { entity_id: id, state, attributes };
    }),
  } : undefined);
  backend = await new BackendProcess().start(ha.wsBase);
  for (const p of PROFILES) await backend.api('PUT', `/api/profiles/${p.id}`, p);
  for (const b of boards) await backend.publishDashboard(b);
});
test.afterAll(() => { backend?.stop(); ha?.stop(); });
test.beforeEach(async ({ context }) => context.addCookies(backend.playwrightCookies()));

const play = async () => { for (const id of SCOPE) await ha.setState(id, ...playingLongTitle(id)); };
const silence = async () => { for (const id of EVERY_PLAYER) await ha.setState(id, ...idle(id)); };

for (const [index, bp] of (target.pages ?? []).entries()) {
  test(`${target.id}/${bp.id}`, async ({ page }) => {
    await panelViewport(page, target.profile_id);
    await pinAfternoon(page);
    if (states.length) { await silence(); await play(); }
    await page.goto(`${backend.baseUrl}/dashboards/${target.id}`);
    await page.waitForSelector('.hd-canvas', { timeout: 15_000 });
    if (index > 0) await page.locator(`.hd-tabs__tab[data-page-id="${bp.id}"]`).click();
    await page.waitForTimeout(2200);
    const counts = await page.evaluate(() => ({
      widgets: document.querySelectorAll('.hd-widget').length,
      empties: [...document.querySelectorAll('.hd-widget')]
        .filter((w) => w.innerText.trim().length === 0).length,
      text: document.querySelector('.hd-canvas')?.innerText.trim().length ?? 0,
    }));
    console.log(`${target.id}/${bp.id}`, JSON.stringify(counts));
    if (!states.length) {
      await page.screenshot({ path: join(OUT, `${target.id}-${bp.id}.png`) });
      return;
    }

    const shoot = (state) => page.screenshot({ path: join(OUT, `${target.id}-${bp.id}-${state}.png`) });
    // `up`: the bar is already playing from before the mount, so this only
    // waits for the class and for the glide to have finished.
    if (SCOPE.length) {
      await expect(page.locator('.hd-root'), `${target.id}/${bp.id}: no bar to shoot`)
        .toHaveClass(BAR_UP, { timeout: 15_000 });
    }
    await page.waitForTimeout(700);
    if (wanted.has('up')) await shoot('up');

    if (wanted.has('dismissed')) {
      const dismiss = page.locator('.hd-dock__dismiss');
      if (await dismiss.count()) await dismiss.click();
      await page.waitForTimeout(700);
      await shoot('dismissed');
    }

    if (wanted.has('gone')) {
      await silence();
      // The linger is three seconds of the page's own clock, which is ours.
      await page.clock.runFor(3500);
      await page.waitForTimeout(700);
      await shoot('gone');
    }
    console.log(`${target.id}/${bp.id} shot ${states.join(',')}`);
  });
}
