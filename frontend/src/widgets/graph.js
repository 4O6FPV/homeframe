/**
 * Statistics graph — FR-W-14.
 *
 * A tile-sized answer to "what has this been doing?", which on a kitchen panel
 * is usually the temperature overnight or the energy since midnight — neither
 * of which the current value tells you.
 *
 * It reads Home Assistant's *long-term statistics* rather than its history, and
 * the distinction is the whole reason this is a separate widget. The recorder
 * keeps raw state for a few days and statistics for years, downsampled to one
 * row an hour. A week of a temperature sensor is tens of thousands of state
 * rows and 168 statistics rows; asking history for a week is asking a Pi to
 * parse megabytes to draw a line 300px wide.
 *
 * Only entities with a `state_class` have statistics, which is a minority — so
 * an empty answer is the *expected* one, and the widget falls back to history
 * and says which it drew. Silently plotting a different dataset than the one
 * asked for is how a graph comes to disagree with the number above it.
 *
 * Drawn by hand in SVG, like the more-info graph and for the same reason: NFR-2
 * gives the entire runtime 300 KB gzip, and Chart.js alone is 70 of them.
 */

import { el, setText } from '../core/dom.js';
import { friendlyName, isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { restingInterval } from '../core/rest.js';
import { createTile, updateTile } from './base.js';

const REFRESH_MS = 5 * 60 * 1000;
const VIEW = { width: 320, height: 120 };
const PAD = { top: 10, right: 6, bottom: 4, left: 6 };

/**
 * What to plot, per kind of sensor.
 *
 * `mean` is the shape of a temperature; `sum` is the shape of a meter, where
 * the reading only ever climbs and the interesting number is the increase over
 * each period. Plotting a meter's `mean` draws a staircase that looks like a
 * fault, and plotting a temperature's `sum` draws a ramp that means nothing.
 */
const STAT_FOR = { measurement: 'mean', total: 'change', total_increasing: 'change' };

function svgNode(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined) node.setAttribute(key, String(value));
  }
  return node;
}

/** The series a set of statistics rows yields for the chosen statistic. */
export function seriesFrom(rows, statistic) {
  const series = [];
  for (const row of rows ?? []) {
    if (!row) continue;
    const at = Number(row.start);
    let value = row[statistic];
    // `change` is what HA calls the per-period increase of a total, and older
    // cores do not send it — deriving it from consecutive sums is the same
    // number and keeps the widget working against both.
    if (value === undefined && statistic === 'change' && row.sum !== undefined) {
      const previous = series.at(-1);
      value = previous === undefined ? 0 : Number(row.sum) - previous.sum;
      series.push({ at, value: Number(value), sum: Number(row.sum) });
      continue;
    }
    if (value === undefined || value === null) continue;
    const numeric = Number(value);
    if (!Number.isFinite(numeric) || !Number.isFinite(at)) continue;
    series.push({ at, value: numeric, sum: Number(row.sum ?? numeric) });
  }
  return series;
}

/** History points (`{s, lu}`) as the same series shape. */
export function seriesFromHistory(points) {
  const series = [];
  for (const point of points ?? []) {
    const value = Number(point?.s);
    const at = Number(point?.lu) * 1000;
    if (!Number.isFinite(value) || !Number.isFinite(at)) continue;
    series.push({ at, value, sum: value });
  }
  return series;
}

/**
 * The y range to draw in.
 *
 * Padded by a tenth so the line never touches the frame, and never
 * zero-height: a sensor that has held one value all day would otherwise divide
 * by zero and put every point on the same pixel row, which reads as a flat line
 * at an arbitrary height rather than as "steady".
 */
export function boundsOf(series, { fromZero = false } = {}) {
  const values = series.map((point) => point.value);
  let low = fromZero ? Math.min(0, ...values) : Math.min(...values);
  let high = Math.max(...values);
  if (!Number.isFinite(low) || !Number.isFinite(high)) return { low: 0, high: 1 };
  if (high - low < 1e-9) {
    const nudge = Math.max(Math.abs(high) * 0.05, 0.5);
    low -= nudge;
    high += nudge;
  } else {
    const margin = (high - low) * 0.1;
    low -= margin;
    high += margin;
  }
  return { low, high };
}

function plot(series, bounds) {
  const width = VIEW.width - PAD.left - PAD.right;
  const height = VIEW.height - PAD.top - PAD.bottom;
  const first = series[0].at;
  const span = Math.max(1, series.at(-1).at - first);
  const range = bounds.high - bounds.low;

  return series.map((point) => ({
    x: PAD.left + ((point.at - first) / span) * width,
    y: PAD.top + (1 - (point.value - bounds.low) / range) * height,
  }));
}

/** The line, and the area under it. */
export function buildPaths(series, bounds) {
  const points = plot(series, bounds);
  const line = points
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${point.x.toFixed(1)},${point.y.toFixed(1)}`)
    .join(' ');
  const floor = (VIEW.height - PAD.bottom).toFixed(1);
  const area = `${line} L${points.at(-1).x.toFixed(1)},${floor} L${points[0].x.toFixed(1)},${floor} Z`;
  return { line, area };
}

/** Bars, for a total — an hour of energy is a quantity, not a reading. */
export function buildBars(series, bounds) {
  const width = VIEW.width - PAD.left - PAD.right;
  const height = VIEW.height - PAD.top - PAD.bottom;
  const floor = VIEW.height - PAD.bottom;
  const slot = width / series.length;
  const range = bounds.high - bounds.low;

  return series.map((point, index) => {
    const top = PAD.top + (1 - (point.value - bounds.low) / range) * height;
    return {
      x: PAD.left + index * slot + slot * 0.15,
      // Never zero: a period with nothing in it should read as an empty slot
      // rather than as a gap where a bar failed to draw.
      y: Math.min(top, floor - 1),
      width: Math.max(1, slot * 0.7),
      height: Math.max(1, floor - top),
    };
  });
}

export default {
  type: 'graph',
  displayName: 'Graph',
  category: 'entity',
  defaultSize: { w: 6, h: 4 },
  minSize: { w: 3, h: 2 },
  supportedDomains: ['sensor', 'number', 'input_number'],

  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Sensor', required: true },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'hours', type: 'number', label: 'Hours shown', default: 24, min: 1, max: 720 },
    { key: 'statistic', type: 'select', label: 'Statistic',
      options: ['auto', 'mean', 'min', 'max', 'change'], default: 'auto' },
    { key: 'style', type: 'select', label: 'Style',
      options: ['auto', 'line', 'bars'], default: 'auto' },
    { key: 'from_zero', type: 'boolean', label: 'Start the axis at zero', default: false },
  ],

  render(ctx) {
    const graph = svgNode('svg', {
      viewBox: `0 0 ${VIEW.width} ${VIEW.height}`,
      class: 'hd-graph__svg',
      role: 'img',
      preserveAspectRatio: 'none',
    });
    const caption = el('div', { class: 'hd-graph__caption' });
    const body = el('div', { class: 'hd-graph', children: [graph, caption] });

    const { root, refs } = createTile(ctx, {
      extraClass: 'hd-tile--graph',
      body,
      icon: ICONS.chart,
    });

    const state = { destroyed: false, timer: null, series: [], source: null };
    const live = () => root._ctx ?? ctx;

    const load = async () => {
      const config = live().config ?? {};
      const entityId = config.entity_id;
      if (!entityId || state.destroyed) return;
      const hours = clampHours(config.hours);

      // Statistics first, history second — and it says which it drew, because
      // a graph that quietly plots a different dataset from the one asked for
      // is a graph that disagrees with the number above it for no visible
      // reason.
      let series = [];
      let source = null;
      const statistic = chosenStatistic(config, live().state);
      try {
        const data = await live().api.getStatistics(entityId, {
          hours,
          period: hours > 72 ? 'day' : 'hour',
          types: statistic === 'change' ? 'change,sum' : statistic,
        });
        series = seriesFrom(data.statistics, statistic);
        if (series.length) source = 'statistics';
      } catch {
        /* fall through to history */
      }

      if (!series.length) {
        try {
          const data = await live().api.getHistory(entityId, Math.min(hours, 72));
          series = seriesFromHistory(data.history);
          if (series.length) source = 'history';
        } catch {
          /* nothing to draw; the caption says so */
        }
      }

      if (state.destroyed) return;
      state.series = series;
      state.source = source;
      paint();
    };

    const paint = () => {
      if (state.destroyed) return;
      const config = live().config ?? {};
      const unit = live().state?.attributes?.unit_of_measurement ?? '';

      if (state.series.length < 2) {
        graph.replaceChildren();
        setText(caption, state.source === null ? 'No recorded history' : 'Not enough data yet');
        return;
      }

      const statistic = chosenStatistic(config, live().state);
      const bars = chosenStyle(config, statistic) === 'bars';
      const bounds = boundsOf(state.series, {
        // Bars are read as quantities and a bar chart that does not start at
        // zero exaggerates every difference in it.
        fromZero: bars || config.from_zero === true,
      });

      graph.replaceChildren(
        ...(bars
          ? buildBars(state.series, bounds).map((bar) =>
              svgNode('rect', { ...bar, class: 'hd-graph__bar', rx: 1 }))
          : (() => {
              const { line, area } = buildPaths(state.series, bounds);
              return [
                svgNode('path', { d: area, class: 'hd-graph__area' }),
                svgNode('path', { d: line, class: 'hd-graph__line', fill: 'none' }),
              ];
            })()),
      );

      const low = state.series.reduce((a, b) => (b.value < a.value ? b : a));
      const high = state.series.reduce((a, b) => (b.value > a.value ? b : a));
      // Low and high rather than a full axis: on a tile this size an axis is
      // four unreadable labels, and the two numbers you actually want from a
      // glance are the extremes.
      setText(
        caption,
        `${format(low.value)}–${format(high.value)}${unit ? ` ${unit}` : ''}` +
          `${state.source === 'history' ? ' · recent history' : ''}`,
      );
      graph.setAttribute(
        'aria-label',
        `${isolate(friendlyName(live().state, config, config.entity_id))}: ` +
          `${format(low.value)} to ${format(high.value)} ${unit}`.trim(),
      );
    };

    load();
    // Rests with the panel: no fetch behind the screensaver, one refresh on
    // wake if any tick was skipped (core/rest.js).
    state.stopRefresh = restingInterval(load, REFRESH_MS);
    root._destroy = () => {
      state.destroyed = true;
      state.stopRefresh();
    };

    root._refs = { ...refs, graph, caption, state, load, paint };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);
    // The header carried the entity's current reading and the caption carried
    // the range it sits inside — two overlapping facts, one of which the graph
    // itself already draws. The caption is the one that says something the
    // picture does not.
    setText(refs.valueNode, '');
    refs.paint();
  },
};

function clampHours(value) {
  const hours = Number(value ?? 24);
  return Number.isFinite(hours) ? Math.min(720, Math.max(1, Math.round(hours))) : 24;
}

/** `auto` reads the entity's own `state_class`, which is what HA records by. */
function chosenStatistic(config, state) {
  const configured = config?.statistic;
  if (configured && configured !== 'auto') return configured;
  return STAT_FOR[state?.attributes?.state_class] ?? 'mean';
}

/** A total is a quantity per period, and a quantity reads as a bar. */
function chosenStyle(config, statistic) {
  const configured = config?.style;
  if (configured && configured !== 'auto') return configured;
  return statistic === 'change' ? 'bars' : 'line';
}

function format(value) {
  const rounded = Math.abs(value) >= 100 ? Math.round(value) : Math.round(value * 10) / 10;
  return String(rounded);
}
