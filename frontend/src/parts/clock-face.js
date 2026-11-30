/**
 * The analog face (ADMIN-UX-PLAN §16.4, the clock axis: `analog` and the small
 * dial beside the digits of `instrument`). One drawing for the header strip,
 * the clock tile and anything else that wants the time as hands.
 *
 * Twelve ticks, an hour and a minute hand in the ink, a second-hand-coloured
 * accent tip on the minute (no seconds: the face turns on the minute like the
 * rest of the wall, core/minute.js). Colours are the stylesheet's.
 */
const NS = 'http://www.w3.org/2000/svg';

function node(name, attrs) {
  const n = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  return n;
}

/** @returns {{root: SVGElement, set: (date?: Date) => void}} */
export function ClockFace() {
  const svg = node('svg', { viewBox: '0 0 100 100', class: 'hd-clockface', 'aria-hidden': 'true', 'data-part': 'clock-face' });
  svg.append(node('circle', { cx: 50, cy: 50, r: 46, class: 'hd-clockface__rim' }));
  for (let i = 0; i < 12; i += 1) {
    const a = (i / 12) * 2 * Math.PI;
    const long = i % 3 === 0;
    const r1 = 41;
    const r2 = long ? 33 : 37;
    svg.append(node('line', {
      x1: (50 + r1 * Math.sin(a)).toFixed(1), y1: (50 - r1 * Math.cos(a)).toFixed(1),
      x2: (50 + r2 * Math.sin(a)).toFixed(1), y2: (50 - r2 * Math.cos(a)).toFixed(1),
      class: long ? 'hd-clockface__tick is-major' : 'hd-clockface__tick',
    }));
  }
  const hour = node('line', { x1: 50, y1: 50, x2: 50, y2: 26, class: 'hd-clockface__hour' });
  const minute = node('line', { x1: 50, y1: 50, x2: 50, y2: 14, class: 'hd-clockface__minute' });
  const hub = node('circle', { cx: 50, cy: 50, r: 3.2, class: 'hd-clockface__hub' });
  svg.append(hour, minute, hub);
  return {
    root: svg,
    set(date = new Date()) {
      const m = date.getMinutes();
      const h = (date.getHours() % 12) + m / 60;
      hour.setAttribute('transform', `rotate(${(h * 30).toFixed(1)} 50 50)`);
      minute.setAttribute('transform', `rotate(${m * 6} 50 50)`);
    },
  };
}
