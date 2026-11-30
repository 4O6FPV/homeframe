/**
 * The same question as night-camera.mjs, asked of a real wall.
 *
 * The synthetic probe builds its own DOM from the stylesheet on disk. This one
 * attaches to the panel that is actually hanging in the room and reads the
 * camera tile the household looks at, through whatever bundle the server really
 * served — which is the only version that matters and the one a local file
 * check cannot see.
 *
 * Non-destructive: `data-night` is read first, toggled only if the panel is not
 * already in night, and restored to exactly what it was.
 *
 *   node e2e/night-camera-glass.mjs 9223
 */
import { chromium } from '@playwright/test';

const port = process.argv[2] ?? '9223';
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
// The kiosk keeps an `about:blank` target alongside the real one, and picking
// the wrong one reports "no camera tile" — a skip that reads like an answer.
// Match the dashboard URL rather than taking the first page.
const pages = browser.contexts().flatMap((c) => c.pages());
const page = pages.find((p) => p.url().includes('/dashboards/'));
if (!page) {
  console.error(`no dashboard page on :${port} — saw ${pages.map((p) => p.url()).join(', ')}`);
  process.exit(2);
}

const result = await page.evaluate(() => {
  const root = document.documentElement;
  const was = root.getAttribute('data-night');
  const camera = document.querySelector('.hd-tile--camera');
  const other = document.querySelector('.hd-tile:not(.hd-tile--camera)');
  if (!camera) return { error: 'no camera tile on the page currently shown' };

  const read = () => ({
    camera: getComputedStyle(camera).filter,
    other: other ? getComputedStyle(other).filter : null,
  });

  const before = read();
  root.setAttribute('data-night', 'true');
  const night = read();
  // Put the wall back exactly as it was, including the absent-attribute case.
  if (was === null) root.removeAttribute('data-night');
  else root.setAttribute('data-night', was);

  return { wasNight: was, before, night, restored: root.getAttribute('data-night') };
});
await browser.close();

if (result.error) {
  console.error(`SKIP  ${result.error}`);
  process.exit(2);
}
console.log(`data-night was: ${result.wasNight}`);
console.log(`  forced night  camera=${result.night.camera}  other=${result.night.other}`);
console.log(`  restored to:  ${result.restored}`);

if (result.night.camera !== 'none') {
  console.error(`\nFAIL  the wall dims its camera at night (${result.night.camera})`);
  process.exit(1);
}
if (!String(result.night.other).includes('saturate')) {
  console.error(`\nFAIL  no night filter applied at all (other=${result.night.other}) — proves nothing`);
  process.exit(1);
}
console.log('\nOK  on glass: the camera keeps its picture, other tiles are muted');
