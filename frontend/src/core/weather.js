/**
 * Weather: what a condition is called, and what it looks like.
 *
 * Home Assistant reports a condition as a machine token — `partlycloudy`,
 * `lightning-rainy`, `clear-night`. Running those through the generic state
 * formatter produced "Partlycloudy" and "Lightning rainy" on the wall, which is
 * the single most first-pass thing on the panel: a product that shows you its
 * database keys. There are fifteen of them and they are a closed set, so there
 * is no excuse for not writing them out.
 *
 * The icon matters more than the label. One cloud glyph for every condition is
 * the visual equivalent of the same sentence: it makes the tile *readable* but
 * never *glanceable*, and a weather widget you have to read is a weather widget
 * that has failed. Each condition gets its own shape, and the ones that involve
 * something falling or moving get it drawn as separate elements so CSS can
 * animate them — rain that falls, a sun that turns.
 *
 * Day and night are different conditions with the same name. `sunny` at 9pm is
 * a moon, and HA will not tell you: it sends `sunny` and expects the frontend
 * to know. So does every other weather UI, which is why they all show a moon.
 */

const SVG_NS = 'http://www.w3.org/2000/svg';

/**
 * The whole of HA's condition vocabulary, written out.
 * @see https://developers.home-assistant.io/docs/core/entity/weather
 */
export const CONDITION_LABELS = {
  'clear-night': 'Clear',
  cloudy: 'Cloudy',
  exceptional: 'Severe weather',
  fog: 'Fog',
  hail: 'Hail',
  lightning: 'Thunderstorms',
  'lightning-rainy': 'Thunderstorms',
  partlycloudy: 'Partly cloudy',
  pouring: 'Heavy rain',
  rainy: 'Rain',
  snowy: 'Snow',
  'snowy-rainy': 'Sleet',
  sunny: 'Sunny',
  windy: 'Windy',
  'windy-variant': 'Windy',
};

/** Conditions whose meaning changes between day and night. */
const NIGHT_SWAP = { sunny: 'clear-night', partlycloudy: 'partlycloudy-night' };

export function conditionLabel(condition, { isNight = false } = {}) {
  const key = String(condition ?? '');
  if (isNight && key === 'sunny') return 'Clear';
  return (
    CONDITION_LABELS[key] ??
    // An unknown token still reads as English rather than as a key.
    (key ? key.replace(/[-_]/g, ' ').replace(/^./, (c) => c.toUpperCase()) : '')
  );
}

/**
 * Is it dark, from the sun entity where there is one and the clock otherwise?
 *
 * The clock fallback is crude on purpose: it is only ever used to pick between
 * a sun and a moon, and being an hour out around the equinox is not a thing
 * anyone will notice on a kitchen wall.
 */
export function isNightNow(states = {}, now = new Date()) {
  const sun = states['sun.sun'];
  if (sun?.state === 'above_horizon') return false;
  if (sun?.state === 'below_horizon') return true;
  const hour = now.getHours();
  return hour < 6 || hour >= 20;
}

function node(tag, attrs = {}) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) element.setAttribute(key, String(value));
  }
  return element;
}

/** The sun, with rays as one element so they can turn together. */
function sun(size = 1) {
  const group = node('g', { class: 'hd-wx__sun' });
  group.append(node('circle', { cx: 24, cy: 24, r: 8 * size, class: 'hd-wx__disc' }));
  const rays = node('g', { class: 'hd-wx__rays' });
  for (let index = 0; index < 8; index += 1) {
    const angle = (index * Math.PI) / 4;
    rays.append(
      node('line', {
        x1: 24 + Math.cos(angle) * 12 * size,
        y1: 24 + Math.sin(angle) * 12 * size,
        x2: 24 + Math.cos(angle) * 16 * size,
        y2: 24 + Math.sin(angle) * 16 * size,
      }),
    );
  }
  group.append(rays);
  return group;
}

function moon() {
  // A crescent as one path with an even-odd cut-out, so it stays a crescent at
  // any size rather than two circles that separate when scaled.
  return node('path', {
    class: 'hd-wx__moon',
    d: 'M30 14a12 12 0 1 0 4 16 14 14 0 0 1-4-16z',
  });
}

function cloud({ x = 24, y = 27, scale = 1, className = 'hd-wx__cloud' } = {}) {
  const group = node('g', { class: className });
  const path = node('path', {
    d: 'M-13 6a7 7 0 0 1 1-14 9 9 0 0 1 17-3 8 8 0 0 1 8 8 7 7 0 0 1-3 9z',
    transform: `translate(${x} ${y}) scale(${scale})`,
  });
  group.append(path);
  return group;
}

function drops(kind) {
  const group = node('g', { class: `hd-wx__drops hd-wx__drops--${kind}` });
  const columns = kind === 'pouring' ? [-9, -3, 3, 9] : [-7, 1, 8];
  columns.forEach((offset, index) => {
    const drop = node(kind === 'snowy' ? 'circle' : 'line', {
      class: 'hd-wx__drop',
      style: `--drop: ${index}`,
      ...(kind === 'snowy'
        ? { cx: 24 + offset, cy: 36, r: 1.8 }
        : { x1: 24 + offset, y1: 33, x2: 24 + offset - 2, y2: 40 }),
    });
    group.append(drop);
  });
  return group;
}

function bolt() {
  return node('path', {
    class: 'hd-wx__bolt',
    d: 'M25 31l-6 8h5l-2 8 8-10h-5l3-6z',
  });
}

function fogLines() {
  const group = node('g', { class: 'hd-wx__fog' });
  [30, 35, 40].forEach((y, index) => {
    group.append(
      node('line', { x1: 10, y1: y, x2: 38, y2: y, class: 'hd-wx__fog-line', style: `--line: ${index}` }),
    );
  });
  return group;
}

function windLines() {
  const group = node('g', { class: 'hd-wx__wind' });
  [20, 26, 32].forEach((y, index) => {
    group.append(
      node('path', {
        class: 'hd-wx__wind-line',
        style: `--line: ${index}`,
        d: `M8 ${y}h${18 + index * 4}a4 4 0 1 0-4-4`,
      }),
    );
  });
  return group;
}

/**
 * An icon for a condition.
 *
 * Built from parts rather than picked from a set of flat paths, because the
 * parts are what animate: a cloud that drifts over a sun that turns, rain that
 * falls behind it. The animation is CSS, so a `low` tier turns it off with one
 * rule and the same markup renders static.
 *
 * @param {string} condition HA's condition token
 * @param {object} [options]
 * @param {boolean} [options.isNight]
 * @param {number} [options.size]
 * @returns {SVGElement}
 */
export function weatherIcon(condition, { isNight = false, size = 48 } = {}) {
  const key = isNight ? (NIGHT_SWAP[condition] ?? condition) : condition;
  const svg = node('svg', {
    viewBox: '0 0 48 48',
    width: size,
    height: size,
    class: `hd-wx hd-wx--${String(key || 'unknown').replace(/[^a-z-]/gi, '')}`,
    'aria-hidden': 'true',
    focusable: 'false',
  });

  switch (key) {
    case 'sunny':
      svg.append(sun());
      break;
    case 'clear-night':
      svg.append(moon());
      break;
    case 'partlycloudy':
      svg.append(sun(0.7), cloud({ x: 27, y: 30, scale: 0.85 }));
      break;
    case 'partlycloudy-night':
      svg.append(moon(), cloud({ x: 27, y: 30, scale: 0.85 }));
      break;
    case 'cloudy':
      svg.append(cloud({ x: 20, y: 22, scale: 0.7, className: 'hd-wx__cloud hd-wx__cloud--back' }),
        cloud({ x: 26, y: 27 }));
      break;
    case 'rainy':
    case 'snowy-rainy':
      svg.append(cloud(), drops('rainy'));
      break;
    case 'pouring':
      svg.append(cloud(), drops('pouring'));
      break;
    case 'snowy':
    case 'hail':
      svg.append(cloud(), drops('snowy'));
      break;
    case 'lightning':
    case 'lightning-rainy':
      svg.append(cloud(), bolt());
      break;
    case 'fog':
      svg.append(cloud({ y: 24 }), fogLines());
      break;
    case 'windy':
    case 'windy-variant':
      svg.append(windLines());
      break;
    case 'exceptional':
      svg.append(cloud(), bolt(), drops('pouring'));
      break;
    default:
      svg.append(cloud());
  }
  return svg;
}
