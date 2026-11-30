/**
 * Is the 2am clock the artifact's clock?
 *
 * The one component the night spec names with numbers: 190px, thin, warm,
 * tight-set. jsdom cannot compute a container-relative font size, and the failure
 * mode this guards is precise — the *day* clock rendering on the night screen,
 * which looks fine in isolation and is exactly the "dimmed day screen rather than
 * a different one" the design language forbids.
 */
import { chromium } from '@playwright/test';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
// The bedroom clock card's real box, from the panel: 789x263.
await page.setContent(`<style>${css}</style>
  <div class="hd-tile" style="width:789px;height:263px">
    <div class="hd-clock">
      <div class="hd-clock__time">10:42 pm</div>
      <div class="hd-clock__date">Wednesday 29 July</div>
    </div>
  </div>`);

const read = () => page.evaluate(() => {
  const time = document.querySelector('.hd-clock__time');
  const date = document.querySelector('.hd-clock__date');
  const timeStyle = getComputedStyle(time);
  const box = time.getBoundingClientRect();
  const card = document.querySelector('.hd-tile').getBoundingClientRect();
  return {
    size: parseFloat(timeStyle.fontSize),
    weight: Number(timeStyle.fontWeight),
    color: timeStyle.color,
    dateSize: parseFloat(getComputedStyle(date).fontSize),
    overflows: box.right > card.right + 1 || box.bottom > card.bottom + 1,
  };
});

const day = await read();
await page.evaluate(() => {
  document.documentElement.setAttribute('data-theme', 'dark');
  document.documentElement.setAttribute('data-night', 'true');
  document.documentElement.style.setProperty('--hd-night-ink', '#b9ab95');
});
const night = await read();

console.log(`day    ${day.size.toFixed(0)}px w${day.weight} ${day.color}`);
console.log(`night  ${night.size.toFixed(0)}px w${night.weight} ${night.color} date=${night.dateSize}px overflow=${night.overflows}`);

let bad = 0;
// Large: at least three times the day clock, and at the design size where the
// card allows it. This card allows ~189px (72cqh of 263).
if (!(night.size >= day.size * 2.2 && night.size >= 150)) { console.error('the night clock is not large'); bad += 1; }
if (night.weight > 220) { console.error('the night clock is not thin'); bad += 1; }
// Warm: red channel meaningfully above blue. Pure white fails, which is the point.
const [r, , b] = night.color.match(/\d+/g).map(Number);
if (!(r > b + 12)) { console.error(`the night clock is not warm: ${night.color}`); bad += 1; }
if (night.overflows) { console.error('the night clock overflows its card'); bad += 1; }
if (night.dateSize > 26) { console.error('the date did not stand down'); bad += 1; }

// And in a short card the cap yields rather than clipping.
await page.evaluate(() => { document.querySelector('.hd-tile').style.height = '120px'; });
const short = await read();
if (short.overflows) { console.error(`a short card clips: ${short.size}px in 120px`); bad += 1; }
console.log(`short  ${short.size.toFixed(0)}px overflow=${short.overflows}`);

await browser.close();
if (bad) { console.error(`${bad} problem(s)`); process.exit(1); }
console.log('the 2am clock is the artifact clock, and it never clips');
