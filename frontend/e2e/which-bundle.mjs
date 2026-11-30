/**
 * Which bundle is a panel actually running?
 *
 * A deploy is only real once every panel has picked it up, and a panel holding a
 * stale bundle looks identical to one that is up to date. Both hashes matter: JS
 * and CSS get separate ones, so a CSS-only change leaves the JS hash unmoved and
 * "the script did not change" is not evidence of anything.
 *
 *   node e2e/which-bundle.mjs 9231 9232 9233
 *
 * With `--expect`, it becomes a check rather than a report: the served
 * bundle's name, read from the container, is compared against what each
 * panel loaded, and a mismatch exits 1. That is the first step of any
 * on-device smoke test — everything after it measures the glass, and measuring
 * yesterday's bundle proves nothing about today's deploy.
 *
 *   EXPECT=$(docker exec homeframe sh -c "grep -o 'runtime-[A-Za-z0-9_-]*\.js' /app/web/runtime/index.html")
 *   node e2e/which-bundle.mjs 9231 --expect "$EXPECT"
 */
import { chromium } from '@playwright/test';

const args = process.argv.slice(2);
let expected = null;
const ports = [];
for (let i = 0; i < args.length; i += 1) {
  if (args[i] === '--expect') {
    expected = args[i + 1];
    i += 1;
  } else {
    ports.push(args[i]);
  }
}
if (!ports.length || (args.includes('--expect') && !expected)) {
  console.error('usage: node e2e/which-bundle.mjs <cdpPort>... [--expect runtime-<hash>.js]');
  process.exit(2);
}
// Accept the bare name, a path, or a hash: only the file name is compared.
const expectedName = expected ? expected.trim().split('/').pop() : null;

let failed = 0;
for (const port of ports) {
  let browser;
  try {
    browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
  } catch (error) {
    console.log(`${port}  (cannot reach CDP: ${String(error.message).split('\n')[0]})`);
    failed += 1;
    continue;
  }
  const page = browser.contexts().flatMap((c) => c.pages())
    .find((p) => p.url().includes('/dashboards/'));
  if (!page) {
    console.log(`${port}  (no dashboard page on that endpoint)`);
    failed += 1;
    await browser.close();
    continue;
  }
  const assets = await page.evaluate(() => ({
    js: document.querySelector('script[src]')?.getAttribute('src'),
    css: [...document.querySelectorAll('link[rel=stylesheet]')].map((l) => l.getAttribute('href')),
  }));
  const board = page.url().split('?')[0].split('/').pop();
  const jsName = assets.js ? assets.js.split('/').pop() : '(no script)';
  let verdict = '';
  if (expectedName) {
    const ok = jsName === expectedName || (expectedName.length >= 8 && jsName.includes(expectedName));
    verdict = ok ? '  PASS' : `  FAIL (expected ${expectedName})`;
    if (!ok) failed += 1;
  }
  console.log(`${port}  ${board.padEnd(10)} ${assets.js}  ${assets.css.join(' ')}${verdict}`);
  await browser.close();
}

if (expectedName && failed) process.exit(1);
