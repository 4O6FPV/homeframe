/**
 * The window's drawn figures for the theme variants (runtime/css/themes/window.css):
 * a clock dial for the glance (data-th-clock analog | instrument) and a level
 * figure for a tile (data-th-viz rings | dials). Built once, static; what moves
 * is a custom property the painters set (--hd-win-hour / --hd-win-minute in
 * turns, --hd-win-level 0..1), so a minute or a level change restyles one
 * transform or one dash offset, never the markup. Hidden (display: none) unless
 * a theme asks for them, so with no theme nothing of them is drawn.
 */

const NS = 'http://www.w3.org/2000/svg';

function svg(tag, attrs = {}, children = []) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  for (const child of children) node.append(child);
  return node;
}

const round = (n) => Math.round(n * 100) / 100;

/** A clock face: ticks (a minute track for the instrument), the four numerals, two hands and the hub. */
export function clockDial() {
  const ticks = [];
  for (let i = 0; i < 60; i += 1) {
    const hour = i % 5 === 0;
    const a = (i / 60) * Math.PI * 2;
    const r1 = hour ? 39 : 42.5;
    const r2 = 45;
    ticks.push(svg('line', {
      class: hour ? 'hd-win__dial-tick' : 'hd-win__dial-minute',
      x1: round(50 + Math.sin(a) * r1), y1: round(50 - Math.cos(a) * r1),
      x2: round(50 + Math.sin(a) * r2), y2: round(50 - Math.cos(a) * r2),
    }));
  }
  const numerals = [['12', 50, 23], ['3', 77, 50], ['6', 50, 77], ['9', 23, 50]]
    .map(([t, x, y]) => {
      const node = svg('text', { class: 'hd-win__dial-num', x, y });
      node.textContent = t;
      return node;
    });
  return svg('svg', { class: 'hd-win__dial', viewBox: '0 0 100 100', 'aria-hidden': 'true', focusable: 'false' }, [
    svg('circle', { class: 'hd-win__dial-face', cx: 50, cy: 50, r: 47 }),
    ...ticks,
    ...numerals,
    svg('line', { class: 'hd-win__dial-hour', x1: 50, y1: 50, x2: 50, y2: 27 }),
    svg('line', { class: 'hd-win__dial-min', x1: 50, y1: 56, x2: 50, y2: 13 }),
    svg('circle', { class: 'hd-win__dial-hub', cx: 50, cy: 50, r: 3.6 }),
  ]);
}

/** The hands' turns for a time, as the dial's custom properties. */
export function setDialTime(node, now = new Date()) {
  const m = now.getMinutes();
  const h = (now.getHours() % 12) + m / 60;
  node.style.setProperty('--hd-win-hour', `${round(h / 12)}turn`);
  node.style.setProperty('--hd-win-minute', `${round(m / 60)}turn`);
}

/**
 * A tile's level, drawn two ways (the theme picks one): a ring (track and arc,
 * the arc's dash offset from --hd-win-level) and a dial (a ticked half circle
 * with one needle turned by it).
 */
export function levelViz() {
  const ticks = [];
  for (let i = 0; i <= 10; i += 1) {
    const a = Math.PI * (1 - i / 10);
    const long = i % 5 === 0;
    ticks.push(svg('line', {
      class: 'hd-win__gauge-tick',
      x1: round(50 + Math.cos(a) * (long ? 33 : 37)), y1: round(52 - Math.sin(a) * (long ? 33 : 37)),
      x2: round(50 + Math.cos(a) * 42), y2: round(52 - Math.sin(a) * 42),
    }));
  }
  return svg('svg', { class: 'hd-win__viz', viewBox: '0 0 100 100', 'aria-hidden': 'true', focusable: 'false' }, [
    svg('g', { class: 'hd-win__ring' }, [
      svg('circle', { class: 'hd-win__ring-track', cx: 50, cy: 50, r: 40, pathLength: 100 }),
      svg('circle', { class: 'hd-win__ring-arc', cx: 50, cy: 50, r: 40, pathLength: 100 }),
    ]),
    svg('g', { class: 'hd-win__gauge' }, [
      ...ticks,
      svg('line', { class: 'hd-win__gauge-needle', x1: 50, y1: 52, x2: 50, y2: 16 }),
      svg('circle', { class: 'hd-win__gauge-hub', cx: 50, cy: 52, r: 3.5 }),
    ]),
  ]);
}
