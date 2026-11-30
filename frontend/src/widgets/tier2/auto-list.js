/**
 * Auto-populating list (FR-W-12) — a parity widget, split out of `tier2.js`.
 */

import { NAME, el, icon as iconEl, setText } from '../../core/dom.js';
import { clamp, formatState, friendlyName, isolate } from '../../core/format.js';
import { ICONS, iconForEntity } from '../../core/icons.js';
import { createTile, updateTile } from '../base.js';

export const autoListWidget = {
  type: 'auto-list',
  displayName: 'Auto list',
  category: 'entity',
  defaultSize: { w: 5, h: 6 },
  minSize: { w: 3, h: 2 },
  supportedDomains: [],
  configSchema: [
    { key: 'name', type: 'text', label: 'Title', default: 'Filtered' },
    { key: 'domain', type: 'text', label: 'Domain filter (e.g. light)' },
    { key: 'state', type: 'text', label: 'State filter (e.g. on)' },
    { key: 'device_class', type: 'text', label: 'Device class filter' },
    { key: 'area_id', type: 'text', label: 'Area filter' },
    { key: 'max_items', type: 'number', label: 'Max items', default: 20, min: 1, max: 100 },
    { key: 'empty_text', type: 'text', label: 'Text when empty', default: 'Nothing matches' },
  ],

  render(ctx) {
    const list = el('ul', { class: 'hd-autolist__list' });
    const body = el('div', { class: 'hd-autolist', children: [list] });
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--autolist',
      body,
      // A filter, not an entity — there is nothing to resolve an icon from.
      icon: ICONS.list,
    });
    /* Whole rows or none of that row — the roster's ladder, not a scroller.
     * A one-row Auto list on the wall used to draw the top of its first item
     * and clip the rest behind an invisible scroll; the rows that do not fit
     * are shed from the bottom and counted. */
    const more = el('li', { class: 'hd-autolist__more' });
    more.hidden = true;
    root._fitPlan = () => ({
      regions: [list, body],
      steps: [...list.querySelectorAll('.hd-autolist__item')]
        .reverse()
        .map((item) => ({ tier: 'preferred', node: item, counts: true })),
      counter: { node: more, text: (n) => `+${n} more` },
    });
    root._refs = { ...refs, list, more };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    setText(refs.nameNode, ctx.config?.name || 'Filtered');
    setText(refs.valueNode, '');
    root.classList.remove('is-unavailable', 'is-missing');

    const matches = filterEntities(ctx.states ?? {}, ctx.config ?? {}, ctx.registry);
    const limit = clamp(ctx.config?.max_items ?? 20, 1, 100);
    setText(refs.valueNode, matches.length ? String(matches.length) : '');

    const shown = matches.slice(0, limit);
    // Rebuilt only when a row would change: every state tick used to mint a
    // fresh list and the fit pass re-measured it. Same guard as the roster.
    const signature = shown
      .map(([entityId, state]) => `${entityId}:${friendlyName(state, {}, entityId)}=${formatState(state)}`)
      .join('|') || `empty:${ctx.config?.empty_text ?? ''}`;
    if (signature === refs.listSignature) return;
    refs.listSignature = signature;
    refs.list.replaceChildren(
      ...(shown.length
        ? shown.map(([entityId, state]) => {
            const open = (event) => {
              event.stopPropagation();
              (root._ctx ?? ctx).openMoreInfo?.(entityId);
            };
            return el('li', {
              class: 'hd-autolist__item',
              // A row is a button: tap opens the entity, and the keyboard gets
              // Enter and Space like every other row on the glass.
              attrs: { role: 'button', tabindex: '0', 'aria-label': `${isolate(friendlyName(state, {}, entityId))}: ${formatState(state)}` },
              children: [
                el('span', {
                  class: 'hd-autolist__icon',
                  children: [iconEl(iconForEntity(entityId, state), { size: 18 })],
                }),
                el('span', {
                  class: 'hd-autolist__name',
                  text: friendlyName(state, {}, entityId),
                  attrs: { ...NAME },
                }),
                el('span', { class: 'hd-autolist__state', text: formatState(state) }),
              ],
              on: {
                click: open,
                keydown: (event) => {
                  if (event.key !== 'Enter' && event.key !== ' ') return;
                  event.preventDefault();
                  open(event);
                },
              },
            });
          })
        : [
            el('li', {
              class: 'hd-autolist__empty',
              text: ctx.config?.empty_text ?? 'Nothing matches',
            }),
          ]),
      refs.more,
    );
    root._fit?.reflow();
  },
};

/**
 * The `auto-entities` power feature (§11½): membership by criteria rather than
 * by hand. Exported for testing because the filter *is* the widget.
 */
export function filterEntities(states, config, registry = null) {
  const domain = (config.domain ?? '').trim();
  const wantedState = (config.state ?? '').trim();
  const deviceClass = (config.device_class ?? '').trim();
  const areaId = (config.area_id ?? '').trim();

  return Object.entries(states)
    .filter(([entityId, state]) => {
      if (!state) return false;
      if (domain && !entityId.startsWith(`${domain}.`)) return false;
      if (wantedState && String(state.state) !== wantedState) return false;
      if (deviceClass && state.attributes?.device_class !== deviceClass) return false;
      if (areaId) {
        const info = registry?.[entityId];
        if (!info || info.area_id !== areaId) return false;
      }
      return true;
    })
    .sort((a, b) => friendlyName(a[1], {}, a[0]).localeCompare(friendlyName(b[1], {}, b[0])));
}
