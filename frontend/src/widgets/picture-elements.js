/**
 * Picture-elements / floorplan — FR-W-11.
 *
 * "Place tappable controls + state overlays on a room image or floorplan.
 *  Hugely popular and fiddly in Lovelace — our drag editor can make it better."
 *
 * The layout model is deliberately *not* the grid: overlays are positioned as
 * percentages of the image, which is what makes a floorplan survive being shown
 * on a 5" panel and a 35" TV. Absolute pixels would drift the moment the image
 * scaled, and that drift is exactly what makes the Lovelace version fiddly —
 * you tune pin positions against one screen and they are wrong on another.
 *
 * Percentages also make the builder's pin-placement editor trivial to get
 * right: the number stored is the number the author dragged to, in the same
 * units, at any zoom.
 */

import { NAME, el, icon as iconEl, safeUrl, setText } from '../core/dom.js';
import { formatState, friendlyName, isActive, isolate } from '../core/format.js';
import { iconForEntity, ICONS } from '../core/icons.js';
import { runAction } from '../core/actions.js';
import { createTile, updateTile } from './base.js';

/** Overlay kinds. `state-icon` is the workhorse; the others are labels. */
const KINDS = ['state-icon', 'state-label', 'state-badge', 'button'];

export default {
  type: 'picture-elements',
  displayName: 'Floorplan',
  category: 'system',
  defaultSize: { w: 10, h: 8 },
  minSize: { w: 3, h: 3 },

  configSchema: [
    { key: 'image', type: 'text', label: 'Background image URL', required: true },
    { key: 'name', type: 'text', label: 'Title' },
    { key: 'fit', type: 'select', label: 'Image fit', default: 'contain',
      options: ['contain', 'cover'] },
    // Overlays are authored by the builder's pin editor and stored as an
    // array; the generated form shows them as a list rather than raw JSON.
    { key: 'elements', type: 'entity-list', label: 'Overlay entities' },
  ],

  render(ctx) {
    const image = el('img', {
      class: 'hd-floorplan__image',
      attrs: { alt: '', decoding: 'async' },
    });
    const layer = el('div', { class: 'hd-floorplan__layer' });
    const frame = el('div', { class: 'hd-floorplan', children: [image, layer] });

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--floorplan',
      body: frame,
      // A floorplan is a picture plus overlays; it has no entity of its own, so
      // icon resolution had nothing to work from and captioned it with the
      // unknown-entity question mark.
      icon: ICONS.floorPlan,
    });
    root._refs = { ...refs, image, layer, frame };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    setText(refs.nameNode, ctx.config?.name || 'Floorplan');
    setText(refs.valueNode, '');
    // A floorplan has no backing entity of its own.
    root.classList.remove('is-unavailable', 'is-missing');
    (refs.activator ?? root).setAttribute('aria-disabled', 'false');

    const url = safeUrl(ctx.config?.image ?? '');
    if (url) {
      if (refs.image.getAttribute('src') !== url) refs.image.src = url;
      refs.image.hidden = false;
    } else {
      refs.image.hidden = true;
    }
    refs.frame.dataset.fit = ctx.config?.fit === 'cover' ? 'cover' : 'contain';

    refs.layer.replaceChildren(
      ...normaliseElements(ctx.config).map((element) => buildOverlay(element, ctx)),
    );
  },
};

/**
 * Accepts either a rich `elements` array (from the pin editor) or a plain list
 * of entity ids (from the generic form), so a floorplan is usable before the
 * visual editor has been touched.
 */
export function normaliseElements(config) {
  const raw = config?.elements;
  if (!Array.isArray(raw)) return [];

  return raw
    .map((entry, index) => {
      if (typeof entry === 'string') {
        // Entities added through the generic picker get laid out in a column
        // rather than stacked at one point, so they are all reachable.
        return {
          entity_id: entry,
          kind: 'state-icon',
          x: 10,
          y: 10 + index * 12,
        };
      }
      if (!entry || typeof entry !== 'object') return null;
      return {
        entity_id: typeof entry.entity_id === 'string' ? entry.entity_id : '',
        kind: KINDS.includes(entry.kind) ? entry.kind : 'state-icon',
        // Percentages, clamped so a bad value cannot place a pin off-image
        // where nobody can tap it.
        x: clampPercent(entry.x),
        y: clampPercent(entry.y),
        label: typeof entry.label === 'string' ? entry.label : null,
        actions: entry.actions ?? null,
      };
    })
    .filter((element) => element && element.entity_id);
}

function buildOverlay(element, ctx) {
  const state = ctx.states?.[element.entity_id] ?? null;
  const label =
    element.label ?? friendlyName(state, {}, element.entity_id);

  const children =
    element.kind === 'state-icon'
      ? [iconEl(iconForEntity(element.entity_id, state), { size: 22 })]
      : element.kind === 'state-badge'
        ? [
            el('span', { class: 'hd-floorplan__badge-name', text: label, attrs: { ...NAME } }),
            el('span', { class: 'hd-floorplan__badge-state', text: formatState(state) }),
          ]
        : element.kind === 'button'
          ? [el('span', { text: label, attrs: { ...NAME } })]
          : [el('span', { text: formatState(state) })];

  const overlay = el('button', {
    class: [
      'hd-floorplan__element',
      `hd-floorplan__element--${element.kind}`,
      isActive(state) ? 'is-on' : null,
    ],
    attrs: {
      type: 'button',
      'aria-label': `${isolate(label)}: ${formatState(state)}`,
      title: label,
    },
    // Percentage placement: survives any panel size unchanged.
    style: { left: `${element.x}%`, top: `${element.y}%` },
    children,
    on: {
      click: (event) => {
        event.stopPropagation();
        const actions = element.actions ?? {};
        runAction(
          actions.tap ?? { action: 'toggle' },
          // Config rebound to the pin's entity so a configured action targets
          // it — but that same rebinding makes the pin read as "the tile's
          // own entity" to `toggleEntity`'s optimistic flip, and the spread
          // carries `ctx.element`: the whole floorplan card. The flip landed
          // there — a full-card `is-on` wash for one pin's lamp — and never
          // reconciled, because this widget's update manages overlays, not
          // the root's on-state. Right value, wrong subject. So the element
          // is dropped: the pin's acknowledgement is the overlay rebuild when
          // the state push arrives.
          { ...ctx, state, config: { entity_id: element.entity_id }, element: null },
          element.entity_id,
        );
      },
      // The tile beneath must not also receive the press.
      pointerdown: (event) => event.stopPropagation(),
    },
  });

  return overlay;
}

function clampPercent(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return 50;
  return Math.min(98, Math.max(2, number));
}

export { KINDS, clampPercent };
