/**
 * The statistics graph — FR-W-14.
 *
 * Almost all of a graph is arithmetic that is invisible until it is wrong:
 * which statistic to plot for which kind of sensor, what to do when a sensor
 * has held one value all day, and whether the fallback to history is announced
 * or silent. Each of those produces a plausible-looking line when it is wrong,
 * which is the worst kind of bug a graph can have.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import graphWidget, {
  boundsOf,
  buildBars,
  buildPaths,
  seriesFrom,
  seriesFromHistory,
} from './graph.js';

const HOUR = 3600_000;
const T0 = 1_721_000_000_000;

const stats = (...values) =>
  values.map((value, index) => ({
    start: T0 + index * HOUR,
    end: T0 + (index + 1) * HOUR,
    mean: value,
    min: value - 1,
    max: value + 1,
  }));

function makeCtx(overrides = {}) {
  return {
    config: { entity_id: 'sensor.bedroom_temperature' },
    state: {
      entity_id: 'sensor.bedroom_temperature',
      state: '21',
      attributes: { friendly_name: 'Bedroom', unit_of_measurement: '°C',
        state_class: 'measurement' },
    },
    states: {},
    actions: {},
    callService: vi.fn(),
    api: {
      getStatistics: vi.fn().mockResolvedValue({ statistics: stats(20, 21, 22) }),
      getHistory: vi.fn().mockResolvedValue({ history: [] }),
    },
    ...overrides,
  };
}

async function render(ctx = makeCtx()) {
  const root = graphWidget.render(ctx);
  document.body.append(root);
  await vi.waitFor(() => {
    if (!root.querySelector('.hd-graph__caption')?.textContent) throw new Error('not drawn');
  });
  return root;
}

const caption = (root) => root.querySelector('.hd-graph__caption').textContent;

beforeEach(() => {
  document.body.replaceChildren();
});

describe('reading statistics rows', () => {
  it('takes the named statistic', () => {
    expect(seriesFrom(stats(20, 21), 'mean').map((p) => p.value)).toEqual([20, 21]);
    expect(seriesFrom(stats(20, 21), 'max').map((p) => p.value)).toEqual([21, 22]);
  });

  it('derives `change` from consecutive sums when HA does not send it', () => {
    // `change` is a newer field. Deriving it is the same number and keeps the
    // widget working against an older core rather than drawing nothing.
    const rows = [
      { start: T0, sum: 100 },
      { start: T0 + HOUR, sum: 104 },
      { start: T0 + 2 * HOUR, sum: 111 },
    ];
    expect(seriesFrom(rows, 'change').map((p) => p.value)).toEqual([0, 4, 7]);
  });

  it('prefers a `change` HA did send', () => {
    const rows = [
      { start: T0, sum: 100, change: 3 },
      { start: T0 + HOUR, sum: 104, change: 4 },
    ];
    expect(seriesFrom(rows, 'change').map((p) => p.value)).toEqual([3, 4]);
  });

  it('drops rows with nothing to plot rather than plotting NaN', () => {
    const rows = [
      { start: T0, mean: 20 },
      { start: T0 + HOUR, mean: null },
      { start: T0 + 2 * HOUR },
      null,
      { start: 'nonsense', mean: 5 },
      { start: T0 + 3 * HOUR, mean: 'warm' },
      { start: T0 + 4 * HOUR, mean: 22 },
    ];
    expect(seriesFrom(rows, 'mean').map((p) => p.value)).toEqual([20, 22]);
  });

  it('survives no rows at all', () => {
    expect(seriesFrom(undefined, 'mean')).toEqual([]);
    expect(seriesFrom([], 'mean')).toEqual([]);
  });

  it('reads history points, whose timestamps are in seconds', () => {
    const series = seriesFromHistory([
      { s: '19.5', lu: 1_721_000_000 },
      { s: '21', lu: 1_721_003_600 },
      { s: 'unavailable', lu: 1_721_007_200 },
    ]);
    expect(series.map((p) => p.value)).toEqual([19.5, 21]);
    expect(series[0].at).toBe(1_721_000_000_000);
  });
});

describe('the y range', () => {
  it('pads so the line never touches the frame', () => {
    const { low, high } = boundsOf(seriesFrom(stats(20, 30), 'mean'));
    expect(low).toBeLessThan(20);
    expect(high).toBeGreaterThan(30);
  });

  it('is never zero-height for a sensor that has not moved', () => {
    // Otherwise the plot divides by zero and every point lands on the same
    // pixel row — which reads as a flat line at an arbitrary height rather
    // than as "steady", and is one NaN away from drawing nothing at all.
    const { low, high } = boundsOf(seriesFrom(stats(21, 21, 21), 'mean'));
    expect(high).toBeGreaterThan(low);
    expect(Number.isFinite(low) && Number.isFinite(high)).toBe(true);
  });

  it('starts at zero when asked, so bars are not exaggerated', () => {
    const { low } = boundsOf(seriesFrom(stats(20, 22), 'mean'), { fromZero: true });
    expect(low).toBeLessThanOrEqual(0);
  });

  it('still includes negatives below zero when starting from zero', () => {
    // An outdoor temperature in winter, with `from_zero` left on.
    const { low } = boundsOf(seriesFrom(stats(-4, 2), 'mean'), { fromZero: true });
    expect(low).toBeLessThan(-4);
  });
});

describe('the drawing', () => {
  it('produces a path that starts with a move and continues with lines', () => {
    const series = seriesFrom(stats(20, 21, 22), 'mean');
    const { line, area } = buildPaths(series, boundsOf(series));
    expect(line.startsWith('M')).toBe(true);
    expect(line.match(/L/g)).toHaveLength(2);
    // The area closes down to the floor and back, so it fills under the line.
    expect(area.endsWith('Z')).toBe(true);
  });

  it('rises as the value rises', () => {
    // SVG y grows downward, so a higher reading is a *smaller* y. Getting this
    // backwards draws a graph that is upside down and entirely plausible.
    const series = seriesFrom(stats(10, 20), 'mean');
    const { line } = buildPaths(series, boundsOf(series));
    const ys = [...line.matchAll(/[ML][\d.]+,([\d.]+)/g)].map((m) => Number(m[1]));
    expect(ys[1]).toBeLessThan(ys[0]);
  });

  it('gives every bar a visible height, including an empty period', () => {
    const series = seriesFrom(
      [
        { start: T0, sum: 0 },
        { start: T0 + HOUR, sum: 0 },
        { start: T0 + 2 * HOUR, sum: 5 },
      ],
      'change',
    );
    const bars = buildBars(series, boundsOf(series, { fromZero: true }));
    expect(bars).toHaveLength(3);
    // A period with nothing in it should read as an empty slot, not as a gap
    // where a bar failed to draw.
    expect(bars.every((bar) => bar.height >= 1 && bar.width >= 1)).toBe(true);
  });

  it('lays bars out left to right without overlapping', () => {
    const series = seriesFrom(stats(1, 2, 3, 4), 'mean');
    const bars = buildBars(series, boundsOf(series, { fromZero: true }));
    for (let index = 1; index < bars.length; index += 1) {
      expect(bars[index].x).toBeGreaterThanOrEqual(bars[index - 1].x + bars[index - 1].width);
    }
  });
});

describe('choosing what to plot', () => {
  it('plots the mean of a measurement', async () => {
    const ctx = makeCtx();
    await render(ctx);
    expect(ctx.api.getStatistics.mock.calls[0][1].types).toBe('mean');
    expect(document.querySelector('.hd-graph__line')).not.toBeNull();
  });

  it('plots the change of a meter, as bars', async () => {
    // A meter's reading only climbs; its mean is a staircase that looks like a
    // fault. The quantity per period is the answer, and a quantity is a bar.
    const ctx = makeCtx({
      state: {
        entity_id: 'sensor.energy',
        state: '1200',
        attributes: { state_class: 'total_increasing', unit_of_measurement: 'kWh' },
      },
      api: {
        getStatistics: vi.fn().mockResolvedValue({
          statistics: [
            { start: T0, sum: 100 },
            { start: T0 + HOUR, sum: 104 },
            { start: T0 + 2 * HOUR, sum: 111 },
          ],
        }),
        getHistory: vi.fn(),
      },
    });
    await render(ctx);

    expect(ctx.api.getStatistics.mock.calls[0][1].types).toContain('change');
    expect(document.querySelectorAll('.hd-graph__bar').length).toBeGreaterThan(0);
    expect(document.querySelector('.hd-graph__line')).toBeNull();
  });

  it('honours an explicit statistic and style', async () => {
    const ctx = makeCtx({
      config: { entity_id: 'sensor.bedroom_temperature', statistic: 'max', style: 'bars' },
    });
    await render(ctx);
    expect(ctx.api.getStatistics.mock.calls[0][1].types).toBe('max');
    expect(document.querySelectorAll('.hd-graph__bar').length).toBeGreaterThan(0);
  });

  it('asks for daily rows over a long window', async () => {
    // 30 days of hourly rows is 720 points on a 320px-wide plot: seven weeks
    // of parsing for a line nobody can read.
    const ctx = makeCtx({ config: { entity_id: 'sensor.bedroom_temperature', hours: 720 } });
    await render(ctx);
    expect(ctx.api.getStatistics.mock.calls[0][1].period).toBe('day');
  });

  it('clamps a nonsense window rather than asking for it', async () => {
    const ctx = makeCtx({ config: { entity_id: 'sensor.bedroom_temperature', hours: -5 } });
    await render(ctx);
    expect(ctx.api.getStatistics.mock.calls[0][1].hours).toBe(1);
  });
});

describe('falling back to history', () => {
  it('uses history when the entity has no statistics, and says so', async () => {
    // Only entities with a `state_class` get statistics, which is a minority —
    // so this is the expected path, not an error one. Saying which dataset was
    // drawn is what stops the graph quietly disagreeing with the number above.
    const ctx = makeCtx({
      api: {
        getStatistics: vi.fn().mockResolvedValue({ statistics: [] }),
        getHistory: vi.fn().mockResolvedValue({
          history: [
            { s: '19', lu: 1_721_000_000 },
            { s: '21', lu: 1_721_003_600 },
          ],
        }),
      },
    });
    const root = await render(ctx);

    expect(ctx.api.getHistory).toHaveBeenCalled();
    expect(caption(root)).toContain('recent history');
    expect(root.querySelector('.hd-graph__line')).not.toBeNull();
  });

  it('does not say "history" when it drew statistics', async () => {
    expect(caption(await render())).not.toContain('history');
  });

  it('caps the history window, because raw state is expensive', async () => {
    const ctx = makeCtx({
      config: { entity_id: 'sensor.x', hours: 720 },
      api: {
        getStatistics: vi.fn().mockResolvedValue({ statistics: [] }),
        getHistory: vi.fn().mockResolvedValue({ history: [] }),
      },
    });
    await render(ctx);
    expect(ctx.api.getHistory.mock.calls[0][1]).toBe(72);
  });

  it('says there is nothing rather than drawing an empty frame', async () => {
    const ctx = makeCtx({
      api: {
        getStatistics: vi.fn().mockResolvedValue({ statistics: [] }),
        getHistory: vi.fn().mockResolvedValue({ history: [] }),
      },
    });
    const root = await render(ctx);
    expect(caption(root)).toBe('No recorded history');
    expect(root.querySelector('.hd-graph__line')).toBeNull();
  });

  it('survives both endpoints failing', async () => {
    const ctx = makeCtx({
      api: {
        getStatistics: vi.fn().mockRejectedValue(new Error('503')),
        getHistory: vi.fn().mockRejectedValue(new Error('503')),
      },
    });
    const root = await render(ctx);
    expect(caption(root)).toBe('No recorded history');
  });
});

describe('the caption', () => {
  it('reports the low and the high with the unit', async () => {
    // An axis at this size is four unreadable labels; the extremes are what a
    // glance actually wants.
    expect(caption(await render())).toBe('20–22 °C');
  });

  it('rounds sensibly at both magnitudes', async () => {
    const ctx = makeCtx({
      api: {
        getStatistics: vi.fn().mockResolvedValue({ statistics: stats(19.44, 1204.6) }),
        getHistory: vi.fn(),
      },
    });
    expect(caption(await render(ctx))).toBe('19.4–1205 °C');
  });

  it('describes itself for a screen reader', async () => {
    const root = await render();
    expect(root.querySelector('.hd-graph__svg').getAttribute('aria-label'))
      .toBe('Bedroom: 20 to 22 °C');
  });
});

describe('lifecycle', () => {
  it('stops refreshing once destroyed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const ctx = makeCtx();
      const root = await render(ctx);
      root._destroy();
      ctx.api.getStatistics.mockClear();

      await vi.advanceTimersByTimeAsync(11 * 60 * 1000);
      expect(ctx.api.getStatistics).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('does nothing without an entity', async () => {
    const ctx = makeCtx({ config: {} });
    const root = graphWidget.render(ctx);
    expect(ctx.api.getStatistics).not.toHaveBeenCalled();
    expect(root).toBeTruthy();
  });
});
