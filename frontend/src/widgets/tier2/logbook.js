/**
 * The logbook (FR-W-13). Split out of `tier2.js`.
 */

import { el, setText } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { restingInterval } from '../../core/rest.js';
import { createTile, updateTile } from '../base.js';
import { formatLocale } from '../../core/i18n.js';

export const logbookWidget = {
  type: 'logbook',
  displayName: 'Logbook',
  category: 'entity',
  defaultSize: { w: 5, h: 5 },
  minSize: { w: 3, h: 2 },
  supportedDomains: [],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Entity', required: true },
    { key: 'name', type: 'text', label: 'Title' },
    { key: 'hours', type: 'number', label: 'Hours of history', default: 24, min: 1, max: 168 },
  ],
  render(ctx) {
    const list = el('ul', { class: 'hd-logbook' });
    // A logbook is a list, and a list that shows five of thirty without saying
    // so is not a shorter list — it is a wrong one. "18 earlier" is the whole
    // difference between "nothing else happened" and "look in the history".
    const earlier = el('li', { class: 'hd-logbook__earlier' });
    earlier.hidden = true;
    const wrap = el('div', { class: 'hd-logbookwrap', children: [list] });
    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--logbook',
      body: wrap,
    });

    // Newest first is how the list is built, so the rows that give way are the
    // *oldest* — which is the right end to lose. An entry sliced in half at
    // the fold is a time you cannot read beside a name you cannot read.
    root._fitPlan = () => ({
      regions: [wrap, list],
      steps: [...list.querySelectorAll('.hd-logbook__entry')]
        .reverse()
        .map((entry) => ({ tier: 'preferred', node: entry, counts: true })),
      counter: { node: earlier, text: (n) => `${n} earlier` },
    });

    const state = { destroyed: false, timer: null };
    const load = async () => {
      const live = root._ctx ?? ctx;
      const entityId = live.config?.entity_id;
      if (!entityId || state.destroyed) return;
      try {
        const data = await live.api.getLogbook(entityId, live.config?.hours ?? 24);
        if (state.destroyed) return;
        // Newest first, and the cap taken from the newest end.
        //
        // Home Assistant returns the window in chronological order, so
        // `slice(0, 30)` kept the *oldest* thirty: a tile titled "Recent
        // activity", asked for 48 hours of a front door, showed what happened
        // the night before last and hid this evening off the bottom edge.
        const entries = [...(data.entries ?? [])].reverse().slice(0, 30);
        list.replaceChildren(
          ...entries.map((entry) =>
            el('li', {
              class: 'hd-logbook__entry',
              children: [
                el('span', {
                  class: 'hd-logbook__when',
                  text: entry.when
                    ? new Date(entry.when * 1000).toLocaleTimeString(formatLocale(), {
                        hour: 'numeric',
                        minute: '2-digit',
                      })
                    : '',
                }),
                el('span', {
                  class: 'hd-logbook__what',
                  text: `${isolate(entry.name ?? '')} ${entry.message ?? entry.state ?? ''}`.trim(),
                }),
              ],
            }),
          ),
          earlier,
        );
      } catch {
        list.replaceChildren(
          el('li', { class: 'hd-logbook__entry', text: 'Unavailable' }),
          earlier,
        );
      }
      // A fresh list is a fresh plan, and the rows are the only thing on this
      // card that can give way.
      root._fit?.reflow();
    };

    load();
    // Rests with the panel: a logbook polled every minute behind a black
    // screen is exactly the idle cost NFR-1 forbids (core/rest.js).
    state.stopRefresh = restingInterval(load, 60000);
    root._destroy = () => {
      state.destroyed = true;
      state.stopRefresh();
    };
    root._refs = { ...refs, list, load };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    if (ctx.config?.name) setText(refs.nameNode, ctx.config.name);
  },
};
