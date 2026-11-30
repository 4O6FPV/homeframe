/**
 * Energy card — shown when energy sensors exist: solar, grid, cost.
 *
 * Four numbers and the shape of the day: consumption today and this week,
 * what each cost, and a strip of hourly bars. The arithmetic all happens
 * server-side (`/api/ha/energy/summary`) against HA's own energy dashboard
 * config — this card only draws what it is told, which is also what keeps it
 * honest. Three empty states, each named:
 *
 *   - no energy config in HA        → say so, with where to set it up
 *   - config but no recorded rows   → "no consumption recorded yet"
 *   - consumption but no price data → the kWh stand alone; no invented cost
 *
 * A cost the server could not derive is *absent*, never estimated. A number
 * with a currency symbol carries authority a guess has no right to.
 */

import { createTile } from './base.js';
import { el, setText } from '../core/dom.js';
import { ICONS } from '../core/icons.js';
import { currentTier } from '../core/motion.js';
import { restingInterval } from '../core/rest.js';

/**
 * Statistics only gain a row an hour, so even the fast rung is generous.
 * The low tier stretches further: NFR-1's rung is still and cheap, and a
 * kitchen's cost-so-far does not change meaningfully in five minutes.
 */
export function energyRefreshMs(tier = currentTier()) {
  return tier === 'low' ? 15 * 60 * 1000 : 5 * 60 * 1000;
}

/** "12.4 kWh" — one decimal while it is small, whole once it is not. */
export function formatEnergy(value, unit = 'kWh') {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  const numeric = Number(value);
  const rounded = Math.abs(numeric) >= 100 ? Math.round(numeric) : Math.round(numeric * 10) / 10;
  return `${rounded} ${unit}`;
}

/** Money in the house's own currency, or a bare 2-decimal number without one. */
export function formatMoney(value, currency) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return null;
  if (currency) {
    try {
      return new Intl.NumberFormat(undefined, { style: 'currency', currency })
        .format(Number(value));
    } catch {
      /* an unknown currency code falls through to the bare number */
    }
  }
  return Number(value).toFixed(2);
}

function stat(label) {
  const value = el('div', { class: 'hd-energy__figure' });
  const cost = el('div', { class: 'hd-energy__cost' });
  const root = el('div', {
    class: 'hd-energy__stat',
    children: [el('div', { class: 'hd-energy__label', text: label }), value, cost],
  });
  return { root, value, cost };
}

export default {
  type: 'energy',
  displayName: 'Energy',
  category: 'system',
  defaultSize: { w: 6, h: 4 },
  minSize: { w: 3, h: 2 },

  configSchema: [
    { key: 'name', type: 'text', label: 'Title', default: 'Energy' },
    { key: 'show_cost', type: 'boolean', label: 'Show cost', default: true },
  ],

  render(ctx) {
    const today = stat('Today');
    const week = stat('This week');
    const stats = el('div', { class: 'hd-energy__stats', children: [today.root, week.root] });
    const bars = el('div', { class: 'hd-energy__bars', attrs: { 'aria-hidden': 'true' } });
    const caption = el('div', { class: 'hd-energy__caption' });
    const body = el('div', { class: 'hd-energy', children: [stats, bars, caption] });

    /* The tile scaffolding through `createTile` after all (batch 2, D20).
     *
     * It was hand-rolled here for a reason this file wrote down — "that helper
     * is entity-shaped … a card with no entity would render permanently
     * unavailable through it" — and the reason was exactly right:
     * `isReportOnly('')` is false and `isUnavailable(null)` is true, so the
     * default path dressed this card as a dead button. `subject: 'none'` is
     * the answer to that, rather than another hand-built root: what the hand
     * built was the markup, and what it went without was the measurement —
     * the size container, the rung stamp, the fit pass and a `_destroy` that
     * composes instead of replacing.
     *
     * The header is byte-for-byte the one this built: the icon circle, then
     * `.hd-tile__labels` holding the name. There is no value line, because
     * there is no state to say — the stats are the body. */
    const { root, refs } = createTile(ctx, {
      subject: 'none',
      header: true,
      extraClass: 'hd-tile--energy',
      icon: ICONS.flash,
      domain: 'energy',
      body,
    });
    const nameNode = refs.nameNode;

    root._ctx = ctx;
    const live = () => root._ctx ?? ctx;
    const state = { destroyed: false, timer: null, summary: null, failed: false };

    const load = async () => {
      if (state.destroyed || !live().api?.getEnergySummary) return;
      try {
        state.summary = await live().api.getEnergySummary();
        state.failed = false;
      } catch {
        // Keep the last summary if there was one; a stale number beats a
        // flash of "not configured" on every network blip.
        state.failed = state.summary === null;
      }
      if (!state.destroyed) paint();
    };

    const paint = () => {
      const summary = state.summary;
      const showCost = live().config?.show_cost !== false;

      if (state.failed || !summary) {
        stats.hidden = true;
        bars.hidden = true;
        setText(caption, state.failed ? 'Energy data unavailable' : 'Loading…');
        return;
      }
      if (!summary.configured) {
        stats.hidden = true;
        bars.hidden = true;
        // The honest empty state, with the way out of it.
        setText(caption, 'Energy isn’t set up in Home Assistant (Settings → Energy)');
        return;
      }

      const consumption = summary.consumption ?? {};
      const unit = consumption.unit ?? 'kWh';
      stats.hidden = false;
      setText(today.value, formatEnergy(consumption.today, unit));
      setText(week.value, formatEnergy(consumption.week, unit));

      const cost = summary.cost;
      const todayCost = showCost && cost ? formatMoney(cost.today, cost.currency) : null;
      const weekCost = showCost && cost ? formatMoney(cost.week, cost.currency) : null;
      setText(today.cost, todayCost ?? '');
      setText(week.cost, weekCost ?? '');
      today.cost.hidden = !todayCost;
      week.cost.hidden = !weekCost;

      if (consumption.today === null && consumption.week === null) {
        setText(caption, 'No consumption recorded yet');
      } else if (showCost && !cost) {
        // Derivable cost is absent — say why there is no number rather than
        // leaving a gap that reads as a bug (or worse, inventing one).
        setText(caption, 'No price data in HA’s energy settings');
      } else {
        setText(caption, '');
      }

      paintBars(summary.today_hours ?? []);
    };

    const paintBars = (hours) => {
      const values = hours
        .map((row) => Number(row?.value))
        .filter((value) => Number.isFinite(value) && value >= 0);
      bars.hidden = values.length < 2;
      if (bars.hidden) {
        bars.replaceChildren();
        return;
      }
      const peak = Math.max(...values, 0.001);
      bars.replaceChildren(
        ...values.map((value) =>
          el('i', {
            class: 'hd-energy__bar',
            // Never zero-height: an empty hour reads as an empty slot, not a
            // gap where a bar failed to draw — the graph widget's rule.
            style: { height: `${Math.max(3, Math.round((value / peak) * 100))}%` },
          }),
        ),
      );
    };

    load();
    // Rests with the panel: no fetch behind the screensaver, one refresh on
    // wake if any tick was skipped (core/rest.js).
    state.stopRefresh = restingInterval(load, energyRefreshMs());
    root._destroy = () => {
      state.destroyed = true;
      state.stopRefresh();
    };

    root._refs = { nameNode, stats, bars, caption, today, week, state, load, paint };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    root._ctx = ctx;
    setText(refs.nameNode, ctx.config?.name ?? 'Energy');
    refs.paint();
  },
};
