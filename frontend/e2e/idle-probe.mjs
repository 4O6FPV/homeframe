/**
 * The idle screen, measured against the glass it is on.
 *
 * USER-REPORTED, with a photograph: "This is kitchen idle so it's not
 * aligned." A photograph shows the symptom; only the boxes say which element
 * is off and by how much, so this reports every block's offset from the
 * center the screen claims to use.
 *
 *   node e2e/idle-probe.mjs 9223 /tmp/idle.png
 */
import { chromium } from '@playwright/test';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2] ?? 9223}`);
const page = browser.contexts().flatMap((c) => c.pages()).find((p) => p.url().includes('/dashboards/'));
page.on('pageerror', (e) => console.error('[pageerror]', e.stack ?? String(e)));

/* Nothing is forced and nothing is touched.
 *
 * The idle screen arrives from the server's screen rules after the panel's
 * `idle_seconds`, and there is no client handle to shortcut it — deliberately,
 * since the policy is the server's. A probe that clicked to set up would also
 * be the thing that reset the timer, so this reads whatever is on the glass
 * right now and says plainly when that is not the idle screen. */
const seen = await page.evaluate(() => {
  const root = document.querySelector('.hd-ambient, .hd-screensaver, .hd-night');
  if (!root) return { shown: false, showing: document.querySelector('.hd-canvas')
    ? 'the dashboard — panel is awake, wait out idle_seconds' : 'nothing recognizable' };
  const r = root.getBoundingClientRect();
  const centre = r.x + r.width / 2;
  const blocks = [...root.querySelectorAll('*')]
    .filter((n) => {
      const b = n.getBoundingClientRect();
      if (b.width < 8 || b.height < 8) return false;
      // Only leaf-ish blocks: a wrapper that spans the screen is centered by
      // definition and says nothing.
      return b.width < r.width * 0.96;
    })
    .map((n) => {
      const b = n.getBoundingClientRect();
      return {
        cls: String(n.className).split(' ')[0],
        x: Math.round(b.x), right: Math.round(b.right),
        w: Math.round(b.width), h: Math.round(b.height),
        // How far this block's own center is from the screen's.
        off: Math.round(b.x + b.width / 2 - centre),
        align: getComputedStyle(n).textAlign,
      };
    });
  return { shown: true, cls: root.className, screen: [Math.round(r.width), Math.round(r.height)],
           vw: innerWidth, vh: innerHeight, blocks };
});
console.log(JSON.stringify(seen, null, 1));
await page.screenshot({ path: process.argv[3] ?? '/tmp/idle.png' });
await browser.close();
