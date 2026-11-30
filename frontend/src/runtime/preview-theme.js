/**
 * The admin's theme preview on the real runtime (ADMIN-UX-PLAN §16.4): the
 * theme gallery and the theme editor frame a board in a device and need it to
 * wear a theme the house does not, at any stage, without a reload per click.
 *
 * Two doors, both shut on a wall:
 *
 *   - `?theme=<id>` (runtime/preview-pins.js) wears a saved theme, read from
 *     `/api/themes/<id>` with the admin's session; `?device=` says which device
 *     class it adapts to and `?rest=1` starts on the resting face;
 *   - while such a pin is set, the page that FRAMED this one (same origin,
 *     `window.parent`, nobody else) may post `{ type: 'homeframe:preview' }`
 *     with any of: `theme` (a compiled theme, for an unsaved draft: it is
 *     written through core/world.js, which drops anything that is not a token
 *     value), `phase` (day | evening | night) and `rest` (true | false).
 *
 * `?theme=draft` names no saved theme: the page shows the house's look until
 * the framing page posts the draft. On start this page posts
 * `{ type: 'homeframe:preview-ready' }` to its parent so the parent can send
 * the draft and the stage it wants. A load with `?token=` (a wall) never pins,
 * so it never listens: previewPins returns no theme for it.
 */

import { pinWorld } from '../core/world.js';
import { withBase } from '../core/base.js';

export const PREVIEW_MESSAGE = 'homeframe:preview';
export const READY_MESSAGE = 'homeframe:preview-ready';
const PHASES = ['day', 'evening', 'night'];

export function startThemePreview({
  pins, theme = null, screensaver = null, win = typeof window !== 'undefined' ? window : null,
  fetchTheme = defaultFetch,
} = {}) {
  if (!pins?.theme || !win) return null;
  const opts = pins.device ? { deviceClass: pins.device } : {};
  const wear = (compiled) => pinWorld(compiled, opts);
  const rest = (on) => {
    if (!screensaver) return;
    // `auto`: the resting face takes the theme's resting palette, not the
    // saver's own dark default.
    if (on) screensaver.enter({ mode: 'clock', appearance: 'auto' });
    else if (screensaver.active) screensaver.exit({ via: 'preview' });
  };

  if (pins.theme !== 'draft') {
    fetchTheme(pins.theme).then((compiled) => { if (compiled) wear(compiled); }).catch(() => undefined);
  }
  // After the first paint: the resting face rests over a mounted board.
  if (pins.rest) win.setTimeout(() => rest(true), 1000);

  const framed = win.parent && win.parent !== win;
  const onMessage = (event) => {
    if (!framed || event.source !== win.parent || event.origin !== win.location.origin) return;
    const data = event.data;
    if (!data || typeof data !== 'object' || data.type !== PREVIEW_MESSAGE) return;
    if (data.theme && typeof data.theme === 'object') wear(data.theme);
    if (PHASES.includes(data.phase)) theme?.setPhasePin(data.phase);
    if (typeof data.rest === 'boolean') rest(data.rest);
  };
  if (framed) {
    win.addEventListener('message', onMessage);
    win.parent.postMessage({ type: READY_MESSAGE }, win.location.origin);
  }
  return () => win.removeEventListener('message', onMessage);
}

async function defaultFetch(id) {
  const response = await fetch(withBase(`/api/themes/${encodeURIComponent(id)}`), {
    credentials: 'same-origin', headers: { Accept: 'application/json' },
  });
  if (!response.ok) return null;
  return (await response.json())?.compiled ?? null;
}
