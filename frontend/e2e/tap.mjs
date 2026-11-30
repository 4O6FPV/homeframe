/**
 * Tap a card on a panel and report what it did.
 *
 * For the behaviour that only exists in response to a touch — a camera going
 * live, an overlay claiming the screen — which no static measurement can see.
 * It taps once and taps again to put the panel back where it was.
 *
 *   node e2e/tap.mjs 9233 cam-driveway
 */
import { chromium } from '@playwright/test';

const [port, widgetId] = process.argv.slice(2);
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));

const state = () => page.evaluate((id) => {
  const card = document.querySelector(`[data-widget-id="${id}"] .hd-tile`);
  const rect = card?.getBoundingClientRect();
  const video = card?.querySelector('.hd-camera__video');
  return {
    expanded: !!card?.classList.contains('is-expanded'),
    grown: card?.dataset.grown ?? null,
    streamState: card?.dataset.streamState ?? null,
    box: rect ? `${Math.round(rect.width)}x${Math.round(rect.height)}` : null,
    // A stream that is actually decoding has dimensions; a black <video> does not.
    video: video && !video.hidden ? `${video.videoWidth}x${video.videoHeight}` : 'hidden',
    overlay: document.querySelector('.hd-root')?.dataset.overlay ?? null,
    // On a `low` panel the transport is MJPEG, which paints into the <img> and
    // leaves <video> hidden — so the honest evidence of "live" is which URL the
    // still is pulling: a one-shot snapshot, or a never-ending stream.
    stillSrc: (card?.querySelector('.hd-camera__still')?.getAttribute('src') ?? '')
      .replace(/[?&]t=\d+/, '').slice(-60),
    transport: card?.dataset.transport ?? null,
    badge: card?.querySelector('.hd-camera__badge')?.textContent?.trim() || null,
  };
}, widgetId);

const show = (label, s) => console.log(
  `${label.padEnd(10)} expanded=${String(s.expanded).padEnd(5)} grown=${String(s.grown).padEnd(5)}` +
  ` stream=${String(s.streamState).padEnd(9)} box=${String(s.box).padEnd(10)}` +
  ` video=${String(s.video).padEnd(10)} overlay=${s.overlay} badge=${s.badge ?? '—'}\n` +
  `           transport=${s.transport} still=${s.stillSrc}`,
);

show('before', await state());
await page.click(`[data-widget-id="${widgetId}"] .hd-tile`);
await page.waitForTimeout(6000);
show('tapped', await state());
await page.click(`[data-widget-id="${widgetId}"] .hd-tile`);
await page.waitForTimeout(2000);
show('closed', await state());
await browser.close();
