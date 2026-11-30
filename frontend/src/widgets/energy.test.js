/**
 * The energy card.
 *
 * Most of what can go wrong here is honesty: a house with no energy config, a
 * config with no recorded rows, and consumption without price data are three
 * different truths, and each has to be said rather than papered over with an
 * invented number.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import energyWidget, { energyRefreshMs, formatEnergy, formatMoney } from './energy.js';

const SUMMARY = {
  configured: true,
  consumption: { today: 12.4, week: 80.25, unit: 'kWh' },
  cost: { today: 3.1, week: 20.05, currency: 'USD', source: 'cost_sensors' },
  solar: null,
  today_hours: [
    { start: 1, value: 0.2 },
    { start: 2, value: 0.8 },
    { start: 3, value: 0.5 },
  ],
};

function makeCtx(summary = SUMMARY, config = {}) {
  return {
    config,
    state: null,
    states: {},
    actions: {},
    api: { getEnergySummary: vi.fn().mockResolvedValue(summary) },
  };
}

async function render(ctx = makeCtx()) {
  const root = energyWidget.render(ctx);
  document.body.append(root);
  await vi.waitFor(() => {
    if (root.querySelector('.hd-energy__caption').textContent === 'Loading…') {
      throw new Error('not loaded');
    }
  });
  return root;
}

beforeEach(() => {
  document.body.replaceChildren();
});

describe('with a configured energy dashboard', () => {
  it('shows today and this week with the unit', async () => {
    const root = await render();
    const figures = [...root.querySelectorAll('.hd-energy__figure')].map((n) => n.textContent);
    expect(figures).toEqual(['12.4 kWh', '80.3 kWh']);
    expect(root.textContent).toContain('Today');
    expect(root.textContent).toContain('This week');
  });

  it('shows the cost under each figure when HA can price it', async () => {
    const root = await render();
    const costs = [...root.querySelectorAll('.hd-energy__cost')].map((n) => n.textContent);
    expect(costs[0]).toContain('3.10');
    expect(costs[1]).toContain('20.05');
  });

  it('draws the shape of the day as bars, tallest at the peak', async () => {
    const root = await render();
    const bars = [...root.querySelectorAll('.hd-energy__bar')];
    expect(bars).toHaveLength(3);
    expect(bars[1].style.height).toBe('100%');
  });

  it('hides cost when the card is told to', async () => {
    const root = await render(makeCtx(SUMMARY, { show_cost: false }));
    const costs = [...root.querySelectorAll('.hd-energy__cost')];
    expect(costs.every((node) => node.hidden)).toBe(true);
    // And it does not then complain about missing prices it was asked to hide.
    expect(root.textContent).not.toContain('price');
  });

  it('takes its title from the config', async () => {
    const root = await render(makeCtx(SUMMARY, { name: 'Grid' }));
    expect(root.querySelector('.hd-tile__name').textContent).toBe('Grid');
  });
});

describe('the honest empty states', () => {
  it('says energy is not set up rather than showing zeros', async () => {
    const root = await render(makeCtx({ configured: false, reason: 'not found' }));
    expect(root.textContent).toContain('isn’t set up');
    expect(root.querySelector('.hd-energy__stats').hidden).toBe(true);
    expect(root.querySelectorAll('.hd-energy__bar')).toHaveLength(0);
  });

  it('says there is no price data rather than inventing a cost', async () => {
    const root = await render(
      makeCtx({ ...SUMMARY, cost: null }),
    );
    expect(root.textContent).toContain('No price data');
    const costs = [...root.querySelectorAll('.hd-energy__cost')];
    expect(costs.every((node) => node.hidden)).toBe(true);
  });

  it('says nothing has been recorded when the recorder is empty', async () => {
    const root = await render(
      makeCtx({
        configured: true,
        consumption: { today: null, week: null, unit: 'kWh' },
        cost: null,
        today_hours: [],
      }),
    );
    expect(root.textContent).toContain('No consumption recorded');
    const figures = [...root.querySelectorAll('.hd-energy__figure')].map((n) => n.textContent);
    expect(figures).toEqual(['—', '—']);
  });

  it('reports unavailability when the endpoint fails on first load', async () => {
    const ctx = makeCtx();
    ctx.api.getEnergySummary = vi.fn().mockRejectedValue(new Error('503'));
    const root = await render(ctx);
    expect(root.textContent).toContain('unavailable');
  });
});

describe('lifecycle', () => {
  it('stops refreshing once destroyed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const ctx = makeCtx();
      const root = await render(ctx);
      root._destroy();
      ctx.api.getEnergySummary.mockClear();
      await vi.advanceTimersByTimeAsync(31 * 60 * 1000);
      expect(ctx.api.getEnergySummary).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('refreshes lazily on the low tier', () => {
    expect(energyRefreshMs('low')).toBeGreaterThan(energyRefreshMs('standard'));
  });
});

describe('formatting', () => {
  it.each([
    [null, '—'],
    [undefined, '—'],
    [12.44, '12.4 kWh'],
    [123.6, '124 kWh'],
    [0, '0 kWh'],
  ])('formatEnergy(%s) → %s', (value, expected) => {
    expect(formatEnergy(value)).toBe(expected);
  });

  it('formats money in the house currency and bare without one', () => {
    expect(formatMoney(3.1, 'USD')).toContain('3.10');
    expect(formatMoney(3.1, null)).toBe('3.10');
    expect(formatMoney(null, 'USD')).toBeNull();
    // An unknown code degrades to the bare number rather than throwing.
    expect(formatMoney(3.1, 'NOT_A_CODE')).toBe('3.10');
  });
});

describe('the energy card comes through createTile (batch 2)', () => {
  it('is a tile the measurement can reach, with no entity treatment on it', () => {
    const root = energyWidget.render(makeCtx());
    /* It was hand-rolled for a stated reason — "that helper is entity-shaped
     * … a card with no entity would render permanently unavailable through
     * it" — and the reason was right. `subject: 'none'` answers it without
     * giving up the measurement a second time. */
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    expect(root.style.getPropertyValue('container-name')).toBe('');
    expect(typeof root._fit?.reflow).toBe('function');
    expect(root.getAttribute('role')).toBeNull();
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(root.classList.contains('is-missing')).toBe(false);
    expect(root.classList.contains('is-unavailable')).toBe(false);
    expect(root.dataset.domain).toBe('energy');
  });

  it('keeps the header it built by hand and the body byte for byte', () => {
    const root = energyWidget.render(makeCtx());
    const header = root.querySelector('.hd-tile__header');
    expect(header).not.toBeNull();
    expect(header.querySelector('.hd-tile__icon svg')).not.toBeNull();
    expect(header.querySelector('.hd-tile__labels .hd-tile__name')).not.toBeNull();
    // No value line: there is no state to say.
    expect(root.querySelector('.hd-tile__value')).toBeNull();
    expect(root.lastElementChild.classList.contains('hd-energy')).toBe(true);
  });

  it('teardown composes rather than replacing the tile\'s own', () => {
    // Behavioural, not identity: `_destroy` is a registering setter on a
    // createTile root, so the widget's own teardown is added to the tile's.
    const root = energyWidget.render(makeCtx());
    expect(() => root._destroy()).not.toThrow();
  });
});
