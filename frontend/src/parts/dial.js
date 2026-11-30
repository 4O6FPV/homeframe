/**
 * The dial: a 180-degree ticked scale with the accent needle (ADMIN-UX-PLAN
 * §16.4, the data-viz axis's fifth variant, `data-th-viz='dials'`). One shared
 * drawing for every tile that has a fraction to show (a light group's level, a
 * timer's run, a speaker's volume), so the instruments read alike.
 *
 * Geometry only: the colours are the stylesheet's (themes/board.css), the
 * ticks and the frame the ink, the needle the accent. The needle turns by a
 * transform, so a change is one attribute and never a redraw.
 */
const NS = 'http://www.w3.org/2000/svg';
const W = 120;
const H = 72;
const CX = 60;
const CY = 60;
const R = 48;
const TICKS = 11;

function node(name, attrs) {
  const n = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  return n;
}

/** The point at `t` (0 = left, 1 = right) on a radius `r` arc. */
function at(t, r) {
  const a = Math.PI * (1 - t);
  return [CX + r * Math.cos(a), CY - r * Math.sin(a)];
}

/**
 * @param {{min?: string, max?: string}} [labels] the scale's two ends
 * @returns {{root: SVGElement, set: (fraction: number|null) => void}}
 */
export function Dial({ min = '0', max = '100' } = {}) {
  const svg = node('svg', { viewBox: `0 0 ${W} ${H}`, class: 'hd-gaugedial', 'aria-hidden': 'true', 'data-part': 'dial' });
  for (let i = 0; i < TICKS; i += 1) {
    const t = i / (TICKS - 1);
    const major = i % 5 === 0;
    const [x1, y1] = at(t, R);
    const [x2, y2] = at(t, major ? R - 11 : R - 7);
    svg.append(node('line', {
      x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1),
      class: major ? 'hd-gaugedial__tick is-major' : 'hd-gaugedial__tick',
    }));
  }
  const lo = node('text', { x: 6, y: H - 2, class: 'hd-gaugedial__label' });
  lo.textContent = min;
  const hi = node('text', { x: W - 6, y: H - 2, class: 'hd-gaugedial__label is-end' });
  hi.textContent = max;
  const needle = node('line', { x1: CX, y1: CY, x2: CX - R + 14, y2: CY, class: 'hd-gaugedial__needle' });
  const hub = node('circle', { cx: CX, cy: CY, r: 4, class: 'hd-gaugedial__hub' });
  svg.append(lo, hi, needle, hub);
  return {
    root: svg,
    set(fraction) {
      const known = Number.isFinite(fraction);
      const f = known ? Math.min(1, Math.max(0, fraction)) : 0;
      needle.setAttribute('transform', `rotate(${(f * 180).toFixed(1)} ${CX} ${CY})`);
      svg.classList.toggle('is-unknown', !known);
    },
  };
}
