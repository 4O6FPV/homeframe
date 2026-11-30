/**
 * Does the camera expansion actually move, and does it leave faster than it arrives?
 *
 * jsdom proves the origin is measured and cleared; it cannot say whether an
 * animation plays, how long it takes, or whether a tier turns it off — computed
 * animation values and `getAnimations()` need a real engine. And "exit faster than
 * enter" is a relationship between two durations, so it can only be checked by
 * reading both.
 */
import { chromium } from '@playwright/test';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();
const browser = await chromium.launch();
let bad = 0;

const shell = `<style>${css}</style>
  <div class="hd-root"><div class="hd-canvas">
    <div class="hd-tile hd-tile--camera" style="--hd-from-x:-600px;--hd-from-y:-260px;--hd-from-scale:0.333">
      <video class="hd-camera__video"></video><img class="hd-camera__still" alt="">
    </div>
  </div></div>`;

const read = async (page) => page.evaluate(() => {
  const tile = document.querySelector('.hd-tile--camera');
  const style = getComputedStyle(tile);
  const root = getComputedStyle(document.documentElement);
  const still = getComputedStyle(document.querySelector('.hd-camera__still'));
  return {
    name: style.animationName,
    duration: style.animationDuration,
    enter: root.getPropertyValue('--hd-motion-base').trim(),
    exit: root.getPropertyValue('--hd-motion-exit').trim(),
    stillTransition: still.transitionDuration,
    playing: tile.getAnimations().length,
  };
});
const ms = (value) => (value.endsWith('ms') ? parseFloat(value) : parseFloat(value) * 1000);

for (const [label, tier, reduced] of [
  ['high', 'high', false],
  ['standard', 'standard', false],
  ['low', 'low', false],
  ['reduced motion', 'high', true],
]) {
  const page = await browser.newPage({
    viewport: { width: 1920, height: 1080 },
    reducedMotion: reduced ? 'reduce' : 'no-preference',
  });
  await page.setContent(shell);
  await page.evaluate((value) => { document.documentElement.dataset.tier = value; }, tier);
  // Grown, as `motion.js` marks it on a tier with transforms to spend.
  await page.evaluate(() => {
    const tile = document.querySelector('.hd-tile--camera');
    if (document.documentElement.dataset.tier !== 'low') tile.dataset.grown = 'true';
    tile.classList.add('is-expanded');
  });
  const m = await read(page);

  const still = tier === 'low' || reduced;
  const animates = m.name !== 'none' && ms(m.duration) > 20;
  const ok = still ? !animates : animates;
  console.log(
    `${label.padEnd(15)} animation=${m.name.padEnd(17)} ${m.duration.padEnd(7)}` +
    ` playing=${m.playing}  ${ok ? 'ok' : '← wrong for this tier'}`,
  );
  if (!ok) bad += 1;

  if (label === 'high') {
    const enter = ms(m.enter);
    const exit = ms(m.exit);
    console.log(`                enter=${enter}ms exit=${exit}ms still-fade=${m.stillTransition}`);
    if (!(exit < enter)) {
      console.error('leaving is not faster than arriving');
      bad += 1;
    }
    // The design language's own bound: an arrival anybody can follow.
    if (!(enter >= 150 && enter <= 300)) {
      console.error(`the arrival is ${enter}ms, outside 150-300ms`);
      bad += 1;
    }
  }
  await page.close();
}

await browser.close();
if (bad) {
  console.error(`${bad} problem(s) with the camera motion`);
  process.exit(1);
}
console.log('the camera grows where it should, stays still where it must, and leaves faster than it arrives');
