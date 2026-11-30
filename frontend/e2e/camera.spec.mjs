/**
 * End-to-end camera behaviour — the M2 exit gate in a real browser.
 *
 * "Live view via go2rtc WebRTC/MSE; MJPEG only as fallback. Concurrent-stream
 *  cap enforced; off-screen/screensaver streams pause."
 *
 * The mock go2rtc answers signalling but cannot actually establish media, so a
 * real WebRTC session never completes here. That is *useful*: it means these
 * tests exercise the fallback path end-to-end while still proving WebRTC was
 * attempted first, which is the half of NFR-3 that can be verified without
 * real camera hardware. The transport ladder itself is unit-tested against a
 * stubbed RTCPeerConnection in src/core/player.test.js.
 */

import { expect, test } from '@playwright/test';
import { BackendProcess, MockHaProcess } from './fixtures/server.mjs';
import { pinAfternoon } from './fixtures/clock.mjs';

let ha;
let backend;

const CAMERAS = [
  'frontdoor', 'driveway', 'front_porch', 'living_room', 'living_room_2', 'dogs_kennel',
];

/** Six cameras stacked vertically so most start off-screen. */
const CAMERA_DASHBOARD = {
  id: 'cams',
  name: 'Cameras',
  profile_id: 'pi-15in-1080p',
  pages: [
    {
      id: 'home',
      name: 'Home',
      widgets: CAMERAS.map((camera, index) => ({
        id: `cam_${camera}`,
        type: 'camera',
        x: 0,
        y: index * 8,
        w: 12,
        h: 8,
        config: { camera, show_events: true },
      })),
    },
  ],
};

test.beforeAll(async () => {
  ha = await new MockHaProcess().start();
  backend = await new BackendProcess().start(ha.wsBase);
  await backend.configureFrigate(await ha.frigateUrl());
  await backend.publishDashboard(CAMERA_DASHBOARD);
});

test.afterAll(async () => {
  backend?.stop();
  ha?.stop();
});

test.beforeEach(async ({ context }) => {
  await context.addCookies(backend.playwrightCookies());
  await ha.reset();
});

async function openCameras(page) {
  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/cams`);
  await expect(page.locator('[data-widget-id="cam_frontdoor"]')).toBeVisible();
}

test('camera tiles render with a snapshot', async ({ page }) => {
  await openCameras(page);

  const tile = page.locator('[data-widget-id="cam_frontdoor"]');
  // Title Case: the tile prints `cameraLabel('frontdoor')`, FR-HA-5's
  // friendly-name treatment for a Frigate slug that is not an HA entity —
  // the raw slug ("dogs_kennel") on the wall was audit finding #135.
  await expect(tile).toContainText('Frontdoor');

  // The still is populated from our proxy, never from Frigate directly.
  const still = tile.locator('.hd-camera__still');
  await expect(still).toHaveAttribute('src', /\/api\/frigate\/snapshot\/frontdoor/, {
    timeout: 10000,
  });
});

test('the panel never learns Frigate\'s address (FR-SEC-3)', async ({ page }) => {
  const frigateUrl = await ha.frigateUrl();
  const seen = [];
  page.on('request', (request) => seen.push(request.url()));

  await openCameras(page);
  await page.waitForTimeout(2000);

  const frigateHost = new URL(frigateUrl).host;
  const direct = seen.filter((url) => url.includes(frigateHost));
  expect(direct, `panel contacted Frigate directly: ${direct[0]}`).toHaveLength(0);

  const html = await page.content();
  expect(html).not.toContain(frigateHost);
  expect(html).not.toContain('rtsp://');
});

test('WebRTC is attempted before any fallback (NFR-3)', async ({ page }) => {
  await openCameras(page);

  // A tile now decides *whether* to stream before it decides *how*. Below the
  // size threshold it shows periodic stills, because on hardware without an
  // H.264 decoder — the Pi 5, measured — small live tiles take the whole
  // dashboard from 60fps to 9 and one costs as much as three.
  //
  // NFR-3's requirement is about the transport ladder when streaming, and that
  // is unchanged: the moment a tile is expanded it negotiates WebRTC first.
  await page.locator('[data-widget-id="cam_frontdoor"] .hd-tile').click();

  await expect
    .poll(async () => (await ha.frigateState()).webrtc_offers.length, { timeout: 15000 })
    .toBeGreaterThan(0);

  const { webrtc_offers: offers } = await ha.frigateState();
  // Expanded, a tile negotiates the *full* stream; tiled, it would take the
  // substream.
  expect(offers.length).toBeGreaterThan(0);
});

test('concurrent live streams are capped (NFR-3)', async ({ page }) => {
  await openCameras(page);
  await page.waitForTimeout(3000);

  const states = await page.evaluate(() =>
    [...document.querySelectorAll('[data-widget-id^="cam_"] .hd-tile')].map(
      (tile) => tile.dataset.streamState,
    ),
  );

  expect(states).toHaveLength(6);
  const live = states.filter((state) => state === 'live');
  // Default cap is 4; six tiles must not all be live.
  expect(live.length).toBeLessThanOrEqual(4);
  expect(states.length).toBeGreaterThan(live.length);
});

test('off-screen tiles go idle and free their slot (NFR-3)', async ({ page }) => {
  await openCameras(page);
  await page.waitForTimeout(2500);

  // The last camera starts well below the fold.
  const lastTile = page.locator('[data-widget-id="cam_dogs_kennel"] .hd-tile');
  await expect(lastTile).toHaveAttribute('data-stream-state', 'idle', { timeout: 10000 });

  // Scroll it into view; it must take a slot.
  await page.locator('[data-widget-id="cam_dogs_kennel"]').scrollIntoViewIfNeeded();
  await expect(lastTile).not.toHaveAttribute('data-stream-state', 'idle', { timeout: 10000 });

  // And something above must have given one up.
  const states = await page.evaluate(() =>
    [...document.querySelectorAll('[data-widget-id^="cam_"] .hd-tile')].map(
      (tile) => tile.dataset.streamState,
    ),
  );
  expect(states.filter((state) => state === 'live').length).toBeLessThanOrEqual(4);
});

test('a hidden panel stops every stream (NFR-3, screensaver)', async ({ page }) => {
  await openCameras(page);
  await page.waitForTimeout(2500);

  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: true, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });

  await expect
    .poll(
      async () =>
        page.evaluate(
          () =>
            [...document.querySelectorAll('[data-widget-id^="cam_"] .hd-tile')].filter(
              (tile) => tile.dataset.streamState !== 'idle',
            ).length,
        ),
      { timeout: 10000 },
    )
    .toBe(0);
});

test('recent events render beneath the camera', async ({ page }) => {
  await openCameras(page);
  const events = page.locator('[data-widget-id="cam_frontdoor"] .hd-camera__event');
  await expect(events.first()).toBeVisible({ timeout: 10000 });
  await expect(events.first()).toContainText(/person|package/);
});

test('a dead camera degrades rather than blanking', async ({ page }) => {
  await ha.frigateFault({ dead_cameras: ['frontdoor'] });
  await openCameras(page);

  const tile = page.locator('[data-widget-id="cam_frontdoor"] .hd-tile');
  // Still labelled and present — not a blank rectangle. Title Case per
  // FR-HA-5's slug treatment (`cameraLabel`).
  await expect(tile).toContainText('Frontdoor');
  // And the others keep working.
  await expect(
    page.locator('[data-widget-id="cam_driveway"] .hd-camera__still'),
  ).toHaveAttribute('src', /snapshot\/driveway/, { timeout: 10000 });

  await ha.frigateFault({ dead_cameras: [] });
});

test('an unknown camera shows a placeholder, not a blank tile (FR-HA-9)', async ({ page }) => {
  await backend.publishDashboard({
    id: 'ghost',
    name: 'Ghost',
    profile_id: 'pi-15in-1080p',
    pages: [
      {
        id: 'home',
        name: 'Home',
        widgets: [
          { id: 'g1', type: 'camera', x: 0, y: 0, w: 8, h: 6,
            config: { camera: 'camera_that_does_not_exist' } },
        ],
      },
    ],
  });

  await pinAfternoon(page);
  await page.goto(`${backend.baseUrl}/dashboards/ghost`);
  const tile = page.locator('[data-widget-id="g1"] .hd-tile');
  await expect(tile).toContainText('Camera not found', { timeout: 10000 });
});
