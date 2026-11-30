/**
 * The clock every board spec runs under.
 *
 * The runtime has a phase. After sunset a board enters its night set, the
 * ambient face changes, the theme goes dark without an OS signal, and the
 * strip's clock reads a different width — so a spec that measures a board
 * against a fixed expectation measures a different board at 21:00 than at
 * 13:00. Three specs had learned this and pinned the clock inline; the other
 * fourteen had not, and three of them fail after dark on a pristine HEAD.
 *
 * One helper, used before every `/dashboards/` goto, and a vitest
 * (tools/spec-hygiene.test.js) that refuses a board spec without it. The
 * pin has to land before navigation — `page.clock.install` is an init
 * script — and a second install on the same page throws, so the helper
 * remembers which pages it has already pinned.
 */
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

/** Early afternoon on a weekday in winter: day phase, no night window, no DST edge. */
export const AFTERNOON = '2026-01-15T13:00:00';

const PROFILES = JSON.parse(
  readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'profiles.json'), 'utf8'),
);

const pinned = new WeakSet();

/**
 * Pin the page's clock to early afternoon (or the given ISO time). Call before
 * the first `goto`; a page already pinned is left as it is.
 */
export async function pinAfternoon(page, time = AFTERNOON) {
  if (pinned.has(page)) return;
  await page.clock.install({ time: new Date(time) });
  pinned.add(page);
}

/**
 * Size the page to a real device profile from fixtures/profiles.json, so a
 * board is measured at the glass it is served to. Returns the profile.
 */
export async function panelViewport(page, profileId) {
  const profile = PROFILES.find((entry) => entry.id === profileId);
  if (!profile) throw new Error(`no profile ${profileId} in e2e/fixtures/profiles.json`);
  await page.setViewportSize({ width: profile.width, height: profile.height });
  return profile;
}
