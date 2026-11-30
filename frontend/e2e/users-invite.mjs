/**
 * The Users & phones screen, against a real backend under the real CSP.
 *
 * The unit tests prove the flows against a mocked API; what they cannot prove
 * is that the built bundle draws a QR under `script-src 'self'` — the exact
 * class of thing the CSP exists to break — or that the screen loads with zero
 * console errors on an instance that has no Home Assistant. So this drives
 * the *served* admin on a scratch instance: sign in through the real login
 * page, open People & rooms, create a viewer, and mint an invite.
 *
 * Needs a scratch backend whose admin is `alex` / the password below (see
 * the workflow notes); never point it at a live instance — it mutates.
 */
import { chromium } from '@playwright/test';

const BASE = process.env.HOMEFRAME_BASE ?? 'http://127.0.0.1:18631';
const USER = process.env.HOMEFRAME_USER ?? 'alex';
const PASS = process.env.HOMEFRAME_PASS ?? 'scratch-admin-pass-1';
const SHOTS = process.env.HOMEFRAME_SHOTS ?? '/tmp';

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });

/** Every console error and page error, verbatim — the count must end at zero. */
const errors = [];
page.on('console', (message) => {
  if (message.type() === 'error') errors.push(`console: ${message.text()}`);
});
page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));

// Through the real login page, so its inline script runs under the CSP too.
await page.goto(`${BASE}/login?next=/admin`);
await page.fill('input[name="username"], input[autocomplete="username"]', USER);
await page.fill('input[type="password"]', PASS);
await page.click('button[type="submit"]');
// A predicate, not the glob '**/admin**' — that glob also matches the login
// page's own `?next=/admin`, which navigated this script away mid-login once.
await page.waitForURL((url) => url.pathname === '/admin');

await page.goto(`${BASE}/admin#/house`);
await page.waitForSelector('h3:has-text("Users & phones")');
// The signed-in admin must list itself.
await page.waitForSelector('table >> text=alex');
await page.screenshot({ path: `${SHOTS}/users-screen.jpg`, fullPage: false });
console.log('users screen rendered');

// Create a viewer through the form — no password field is the whole point.
await page.click('button:has-text("Add a person")');
if (await page.locator('.hd-settings__subcard input[type="password"]').count()) {
  errors.push('assertion: the create form offered a password field');
}
await page.fill('input[placeholder="sam"]', 'testphone');
await page.fill('input[placeholder="Sam"]', 'Test Phone');
await page.selectOption('.hd-settings__subcard select', { label: 'Phone' });
await page.click('button:has-text("Create and invite")');

// Creation flows straight into the invite dialog with its QR.
await page.waitForSelector('[role="dialog"] canvas');
// A drawn QR has dark modules; a blank canvas is all one colour. Count the
// distinct pixel values rather than trusting that no exception was thrown.
const distinct = await page.evaluate(() => {
  const canvas = document.querySelector('[role="dialog"] canvas');
  const context = canvas.getContext('2d');
  const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
  const seen = new Set();
  for (let i = 0; i < data.length; i += 4) seen.add(data[i]);
  return seen.size;
});
if (distinct < 2) errors.push(`assertion: QR canvas is blank (${distinct} pixel value)`);
const url = await page.locator('[role="dialog"] code').textContent();
if (!url || !url.includes('/enroll?code=')) {
  errors.push(`assertion: dialog shows no enroll URL (got ${JSON.stringify(url)})`);
}
await page.screenshot({ path: `${SHOTS}/invite-qr.jpg`, fullPage: false });
console.log(`invite dialog rendered, url ${url?.slice(0, 40)}…, qr pixel values ${distinct}`);

await browser.close();

if (errors.length) {
  console.error(`${errors.length} error(s):`);
  for (const line of errors) console.error(`  ${line}`);
  process.exit(1);
}
console.log('zero console errors, zero page errors');
