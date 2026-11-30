/**
 * A board rendered at a device's own profile, in a browser we control.
 *
 * The living-room tablet runs Fully Kiosk, which exposes no remote-debugging
 * port — so it can never be screenshotted the way the three Chromium panels
 * can. Every check on it so far has been an audit of its stored JSON, which
 * says nothing about what the glass shows.
 *
 * This is the nearest honest substitute: the same server, the same bundle, the
 * same board and the same profile, drawn at the tablet's CSS viewport. It is a
 * render of what the tablet is *served*, not a photograph of the tablet. Where
 * that distinction matters — a font the tablet lacks, a GPU quirk, Fully's own
 * chrome — this will not catch it, and the report has to say so.
 *
 *   node e2e/render-board.mjs livingroom 1280 800 out.png [tab]
 */
import { chromium } from '@playwright/test';

/* A panel token, supplied — never harvested.
 *
 * `/dashboards/<id>` needs a device token or an admin session, and this
 * browser has neither. The token is passed in rather than read out of a
 * running panel's cookie jar: lifting a live credential to make a screenshot
 * is the kind of shortcut that is fine exactly once and then becomes how
 * things are done.
 *
 *   HD_PANEL_TOKEN=... node e2e/render-board.mjs livingroom 1280 800 out.png
 */
const token = process.env.HD_PANEL_TOKEN;
if (!token) {
  console.error('set HD_PANEL_TOKEN (Admin > Panels > the panel) — refusing to guess');
  process.exit(2);
}

const [board, width, height, out, tab] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({
  viewport: { width: Number(width), height: Number(height) },
  deviceScaleFactor: 1,
});
const errors = [];
page.on('pageerror', (error) => errors.push(String(error)));
await page.goto(`http://127.0.0.1:8080/dashboards/${board}`, { waitUntil: 'load' });
await page.waitForSelector('.hd-tile, .hd-musiccard', { timeout: 20000 }).catch(() => {});
await page.waitForTimeout(3500);
if (tab) {
  await page.click(`.hd-tabs__tab:has-text("${tab}")`).catch(() => {});
  await page.waitForTimeout(1800);
}
await page.screenshot({ path: out, animations: 'disabled' });
console.log('wrote', out, errors.length ? `PAGE ERRORS: ${errors.join(' | ')}` : '(no page errors)');
await browser.close();
