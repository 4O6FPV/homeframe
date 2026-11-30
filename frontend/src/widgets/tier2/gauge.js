/**
 * The gauge (FR-W-13) — a parity widget, split out of `tier2.js`.
 */

import { el, setText } from '../../core/dom.js';
import { clamp, formatState } from '../../core/format.js';
import { createTile, updateTile } from '../base.js';

export const gaugeWidget = {
  type: 'gauge',
  displayName: 'Gauge',
  category: 'entity',
  defaultSize: { w: 3, h: 3 },
  minSize: { w: 2, h: 2 },
  supportedDomains: ['sensor', 'number', 'input_number'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Sensor', required: true },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'min', type: 'number', label: 'Minimum', default: 0 },
    { key: 'max', type: 'number', label: 'Maximum', default: 100 },
  ],
  render(ctx) {
    const arc = svg('path', { class: 'hd-gauge__value', fill: 'none' });
    const track = svg('path', {
      class: 'hd-gauge__track',
      fill: 'none',
      d: arcPath(1),
    });
    const graphic = svg('svg', { viewBox: '0 0 100 60', class: 'hd-gauge__svg' });
    graphic.append(track, arc);

    const readout = el('div', { class: ['hd-gauge__readout', 'hd-figure'] });
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--gauge',
      body: el('div', { class: 'hd-gauge', children: [graphic, readout] }),
    });
    root._refs = { ...refs, arc, readout };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    const value = Number(ctx.state?.state);
    const min = Number(ctx.config?.min ?? 0);
    const max = Number(ctx.config?.max ?? 100);
    const fraction =
      Number.isNaN(value) || max <= min ? 0 : clamp((value - min) / (max - min), 0, 1);

    refs.arc.setAttribute('d', arcPath(fraction));
    // A reading, not an acknowledgement — shown at once. The *arc* still
    // sweeps, because that is the shape of the change rather than the value of
    // it, and nobody reads a number off an arc.
    setText(refs.readout, formatState(ctx.state));
    setText(refs.valueNode, '');
  },
};

function svg(tag, attrs) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
}

/**
 * A 180-degree arc across the top of the dial, from (10,55) round to (90,55),
 * swept to `fraction`.
 *
 * The angle runs *with* the fill — 0 at the left endpoint, pi at the right —
 * which sounds obvious and was not what this did. It measured from the far end
 * and then negated the cosine, which mirrored the whole gauge: the fill grew
 * from the right, and the endpoint at f=1 landed back on the start point. An
 * arc whose endpoints coincide draws nothing at all, so the *track* — drawn at
 * `arcPath(1)` by definition — was invisible on every gauge ever rendered.
 *
 * `large-arc-flag` is always 0 for the same reason: a half-dial never sweeps
 * more than 180 degrees, so the minor arc is always the one wanted. Setting it
 * from `fraction > 0.5` sent everything above half the wrong way round the
 * circle — a 68% gauge drew a near-complete ring 80 units across, hanging out
 * of its own tile. Both faults were hidden by the missing stroke.
 */
function arcPath(fraction) {
  const swept = clamp(fraction, 0, 1);
  if (swept <= 0) return 'M10,55';
  const angle = Math.PI * swept;
  const x = 50 - 40 * Math.cos(angle);
  const y = 55 - 40 * Math.sin(angle);
  return `M10,55 A40,40 0 0,1 ${x.toFixed(2)},${y.toFixed(2)}`;
}

// Exported for the unit test: the geometry is the whole widget, and asserting
// it through a rendered DOM would only prove that *something* was drawn.
export { arcPath as _arcPath };
