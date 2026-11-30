/** The Toggle tile — FR-W-2. Split out of `widgets/tier1.js`. */

import { createTile, updateTile } from '../base.js';

// --- Toggle ----------------------------------------------------------------

export const toggleWidget = {
  type: 'toggle',
  displayName: 'Toggle',
  category: 'entity',
  defaultSize: { w: 4, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['switch', 'input_boolean', 'automation', 'fan', 'siren'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'icon', type: 'icon', label: 'Icon' },
  ],
  render(ctx) {
    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--toggle' });
    root._refs = refs;
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    if (!root._refs) return;
    updateTile(root, root._refs, ctx);
    root.classList.toggle('is-on', ctx.state?.state === 'on');
  },
  // No widget hook for the tap: nothing ever called `onAction`, so the
  // optimism it promised lived only in dead code while the real path —
  // wireActions → runAction → toggleEntity — waited out the whole HA round
  // trip. The flip now lives in `toggleEntity` itself (core/actions.js),
  // where every binary tap already travels.
};
