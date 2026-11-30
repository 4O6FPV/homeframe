/* Camera stills re-fetched while a sheet opens and closes.
 *
 * The state a tile is in does not change when a sheet opens over it — a
 * snapshot tile stays `snapshot`. So a mutation probe sees nothing while the
 * pictures visibly reload, which is why "clicking around is freaking out
 * loading stuff" survived two DOM probes. Count the requests instead. */
import { chromium } from 'playwright';

const port = process.argv[2] ?? '9223';
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
const page = browser.contexts()[0].pages().find((p) => p.url().includes('/dashboards/'))
  ?? browser.contexts()[0].pages()[0];

const stills = [];
page.on('request', (r) => {
  if (/camera|snapshot|still/i.test(r.url())) stills.push(r.url().slice(0, 60));
});

/* A page carrying both a camera and a holdable tile — the sheet has to open
 * over cameras that are mounted, or there is nothing to disturb. */
const tabCount = await page.$$eval('.hd-tabs__tab', (ns) => ns.length);
let found = -1;
for (let i = 0; i < tabCount; i += 1) {
  await page.$$eval('.hd-tabs__tab', (ns, n) => ns[n].click(), i);
  await page.waitForTimeout(2500);
  const both = await page.evaluate(() =>
    document.querySelectorAll('[data-stream-state]').length > 0
    && document.querySelectorAll('.hd-tile').length > 0);
  if (both) { found = i; break; }
}
if (found < 0) {
  console.error('no page carries both a camera and a holdable tile — nothing to measure');
  await browser.close();
  process.exit(2);
}
const cams = await page.evaluate(() => document.querySelectorAll('[data-stream-state]').length);
console.log(`page ${found}: ${cams} camera tiles`);

/* The interaction phase is timed, and the idle baseline is then measured over
 * the *same* wall-clock duration. A 4s baseline against a 15s interaction makes
 * the snapshot timer itself look like churn. */
const started = Date.now();

// A long press on the first holdable tile opens the sheet; a tap outside closes it.
stills.length = 0;
let toggles = 0;
for (let i = 0; i < 3; i += 1) {
  const target = await page.$('.hd-tile');
  if (!target) break;
  const box = await target.boundingBox();
  if (!box) break;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(700);           // past the hold threshold
  await page.mouse.up();
  await page.waitForTimeout(900);
  // `openDetail` stamps this on the root — the one signal that cannot drift
  // from whether a sheet is actually up.
  const open = await page.evaluate(() =>
    document.documentElement.classList.contains('hd-has-detail'));
  await page.keyboard.press('Escape');
  await page.waitForTimeout(900);
  if (open) toggles += 1;
}
const during = stills.length;
const window = Date.now() - started;

stills.length = 0;
await page.waitForTimeout(window);
const idle = stills.length;
console.log(`window: ${Math.round(window / 1000)}s each`);

console.log(`still requests, idle:                 ${idle}`);
console.log(`still requests, ${toggles} sheet open+close:  ${during}`);
/* A probe that measured nothing must say so rather than report calm: three
 * separate investigations here have been sent the wrong way by exactly that. */
if (toggles === 0) {
  console.error('FAILED TO MEASURE: no sheet ever opened, so this run proves nothing');
  await browser.close();
  process.exit(2);
}
/* One fetch per sheet open is correct and expected, not churn.
 *
 * A tile holding a live stream gives it up while a sheet owns the screen —
 * that is the #156 fix, because a live H.264 layer under a full-screen overlay
 * is what a Pi composites badly. Falling back to snapshots costs exactly one
 * JPEG (`startSnapshots` -> `refreshStill`). Measured on the kitchen wall: the
 * tile reads `live` at rest, `snapshot` while the sheet is open, `live` again
 * after it closes, for one fetch per cycle.
 *
 * So the budget is one per sheet open, and only a surplus is a defect. Calling
 * the intended fallback churn is how a probe cries wolf until nobody reads it. */
const budget = toggles;
console.log(`expected (one per sheet open):        ${budget}`);
console.log(during > idle + budget
  ? `CHURN: ${during - idle - budget} still fetches beyond the fallback's own cost`
  : 'quiet: only the snapshot fallback each sheet open pays for');
await browser.close();
