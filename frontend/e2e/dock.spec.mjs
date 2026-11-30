/**
 * The now-playing dock over every real board, at its own device's size.
 *
 * The dock census (2026-09-15) found the bar colliding with what it sits over
 * in six distinct ways, and every one of them had a passing unit test: the
 * reservation was read off the bar's class rather than owned, so a phone
 * reserved the band twice and a wall gave it back before the bar had left; a
 * long title collapsed the desk's progress line to a 6px dot; the phone's
 * title ran under the transport; the status strip measured its chips inside
 * the flex squeeze and clipped its own fold; the collapsed pill was a 16px
 * target floating over the kitchen's blinds; and the desk's thermostat drew
 * its caption across its own ring while the dock shortened the card.
 *
 * So this measures rather than reasons. Each board plays a long track on its
 * own scoped speakers and every page is measured with the bar up, slid away,
 * leaving, gone and back — against the gate the census wrote (scratch
 * `gate.mjs`, rules R1-R11), on the boards the house actually runs.
 */

import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, test } from '@playwright/test';

import { DOCK_MEASURE } from './audit-shared.mjs';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';
import { tvAudio } from './fixtures/media-states.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const BOARDS = join(here, 'fixtures', 'boards');
const PROFILES = JSON.parse(readFileSync(join(here, 'fixtures', 'profiles.json'), 'utf8'));
const boards = readdirSync(BOARDS)
  .filter((name) => name.endsWith('.json'))
  .map((name) => JSON.parse(readFileSync(join(BOARDS, name), 'utf8')))
  // A board with no speakers of its own has no dock of its own to measure.
  .filter((board) => (board.media_players ?? []).length > 0);

/* 62 characters: the census's title, long enough to starve every layout that
 * lets the title win. A 2x2 PNG stands in for the artwork. */
const LONG_TITLE = 'Weird Fishes / Arpeggi (Live from the Basement, 2008 Remaster)';
const ART = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFElEQVQIW2P8z8Dwn4GBgYGJAQQAHxYCAo9k1QcAAAAASUVORK5CYII=';
const pretty = (id) => id.split('.')[1].replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
const playing = (id) => ({
  friendly_name: pretty(id),
  media_title: LONG_TITLE,
  media_artist: 'Radiohead',
  media_album_name: 'In Rainbows',
  media_duration: 318,
  media_position: 200,
  media_position_updated_at: new Date().toISOString(),
  media_content_type: 'music',
  media_content_id: 'x-sonos-spotify:spotify%3atrack%3a1',
  entity_picture: ART,
  volume_level: 0.4,
  is_volume_muted: false,
  group_members: [id],
  device_class: 'speaker',
  supported_features: 4127295,
});
const idle = (id) => ({ friendly_name: pretty(id), device_class: 'speaker', volume_level: 0.4 });

/* Every speaker any board names, plus the fixture's own living-room player —
 * which the mock ships PLAYING "Something", so "nothing playing" has to stop
 * it too or the fallback docks it on every board. */
const EVERY_PLAYER = [...new Set([
  ...boards.flatMap((board) => board.media_players ?? []),
  'media_player.living_room',
])];

let ha;
let backend;

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  for (const profile of PROFILES) {
    const saved = await backend.api('PUT', `/api/profiles/${profile.id}`, profile);
    if (!saved.ok) throw new Error(`profile ${profile.id}: ${await saved.text()}`);
  }
  for (const board of boards) await backend.publishDashboard(board);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
});

const silence = async () => {
  for (const id of EVERY_PLAYER) await ha.setState(id, 'idle', idle(id));
};
const play = async (ids) => {
  for (const id of ids) await ha.setState(id, 'playing', playing(id));
};
const measure = (page) => page.evaluate(DOCK_MEASURE);
const px = (s) => Number.parseFloat(s) || 0;
/* The bar's own class, as a whole word: `has-dock-reserve` is a different
 * class — the one that must still be there after the bar has gone — and a
 * bare /has-dock/ matches it too. */
const BAR_UP = /(^|\s)has-dock(\s|$)/;

/** Stamp the surface so a remount can be told from a reflow. */
const markSurface = (page) => page.evaluate(() => {
  const surface = document.querySelector('.hd-surface');
  if (surface) surface.__dockProbe = 'kept';
});

for (const board of boards) {
  const profile = PROFILES.find((entry) => entry.id === board.profile_id);
  const scope = board.media_players;

  test.describe(`${board.id} at ${board.profile_id}`, () => {
    test.skip(!profile, `no profile ${board.profile_id} in fixtures/profiles.json`);

    for (const [index, boardPage] of (board.pages ?? []).entries()) {
      test(`${boardPage.id}: the bar, the band and the chip`, async ({ page }) => {
        await page.setViewportSize({ width: profile.width, height: profile.height });
        await pinAfternoon(page);
        await silence();
        await play(scope);
        await page.goto(`${backend.baseUrl}/dashboards/${board.id}`);
        await page.waitForSelector('.hd-canvas', { timeout: 15_000 });
        if (index > 0) {
          const tab = page.locator(`.hd-tabs__tab[data-page-id="${boardPage.id}"]`);
          await expect(tab, `no tab for page ${boardPage.id}`).toHaveCount(1);
          await tab.click();
          await expect(page.locator('.hd-tabs__tab.is-current'))
            .toHaveAttribute('data-page-id', boardPage.id);
        }
        await page.evaluate(() => document.fonts?.ready);
        await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
        // The fit ladder settles a beat after the mount.
        await page.waitForTimeout(1500);
        await markSurface(page);

        const up = await measure(page);
        const at = `${board.id}/${boardPage.id}`;
        const slack = up.canvas ? up.canvas.scrollH - up.canvas.clientH : 0;
        const held = Boolean(up.held);
        expect(up.dockVisible, `${at}: the bar is up`).toBe(true);
        expect(up.hasDockReserve, `${at}: layout holds the band`).toBe(true);

        // R1: the bar never covers a tile. On a scroller, only if the page can
        // be scrolled clear of it — the held padding is the reservation.
        const worst = Math.max(0, ...up.overlapsDock.map((o) => o.overlapPx));
        if (up.fit === 'scroll') {
          expect(worst, `${at}: bar over ${up.overlapsDock.map((o) => o.id)} past the scroll`)
            .toBeLessThanOrEqual(slack);
        } else {
          expect(up.overlapsDock.map((o) => `${o.id}:${o.overlapPx}px`), `${at}: bar over tiles`)
            .toEqual([]);
        }
        // R2: nothing inside the bar overlaps anything else inside it.
        expect(up.partOverlaps, `${at}: dock parts collide`).toEqual([]);
        // R3: the progress line exists and has its floor.
        const floor = (profile.width <= 620 ? 48 : 120) * up.scale - 1;
        expect(up.inner.bar?.visible, `${at}: no progress line`).toBe(true);
        expect(up.inner.bar.box.w, `${at}: progress line under its floor`).toBeGreaterThanOrEqual(floor);
        // R4: the title stays inside the line and clear of the transport.
        expect(up.inner.open.overflowX, `${at}: the line overflows`).toBeLessThanOrEqual(0);
        expect(up.inner.text.box.r, `${at}: title under the transport`)
          .toBeLessThanOrEqual(up.inner.transport.box.l);
        // R5: the strip folds honestly — text fits its boxes, the fold included.
        for (const chip of up.chips) {
          expect(chip.labelOverflow, `${at}: strip chip "${chip.text}" clipped`).toBeLessThanOrEqual(0);
          if (chip.more) {
            expect(chip.ownOverflow, `${at}: fold chip "${chip.text}" clipped`).toBeLessThanOrEqual(0);
          }
        }
        // R6: every visible dock control is a real target — the volume
        // included, which was 24px*scale: a 35px pill on the desk against
        // its 74px floor, the one control in the bar under it.
        const small = [];
        for (const name of ['prev', 'play', 'next', 'vol', 'dismiss']) {
          const part = up.inner[name];
          if (!part?.visible) continue;
          if (part.box.w + 0.5 < up.touchMin || part.box.h + 0.5 < up.touchMin) {
            small.push(`${name}:${part.box.w}x${part.box.h}`);
          }
        }
        for (const chip of up.inner.roomChips ?? []) {
          if (chip.visible && chip.box.h + 0.5 < up.touchMin) small.push(`room:${chip.box.h}`);
        }
        expect(small, `${at}: dock controls under the ${up.touchMin}px touch minimum`).toEqual([]);
        // R11: a thermostat's caption sits inside its ring and its buttons
        // never outgrow the dial — with the dock shortening the card. The
        // touch minimum is the one floor a button may not fall through, so on
        // a card whose dial is smaller than a finger (a phone tile) the
        // buttons stop at the floor and the dial is what gave way.
        for (const t of up.thermo) {
          expect(t.captionFits, `${at}#${t.id}: caption "${t.caption}" across the ring`).toBe(true);
          expect(t.targetFits, `${at}#${t.id}: setpoint across the ring`).toBe(true);
          expect(t.buttonMax, `${at}#${t.id}: buttons outgrow the dial`)
            .toBeLessThanOrEqual(Math.max(t.readoutH, up.touchMin) + 1);
        }

        /* R10 (D1): Hide gives the whole band back, through the glide, and
         * leaves nothing on the glass. The way back is the status strip's
         * playing chip. */
        const dockH = () => page.evaluate(() =>
          getComputedStyle(document.querySelector('.hd-canvas')).getPropertyValue('--hd-dock-h').trim());

        /* MID-FLIGHT, on a wall: the band has to be seen MOVING, not just
         * seen at its two ends. This is the only assertion that can tell a
         * glide from a snap — a board that jumps 106px to 0 in one frame
         * passes every resting check in this file silently, and a panel
         * whose Chromium cannot register the property does exactly that.
         * Boards that FIT only: a scrolling board's reservation is padding
         * and is not animated at all (D9 re-keys D1.4's device test onto the
         * board, which is what arms this on the living-room tablet for the
         * first time — under `!held` the one thing D9 adds was the one thing
         * this skipped).
         *
         * Sampled IN-PAGE, armed before the tap, and read afterwards. The
         * first version of this took one reading ~100 ms after the click
         * from the test process, and that is a race it loses on a loaded
         * box: the whole glide is ~250 ms, and one `expect().not.toHaveClass`
         * poll plus a round trip can outlast it, so the sample lands at 0
         * and a working band reads as a snapped one. It failed that way on
         * bedroom/bedroom in one run and kitchen/home+house in the next —
         * different pages each time, which is the signature of a race, and
         * an in-page rAF trace of kitchen/home showed thirteen distinct
         * values between 72px and 0. The rAF loop cannot lose that race: it
         * runs beside the transition, so slow frames make it sample less
         * often, not later. */
        const arm = up.fit === 'screen' && px(up.dockH) > 0;
        if (arm) {
          await page.evaluate(() => {
            const canvas = document.querySelector('.hd-canvas');
            window.__glide = [];
            const t0 = performance.now();
            const tick = () => {
              window.__glide.push(
                Number.parseFloat(getComputedStyle(canvas).getPropertyValue('--hd-dock-h')) || 0,
              );
              if (performance.now() - t0 < 1500) requestAnimationFrame(tick);
            };
            requestAnimationFrame(tick);
          });
        }
        await page.locator('.hd-dock__dismiss').click();
        await expect(page.locator('.hd-root')).not.toHaveClass(BAR_UP);

        if (arm) {
          // Longer than the 220 ms glide by enough that a slow box still
          // finishes it; the trace is read, not sampled, so waiting longer
          // costs nothing but time.
          await page.waitForTimeout(600);
          const trace = await page.evaluate(() => window.__glide ?? []);
          const top = px(up.dockH);
          const moving = [...new Set(trace.filter((v) => v > 0 && v < top))];
          expect(moving.length, `${at}: the band snapped instead of gliding (${up.dockH} → 0; `
            + `${trace.length} frames sampled, values ${[...new Set(trace)].join(',')})`)
            .toBeGreaterThanOrEqual(2);
          // And it only ever fell: a settle, not a bounce (jitter-trace's
          // vocabulary — a monotonic ramp is one settle, zero reversals).
          const rose = trace.filter((v, i) => i > 0 && v > trace[i - 1] + 0.01);
          expect(rose, `${at}: the band went back up mid-glide`).toEqual([]);
        }

        // And it lands at zero without waiting out the linger: a Hide is not
        // silence.
        await expect.poll(dockH, { message: `${at}: the band never came back from a Hide`, timeout: 3000 })
          .toBe('0px');
        await page.waitForTimeout(500);
        const slid = await measure(page);
        expect(slid.handle, `${at}: a pill is back on the glass`).toBeNull();
        expect(slid.handleOverlaps, `${at}: a pill is back on the glass`).toEqual([]);
        expect(slid.hasDockReserve, `${at}: a dismissed bar still holds a band`).toBe(false);
        expect(slid.dockReserve, `${at}: --hd-dock-reserve survived the Hide`).toBe('0px');
        expect(slid.dockGap, `${at}: the band's gutter survived the Hide`).toBe('0px');
        expect(slid.gapVar, `${at}: the board's gutter moved with the bar`).toBe(up.gapVar);
        expect(slid.surfaceMark, `${at}: the Hide remounted the board`).toBe('kept');
        /* The giveback, on every board that reserves out of its grid box:
         * the band leaves and every row grows into it. A scroller gives
         * nothing back — its rows kept their authored height throughout and
         * only the scroll got shorter — so it is the BOARD that decides
         * whether this is assertable, not the device (D9). The tablet's
         * giveback was measured in the dump and unasserted until now. */
        if (up.fit === 'screen') {
          expect(slid.lowestWidgetBottom, `${at}: the room never came back`)
            .toBeGreaterThan(up.lowestWidgetBottom);
        }

        /* The chip is the way back, and it says so: it counts what is
         * playing and wears the folded mark. */
        const chipSel = '.hd-summary__chip[data-category="media"]';
        const chip = page.locator(chipSel);
        const more = page.locator('.hd-summary__chip--more');
        const hasStrip = await page.locator('.hd-summary').count();
        if (!hasStrip) {
          test.info().annotations.push({
            type: 'no strip', description: `${at} has no status strip: the folded bar has no way back here`,
          });
          /* Nothing on this page can re-open it, so the bar is restored the
           * way the house would: silence ends the dismissed session and the
           * next thing to start is a new one. R7 below needs a bar up. */
          await silence();
          await play(scope);
          await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
          await expect.poll(dockH, { message: `${at}: a new session came back without its band`, timeout: 6000 })
            .toBe(up.dockH);
          await page.waitForTimeout(300);
        } else {
          expect(slid.chip, `${at}: no playing chip to bring the bar back`).not.toBeNull();
          /* What it says, not how many: `phrase()` names the one player when
           * there is one ("Office playing") and counts when there are
           * several ("3 playing"). Both are the chip saying what the tap
           * will bring back. */
          expect(slid.chip.label, `${at}: the chip does not say what is playing`).toMatch(/playing/i);
          expect(slid.chip.folded, `${at}: the chip does not wear the folded bar`).toBe(true);

          if (await chip.isVisible()) {
            await chip.click();
          } else {
            // Folded into the more-sheet: the chip is still readable there,
            // and still the way back.
            await more.click();
            await page.locator('.hd-summary-sheet__alert', { hasText: /playing/ }).first().click();
          }
          await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
          await expect.poll(dockH, { message: `${at}: the bar came back without its band`, timeout: 3000 })
            .toBe(up.dockH);
          await page.waitForTimeout(300);
          const back = await measure(page);
          expect(back.surfaceMark, `${at}: coming back remounted the board`).toBe('kept');
          expect(back.chip?.folded, `${at}: the chip still reads folded with the bar up`).toBe(false);
        }

        // R7: the reservation lingers. The bar leaves; nothing moves.
        await silence();
        await expect(page.locator('.hd-root')).not.toHaveClass(BAR_UP);
        const leaving = await measure(page);
        expect(leaving.hasDockReserve, `${at}: band dropped with the bar`).toBe(true);
        expect(leaving.dockH, `${at}: --hd-dock-h moved as the bar left`).toBe(up.dockH);
        expect(leaving.dockReserve, `${at}: --hd-dock-reserve moved as the bar left`).toBe(up.dockReserve);
        expect(leaving.canvas.paddingBottom, `${at}: canvas padding moved as the bar left`)
          .toBe(up.canvas.paddingBottom);
        expect(leaving.rowHeight, `${at}: rows moved as the bar left`).toBe(up.rowHeight);
        expect(Math.abs(leaving.lowestWidgetBottom - up.lowestWidgetBottom), `${at}: tiles moved as the bar left`)
          .toBeLessThanOrEqual(1);
        expect(leaving.surfaceMark, `${at}: the bar leaving remounted the board`).toBe('kept');

        // R8: after the linger the band is given back; R9: a held device's
        // rows and gaps are authored on both edges — reserved once, not twice.
        await page.waitForTimeout(3500);
        const gone = await measure(page);
        expect(gone.hasDock).toBe(false);
        expect(gone.hasDockReserve, `${at}: band never given back`).toBe(false);
        expect(gone.dockH, `${at}: --hd-dock-h never given back`).toBe('0px');
        expect(gone.dockReserve).toBe('0px');
        expect(gone.dockGap, `${at}: the band's gutter never given back`).toBe('0px');
        expect(gone.gapVar, `${at}: the board's own gutter moved with the bar`).toBe(up.gapVar);
        if (held) {
          expect(gone.rowHeight, `${at}: held rows changed with the dock`).toBe(up.rowHeight);
          expect(gone.gapVar, `${at}: held gap changed with the dock`).toBe(up.gapVar);
          expect(up.rowHeight).toBe(`${profile.grid.row_height}px`);
        }
        for (const t of gone.thermo) {
          expect(t.captionFits, `${at}#${t.id}: caption across the ring with the dock gone`).toBe(true);
          expect(t.buttonMax, `${at}#${t.id}: buttons outgrow the dial with the dock gone`)
            .toBeLessThanOrEqual(Math.max(t.readoutH, gone.touchMin) + 1);
        }

        // A resume inside the window moves nothing at all — first page only,
        // the timing is the board's and not the page's.
        if (index === 0) {
          await play(scope);
          await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
          await page.waitForTimeout(600);
          await markSurface(page);
          const again = await measure(page);
          expect(again.dockH).toBe(up.dockH);
          await silence();
          await expect(page.locator('.hd-root')).not.toHaveClass(BAR_UP);
          await page.waitForTimeout(1000);
          await play(scope);
          await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
          await page.waitForTimeout(3000);
          const resumed = await measure(page);
          expect(resumed.dockH, `${at}: a resume inside the linger dropped the band`).toBe(up.dockH);
          expect(resumed.hasDockReserve).toBe(true);
          expect(resumed.surfaceMark, `${at}: a resume inside the linger remounted the board`).toBe('kept');
          expect(Math.abs(resumed.lowestWidgetBottom - again.lowestWidgetBottom)).toBeLessThanOrEqual(1);
        }
      });
    }
  });
}

/* The office TV goes through the Harmony (media-playback-7). The live desk
 * and phone-home boards carried the TV with no `power_entity`, so "Turn on"
 * powered the television directly and left the hub — and the physical remote
 * — behind. The fixtures now carry the wiring; this is the card on the glass
 * proving it sends the hub the activity, not the TV a turn_on.
 *
 * Opened as a PANEL, the way the wall opens it, not on the harness's admin
 * session: an admin may call any service, so an admin's desk proved nothing
 * about the desk's. A panel's calls are scoped to its board's entities, and
 * the hub is in that scope only because `power_entity` is one of the keys
 * the scope reads (models/dashboard.py) — which is the half this has to
 * prove. The screensaver spec opens its panel the same way. */
test('the office TV card starts the Harmony activity rather than powering the TV', async ({ page }) => {
  const desk = boards.find((board) => board.id === 'desk');
  test.skip(!desk, 'no desk board in the fixtures');
  const profile = PROFILES.find((entry) => entry.id === desk.profile_id);
  await page.setViewportSize({ width: profile.width, height: profile.height });
  await pinAfternoon(page);
  await silence();
  await ha.setState('media_player.office_tv_2', 'off', {
    friendly_name: 'Office TV', device_class: 'tv', supported_features: 384,
  });
  // A panel's scope is cut from the entity registry at connect time, and a
  // test connects milliseconds after boot; a real panel has been up for
  // hours. Without this it is racing the first registry sync.
  await expect(async () => {
    const status = await (await backend.api('GET', '/api/ha/status')).json();
    expect(status.registry_synced).toBe(true);
  }).toPass({ timeout: 10_000 });
  const token = await backend.createPanel('desk-wall', { dashboardId: 'desk' });
  await page.goto(`${backend.baseUrl}/dashboards/desk?token=${encodeURIComponent(token)}`);
  await page.waitForSelector('.hd-canvas', { timeout: 15_000 });
  const turnOn = page.locator('[data-widget-id="d_tv"] .hd-media__turnon');
  await expect(turnOn).toBeVisible();
  const before = (await ha.serviceCalls()).length;
  await turnOn.click();
  await expect.poll(async () => (await ha.serviceCalls()).length).toBeGreaterThan(before);
  const calls = (await ha.serviceCalls()).slice(before);
  expect(calls.map((call) => `${call.domain}.${call.service}`)).toContain('remote.turn_on');
  const hub = calls.find((call) => call.domain === 'remote' && call.service === 'turn_on');
  expect(hub.target?.entity_id ?? hub.service_data?.entity_id).toBe('remote.office_harmony_hub');
  expect(hub.service_data?.activity).toBe('Watch PC 2');
  expect(calls.map((call) => `${call.domain}.${call.service}`)).not.toContain('media_player.turn_on');
});


/* D2, batch 1a commit 4 — the strip counts THIS BOARD's music.
 *
 * These are here and not in visual-matrix.spec.mjs on purpose: that fixture
 * silences the house and plays exactly `board.media_players`
 * (visual-matrix.spec.mjs:95-99), so on all 25 board-pages the whole-house
 * set already equals the scoped set and the matrix is blind to D2 by
 * construction. Changing that fixture would move 350 measurements and force
 * the V6 floor to be re-derived — a C1 change with its own EXPECTED_RED
 * derivation, not a side effect of 1a.
 */
const chipLabel = (page) => page
  .locator('.hd-summary__chip[data-category="media"] .hd-summary__chip-label')
  .first().innerText();

test('the desk counts its own room while the rest of the house plays', async ({ page }) => {
  const desk = boards.find((board) => board.id === 'desk');
  test.skip(!desk, 'no desk board in the fixtures');
  const profile = PROFILES.find((entry) => entry.id === desk.profile_id);
  await page.setViewportSize({ width: profile.width, height: profile.height });
  await pinAfternoon(page);
  await silence();
  await play(['media_player.office', 'media_player.kitchen', 'media_player.living_room']);
  await page.goto(`${backend.baseUrl}/dashboards/desk`);
  await page.waitForSelector('.hd-canvas', { timeout: 15_000 });
  await page.waitForTimeout(1500);

  /* The desk's scope is ['media_player.office']. Three speakers were told
   * to play; two of them are inside this panel's subscription (the office
   * and the living room — CHROME_DOMAINS subscribes the house's speakers,
   * the mock's registry holds these two), and the whole-house count said
   * "2 playing" beside a one-room dock. */
  expect(await chipLabel(page)).toBe('Office playing');

  // And "pause all" would only ever reach the one room: the sheet behind the
  // chip lists exactly what the count counted.
  await page.locator('.hd-dock__dismiss').click();
  await expect(page.locator('.hd-root')).not.toHaveClass(BAR_UP);
  await page.locator('.hd-summary__chip[data-category="media"]').click();
  await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
  await page.locator('.hd-summary__chip[data-category="media"]').click();
  const rows = page.locator('.hd-sheet .hd-group-row');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('Office');
});

test('a bar docked outside the scope still has a chip to bring it back', async ({ page }) => {
  const desk = boards.find((board) => board.id === 'desk');
  test.skip(!desk, 'no desk board in the fixtures');
  const profile = PROFILES.find((entry) => entry.id === desk.profile_id);
  await page.setViewportSize({ width: profile.width, height: profile.height });
  await pinAfternoon(page);
  await silence();
  /* Nothing in the desk's own scope is playing; the dock's out-of-scope
   * fallback (nowplaying.js:139-147) docks the living room, which this panel
   * can see because CHROME_DOMAINS subscribes the house's speakers. */
  await play(['media_player.living_room']);
  await page.goto(`${backend.baseUrl}/dashboards/desk`);
  await page.waitForSelector('.hd-canvas', { timeout: 15_000 });
  await page.waitForTimeout(1500);
  await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
  await expect(page.locator('.hd-dock')).toContainText('Living Room');

  await page.locator('.hd-dock__dismiss').click();
  await expect(page.locator('.hd-root')).not.toHaveClass(BAR_UP);
  await page.waitForTimeout(500);

  // Strict scoping counts nothing here, so the count is not the way back —
  // the handle chip is, and it names the player rather than a number.
  const chip = page.locator('.hd-summary__chip[data-category="media"]');
  await expect(chip).toHaveCount(1);
  expect(await chipLabel(page)).toBe('Living Room playing');
  await expect(chip).toHaveAttribute('data-dock', 'folded');
  await chip.click();
  await expect(page.locator('.hd-root')).toHaveClass(BAR_UP);
});

test('no television in the count', async ({ page }) => {
  const kitchen = boards.find((board) => board.id === 'kitchen');
  test.skip(!kitchen, 'no kitchen board in the fixtures');
  const profile = PROFILES.find((entry) => entry.id === kitchen.profile_id);
  await page.setViewportSize({ width: profile.width, height: profile.height });
  await pinAfternoon(page);
  await silence();
  await play(['media_player.kitchen']);
  // The kitchen board's scope is both speakers; the living room is carrying
  // the television's audio, which is not music and is not counted.
  await ha.setState('media_player.living_room', ...tvAudio('media_player.living_room'));
  await page.goto(`${backend.baseUrl}/dashboards/kitchen`);
  await page.waitForSelector('.hd-canvas', { timeout: 15_000 });
  await page.waitForTimeout(1500);
  expect(await chipLabel(page)).toBe('Kitchen playing');
});
