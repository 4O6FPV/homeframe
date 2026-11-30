/**
 * The D instrument, asserted deterministically (this file was roster.spec —
 * the roster left the face for the hold screen with the D grammar).
 *
 * Live panels proved unprobeable for this: the kitchen flips pages reactively
 * and a headless twin sharing a panel's token gets the real panel's directives,
 * so identical loads alternated between states and computed styles were read
 * off detached nodes. A fixture backend has none of that.
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { test, expect } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';

const here = dirname(fileURLToPath(import.meta.url));
/* The living-room tablet's own profile, out of the matrix's fixture set: the
 * dock edge walks ITS group cards between the two boxes the batch below
 * measures, and scale 1.5 is where a 16px caption line box and a 44px track
 * are far enough apart to be told from each other. */
const TABLET = JSON.parse(readFileSync(join(here, 'fixtures', 'profiles.json'), 'utf8'))
  .find((profile) => profile.id === 'tablet-10in-1920');

let ha;
let backend;

/* The short board is FULL — four one-unit rows — so the packer has no room to
 * stretch the group card into a slab. What governs the roster is the height a
 * card actually gets on screen, not the height it was authored: a lone
 * authored-short card stretched to fill an empty board has earned its roster. */
const board = (id, h, fill = false) => ({
  id, name: id, profile_id: 'pi-15in-1080p',
  pages: [{
    id: 'home', name: 'Home', layout: 'auto',
    widgets: [
      {
        id: 'grp', type: 'entity-group', x: 0, y: 0, w: 2, h,
        config: { entity_ids: ['light.kitchen_main', 'switch.kitchen_kettle'], name: 'Lights' },
      },
      ...(fill
        ? Array.from({ length: 15 }, (_, n) => ({
            id: `pad${n}`, type: 'toggle', x: 0, y: 0, w: 2, h: 5,
            config: { entity_id: 'switch.kitchen_kettle' },
          }))
        : []),
    ],
  }],
});

/* The timer board: one idle timer and nothing else, so the card's box is the
 * only thing the run varies. Two heights and one narrow width — the fold is a
 * question about WIDTH, so the two heights must answer it identically. */
const timerBoard = (id, h, { w = 4, pads = 0 } = {}) => ({
  id, name: id, profile_id: 'pi-15in-1080p',
  pages: [{
    id: 'home', name: 'Home', layout: 'auto',
    widgets: [
      { id: 'tmr', type: 'timer', x: 0, y: 0, w, h, config: { entity_id: 'timer.kitchen_timer' } },
      ...Array.from({ length: pads }, (_, n) => ({
        id: `pad${n}`, type: 'toggle', x: 0, y: 0, w: 4, h: 5,
        config: { entity_id: 'switch.kitchen_kettle' },
      })),
    ],
  }],
});

/* The tablet's group card at one authored height, with the page filled so
 * the packer cannot stretch the card into a slab — the same trick
 * `board('short', 5, true)` uses. Two of these, one row apart, are the pair
 * of boxes the dock edge walks the living-room card between.
 *
 * The pair is 296 and 354 content px, not the live 275 and 319: this
 * profile's grid is 48px rows on a 10px gap, so an authored card's height
 * quantises to 58px steps (238, 296, 354) and the live pair — which comes
 * off a canvas that fits to screen — is not on the ladder. 296 and 354
 * bracket it, and they are 58px apart where the dock edge is 44, so the
 * question is asked harder rather than softer. */
const tabletBoard = (id, h) => ({
  id, name: id, profile_id: TABLET.id,
  pages: [{
    id: 'home', name: 'Home', layout: 'auto',
    widgets: [
      {
        id: 'grp', type: 'entity-group', x: 0, y: 0, w: 2, h,
        config: { entity_ids: ['light.kitchen_main', 'switch.kitchen_kettle'], name: 'Lights' },
      },
      ...Array.from({ length: 14 }, (_, n) => ({
        id: `pad${n}`, type: 'toggle', x: 0, y: 0, w: 2, h: 5,
        config: { entity_id: 'switch.kitchen_kettle' },
      })),
    ],
  }],
});

/* The two hand-rolled roots the gate has never seen (D21): `navigation` and
 * `energy` are registered widget types that no fixture board renders, and
 * both are batch 2's own subjects. A board of their own until B1 gives the
 * gate all fifty. */
const rootsBoard = () => ({
  id: 'roots', name: 'roots', profile_id: 'pi-15in-1080p',
  pages: [{
    id: 'home', name: 'Home', layout: 'auto',
    widgets: [
      /* Below row 0 on purpose: `navigation` is in `CHROME_TYPES`, so the
         packer pins it where it is authored, and a nav card authored at
         (0,0) collides with the status strip and is dropped for no room. */
      { id: 'nav', type: 'navigation', x: 0, y: 3, w: 2, h: 5,
        config: { label: 'Kitchen', target: 'tall', icon: 'flash' } },
      { id: 'nrg', type: 'energy', x: 2, y: 3, w: 3, h: 5, config: { name: 'Energy' } },
      /* The other three roots C1 moved onto `createTile`. They are here for
         one reason: `createTile` stamps `container-type: size` INLINE, and an
         inline declaration outranks whatever the sheet said — `.hd-musiccard`
         asked for `inline-size` and no longer gets it. A container NAME, by
         contrast, only ever comes from the sheet, so an inline `container`
         shorthand on any of these would silently orphan `hd-musicwin`,
         `hd-recipewin` and the rest, and the symptom is a `cqw` resolving
         against the viewport, which looks like nothing at all until a card is
         squeezed. Two roots were pinned; all five are pinned now. */
      { id: 'mus', type: 'music', x: 5, y: 3, w: 3, h: 5, config: {} },
      { id: 'rcp', type: 'recipes', x: 8, y: 3, w: 3, h: 5, config: {} },
      { id: 'mc', type: 'media-center', x: 11, y: 3, w: 3, h: 5, config: { name: 'Media' } },
    ],
  }],
});

test.beforeAll(async () => {
  ha = await new MockHaProcess().start({
    seed: [{
      entity_id: 'timer.kitchen_timer',
      state: 'idle',
      attributes: { friendly_name: 'Kitchen timer', duration: '0:10:00' },
    }],
  });
  backend = await new BackendProcess().start(ha.wsBase);
  await backend.publishDashboard(board('tall', 10));
  await backend.publishDashboard(board('short', 5, true));
  // 341 content px (`tall`) against 413 (`hero`): two genuinely different
  // boxes, one of which even takes a taller foot slot.
  await backend.publishDashboard(timerBoard('timer2', 2));
  await backend.publishDashboard(timerBoard('timer3', 3));
  await backend.publishDashboard(timerBoard('timernarrow', 3, { w: 1, pads: 12 }));
  const saved = await backend.api('PUT', `/api/profiles/${TABLET.id}`, TABLET);
  if (!saved.ok) throw new Error(`profile ${TABLET.id}: ${await saved.text()}`);
  await backend.publishDashboard(tabletBoard('tabcard6', 6));
  await backend.publishDashboard(tabletBoard('tabcard7', 7));
  await backend.publishDashboard(rootsBoard());
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
  await ha.reset();
});

test('a tall group card is the instrument: one figure, one track, a hint', async ({ page }) => {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/tall`);
  const tile = page.locator('.hd-tile--group');
  await expect(tile).toBeVisible({ timeout: 15000 });
  await expect(tile.locator('.hd-inst__big')).toBeVisible();
  await expect(tile.locator('.hd-group__track')).toBeVisible();
  await expect(tile.locator('.hd-tile__hint')).toHaveText('hold for each');
  // Nothing per-member on the face — that lives behind the hold now.
  await expect(tile.locator('.hd-group__roster')).toHaveCount(0);
  await expect(tile.locator('.hd-group__members')).toHaveCount(0);
  expect(await tile.evaluate((el) => getComputedStyle(el).containerType)).toBe('size');
  /* And the figure is inside its own box. It was not: the caption's line box
   * landed inside the track's on four boards, painted rather than clipped,
   * with nothing able to see it — V1's first clipping ancestor was the tile,
   * 41px clear; V4 never formed the pair because the track carries no text;
   * and the ladder measured the body, which the figure had absorbed the
   * squeeze on behalf of. */
  const inside = await tile.evaluate((el) => {
    const figure = el.querySelector('.hd-inst__figure');
    const cap = el.querySelector('.hd-inst__cap').getBoundingClientRect();
    const track = el.querySelector('.hd-group__track').getBoundingClientRect();
    return {
      over: figure.scrollHeight - figure.clientHeight,
      overlaps: cap.bottom > track.top && cap.top < track.bottom,
    };
  });
  expect(inside.over).toBeLessThanOrEqual(1);
  expect(inside.overlaps).toBe(false);
});

/* The dock edge, as two boxes rather than as a bar.
 *
 * The living-room tablet's `t_lights` and `t_blinds` stood on the tight rung
 * with the bar up and the normal rung with it gone, shedding the whole
 * figure in one state and keeping it in the other: one card, two faces, and
 * the band was the only thing that moved. The two boards below are that pair
 * of boxes, held side by side in one run, so the face can be compared
 * without a dock to raise and lower. */
const tabletFace = async (page, id) => {
  await pinAfternoon(page);
  await page.setViewportSize({ width: TABLET.width, height: TABLET.height });
  await page.goto(`${backend.baseUrl}/dashboards/${id}`);
  const tile = page.locator('.hd-tile--group');
  await expect(tile).toBeVisible({ timeout: 15000 });
  await expect(tile.locator('.hd-inst__big')).toBeVisible();
  await page.waitForTimeout(600);
  return tile.evaluate((el) => {
    const body = el.querySelector('.hd-group');
    const slot = el.querySelector('.hd-inst__figure');
    const big = el.querySelector('.hd-inst__big');
    const cap = el.querySelector('.hd-inst__cap').getBoundingClientRect();
    const track = el.querySelector('.hd-group__track').getBoundingClientRect();
    const style = getComputedStyle(big);
    return {
      content: Math.round(el.getBoundingClientRect().height
        - parseFloat(getComputedStyle(el).paddingTop)
        - parseFloat(getComputedStyle(el).paddingBottom)),
      rung: el.dataset.rung ?? null,
      shed: el.querySelectorAll('.hd-shed').length,
      fontSize: parseFloat(style.fontSize),
      bigPainted: big.getBoundingClientRect().height > 0 && style.visibility !== 'hidden',
      capOverlapsTrack: cap.bottom > track.top && cap.top < track.bottom,
      trackH: Math.round(track.height * 100) / 100,
      slotOver: slot.scrollHeight - slot.clientHeight,
      bodyOver: body.scrollHeight - body.clientHeight,
    };
  });
};

test('the tablet card holds one face across the two boxes the dock edge walks it between', async ({ page }) => {
  const lower = await tabletFace(page, 'tabcard6');
  const upper = await tabletFace(page, 'tabcard7');
  expect([lower.content, upper.content]).toEqual([296, 354]);
  for (const [name, face] of [['296px', lower], ['354px', upper]]) {
    // The guard against the size-container collapse: a slot with
    // `container-type: size` and `flex-basis: auto` renders at height 0 with
    // the number outside it, at the 11px floor, which V14 passes.
    expect(face.bigPainted, `${name}: the number is on the glass`).toBe(true);
    expect(face.fontSize, `${name}: above the text floor`).toBeGreaterThanOrEqual(11 * 1.5);
    expect(face.capOverlapsTrack, `${name}: the caption is off the track`).toBe(false);
    expect(face.slotOver, `${name}: the slot holds its own content`).toBeLessThanOrEqual(1);
    expect(face.bodyOver, `${name}: the body holds its own content`).toBeLessThanOrEqual(1);
  }
  /* The track yields to the figure and stops at the reading it already
     becomes on a one-row card — 14px x 1.5 — rather than disappearing. */
  expect(lower.trackH).toBeGreaterThanOrEqual(21);
  expect(upper.trackH).toBe(66);
  // One face: same rung, same nothing-shed, at both boxes.
  expect(upper.rung).toBe(lower.rung);
  expect(upper.shed).toBe(lower.shed);
});

test('a one-unit group card takes the compact rung: the header carries the number', async ({ page }) => {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/short`);
  const tile = page.locator('.hd-tile--group');
  await expect(tile).toBeVisible({ timeout: 15000 });
  // The mechanism, not the symptom: the figure yields and the track stands
  // down because the tile STAMPED `strip`, not because a measurement of this
  // particular box happened to end there.
  await expect(tile).toHaveAttribute('data-rung', 'strip');
  await expect(tile.locator('.hd-group__track')).toBeHidden();
  await expect(tile.locator('.hd-tile__value')).toContainText('of');
});

test('the hold opens the members screen with the master dial', async ({ page }) => {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/tall`);
  const tile = page.locator('.hd-tile--group');
  await expect(tile).toBeVisible({ timeout: 15000 });
  const box = await tile.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(650);
  await page.mouse.up();
  await expect(page.locator('.hd-detail')).toBeVisible();
  await expect(page.locator('.hd-ring')).toBeVisible();
  await expect(page.locator('.hd-member')).toHaveCount(2);
});

/* The timer's first browser-level pin, ever.
 *
 * `data-fold` is the COUNT vocabulary and V19 holds it equal across the dock
 * edge; the way to make that true by construction rather than by margin is to
 * compute it from the tile's WIDTH, which the band does not move. Two boards
 * that differ only in the tile's authored HEIGHT must therefore fold to the
 * same number, and neither may shed anything. */
const foldOf = async (page, id) => {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/${id}`);
  const tile = page.locator('.hd-tile--timer');
  await expect(tile).toBeVisible({ timeout: 15000 });
  await page.waitForTimeout(800);
  return {
    fold: await tile.locator('.hd-timer__quick').getAttribute('data-fold'),
    shed: await tile.getAttribute('data-shed'),
    standing: await tile.locator('.hd-timer__preset:not([hidden])').allTextContents(),
    countdownHidden: await tile.locator('.hd-timer__countdown').isHidden(),
  };
};

test('the idle timer folds its chips by width, so the count does not move with the card height', async ({ page }) => {
  const two = await foldOf(page, 'timer2');
  const three = await foldOf(page, 'timer3');
  expect(two.fold).not.toBeNull();
  expect(three.fold).toBe(two.fold);
  // A fold is a count, never a loss: nothing on the card is shed at either
  // height.
  expect(two.shed).toBeNull();
  expect(three.shed).toBeNull();
  // And the em-dash is gone from the idle face at both, which is what takes
  // the kitchen's card off the edge.
  expect(two.countdownHidden).toBe(true);
  expect(three.countdownHidden).toBe(true);
});

test('a narrow idle timer keeps the way into the sheet', async ({ page }) => {
  // "More…" is first in the candidate list, and `foldToFit` hides the TAIL —
  // so the chip that survives a card with room for one is the way to every
  // duration, not the shortest preset.
  const narrow = await foldOf(page, 'timernarrow');
  expect(Number(narrow.fold)).toBeGreaterThanOrEqual(1);
  expect(narrow.standing).toContain('More…');
  expect(narrow.countdownHidden).toBe(true);
});

/* The running face, which no dump in the matrix has ever held: every timer
 * on all 25 pages is idle, so `pris` is `[hidden]` in every one of them and
 * the transport's box has never been measured by anything but this test. */
const runTimer = async (page, id) => {
  await ha.setState('timer.kitchen_timer', 'active', {
    friendly_name: 'Kitchen timer',
    duration: '0:10:00',
    finishes_at: new Date(Date.now() + 9 * 60 * 1000).toISOString(),
  });
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/${id}`);
  const tile = page.locator('.hd-tile--timer');
  await expect(tile).toBeVisible({ timeout: 15000 });
  await expect(tile.locator('.hd-timer__pris')).toBeVisible();
  await page.waitForTimeout(800);
  return tile;
};

test('a running timer keeps its number: the foot slot is as tall as the transport it holds', async ({ page }) => {
  const tile = await runTimer(page, 'timer2');
  const measured = await tile.evaluate((el) => {
    const foot = el.querySelector('.hd-tile__foot');
    const btn = el.querySelector('.hd-timer__pris .hd-iconbtn');
    const countdown = el.querySelector('.hd-timer__countdown');
    return {
      shed: el.dataset.shed ?? null,
      footH: foot.getBoundingClientRect().height,
      footOverflow: foot.scrollHeight - foot.clientHeight,
      buttonH: btn.getBoundingClientRect().height,
      countdownH: countdown.getBoundingClientRect().height,
    };
  });
  // The slot holds its control, so the pass converges and nothing is lost.
  expect(measured.footOverflow).toBe(0);
  expect(measured.footH).toBeGreaterThanOrEqual(measured.buttonH);
  expect(measured.shed).toBeNull();
  // And the one number the card exists for is on the glass.
  expect(measured.countdownH).toBeGreaterThan(0);
});

test('a timer that stops running folds the chips it unhides', async ({ page }) => {
  /* The fold has to be computed on the face the card is about to SHOW. A
   * chip row unhidden after the pass had measured it at width 0 stood every
   * chip, and the row spills sideways, which no fit ladder can see. */
  const narrow = await foldOf(page, 'timernarrow');
  const tile = page.locator('.hd-tile--timer');
  await ha.setState('timer.kitchen_timer', 'active', {
    friendly_name: 'Kitchen timer',
    duration: '0:10:00',
    finishes_at: new Date(Date.now() + 9 * 60 * 1000).toISOString(),
  });
  await expect(tile.locator('.hd-timer__pris')).toBeVisible();
  await ha.setState('timer.kitchen_timer', 'idle', { friendly_name: 'Kitchen timer', duration: '0:10:00' });
  await expect(tile.locator('.hd-timer__quick')).toBeVisible();
  await page.waitForTimeout(400);
  // The same board reached by a state transition, not by a fresh load.
  await expect(tile.locator('.hd-timer__quick')).toHaveAttribute('data-fold', narrow.fold);
  const spill = await tile.evaluate((el) => {
    const chips = [...el.querySelectorAll('.hd-timer__preset')].filter((c) => !c.hidden);
    const last = chips[chips.length - 1].getBoundingClientRect();
    return Math.round(last.right - el.getBoundingClientRect().right);
  });
  expect(spill).toBeLessThanOrEqual(0);
});

test('view-as-panel shows the runtime at any phase (#120)', async ({ page }) => {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/admin`);
  const view = page.locator('li', { hasText: 'tall' }).getByRole('button', { name: /view as panel/i });
  await expect(view).toBeVisible({ timeout: 15000 });
  await view.click();

  const frame = page.locator('.hda-viewas iframe');
  await expect(frame).toHaveAttribute('src', /\/dashboards\/tall\?phase=day/);
  // The real runtime renders inside it — the group tile included.
  await expect(page.frameLocator('.hda-viewas iframe').locator('.hd-tile--group'))
    .toBeVisible({ timeout: 15000 });

  await page.getByRole('button', { name: /^night$/ }).click();
  await expect(frame).toHaveAttribute('src', /phase=night/);
  // The pin engages the night CSS in the framed document root.
  await expect
    .poll(async () =>
      page.frameLocator('.hda-viewas iframe').locator('html').getAttribute('data-phase'),
      { timeout: 15000 })
    .toBe('night');
});

/* Batch 2: the five hand-rolled roots come through `createTile`.
 *
 * Two of them — `navigation` and `energy` — are on no fixture board, so this
 * is the only place in the gate that renders them at all. The other three
 * (`media-center`, the music face, the recipes face) are on the matrix's
 * boards and the matrix measures them.
 *
 * The assertion that matters is the pair: `container-type` inline from
 * `createTile`, and `container-name` still from the SHEET. An inline
 * `container` shorthand would set both and silently orphan every name the
 * stylesheet owns — `hd-nav-tile` here, `hd-recipewin` on the recipes card —
 * and the symptom would be a `cqw` cap resolving against the viewport, which
 * looks like nothing until a card is squeezed.
 */
test('the hand-rolled roots are tiles: contained by createTile, named by the sheet', async ({ page }) => {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/roots`);
  await expect(page.locator('.hd-tile--nav')).toBeVisible({ timeout: 15000 });
  await expect(page.locator('.hd-tile--energy')).toBeVisible();
  await page.waitForTimeout(1200);

  const seen = await page.evaluate(() => {
    const read = (sel) => {
      const el = document.querySelector(sel);
      const cs = getComputedStyle(el);
      const icon = el.querySelector('.hd-nav__icon');
      return {
        tag: el.tagName,
        containerType: cs.containerType,
        containerName: cs.containerName,
        rung: el.dataset.rung ?? '',
        role: el.getAttribute('role'),
        ariaDisabled: el.getAttribute('aria-disabled'),
        unavailable: el.classList.contains('is-unavailable') || el.classList.contains('is-missing'),
        shed: el.dataset.shed ?? '',
        iconW: icon ? Math.round(icon.getBoundingClientRect().width) : null,
        innerW: Math.round(el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)),
      };
    };
    /* The containment question the comment in `pages/music.css` raised and
       nobody answered: does `container-type: size` make this card the
       containing block for a `position: fixed` descendant? That is what the
       sheet's `inline-size` was protecting, and `createTile`'s inline stamp
       took it away. Asked of the live card rather than argued from the
       spec — a fixed box inside it must still land at the viewport origin. */
    const musicCard = document.querySelector('.hd-musiccard');
    const probe = document.createElement('div');
    probe.style.cssText = 'position:fixed;top:0;left:0;width:4px;height:4px';
    musicCard.append(probe);
    const fixedAt = probe.getBoundingClientRect();
    const fixedProbe = { x: Math.round(fixedAt.x), y: Math.round(fixedAt.y) };
    probe.remove();

    return {
      nav: read('.hd-tile--nav'),
      energy: read('.hd-tile--energy'),
      music: read('.hd-musiccard'),
      recipes: read('.hd-recipeshost'),
      mediaCenter: read('.hd-mc'),
      fixedProbe,
    };
  });

  // Contained by the tile, named by the sheet — both roots.
  expect(seen.nav.containerType).toBe('size');
  expect(seen.energy.containerType).toBe('size');
  expect(seen.nav.containerName.split(/\s+/)).toContain('hd-nav-tile');
  expect(seen.energy.containerName.split(/\s+/)).toContain('hd-tile');
  // The measurement they went without: a rung, stamped from the box they got.
  expect(seen.nav.rung).not.toBe('');
  expect(seen.energy.rung).not.toBe('');
  // Neither has an entity, and neither wears the entity treatment.
  expect(seen.energy.role).toBeNull();
  expect(seen.energy.ariaDisabled).toBeNull();
  expect(seen.nav.ariaDisabled).toBeNull();
  expect(seen.nav.unavailable).toBe(false);
  expect(seen.energy.unavailable).toBe(false);
  // The card IS the control, so the role is on the root, and it is a <div>.
  expect(seen.nav.tag).toBe('DIV');
  expect(seen.nav.role).toBe('button');
  // `min(var(--hd-tile-icon), 100cqw)` still resolves against the nav tile.
  expect(seen.nav.iconW).toBeLessThanOrEqual(seen.nav.innerW);

  /* All five roots, not two. Each is a size container with the name its own
     stylesheet declares — `hd-recipewin` in particular, the query that had
     sat in `pages/recipes.css` since the file was written and had never once
     run because nobody declared the container it names. */
  for (const [name, root] of [['music', seen.music], ['recipes', seen.recipes], ['media-center', seen.mediaCenter]]) {
    expect(root.containerType, `${name} is a size container`).toBe('size');
    expect(root.rung, `${name} takes a rung`).not.toBe('');
    expect(root.ariaDisabled, `${name} has no entity treatment`).toBeNull();
    expect(root.unavailable, `${name} has no entity treatment`).toBe(false);
  }
  expect(seen.music.containerName.split(/\s+/)).toContain('hd-musicwin');
  expect(seen.recipes.containerName.split(/\s+/)).toContain('hd-recipewin');
  // `container-type: size` does not make the music card a containing block
  // for its fixed descendants, so the reason `pages/music.css` gave for
  // asking for `inline-size` does not survive the measurement.
  expect(seen.fixedProbe).toEqual({ x: 0, y: 0 });
});
