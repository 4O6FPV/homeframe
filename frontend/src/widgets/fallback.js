/**
 * Generic fallback widget — FR-W-3.
 *
 * "The architectural promise that we never *lose* the ability to see or
 * control an entity — even a niche or brand-new domain HA adds later works on
 * day one, just less prettily until we build a dedicated widget."
 *
 * So this widget is domain-agnostic on purpose. It reads nothing that only
 * exists on lights or covers; it renders name, state, and an icon derived from
 * `device_class`/domain, and opens more-info. If the entity looks toggleable it
 * offers a toggle, because for most domains that is the one control that
 * matters — but it never *requires* that to render.
 *
 * This is also what stands in when a dashboard references a widget type that
 * no longer exists (a removed plugin), so a missing widget degrades to a
 * working tile rather than a blank hole.
 */

import { el } from '../core/dom.js';
import { formatState, friendlyName, isUnavailable } from '../core/format.js';
import { createTile, updateTile } from './base.js';

/** Domains where a plain tap-to-toggle is the sensible default. */
const TOGGLEABLE_DOMAINS = new Set([
  'light', 'switch', 'input_boolean', 'fan', 'siren', 'humidifier',
  'automation', 'script', 'scene', 'button', 'input_button', 'lock',
  'cover', 'media_player', 'vacuum',
]);

export default {
  type: 'entity',
  displayName: 'Entity',
  category: 'entity',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 2, h: 1 },
  // Empty means "no domain restriction" — the picker offers this for anything,
  // which is precisely the guarantee.
  supportedDomains: [],

  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'icon', type: 'icon', label: 'Icon' },
    { key: 'show_state', type: 'boolean', label: 'Show state', default: true },
  ],

  render(ctx) {
    const entityId = ctx.config?.entity_id ?? ctx.config?.entity ?? '';

    // A widget with no entity configured is a builder-time state, not an
    // error: the user just dropped it and has not picked one yet.
    if (!entityId) {
      return el('div', {
        class: ['hd-tile', 'hd-tile--unconfigured'],
        children: [
          el('div', { class: 'hd-tile__name', text: 'No entity selected' }),
          el('div', { class: 'hd-tile__value', text: 'Pick one in the sidebar' }),
        ],
      });
    }

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--entity' });

    // A referenced entity HA does not know about (FR-HA-9 "removed entity →
    // broken-widget placeholder"). Still renders, still opens more-info.
    if (!ctx.state && ctx.registryMissing) {
      root.classList.add('hd-tile--broken');
      refs.valueNode.textContent = 'Entity not found';
    }

    root._refs = refs;
    return root;
  },

  update(root, ctx) {
    if (!root._refs) return;
    updateTile(root, root._refs, ctx);

    if (ctx.config?.show_state === false) {
      root._refs.valueNode.textContent = '';
    }
  },

  /** Reported to the builder so it can suggest a default tap action. */
  defaultActions(entityId) {
    const domain = entityId?.split('.')[0] ?? '';
    return {
      tap: { action: TOGGLEABLE_DOMAINS.has(domain) ? 'toggle' : 'more-info' },
      hold: { action: 'more-info' },
      double_tap: { action: 'none' },
    };
  },
};

export { formatState, friendlyName, isUnavailable };
