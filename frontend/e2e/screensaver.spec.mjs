/**
 * Screensaver, in a real browser — FR-R-5, and the browser half of
 * FR-P-2.
 *
 * The property under test is a safety one and it is entirely about *event
 * ordering*: on a dark panel, the tap that wakes the screen must not also reach
 * the widget underneath. Walk up to a bedroom panel at 2am, tap it to see the
 * time, and unlock the front door because that is what was under your finger.
 *
 * jsdom implements capture phase, so the unit test passes there — but this
 * project has already been bitten once by a handler bug that only a real
 * browser surfaced, and real pointer events are exactly the area where jsdom's
 * model and Chromium's diverge.
 */

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';

let ha;
let backend;
let panelToken;

const DASHBOARD = {
  id: 'saver',
  name: 'Screensaver Test',
  profile_id: 'pi-15in-1080p',
  pages: [
    {
      id: 'home',
      name: 'Home',
      widgets: [
        {
          id: 'lock1', type: 'toggle', x: 0, y: 0, w: 6, h: 3,
          config: { entity_id: 'switch.kitchen_kettle' },
          actions: { tap: { action: 'toggle' } },
        },
      ],
    },
  ],
};

const SLEEP_RULE = {
  id: 'sleep-blackout',
  name: 'Blackout when asleep',
  trigger: { type: 'entity_state', entity_id: "input_boolean.sleep_state", to: 'on' },
  action: { type: 'set_screensaver' },
  scope: { kind: 'panel', panel_id: 'saver-panel' },
  cooldown: 0,
};

const AMBIENT_RULE = {
  id: 'sleep-ambient',
  name: 'Rest when idle',
  trigger: { type: 'entity_state', entity_id: 'input_boolean.rest_state', to: 'on' },
  action: { type: 'set_screensaver', label: 'ambient' },
  scope: { kind: 'panel', panel_id: 'saver-panel' },
  cooldown: 0,
};

const FRAME_RULE = {
  id: 'sleep-photos',
  name: 'Picture frame when framed',
  trigger: { type: 'entity_state', entity_id: 'input_boolean.frame_state', to: 'on' },
  action: { type: 'set_screensaver', label: 'photos' },
  scope: { kind: 'panel', panel_id: 'saver-panel' },
  cooldown: 0,
};

/** A 1x1 PNG — the smallest thing the upload sniff will accept as a photo. */
const TINY_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQAB'
  + 'pfZFQAAAAABJRU5ErkJggg==',
  'base64',
);

const WAKE_RULE = {
  id: 'sleep-wake',
  name: 'Wake when awake',
  trigger: { type: 'entity_state', entity_id: "input_boolean.sleep_state", to: 'off' },
  action: { type: 'wake_screen' },
  scope: { kind: 'panel', panel_id: 'saver-panel' },
  cooldown: 0,
};

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  await backend.publishDashboard(DASHBOARD);
  panelToken = await backend.createPanel('saver-panel', {
    name: 'Screensaver Panel',
    dashboardId: 'saver',
  });
  await backend.saveRule(SLEEP_RULE);
  await backend.saveRule(AMBIENT_RULE);
  await backend.saveRule(WAKE_RULE);
  await backend.saveRule(FRAME_RULE);

  // One photo in the album, uploaded the way the admin card does it —
  // multipart, so not through the JSON `api` helper.
  const form = new FormData();
  form.append('file', new Blob([TINY_PNG], { type: 'image/png' }), 'e2e.png');
  form.append('label', 'e2e');
  const uploaded = await fetch(`${backend.baseUrl}/api/photos`, {
    method: 'POST',
    headers: { Cookie: backend.cookies, 'X-CSRF-Token': backend.csrfToken },
    body: form,
  });
  if (!uploaded.ok) throw new Error(`photo upload failed: ${uploaded.status}`);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async () => {
  await ha.reset();
  // A rule-driven face outlives the page that showed it: the scheduler holds
  // it as the applied target (rules go through `ScreenScheduler.force` now),
  // so a fresh page connecting after a test that ended resting is put straight
  // back to rest by the connect-time resend. Each test therefore starts the
  // way a household ends a rest — with the wake rule.
  await ha.setState('input_boolean.sleep_state', 'on');
  await ha.setState('input_boolean.sleep_state', 'off');
  await new Promise((resolve) => setTimeout(resolve, 300));
});

/** Opens as the *panel*, not as an admin — directives only route to panels. */
async function openPanel(page) {
  // The panel's chrome — the dock, the resting screen — is scoped from the
  // entity registry at connect time, so a panel that connects before the first
  // registry sync gets a thinner one. Real panels have been up for hours; a
  // test opens one milliseconds after boot, and without this it is racing.
  await expect(async () => {
    const status = await (await backend.api('GET', '/api/ha/status')).json();
    expect(status.registry_synced).toBe(true);
  }).toPass({ timeout: 10000 });

  // Pinned to early afternoon for the same reason as runtime.spec: at night
  // the board's own phase rearranges the screen under the test's feet.
  await page.clock.install({ time: new Date('2026-01-15T13:00:00') });
  await page.goto(
    `${backend.baseUrl}/dashboards/saver?token=${encodeURIComponent(panelToken)}`,
  );
  await expect(page.locator('[data-widget-id="lock1"]')).toBeVisible();
}

/** Where an element is, even under the saver: the board keeps its boxes but
 *  is `visibility: hidden` there (the rest gate), and Playwright's
 *  boundingBox() answers null for a hidden element. */
async function rectOf(page, selector) {
  return page.locator(selector).evaluate((node) => {
    const r = node.getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height };
  });
}

test('a sleep rule blacks out the page, not just the backlight', async ({ page }) => {
  await openPanel(page);
  await ha.setState('input_boolean.sleep_state', 'on');

  const layer = page.locator('.hd-screensaver');
  await expect(layer).toBeVisible({ timeout: 5000 });
  // True black over everything, including any overlay (FR-R-5).
  const background = await layer.evaluate((node) => getComputedStyle(node).backgroundColor);
  expect(background).toBe('rgb(0, 0, 0)');
});

test('the waking tap does not reach the widget underneath', async ({ page }) => {
  // This one proves the *covering*: a real click hit-tests to the screensaver
  // layer, not the tile. The capture-phase swallow is proved separately below,
  // because a full-screen overlay would pass this test on its own.
  await openPanel(page);
  await ha.setState('input_boolean.sleep_state', 'on');
  await expect(page.locator('.hd-screensaver')).toBeVisible({ timeout: 5000 });

  const callsBefore = (await ha.serviceCalls()).length;

  // Tap exactly where the toggle is. Nothing must happen but the wake.
  const box = await rectOf(page, '[data-widget-id="lock1"]');
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);

  await expect(page.locator('.hd-screensaver')).toBeHidden();
  // Give a stray call time to arrive rather than asserting on an empty window.
  await expect
    .poll(async () => (await ha.serviceCalls()).length, { timeout: 1500 })
    .toBe(callsBefore);
});

test('the second tap does work — waking does not leave the panel deaf', async ({ page }) => {
  await openPanel(page);
  await ha.setState('input_boolean.sleep_state', 'on');
  await expect(page.locator('.hd-screensaver')).toBeVisible({ timeout: 5000 });

  const tile = page.locator('[data-widget-id="lock1"] .hd-tile');
  const box = await rectOf(page, '[data-widget-id="lock1"] .hd-tile');
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(page.locator('.hd-screensaver')).toBeHidden();

  await tile.click();
  await expect
    .poll(async () => (await ha.serviceCalls()).length, { timeout: 5000 })
    .toBeGreaterThan(0);
});

test('a wake rule exits the screensaver without a touch', async ({ page }) => {
  await openPanel(page);
  await ha.setState('input_boolean.sleep_state', 'on');
  await expect(page.locator('.hd-screensaver')).toBeVisible({ timeout: 5000 });

  await ha.setState('input_boolean.sleep_state', 'off');
  await expect(page.locator('.hd-screensaver')).toBeHidden({ timeout: 5000 });
});


test('an event that bypasses hit-testing is still swallowed', async ({ page }) => {
  // The covering layer is not the whole defense. A synthesized event dispatched
  // straight at the tile skips hit-testing entirely — which is what a stray
  // keystroke, a switch-access device, or an assistive tech click does. Only
  // the capture-phase listener stops those.
  await openPanel(page);
  await ha.setState('input_boolean.sleep_state', 'on');
  await expect(page.locator('.hd-screensaver')).toBeVisible({ timeout: 5000 });

  const callsBefore = (await ha.serviceCalls()).length;
  await page.locator('[data-widget-id="lock1"] .hd-tile').dispatchEvent('pointerdown');
  await page.locator('[data-widget-id="lock1"] .hd-tile').dispatchEvent('click');

  await expect(page.locator('.hd-screensaver')).toBeHidden();
  await expect
    .poll(async () => (await ha.serviceCalls()).length, { timeout: 1500 })
    .toBe(callsBefore);
});

test('a keypress wakes it and is not delivered to the page', async ({ page }) => {
  await openPanel(page);
  await ha.setState('input_boolean.sleep_state', 'on');
  await expect(page.locator('.hd-screensaver')).toBeVisible({ timeout: 5000 });

  const seen = await page.evaluate(() => {
    const received = [];
    document.addEventListener('keydown', (event) => received.push(event.key));
    return new Promise((resolve) => {
      setTimeout(() => resolve(received), 400);
      // Fired after the listener is attached; the capture handler on the same
      // target must stop it before this bubble-phase listener sees it.
      queueMicrotask(() =>
        document.body.dispatchEvent(
          new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }),
        ),
      );
    });
  });

  expect(seen).toEqual([]);
  await expect(page.locator('.hd-screensaver')).toBeHidden();
});


/**
 * The resting screen, reached the way a user would ask for it.
 *
 * The existing tests here assert that *a* screensaver appears; none of them
 * asked for the ambient one. Which is how `set_screensaver` came to accept only
 * `black` and `clock` and silently give a black screen to anyone asking for the
 * most-designed surface in the product.
 */
test('a rule can ask for the resting screen, and gets it', async ({ page }) => {
  await openPanel(page);
  await ha.setState('input_boolean.rest_state', 'on');

  await expect(page.locator('.hd-screensaver')).toBeVisible({ timeout: 5000 });
  const ambient = page.locator('.hd-ambient');
  await expect(ambient).toBeVisible();

  // The composition, not just the layer: a clock, and who is home by name.
  await expect(ambient.locator('.hd-ambient__time')).not.toBeEmpty();
  await expect(ambient.locator('.hd-ambient__people')).toContainText(/home/i);
});

test('a rule can turn the wall into a picture frame', async ({ page }) => {
  // The whole photos path in one pass: the rule's label survives the engine
  // (SCREENSAVER_MODES), the runtime mounts the frame, the manifest is
  // fetched with the panel's own credentials, and the photo actually paints —
  // shown by class, because [hidden] would kill the cross-fade.
  await openPanel(page);
  await ha.setState('input_boolean.frame_state', 'on');

  await expect(page.locator('.hd-screensaver--photos')).toBeVisible({ timeout: 5000 });
  const shown = page.locator('.hd-photoframe__img.is-shown');
  await expect(shown).toHaveAttribute('src', /\/api\/photos\/ph_[0-9a-f]+\/file\?v=1/, {
    timeout: 5000,
  });
  // The corner clock is painting over the photo.
  await expect(page.locator('.hd-photoframe__time')).not.toBeEmpty();
});

test('the resting screen shows faces, and falls back to initials', async ({ page }) => {
  await openPanel(page);
  await ha.setState('input_boolean.rest_state', 'on');
  await expect(page.locator('.hd-ambient')).toBeVisible({ timeout: 5000 });

  // Nobody has uploaded a photograph in this fixture, so every face is
  // initials — which is the path that has to work on a fresh install.
  const faces = page.locator('.hd-ambient__face');
  await expect(faces.first()).toBeVisible();
  await expect(faces.first()).toHaveText(/^[A-Z]{1,2}$/);
});

/**
 * The board under the resting face — MEASURED on the kitchen, 2026-09-15.
 *
 * `document.getAnimations()` while resting listed four running CSS
 * animations on weather-glyph SVG transforms beneath the opaque ambient face:
 * main-thread animations, ~180 BeginMainFrame/Commit a second, the renderer
 * at 20-28% of a core for seven hours, and a swapchain kept rotating under
 * the resting clock — which is what let its stale minute keep coming back.
 * Nothing observed the board under the saver in a real browser; jsdom cannot
 * pause an animation or count a commit, so these run here.
 *
 * The mock house has no weather entity, so the glyph markup is injected: the
 * SELECTOR is what is under test (the rest gate in runtime.css), and the wall
 * census (e2e/rest-census.mjs) is the check against the real board.
 */
const WX_GLYPH = '<svg class="hd-wx" viewBox="0 0 48 48" width="48" height="48">'
  + '<g class="hd-wx__rays"><line x1="24" y1="2" x2="24" y2="8" /></g></svg>';

/* Main-thread frame work over a window, from a CDP trace. Headless Chromium
 * names the events differently from the kitchen's (BeginImplFrameToSend-
 * BeginMainFrame / MainFrame.Draw here; ProxyMain::BeginMainFrame / Commit
 * on the wall), so the family is matched. Begin/end pairs count once. */
const MAIN_FRAME = /^(?:Commit|ProxyMain::BeginMainFrame|BeginImplFrameToSendBeginMainFrame|MainFrame\.Draw|BeginMainThreadFrame)$/;
async function mainFrameWork(page, ms) {
  const cdp = await page.context().newCDPSession(page);
  const events = [];
  cdp.on('Tracing.dataCollected', ({ value }) => events.push(...value));
  await cdp.send('Tracing.start', {
    traceConfig: {
      includedCategories: [
        'devtools.timeline', 'disabled-by-default-devtools.timeline', 'cc', 'viz', 'benchmark',
      ],
    },
    transferMode: 'ReportEvents',
  });
  await page.waitForTimeout(ms);
  const done = new Promise((resolve) => cdp.once('Tracing.tracingComplete', resolve));
  await cdp.send('Tracing.end');
  await done;
  await cdp.detach();
  return events.filter((e) => MAIN_FRAME.test(e.name) && e.ph !== 'E').length;
}

const playStates = (locator) => locator.evaluate((n) => n.getAnimations().map((a) => a.playState));

/* This fixture's saver is rule-driven — rules/engine.py pushes
 * `bus.screensaver` around the screen scheduler — and the scheduler undoes
 * it: its first tick after the panel connected applies `awake` (the backend
 * log reads `panel_screen_target … target=awake` 3.8s after `rule_fired`;
 * the idle log reads `exit via: directive` at +4.3s with nothing on the
 * socket), and on a longer rest two heartbeats echoing `ambient` against
 * that target re-send it (`_check_shown`, seen at +303s across a five-minute
 * clock jump). The older tests never saw it because they look within a
 * second — and lose the race now and then. It is the backend's business
 * (reported with the rest-path work), not these measurements', which need
 * the rest to hold for a 3s trace and a five-minute drift: the server's
 * `off` is dropped on the way in for the test's duration. Everything else
 * passes untouched. */
async function holdTheRest(page) {
  await page.routeWebSocket(/\/ws\/panel/, (ws) => {
    const server = ws.connectToServer();
    ws.onMessage((message) => server.send(message));
    server.onMessage((message) => {
      try {
        const parsed = JSON.parse(message);
        if (parsed.type === 'screensaver' && (parsed.state === 'off' || parsed.state === false)) {
          return;
        }
      } catch {
        // Not a JSON frame of ours; pass it along.
      }
      ws.send(message);
    });
  });
}

test('the board under the resting screen neither paints nor animates', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await holdTheRest(page);
  await openPanel(page);
  await page.evaluate((glyph) => {
    const holder = document.createElement('div');
    holder.id = 'e2e-wx';
    holder.innerHTML = `${glyph}<span class="hd-weather__period-icon">${glyph}</span>`;
    document.querySelector('.hd-canvas').append(holder);
  }, WX_GLYPH);
  const rays = page.locator('#e2e-wx > svg .hd-wx__rays');
  const forecastRays = page.locator('#e2e-wx .hd-weather__period-icon .hd-wx__rays');

  // The rung: before the saver the bare glyph really turns and the renderer
  // really commits for it — otherwise the zeros below would prove nothing.
  expect(await playStates(rays)).toEqual(['running']);
  // The forecast row's copies are still, awake or not (runtime.css).
  expect(await playStates(forecastRays)).toEqual([]);
  expect(await mainFrameWork(page, 1000)).toBeGreaterThanOrEqual(30);
  await page.evaluate(() => {
    document.querySelector('[data-widget-id="lock1"]').__e2eStamp = 'before the rest';
  });
  // The tier controller samples the frame rate once, four seconds after the
  // hello and for 2.5s (index.js `tier.verify`): a rAF a frame that has
  // nothing to do with rest and, on a wall, ran hours ago. Run the page past
  // it so the trace below measures the rest and not the boot.
  await page.clock.runFor(7000);

  await ha.setState('input_boolean.rest_state', 'on');
  await expect(page.locator('.hd-ambient')).toBeVisible({ timeout: 5000 });

  const canvas = page.locator('.hd-canvas');
  expect(await canvas.evaluate((n) => getComputedStyle(n).visibility)).toBe('hidden');
  expect(await playStates(rays)).toEqual(['paused']);
  // Censused by target, not counted: an empty list, or the name of what runs.
  const runningOutside = await page.evaluate(() => document.getAnimations()
    .filter((a) => a.playState === 'running' && !a.effect?.target?.closest?.('.hd-screensaver'))
    .map((a) => {
      const target = a.effect?.target;
      const cls = target?.className?.baseVal ?? target?.className ?? '?';
      return `${a.animationName ?? a.transitionProperty ?? a.constructor.name} on ${cls}`;
    }));
  expect(runningOutside).toEqual([]);
  // The face paints on entry and again as the people store and the alert set
  // land in its first second, settling the wrap for five frames each time —
  // the ~26 events a trace started at once was counting. Measured after that,
  // as on a wall that has been resting for hours: 7 events in 3s here, none
  // of them a requested frame.
  await page.waitForTimeout(1500);
  expect(await mainFrameWork(page, 3000)).toBeLessThan(15);

  // Wake: the same board, the same elements, the glyph turning again.
  const box = await rectOf(page, '[data-widget-id="lock1"]');
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(page.locator('.hd-screensaver')).toBeHidden();
  expect(await canvas.evaluate((n) => getComputedStyle(n).visibility)).toBe('visible');
  expect(await page.evaluate(() =>
    document.querySelector('[data-widget-id="lock1"]').__e2eStamp)).toBe('before the rest');
  expect(await playStates(rays)).toEqual(['running']);
});

test('the resting clock does not travel', async ({ page }) => {
  // MEASURED: the drift anchors were percentages of a full-glass wrap, so on
  // 1920x1080 the clock hopped up to 86x70px every five minutes — "the time
  // and the screen bounce around". Pixels now, and a hop of at most 48.
  await page.setViewportSize({ width: 1920, height: 1080 });
  await holdTheRest(page);
  await openPanel(page);
  await ha.setState('input_boolean.rest_state', 'on');
  const time = page.locator('.hd-ambient__time');
  await expect(time).toBeVisible({ timeout: 5000 });
  const before = await time.boundingBox();

  await page.clock.runFor(5 * 60 * 1000 + 100);
  // The wrap's own transition is real time (6s), not the page clock's.
  await page.waitForTimeout(6500);
  const after = await time.boundingBox();

  const hop = Math.hypot(after.x - before.x, after.y - before.y);
  expect(hop).toBeGreaterThan(0);
  expect(hop).toBeLessThanOrEqual(50);
});

test('the resting clock turns over on the minute', async ({ page }) => {
  // MEASURED: a 20s tick armed when the face went up put the new minute on
  // the glass up to twenty seconds late. The boundary itself, now.
  await openPanel(page);
  await ha.setState('input_boolean.rest_state', 'on');
  const time = page.locator('.hd-ambient__time');
  await expect(time).toBeVisible({ timeout: 5000 });

  let toBoundary = await page.evaluate(() => 60_000 - (Date.now() % 60_000));
  if (toBoundary < 2000) {
    await page.clock.runFor(toBoundary + 1000);
    toBoundary = await page.evaluate(() => 60_000 - (Date.now() % 60_000));
  }
  const before = await time.textContent();
  await page.clock.runFor(toBoundary - 300);
  expect(await time.textContent()).toBe(before);
  await page.clock.runFor(600);
  expect(await time.textContent()).not.toBe(before);
});

test('the people row is styled', async ({ page }) => {
  // ambient.js renders `.hd-ambient__people`; the sheet styled `__who`, so
  // the chips laid out as unstyled blocks on every wall.
  await openPanel(page);
  await ha.setState('input_boolean.rest_state', 'on');
  await expect(page.locator('.hd-ambient')).toBeVisible({ timeout: 5000 });
  const display = await page.locator('.hd-ambient__people')
    .evaluate((n) => getComputedStyle(n).display);
  expect(display).toBe('flex');
});
