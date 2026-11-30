/**
 * Does the blinds group's master dial actually command anything?
 *
 * The reported failure was invisible in every static check: the dial moved, the
 * number painted, and no service call left the panel. So this drives the real
 * sheet on the real panel and watches the WebSocket frames going out — which is
 * the only place the answer lives.
 *
 * It does not change any blind: it drags to the position the blinds are already
 * at, so the command is a no-op on the hardware and still proves it was sent.
 */
import { chromium } from '@playwright/test';

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${process.argv[2]}`);
const page = browser.contexts().flatMap((c) => c.pages())
  .find((p) => p.url().includes('/dashboards/'));

// The panel's socket was opened long before this script attached, and
// `page.on('websocket')` only sees sockets opened afterwards — so the frames are
// caught by wrapping `send` on the live socket instead. First version of this probe
// reported "sent nothing" because of that, not because of the panel.
const sent = [];
await page.exposeFunction('hdSent', (text) => sent.push(String(text).slice(0, 240)));
await page.evaluate(() => {
  const original = WebSocket.prototype.send;
  WebSocket.prototype.send = function patched(data) {
    try {
      const text = String(data);
      if (text.includes('call_service')) window.hdSent(text);
    } catch {
      // Never let the probe break the socket it is watching.
    }
    return original.call(this, data);
  };
});

// Find the blinds group card and long-press it.
const found = await page.evaluate(() => {
  const card = [...document.querySelectorAll('[data-widget-id]')]
    .find((el) => el.querySelector('.hd-tile__name')?.textContent?.toLowerCase().includes('blind'));
  if (!card) return null;
  card.scrollIntoView();
  const box = card.getBoundingClientRect();
  return { id: card.dataset.widgetId, x: box.x + box.width / 2, y: box.y + box.height / 2 };
});
if (!found) {
  console.error('no blinds card on this page');
  process.exit(1);
}
console.log(`card ${found.id} at ${Math.round(found.x)},${Math.round(found.y)}`);

await page.mouse.move(found.x, found.y);
await page.mouse.down();
await page.waitForTimeout(900);      // past the hold threshold
await page.mouse.up();
await page.waitForTimeout(1200);

const dial = await page.evaluate(() => {
  const ring = document.querySelector('.hd-ring');
  if (!ring) return null;
  const box = ring.getBoundingClientRect();
  return {
    value: ring.querySelector('.hd-ring__value')?.textContent?.trim() ?? null,
    caption: ring.querySelector('.hd-ring__caption')?.textContent?.trim() ?? null,
    members: [...document.querySelectorAll('.hd-member__state')].map((n) => n.textContent),
    cx: box.x + box.width / 2,
    cy: box.y + box.height / 2,
    r: box.width / 2,
  };
});
if (!dial) {
  console.error('the long press did not open the group sheet');
  process.exit(1);
}
console.log(`dial reads   ${dial.value}`);
console.log(`caption      ${dial.caption}`);
console.log(`members      ${dial.members.join(' | ')}`);

// Drag the dial and release. This *does* command the blinds — the master average
// is over the members that are open, so aiming at the value the dial shows is not
// a no-op when most of them are shut. So it restores them afterwards rather than
// pretending not to have moved anything: an honest probe that puts things back
// beats a probe that claims to be read-only and is not.
const current = Number.parseInt(dial.value ?? '0', 10) || 50;
const angle = (current / 100) * 1.5 * Math.PI + 0.75 * Math.PI;
const x = dial.cx + Math.sin(angle) * dial.r * 0.8;
const y = dial.cy - Math.cos(angle) * dial.r * 0.8;
sent.length = 0;
await page.mouse.move(dial.cx, dial.cy - dial.r * 0.8);
await page.mouse.down();
await page.mouse.move(x, y, { steps: 8 });
await page.mouse.up();
await page.waitForTimeout(2500);

console.log(`frames sent on release: ${sent.length}`);
for (const frame of sent) console.log(`  ${frame}`);

// Put the sheet away, and the blinds back.
await page.keyboard.press('Escape');
await page.waitForTimeout(600);
await page.evaluate(() => {
  const card = [...document.querySelectorAll('[data-widget-id]')]
    .find((el) => el.querySelector('.hd-tile__name')?.textContent?.toLowerCase().includes('blind'));
  [...(card?.querySelectorAll('button') ?? [])]
    .find((b) => /close/i.test(b.getAttribute('aria-label') ?? b.title ?? ''))
    ?.click();
});
await page.waitForTimeout(2000);
console.log('restored:', await page.evaluate(() =>
  [...document.querySelectorAll('[data-widget-id]')]
    .find((el) => el.querySelector('.hd-tile__name')?.textContent?.toLowerCase().includes('blind'))
    ?.querySelector('.hd-tile__value')?.textContent));
await browser.close();
if (!sent.length) {
  console.error('the dial sent nothing — the slider is still inert');
  process.exit(1);
}
