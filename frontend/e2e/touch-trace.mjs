/**
 * Where does a real finger go?
 *
 * The desk shows a picture and ignores taps. Every layer claims to be healthy:
 * libinput lists the touchscreen, Chromium reports ten touch points, the wake
 * handler is bound to five event types on the document, and a synthetic
 * `Input.dispatchTouchEvent` wakes it instantly. So the question is not whether
 * any layer works — it is which layer the finger stops at.
 *
 * This arms a recorder on EVERY Chromium target at once, then waits while a
 * person taps the glass. Whichever window logs the event is the window that
 * owns input. If none logs it, input never reached the browser at all and the
 * fault is below Chromium.
 *
 * Recording on every target rather than the visible one is the whole point: the
 * kiosk runs two toplevels, and the suspicion is that the one being displayed
 * and the one receiving touch are different windows. Asking only the visible
 * one would show nothing and prove nothing.
 *
 *   node e2e/touch-trace.mjs 9225 20
 */
import { chromium } from '@playwright/test';

const port = process.argv[2] ?? '9225';
const seconds = Number(process.argv[3] ?? 20);

const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const pages = browser.contexts().flatMap((c) => c.pages());

const armed = [];
for (const page of pages) {
  try {
    await page.evaluate(() => {
      window.__taps = [];
      const kinds = ['pointerdown', 'mousedown', 'touchstart', 'click', 'keydown', 'wheel'];
      if (window.__tapOff) window.__tapOff();
      const handler = (e) => {
        window.__taps.push({
          type: e.type,
          x: e.clientX ?? e.touches?.[0]?.clientX ?? null,
          y: e.clientY ?? e.touches?.[0]?.clientY ?? null,
          t: Math.round(performance.now()),
        });
      };
      for (const k of kinds) document.addEventListener(k, handler, { capture: true });
      // Also record whether the surface believes it is on screen while we wait.
      window.__tapMeta = () => ({
        focus: document.hasFocus(),
        vis: document.visibilityState,
        saver: !!document.querySelector('.hd-screensaver'),
      });
      window.__tapOff = () => {
        for (const k of kinds) document.removeEventListener(k, handler, { capture: true });
      };
    });
    armed.push(page);
    console.log(`armed  ${page.url().slice(0, 60)}`);
  } catch (error) {
    console.log(`SKIP   ${page.url().slice(0, 60)} — ${error.message.split('\n')[0]}`);
  }
}

if (!armed.length) {
  console.error('no target could be armed');
  process.exit(2);
}

console.log(`\n>>> TAP THE SCREEN NOW — listening ${seconds}s <<<\n`);
await new Promise((r) => setTimeout(r, seconds * 1000));

let total = 0;
for (const page of armed) {
  const { taps, meta } = await page.evaluate(() => ({
    taps: window.__taps ?? [],
    meta: window.__tapMeta?.() ?? null,
  }));
  total += taps.length;
  const url = page.url().slice(0, 46).padEnd(48);
  console.log(`${url} events=${String(taps.length).padStart(3)}  ${JSON.stringify(meta)}`);
  for (const t of taps.slice(0, 6)) console.log(`      ${t.type} @ ${t.x},${t.y} +${t.t}ms`);
}

console.log(
  total
    ? `\nRESULT: ${total} event(s) reached Chromium — the window listed above owns input.`
    : '\nRESULT: ZERO events reached ANY Chromium window. Input stops below the browser.',
);
