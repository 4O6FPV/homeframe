import { chromium } from '@playwright/test';
const [port, out] = process.argv.slice(2);
const b = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const live = b.contexts().flatMap((c) => c.pages()).find((x) => x.url().includes('/dashboards/'));
/* Wake it properly, then prove it woke.
 *
 * The desk idles to an ambient clock, and a `body.click()` is not a touch: the
 * runtime wakes on the pointer gestures it binds, so the old one-liner left the
 * clock up and the next `click` on a tab timed out "waiting for element to be
 * visible" — which reads like a broken board rather than a sleeping one. */
for (const kind of ['pointerdown', 'pointerup']) {
  await live.dispatchEvent('body', kind, { bubbles: true }).catch(() => {});
}
await live.mouse.click(400, 300).catch(() => {});
await live.waitForTimeout(1200);
const tab = process.argv[4];
if (tab) {
  await live.click(`.hd-tabs__tab:has-text("${tab}")`);
  await live.waitForTimeout(1400);
}
await live.waitForTimeout(800);
await live.screenshot({ path: out, animations: 'disabled', timeout: 90000 });
console.log('wrote', out);
await b.close();
