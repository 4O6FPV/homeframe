/**
 * The demo's devices and the places they stand (docs/DEMO.md, "In-browser
 * demo", "Device frames"): each screen at its real size and shape, in
 * centimeters, with something of known size beside it (a light switch's plate,
 * a nightstand, a TV console, a hand), so a 7.5-inch e-ink frame reads as small
 * and a 55-inch TV as big. No brand's device is drawn: plain glass and bezels.
 *
 * `buildScene(spec, time)` makes the DOM; `fitScene(scene, box)` sets the scale
 * (CSS `--cm`, pixels per centimeter) so the device fills the stage.
 */

import { t } from '../words.js';

/**
 * Each device: its page's CSS size (`css`), its glass in cm (`screen`), the
 * bezel around it (cm), how much of the stage it takes (`fill`), where it
 * stands (`scene`), and what it shows.
 */
export const DEVICES = {
  wall: { css: [1920, 1080], screen: [34.5, 19.4], bezel: 1.5, radius: 0.6, fill: [0.62, 0.66], scene: 'wall', kind: 'board',
    room: 'living_room', as: 'wall', themeDevice: 'wall' },
  tablet: { css: [1280, 800], screen: [21.7, 13.6], bezel: 1.1, radius: 1.1, fill: [0.62, 0.62], scene: 'kitchen', kind: 'board',
    room: 'kitchen', as: 'tablet', themeDevice: 'wall' },
  bedside: { css: [1280, 800], screen: [18.8, 11.75], bezel: 0.9, radius: 0.9, fill: [0.42, 0.44], scene: 'nightstand', kind: 'board',
    room: 'bedroom', as: 'bedside', themeDevice: 'wall' },
  phone: { css: [393, 852], screen: [6.6, 14.3], bezel: 0.38, radius: 1.15, fill: [0.36, 0.8], scene: 'hand', kind: 'board',
    room: 'living_room', as: 'phone', themeDevice: 'phone' },
  tv: { css: [1920, 1080], screen: [121.8, 68.5], bezel: 0.8, radius: 0.25, fill: [0.72, 0.6], scene: 'console', kind: 'tv',
    room: 'living_room', as: 'tv', themeDevice: 'tv' },
  eink: { css: [800, 480], screen: [16.3, 9.8], bezel: 1.9, radius: 0.3, fill: [0.46, 0.52], scene: 'eink', kind: 'eink',
    room: 'hall' },
  admin: { css: [1280, 800], screen: null, fill: [0.96, 0.94], scene: 'browser', kind: 'admin' },
};

export const DEVICE_ORDER = ['wall', 'tablet', 'bedside', 'phone', 'tv', 'eink', 'admin'];

const el = (tag, cls, attrs = {}) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};

/** A light switch's plate: 8.6 × 8.6 cm, the size one is, for scale. */
function switchPlate(x, y) {
  const plate = el('div', 'prop plate', { 'aria-hidden': 'true' });
  plate.style.setProperty('--x', x);
  plate.style.setProperty('--y', y);
  plate.append(el('i'));
  return plate;
}

/**
 * The scene for a device: `{ root, glass, outer }`. `glass` is where the
 * screen goes (an iframe, a picture); `outer` is the device's own box, in cm.
 */
export function buildScene(id) {
  const spec = DEVICES[id];
  const root = el('div', `scene-inner scene--${spec.scene}`);
  if (spec.kind === 'admin') {
    const win = el('div', 'browser');
    const bar = el('div', 'browser-bar', { 'aria-hidden': 'true' });
    bar.append(el('i'), el('i'), el('i'));
    const address = el('span', 'browser-address');
    address.textContent = t('demo.admin.address');
    bar.append(address);
    const glass = el('div', 'glass');
    win.append(bar, glass);
    root.append(win);
    return { root, glass, outer: null, spec };
  }
  const [w, h] = spec.screen;
  const outer = [w + spec.bezel * 2, h + spec.bezel * 2];
  const device = el('div', `device device--${id}`);
  device.style.setProperty('--w', w);
  device.style.setProperty('--h', h);
  device.style.setProperty('--bezel', spec.bezel);
  device.style.setProperty('--radius', spec.radius);
  const glass = el('div', 'glass');
  device.append(glass);

  // What stands around it, placed in cm from the device's center.
  const props = [];
  switch (spec.scene) {
    case 'wall':
      props.push(switchPlate(outer[0] / 2 + 9, 3));
      break;
    case 'kitchen': {
      props.push(switchPlate(outer[0] / 2 + 8, 0));
      const splash = el('div', 'prop splash', { 'aria-hidden': 'true' });
      splash.style.setProperty('--top', outer[1] / 2 + 3.5);
      props.push(splash);
      break;
    }
    case 'nightstand': {
      const stand = el('div', 'prop nightstand', { 'aria-hidden': 'true' });
      stand.style.setProperty('--top', outer[1] / 2 + 1.6);
      const foot = el('div', 'prop easel', { 'aria-hidden': 'true' });
      foot.style.setProperty('--top', outer[1] / 2 - 1);
      const lamp = el('div', 'prop lamp', { 'aria-hidden': 'true' });
      lamp.style.setProperty('--x', -(outer[0] / 2 + 17));
      lamp.style.setProperty('--top', outer[1] / 2 + 1.6);
      lamp.append(el('i', 'shade'), el('i', 'stem'), el('i', 'glow'));
      props.push(stand, foot, lamp);
      break;
    }
    case 'console': {
      const console_ = el('div', 'prop console', { 'aria-hidden': 'true' });
      console_.style.setProperty('--top', outer[1] / 2 + 9);
      props.push(console_, switchPlate(outer[0] / 2 + 16, 14));
      break;
    }
    case 'eink':
      props.push(switchPlate(outer[0] / 2 + 8, 2));
      break;
    case 'hand': {
      const back = el('div', 'prop hand hand--back', { 'aria-hidden': 'true' });
      back.innerHTML = HAND_BACK;
      const front = el('div', 'prop hand hand--front', { 'aria-hidden': 'true' });
      front.innerHTML = HAND_FRONT;
      props.push(back, front);
      break;
    }
    default:
      break;
  }
  const holder = el('div', 'device-holder');
  const front = props.filter((p) => p.classList.contains('hand--front'));
  holder.append(...props.filter((p) => !front.includes(p)), device, ...front);
  root.append(holder);
  return { root, glass, outer, spec, device };
}

/**
 * A hand holding the phone from below: palm and fingers behind it, the thumb
 * over its left edge. Drawn in the stage's own tones, nobody's in particular.
 * Units are cm (the phone is 7.36 × 15.06 cm with its bezel, centered on 0,0).
 */
const HAND_BACK = `<svg viewBox="-12 -10 24 30" width="100%" height="100%">
  <path class="hand-skin" d="M-4.1 4 C-4.9 6.4 -4.8 10 -4 12.4 L-3.3 22 L4.3 22 L4.7 12.4 C5.3 9.6 5.2 6 4.3 4 Z"/>
  <rect class="hand-skin" x="2.6" y="-1.1" width="1.85" height="1.75" rx="0.87"/>
  <rect class="hand-skin" x="2.6" y="0.8" width="1.95" height="1.75" rx="0.87"/>
  <rect class="hand-skin" x="2.6" y="2.7" width="1.9" height="1.75" rx="0.87"/>
  <rect class="hand-skin" x="2.6" y="4.6" width="1.7" height="1.65" rx="0.82"/>
</svg>`;

const HAND_FRONT = `<svg viewBox="-12 -10 24 30" width="100%" height="100%">
  <path class="hand-skin hand-thumb" d="M-4.6 9.2 C-4.8 6.8 -4.3 4.6 -3.3 3.4 C-2.8 2.8 -2.1 3 -2.1 3.8 C-2.1 5.6 -2.4 7.4 -2.7 9.2 C-2.9 10.8 -4.4 11 -4.6 9.2 Z"/>
</svg>`;

/**
 * Scale the scene to the stage: pixels per cm so the device takes its share
 * of the box, and the page inside the glass scaled to the glass.
 */
export function fitScene(scene, box) {
  const { spec, root, glass } = scene;
  if (spec.kind === 'admin') {
    const [w, h] = spec.css;
    const scale = Math.min((box.width * spec.fill[0]) / w, (box.height * spec.fill[1] - 34) / h, 1);
    root.style.setProperty('--admin-w', `${Math.round(w * scale)}px`);
    root.style.setProperty('--admin-h', `${Math.round(h * scale)}px`);
    glass.style.setProperty('--page-scale', scale);
    return scale;
  }
  const [ow, oh] = scene.outer;
  const cm = Math.min((box.width * spec.fill[0]) / ow, (box.height * spec.fill[1]) / oh);
  root.style.setProperty('--cm', `${cm}px`);
  const scale = (spec.screen[0] * cm) / spec.css[0];
  glass.style.setProperty('--page-scale', scale);
  return scale;
}
