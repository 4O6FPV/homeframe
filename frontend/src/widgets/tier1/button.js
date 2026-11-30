/** The Button tile — FR-W-2. Split out of `widgets/tier1.js`. */

import { setText } from '../../core/dom.js';
import { friendlyName, isolate } from '../../core/format.js';
import { createTile, updateTile } from '../base.js';

// --- Button ----------------------------------------------------------------

export const buttonWidget = {
  type: 'button',
  displayName: 'Button',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['button', 'input_button', 'script', 'scene'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true },
    { key: 'name', type: 'text', label: 'Label' },
    { key: 'icon', type: 'icon', label: 'Icon' },
    { key: 'confirm', type: 'boolean', label: 'Confirm before running', default: false },
  ],
  render(ctx) {
    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--button' });
    root._refs = refs;
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    if (!root._refs) return;
    /* The authored confirmation rides the tap action, not a widget hook.
     *
     * "Confirm before running" was checked only by an `onAction` method that
     * nothing ever called, so a script marked as guarded ran on first tap.
     * Enriching the tap here — the same pattern the light uses for its hold —
     * puts the guard on the path taps actually travel: `runAction`, which
     * owns confirmation for every widget and resolves the same per-domain
     * services (press for a button, turn_on for a scene or script) the dead
     * hook duplicated. An explicitly configured tap still wins: an author
     * naming an action is different from a default guessing.
     */
    const entityId = ctx.config?.entity_id;
    const enriched = ctx.config?.confirm === true && !ctx.actions?.tap
      ? {
          ...ctx,
          actions: {
            ...ctx.actions,
            tap: {
              action: 'toggle',
              confirm: true,
              confirm_text: `Run ${isolate(friendlyName(ctx.state, ctx.config, entityId))}?`,
            },
          },
        }
      : ctx;
    updateTile(root, root._refs, enriched);
    // A button's "state" is its last-pressed timestamp, which is meaningless
    // on the tile face.
    setText(root._refs.valueNode, '');
  },
};
