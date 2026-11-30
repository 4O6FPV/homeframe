/**
 * The theme a screen wears (ADMIN-UX-PLAN §16.4): a compiled theme from the
 * server (backend homeframe/themes/derive.py) written onto the document.
 *
 *   - `base` custom properties once, and each stage's under its own selector:
 *     day on the root, evening and night under `data-phase`, resting under the
 *     resting face's mount (`[data-rest]`), so the existing phase machinery
 *     (core/theme.js) picks the palette and nothing here runs on a tick;
 *   - one `data-th-*` attribute per closed axis, which select the variants in
 *     runtime/css/themes/ (each written once, composed by these attributes);
 *   - nothing about fonts: every bundled face is declared in tokens/fonts.css
 *     and a browser fetches a face only when the glass uses it, so a panel
 *     loads the theme's own faces and no others;
 *   - this season's patch, for a theme that turns with the year.
 *
 * The low tier's swaps are made here and nowhere else, so a theme never has to
 * say them: glass becomes a solid card, texture becomes solid, a photo-led
 * ground becomes solid (the photo shows only on the resting face) and motion
 * becomes minimal. Values arrive as hex from the server and are checked again
 * here: anything that is not a colour, a length, a time or a known stack is
 * dropped rather than written, so a bad record cannot inject CSS.
 */

const STYLE_ID = 'hd-world';
const ATTR_PREFIX = 'th';

const AXES = ['world', 'chrome', 'surface', 'art', 'icons', 'icon-weight', 'icon-disc', 'clock', 'viz', 'spark', 'status',
  'motion', 'night-face', 'night-framed', 'rest-face', 'layout', 'window', 'sheets', 'value-text', 'density', 'figures'];
const AXIS_VALUE = /^[a-z0-9-]{1,32}$/;
const VAR_NAME = /^--(hd|hue|th)-[a-z0-9-]{1,40}$/;
const SAFE_VALUE = /^(#[0-9a-f]{6}([0-9a-f]{2})?|-?\d+(\.\d+)?(px|em|%|ms)?|calc\(-?\d+(\.\d+)?px \* var\(--hd-scale\)\)|cubic-bezier\([\d., -]+\)|linear|[\w' ,.-]+)$/i;
const HEX = /^#[0-9a-f]{6}([0-9a-f]{2})?$/i;
/** A quote opened is a quote closed: an odd one would swallow the rule's closing brace. */
const balanced = (v) => (v.match(/'/g)?.length ?? 0) % 2 === 0;
const SEASONS = ['winter', 'spring', 'summer', 'autumn'];

/** Which season `now` is in (meteorological; the south has them the other way). */
export function seasonOf(now = new Date(), hemisphere = 'north') {
  const m = now.getMonth(); // 0 = January
  const north = m === 11 || m <= 1 ? 0 : m <= 4 ? 1 : m <= 7 ? 2 : 3;
  return SEASONS[hemisphere === 'south' ? (north + 2) % 4 : north];
}

/** The axes as this device can draw them (the low tier's swaps live here). */
export function variantsFor(attrs, { tier = 'standard', deviceClass = 'wall', layoutFor = null } = {}) {
  const v = { ...attrs };
  if (tier === 'low') {
    if (v.chrome === 'glass') v.chrome = 'flat';
    if (v.surface === 'texture' || v.surface === 'photo') v.surface = 'solid';
    v.motion = 'minimal';
  }
  if (layoutFor) v.layout = layoutFor;
  // The profile's device class, as the variants know devices: a phone, a TV,
  // or a wall (a Pi on HDMI and a tablet both hang on one).
  v.device = deviceClass === 'phone' || deviceClass === 'tv' ? deviceClass : 'wall';
  return v;
}

function decls(map) {
  return Object.entries(map ?? {})
    .filter(([k, v]) => VAR_NAME.test(k) && typeof v === 'string' && SAFE_VALUE.test(v) && balanced(v) && !/[;{}<>]/.test(v))
    .map(([k, v]) => `${k}: ${v};`)
    .join(' ');
}

/** The stylesheet text for a compiled theme (exported for tests and the admin preview). */
export function worldCss(theme, { season = null, deviceClass = 'wall' } = {}) {
  const id = String(theme.id).replace(/[^a-z0-9-]/g, '');
  const root = `:root[data-th-world='${id}']:not([data-theme='high-contrast'])`;
  const stages = {};
  for (const stage of ['day', 'evening', 'night', 'resting']) {
    stages[stage] = { ...(theme.stages?.[stage] ?? {}), ...(season ? theme.seasons?.[season]?.stages?.[stage] ?? {} : {}) };
  }
  const base = { ...(theme.base ?? {}) };
  const tv = theme.devices?.tv;
  if (deviceClass === 'tv' && tv) base['--th-type-scale'] = String(Number(tv.type_scale) || 1.25);
  // The night face's ink: the theme's own when it names one (base), else its night text.
  const nightInk = [base['--hd-night-ink'], stages.night['--hd-text']].find((v) => HEX.test(v ?? '')) ?? '#b9ab95';
  delete base['--hd-night-ink'];
  const parts = [
    `${root} { ${decls(base)} ${decls(stages.day)} --hd-night-ink: ${nightInk}; }`,
    `${root}[data-phase='evening'] { ${decls(stages.evening)} }`,
    `${root}[data-phase='night'], ${root}[data-night='true'] { ${decls(stages.night)} }`,
    `${root} [data-rest]:not([data-rest='night']), ${root} .hd-rest-face { ${decls(stages.resting)} }`,
  ];
  return parts.filter(Boolean).join('\n');
}

/**
 * Wear `theme` (the compiled record, or null for the stylesheet's own look).
 * Returns a function that takes it off again.
 */
export function applyWorld(theme, { doc = document, deviceClass = 'wall', now = new Date(), hemisphere = 'north' } = {}) {
  const root = doc?.documentElement;
  if (!root) return () => {};
  let style = doc.getElementById(STYLE_ID);
  const clear = () => {
    for (const name of [...root.getAttributeNames()]) if (name.startsWith(`data-${ATTR_PREFIX}-`)) root.removeAttribute(name);
    doc.getElementById(STYLE_ID)?.remove();
  };
  if (!theme || typeof theme !== 'object' || !theme.attrs) {
    clear();
    return () => {};
  }
  const season = theme.seasons ? seasonOf(now, hemisphere) : null;
  const css = worldCss(theme, { season, deviceClass });
  if (!style) {
    style = doc.createElement('style');
    style.id = STYLE_ID;
    doc.head.appendChild(style);
  }
  if (style.textContent !== css) style.textContent = css;

  // The house's own accent and face from before themes: a theme replaces both.
  for (const name of ['--hd-accent-day', '--hd-accent-dark', '--hd-night-ink']) root.style.removeProperty(name);
  delete root.dataset.face;

  const write = () => {
    const v = variantsFor(theme.attrs, { tier: root.dataset.tier, deviceClass });
    for (const axis of [...AXES, 'device']) {
      const value = v[axis];
      const attr = `data-${ATTR_PREFIX}-${axis}`;
      if (typeof value === 'string' && AXIS_VALUE.test(value)) {
        if (root.getAttribute(attr) !== value) root.setAttribute(attr, value);
      } else root.removeAttribute(attr);
    }
    if (season) root.setAttribute(`data-${ATTR_PREFIX}-season`, season);
    else root.removeAttribute(`data-${ATTR_PREFIX}-season`);
  };
  write();
  // The tier can be learned after the theme (tier.js verifies after boot): the
  // swaps follow it.
  let observer = null;
  if (typeof MutationObserver !== 'undefined') {
    observer = new MutationObserver(write);
    observer.observe(root, { attributes: true, attributeFilter: ['data-tier'] });
  }
  return () => {
    observer?.disconnect();
    clear();
  };
}

let current = null;
/** What the server last asked this document to wear, kept so a pin can be lifted. */
let asked = { theme: null, opts: {} };
/** An admin preview's theme (runtime/preview-theme.js); never set on a token load. */
let pinned = null;

/** The one theme of this document (boot-connection/boot-theme call it). */
export function wearWorld(theme, opts = {}) {
  asked = { theme, opts };
  current?.();
  current = pinned ? applyWorld(pinned.theme, { ...opts, ...pinned.opts }) : applyWorld(theme, opts);
}

/**
 * Wear `theme` whatever the server resolves, until unpinned (null): the admin's
 * theme gallery and editor preview a theme on the real runtime this way. The
 * caller gates who may pin (runtime/preview-pins.js: never with a `?token=`).
 */
export function pinWorld(theme, opts = {}) {
  pinned = theme && typeof theme === 'object' && theme.attrs ? { theme, opts } : null;
  wearWorld(asked.theme, asked.opts);
}
