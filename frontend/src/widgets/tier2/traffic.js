/**
 * Traffic / commute (FR-W-9) — a parity widget, split out of `tier2.js`.
 */

import { el, setText } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { createTile, updateTile } from '../base.js';

export const trafficWidget = {
  type: 'traffic',
  displayName: 'Commute',
  category: 'entity',
  defaultSize: { w: 4, h: 3 },
  minSize: { w: 3, h: 2 },
  supportedDomains: ['sensor'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Travel-time sensor', required: true,
      domains: ['sensor'] },
    { key: 'name', type: 'text', label: 'Label' },
    { key: 'baseline', type: 'number', label: 'Typical minutes (for delta)', min: 0, max: 600 },
  ],

  render(ctx) {
    const duration = el('div', { class: 'hd-traffic__duration' });
    const delta = el('div', { class: 'hd-traffic__delta' });
    const route = el('div', { class: 'hd-traffic__route' });
    const body = el('div', { class: 'hd-traffic', children: [duration, delta, route] });

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--traffic', body });
    root._refs = { ...refs, duration, delta, route };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    // §5.2b: "the widget renders its sensors, it does not call a maps API
    // directly". Without the integration there is nothing to show, and saying
    // so is better than an empty tile that looks broken.
    if (!ctx.config?.entity_id || (!ctx.state && ctx.mode === 'runtime')) {
      setText(refs.duration, '—');
      setText(refs.delta, 'Not configured');
      setText(refs.route, 'Add a travel-time sensor in Home Assistant');
      return;
    }

    const attributes = ctx.state?.attributes ?? {};
    const minutes = Number(ctx.state?.state);
    setText(refs.duration, Number.isNaN(minutes) ? '—' : `${Math.round(minutes)} min`);

    const baseline = Number(ctx.config?.baseline ?? attributes.duration);
    if (!Number.isNaN(minutes) && !Number.isNaN(baseline) && baseline > 0) {
      const difference = Math.round(minutes - baseline);
      setText(
        refs.delta,
        difference === 0
          ? 'On time'
          : difference > 0
            ? `${difference} min slower than usual`
            : `${Math.abs(difference)} min faster than usual`,
      );
      root.classList.toggle('is-delayed', difference > 2);
    } else {
      setText(refs.delta, '');
    }

    setText(
      refs.route,
      [attributes.origin, attributes.destination].filter(Boolean).map(isolate).join(' → '),
    );
    setText(refs.valueNode, '');
  },
};
