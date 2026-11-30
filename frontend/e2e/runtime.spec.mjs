/**
 * End-to-end: the M1 exit gate in a real browser.
 *
 * "Tier-1 widgets control real entities on mock HA" and the tap→service→state
 * loop, plus latency (NFR-4), the fallback guarantee (FR-W-3), more-info
 * (FR-W-4), XSS (FR-SEC-6), and offline-first boot (NFR-5).
 *
 * Everything is real except Home Assistant: a live uvicorn, the built runtime
 * bundle, one upstream HA WebSocket, and Chromium.
 */

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';

let ha;
let backend;

// Authored on the ladder's 8-column wall grid (#99), from row 2 down — the
// first two rows belong to the chrome band every board wears (`ensureChrome`/
// `chromeRows`). The original table carried the pre-ladder 24-column
// coordinates (x=8, a w=5 spill), so on a real 8-column profile the overlap
// guard wrapped and cascaded the cards, and the shopping list — with the input
// the keyboard trio needs — landed below the fold.
const DASHBOARD = {
  id: 'kitchen',
  name: 'Kitchen',
  profile_id: 'pi-15in-1080p',
  pages: [
    {
      id: 'home',
      name: 'Home',
      widgets: [
        {
          id: 'light1', type: 'light', x: 0, y: 2, w: 4, h: 3,
          config: { entity_id: 'light.kitchen_main' },
          actions: { tap: { action: 'toggle' }, hold: { action: 'more-info' } },
        },
        {
          id: 'kettle', type: 'toggle', x: 4, y: 2, w: 4, h: 2,
          config: { entity_id: 'switch.kitchen_kettle' },
          actions: { tap: { action: 'toggle' } },
        },
        {
          id: 'temp', type: 'sensor', x: 4, y: 4, w: 4, h: 2,
          config: { entity_id: 'sensor.bedroom_temperature', prominent: true },
        },
        // Five rows: the fit pass sheds a cover's controls before it lets them
        // collide, and at three rows the drag surface and the button strip do
        // not fit under the header — the slider test needs the full face.
        {
          id: 'garage', type: 'cover', x: 0, y: 5, w: 4, h: 5,
          config: { entity_id: 'cover.garage_door' },
        },
        {
          id: 'obscure', type: 'entity', x: 4, y: 6, w: 4, h: 2,
          config: { entity_id: 'person.sam' },
        },
        { id: 'clock1', type: 'clock', x: 4, y: 8, w: 4, h: 2, config: {} },
        // No `actions`: the point of this one is the *default* gesture map, and
        // `light1` above pins hold to more-info explicitly.
        {
          id: 'light2', type: 'light', x: 0, y: 10, w: 4, h: 3,
          config: { entity_id: 'light.kitchen_under_cabinet' },
        },
        {
          id: 'shopping', type: 'todo', x: 4, y: 10, w: 4, h: 5,
          config: { entity_id: 'todo.shopping' },
        },
      ],
    },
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

async function openDashboard(page) {
  // Pinned to early afternoon: run at night, the board enters its night phase
  // and three of these tests failed on a rearranged screen — reds that tracked
  // the wall clock, not the diff under test (the suite's oldest false alarm).
  await page.clock.install({ time: new Date('2026-01-15T13:00:00') });
  await page.goto(`${backend.baseUrl}/dashboards/kitchen`);
  await expect(page.locator('[data-widget-id="light1"]')).toBeVisible();
}

test('renders the published dashboard with live state', async ({ page }) => {
  await openDashboard(page);

  await expect(page.locator('[data-widget-id="light1"]')).toContainText('Kitchen Main');
  await expect(page.locator('[data-widget-id="kettle"]')).toContainText('Kettle');
  await expect(page.locator('[data-widget-id="temp"]')).toContainText('68.4');
  await expect(page.locator('[data-widget-id="clock1"] .hd-clock__time')).not.toBeEmpty();

  // The canvas is sized to the device profile, 1:1 (FR-B-2/B-3).
  const width = await page.locator('.hd-canvas').evaluate((node) =>
    getComputedStyle(node).getPropertyValue('--hd-width'),
  );
  expect(width.trim()).toBe('1920px');
});

test('tap → service call → state update round trip (FR-HA-4)', async ({ page }) => {
  await openDashboard(page);

  const kettle = page.locator('[data-widget-id="kettle"] .hd-tile');
  await expect(kettle).not.toHaveClass(/is-on/);

  await kettle.click();

  // The call reached HA through the backend's single socket.
  //
  // Filtered rather than taken as `[0]`: other widgets on the page make their
  // own calls on mount — a to-do list fetches its items through
  // `todo.get_items` — and whichever happens to land first is not this test's
  // business.
  await expect
    .poll(
      async () =>
        (await ha.serviceCalls()).filter((entry) => entry.domain === 'switch').length,
      { timeout: 5000 },
    )
    .toBeGreaterThan(0);
  const [call] = (await ha.serviceCalls()).filter((entry) => entry.domain === 'switch');
  expect(call.service).toBe('toggle');
  expect(call.target.entity_id).toBe('switch.kitchen_kettle');

  // And the resulting state change comes back down and repaints.
  await ha.setState('switch.kitchen_kettle', 'on');
  await expect(kettle).toHaveClass(/is-on/, { timeout: 5000 });
});

test('state change reaches the screen within the NFR-4 budget', async ({ page }) => {
  await openDashboard(page);
  const value = page.locator('[data-widget-id="temp"] .hd-sensor__value');
  await expect(value).toContainText('68.4');

  const started = Date.now();
  await ha.setState('sensor.bedroom_temperature', '71.2');
  await expect(value).toContainText('71.2', { timeout: 3000 });
  const elapsed = Date.now() - started;

  expect(elapsed, `update took ${elapsed}ms`).toBeLessThan(500);
});

test('only the affected widget repaints (FR-HA-3)', async ({ page }) => {
  await openDashboard(page);

  // Tag the untouched widget so we can prove its DOM was not replaced.
  await page.locator('[data-widget-id="kettle"]').evaluate((node) => {
    node.dataset.marker = 'original';
  });

  await ha.setState('sensor.bedroom_temperature', '73.5');
  await expect(page.locator('[data-widget-id="temp"]')).toContainText('73.5');

  await expect(page.locator('[data-widget-id="kettle"]')).toHaveAttribute(
    'data-marker',
    'original',
  );
});

test('drag-to-dim does not spam service calls (FR-W-2)', async ({ page }) => {
  await openDashboard(page);

  const tile = page.locator('[data-widget-id="light1"] .hd-tile');
  const box = await tile.boundingBox();

  const started = Date.now();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height - 8);
  await page.mouse.down();
  // A slow, deliberate drag: ~40 movements.
  for (let step = 0; step < 40; step += 1) {
    await page.mouse.move(
      box.x + box.width / 2,
      box.y + box.height - 8 - step * (box.height / 50),
    );
    await page.waitForTimeout(20);
  }
  await page.mouse.up();
  const dragMs = Date.now() - started;
  await page.waitForTimeout(300);

  const calls = (await ha.serviceCalls()).filter((call) => call.service === 'turn_on');
  // FR-W-2 is a *rate*: "<=1 call/150ms". Asserting a fixed count would encode
  // an assumption about wall-clock that does not hold when the machine is
  // busy — a slower drag legitimately produces more calls. So the budget is
  // derived from how long the drag actually took, plus the leading and
  // trailing calls the rate limiter always emits.
  const allowed = Math.ceil(dragMs / 150) + 2;
  expect(
    calls.length,
    `${calls.length} calls for a ${dragMs}ms drag (budget ${allowed})`,
  ).toBeLessThanOrEqual(allowed);
  expect(calls.length).toBeGreaterThan(0);
  // The last call carries where the finger actually stopped.
  expect(calls.at(-1).service_data.brightness).toBeGreaterThan(0);
});

test('holding a light opens its detail screen, not more-info (FR-W-2)', async ({ page }) => {
  await openDashboard(page);

  // The three gestures share one surface, and this one was silently broken for
  // as long as the dimmer had existed: the light sets a hold-opens-the-dimmer
  // default at render, `updateTile` reassigns the element's live context, and
  // `render` itself triggers the first update. So the default never survived
  // to the first touch and every hold fell through to more-info.
  const tile = page.locator('[data-widget-id="light2"] .hd-tile');
  const box = await tile.boundingBox();

  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  // Longer than HOLD_MS, without moving — movement would turn it into a dim.
  await page.waitForTimeout(900);
  await page.mouse.up();

  // The dimmer sheet has become a full detail screen: brightness as a ring,
  // plus colour and effects where the bulb has them. A sheet caps its height at
  // half the panel, which is exactly where a colour wheel does not fit.
  await expect(page.locator('.hd-detail')).toBeVisible();
  await expect(page.locator('.hd-ring')).toBeVisible();
  // The colour ring is what says this is the light's own screen rather than
  // the generic entity one; the v1 modal is gone from the runtime entirely.
  await expect(page.locator('.hd-moreinfo')).toHaveCount(0);
});

/**
 * The add form lives in the list's sheet now, not on the board face — the
 * tile is the artifact's compact grammar (icon, name, "3 items") and the
 * depth is behind a tap. So a keyboard test taps the tile first, exactly the
 * gesture a person at the wall makes.
 */
async function openShoppingInput(page) {
  await page.locator('[data-widget-id="shopping"] .hd-tile').click();
  const input = page.locator('.hd-sheet .hd-todo__input');
  await input.click();
  return input;
}

test('a text field brings up the on-screen keyboard (FR-P-1)', async ({ page }) => {
  await openDashboard(page);

  // A wall panel has no keys. Focusing any text field on it has to produce a
  // keyboard, or the field may as well not be there.
  const input = await openShoppingInput(page);
  await expect(page.locator('.hd-kbd')).toBeVisible();

  const key = (label) => page.locator(`.hd-kbd__key[aria-label="${label}"]`);
  for (const letter of ['m', 'i', 'l', 'k']) await key(letter).click();

  await expect(input).toHaveValue('milk');
});

test('the keyboard does not steal focus from the field (FR-P-1)', async ({ page }) => {
  await openDashboard(page);

  const input = await openShoppingInput(page);
  await page.locator('.hd-kbd__key[aria-label="a"]').click();

  // The classic virtual-keyboard failure: the first key focuses the button,
  // the field blurs, and every key after it goes nowhere. One letter arriving
  // proves nothing; the second one does.
  await page.locator('.hd-kbd__key[aria-label="b"]').click();
  await expect(input).toHaveValue('ab');
  await expect(input).toBeFocused();
});

test('Enter submits, and the keyboard gets out of the way (FR-P-1)', async ({ page }) => {
  await openDashboard(page);

  await openShoppingInput(page);
  await page.locator('.hd-kbd__key[aria-label="a"]').click();
  await page.locator('.hd-kbd__key[aria-label="Enter"]').click();

  await expect(page.locator('.hd-kbd')).toHaveCount(0);
});

test('generic fallback renders an entity with no bespoke widget (FR-W-3)', async ({ page }) => {
  await openDashboard(page);
  const fallback = page.locator('[data-widget-id="obscure"]');
  await expect(fallback).toContainText('Sam');
  await expect(fallback).toContainText('Home');
});

test('the entity detail screen shows controls, history and logbook (FR-W-4)', async ({ page }) => {
  await openDashboard(page);

  // Hold a cover — a domain with no bespoke screen of its own, so it lands on
  // the generic detail screen that replaced the more-info modal.
  const tile = page.locator('[data-widget-id="garage"] .hd-tile');
  const box = await tile.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 10);
  await page.mouse.down();
  await page.waitForTimeout(700);
  await page.mouse.up();

  const detail = page.locator('.hd-detail');
  await expect(detail).toBeVisible();
  // The friendly name, and the domain's hue — never the raw entity id.
  await expect(detail.locator('h2')).toContainText('Garage');
  await expect(detail).toHaveAttribute('data-domain', 'cover');
  await expect(detail).not.toContainText('cover.garage_door');

  // Domain controls, present immediately.
  await expect(detail.getByRole('button', { name: 'Close' }).first()).toBeVisible();
  await expect(detail.locator('.hd-controls')).toBeVisible();

  // History and logbook fill in behind their placeholders.
  await expect(detail.locator('.hd-entity__history svg, .hd-entity__history p'))
    .toBeVisible({ timeout: 8000 });
  await expect(detail.locator('.hd-entity__logbook')).toBeVisible({ timeout: 8000 });

  // The attributes survive as a diagnostic, folded shut — never the face.
  const fold = detail.locator('.hd-entity__details');
  await expect(fold).toBeVisible();
  await expect(fold.locator('.hd-attrs')).toBeHidden();

  // It must never trap the panel (FR-R-5's spirit).
  await page.keyboard.press('Escape');
  await expect(detail).toBeHidden();
});

test('cover position slider controls the entity', async ({ page }) => {
  // A positional cover: OPEN|CLOSE|SET_POSITION|STOP. The mock's garage
  // declares no supported_features, and a cover without SET_POSITION is a
  // press card by design (icons read faster than three buttons; a garage has
  // no 40%) — the slider under test only exists on covers that can seek.
  // `set_state` replaces the attribute dict, so the pristine name and class
  // ride along.
  await ha.setState('cover.garage_door', 'closed', {
    friendly_name: 'Garage Door',
    device_class: 'garage',
    current_position: 0,
    supported_features: 15,
  });
  await openDashboard(page);

  const slider = page.locator('[data-widget-id="garage"] .hd-slider');
  const box = await slider.boundingBox();
  await page.mouse.click(box.x + box.width * 0.6, box.y + box.height / 2);

  await expect
    .poll(async () => (await ha.serviceCalls()).some((c) => c.service === 'set_cover_position'))
    .toBe(true);
});

test('XSS via a friendly name does not execute (FR-SEC-6)', async ({ page }) => {
  await openDashboard(page);

  let dialogAppeared = false;
  page.on('dialog', async (dialog) => {
    dialogAppeared = true;
    await dialog.dismiss();
  });
  await page.evaluate(() => {
    window.__pwned = false;
  });

  await ha.setState('sensor.bedroom_temperature', '70', {
    friendly_name: '<img src=x onerror="window.__pwned=true">',
    unit_of_measurement: '<script>window.__pwned=true</script>',
  });

  await expect(page.locator('[data-widget-id="temp"]')).toContainText('<img src=x');
  expect(await page.evaluate(() => window.__pwned)).toBe(false);
  expect(dialogAppeared).toBe(false);
  expect(await page.locator('[data-widget-id="temp"] img').count()).toBe(0);
});

test('unavailable entity degrades rather than blanking (FR-HA-9)', async ({ page }) => {
  await openDashboard(page);

  await ha.setState('switch.kitchen_kettle', 'unavailable');
  const kettle = page.locator('[data-widget-id="kettle"] .hd-tile');
  await expect(kettle).toHaveClass(/is-unavailable/, { timeout: 5000 });
  await expect(kettle).toContainText('Unavailable');
  // Still shows its name — not a blank tile.
  await expect(kettle).toContainText('Kettle');
});

test('boots from cache when the socket is unavailable (NFR-5, FR-R-6)', async ({ page }) => {
  await openDashboard(page);
  await expect(page.locator('[data-widget-id="light1"]')).toContainText('Kitchen Main');

  // Sever the panel's socket and reload. `route()` only covers HTTP, so the
  // WebSocket needs routeWebSocket to actually be blocked.
  await page.routeWebSocket('**/ws/panel*', (ws) => ws.close());
  await page.reload();

  // The dashboard still paints, from cache, with no live connection.
  await expect(page.locator('[data-widget-id="light1"]')).toContainText('Kitchen Main');
  await expect(page.locator('[data-widget-id="temp"]')).toContainText('68.4');
  await expect(page.locator('.hd-status')).toContainText(/last known state|Reconnecting/);
});

test('template output renders as text, never as markup (FR-SEC-6)', async ({ page }) => {
  // The focused adversarial item for templates. The backend deliberately does not
  // strip markup — the guarantee lives here, at the point of insertion.
  const payload = '<img src=x onerror="window.__pwned=true"><script>window.__pwned=true</script>';

  await backend.publishDashboard({
    id: 'tpl',
    name: 'Template Test',
    profile_id: 'pi-15in-1080p',
    pages: [
      {
        id: 'home',
        name: 'Home',
        widgets: [
          { id: 'tpl1', type: 'template', x: 0, y: 0, w: 8, h: 3,
            config: { template: payload, name: 'Injected' } },
        ],
      },
    ],
  });

  let dialogAppeared = false;
  page.on('dialog', async (dialog) => {
    dialogAppeared = true;
    await dialog.dismiss();
  });

  await page.goto(`${backend.baseUrl}/dashboards/tpl`);
  const tile = page.locator('[data-widget-id="tpl1"]');
  await expect(tile).toBeVisible();

  // The payload is displayed as characters…
  await expect(tile.locator('.hd-template__output')).toContainText('<img src=x', {
    timeout: 10000,
  });
  // …and produced no elements and no execution.
  expect(await tile.locator('img').count()).toBe(0);
  expect(await tile.locator('script').count()).toBe(0);
  expect(await page.evaluate(() => window.__pwned)).toBeUndefined();
  expect(dialogAppeared).toBe(false);
});

test('unauthenticated access is denied (FR-SEC-2)', async ({ browser }) => {
  const clean = await browser.newContext(); // no cookies
  const page = await clean.newPage();
  const response = await page.goto(`${backend.baseUrl}/dashboards/kitchen`);
  expect(response.status()).toBe(401);
  await clean.close();
});

/**
 * The now-playing dock.
 *
 * Chrome rather than a widget, which is the part worth an end-to-end test: it
 * is wired to the connection's own state stream, not to the renderer, so a unit
 * test of the bar itself proves nothing about whether the panel ever calls it.
 */
test('a playing speaker docks a now-playing bar, and makes room for it', async ({ page }) => {
  await openDashboard(page);

  const dock = page.locator('.hd-dock');
  await expect(dock).toBeVisible();
  await expect(dock).toContainText('Living Room');
  // A fixed bar over a fixed grid covers the bottom row of tiles unless the
  // canvas pads for it.
  await expect(page.locator('.hd-root')).toHaveClass(/has-dock/);

  // And it leaves when the music does.
  await ha.setState('media_player.living_room', 'idle');
  await expect(dock).toBeHidden();
  await expect(page.locator('.hd-root')).not.toHaveClass(/has-dock/);
});

test('the dock pauses without opening anything, and opens when its bar is pressed', async ({ page }) => {
  await openDashboard(page);
  await expect(page.locator('.hd-dock')).toBeVisible();

  await page.locator('.hd-dock__play').click();
  // Pausing is the one thing you should never have to open a screen for.
  await expect(page.locator('.hd-detail')).toHaveCount(0);

  await page.locator('.hd-dock__open').click();
  await expect(page.locator('.hd-detail')).toBeVisible();
  await expect(page.locator('.hd-speakers, .hd-detail__note')).toBeVisible();
});

test('a profile\'s scale reaches the design tokens', async ({ page }) => {
  /**
   * It never did.
   *
   * `--hd-touch-min` and the fonts are declared at `:root` as
   * `calc(<px> * var(--hd-scale))`. A custom property is substituted where it
   * is *declared*, so those resolved against `:root`'s own scale of 1 and what
   * inherited down the tree was an already-computed `44px`. The renderer set
   * the real scale on the canvas — below the point where the arithmetic had
   * happened.
   *
   * So `profile.scale` moved nothing that mattered for touch. A 7-inch desk
   * panel at scale 2.2 had large tile icons, because those rules spell out
   * `var(--hd-scale)` on the element itself, and a 48px play button in its
   * dock, because that one asked for the token.
   */
  await page.goto(`${backend.baseUrl}/dashboards/${DASHBOARD.id}`);
  await expect(page.locator('.hd-tile').first()).toBeVisible();

  const applied = await page.evaluate(() => {
    document.documentElement.style.setProperty('--hd-scale', '2');
    const root = getComputedStyle(document.documentElement);
    return {
      touch: root.getPropertyValue('--hd-touch-min').trim(),
      font: root.getPropertyValue('--hd-font').trim(),
    };
  });

  // Resolved against the scale that was set, not against the stylesheet's 1.
  expect(applied.touch).toContain('2');
  expect(applied.font).toContain('2');
});


/**
 * FR-SEC-5 on the glass. The server derives which entities a board guards
 * (`control_scope`) and verifies the PIN; the runtime's only job is to ask.
 * Three presses on one lock: an empty PIN goes nowhere, a wrong one is
 * refused server-side and asked for again exactly once, the right one
 * reaches Home Assistant as a single `lock.unlock`.
 */
test('a PIN-guarded lock asks for the PIN, and the server checks it (FR-SEC-5)', async ({ page }) => {
  await backend.publishDashboard({
    id: 'pinned',
    name: 'Pinned',
    profile_id: 'pi-15in-1080p',
    pages: [
      {
        id: 'home',
        name: 'Home',
        widgets: [
          {
            id: 'door', type: 'lock', x: 0, y: 2, w: 4, h: 3,
            config: { entity_id: 'lock.front_door' },
            actions: { tap: { action: 'toggle', require_pin: true } },
          },
        ],
      },
    ],
  });
  const set = await backend.api('PUT', '/api/auth/pin', { pin: '246810' });
  expect(set.ok).toBe(true);
  const lockCalls = async () => (await ha.serviceCalls()).filter((call) => call.domain === 'lock');

  try {
    await page.clock.install({ time: new Date('2026-01-15T13:00:00') });
    await page.goto(`${backend.baseUrl}/dashboards/pinned`);
    const tile = page.locator('[data-widget-id="door"] .hd-tile');
    await expect(tile).toBeVisible();
    const pin = page.locator('.hd-confirm__pin');
    // Submitted with Enter, as a finger on the glass would: typing into the
    // field raises the panel's on-screen keyboard (FR-P-1), which sits over
    // the dialog's own buttons.
    const submit = () => pin.press('Enter');

    // An empty PIN is a cancel: nothing leaves the panel.
    await tile.click();
    await expect(pin).toBeVisible();
    await submit();
    await expect(pin).toHaveCount(0);
    await page.waitForTimeout(500);
    expect(await lockCalls()).toEqual([]);

    // A wrong PIN is refused by the server. A call that already carried a
    // PIN is never re-prompted (that is what keeps the retry from looping),
    // so the refusal lands as the tile's ordinary error toast — and nothing
    // reaches HA.
    await tile.click();
    await pin.fill('000000');
    await submit();
    await expect(page.locator('.hd-toast--error')).toContainText('requires a PIN');
    await expect(page.locator('.hd-confirm')).toHaveCount(0);
    expect(await lockCalls()).toEqual([]);

    // The right PIN unlocks: exactly one lock.unlock reaches HA.
    await tile.click();
    await pin.fill('246810');
    await submit();
    await expect.poll(async () => (await lockCalls()).length, { timeout: 5000 }).toBe(1);
    const [call] = await lockCalls();
    expect(call.service).toBe('unlock');
    expect(call.target.entity_id).toBe('lock.front_door');
  } finally {
    await backend.api('DELETE', '/api/auth/pin');
  }
});
