/**
 * Every offending widget, at a height it does not fit in.
 *
 * The census that started this work was measured in a browser, on three
 * panels, at the sizes the packer had actually drawn — twenty tiles rendering
 * content below their own bottom edge. These tests are the standing version of
 * that: the same widgets, given a box too small, asserting that what comes back
 * is *shorter* rather than *sliced*, and that a list which dropped rows says
 * how many.
 *
 * jsdom lays nothing out, so the box has to be described rather than measured.
 * `constrain` does that: it gives the tile a `clientHeight` and computes a
 * `scrollHeight` from what is still visible, which is exactly the arithmetic a
 * browser performs and exactly what `overflowOf` reads. The numbers are a
 * model, not a measurement — what is under test is the *decision* the fit pass
 * makes given an overflowing box, which is the part that was wrong.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { SHED_CLASS } from '../core/fit.js';
import calendarWidget from './calendar.js';
import fallbackWidget from './fallback.js';
import peopleWidget from './people.js';
import { tier1Widgets } from './tier1.js';
import { tier2Widgets } from './tier2.js';

const byType = (list, type) => list.find((widget) => widget.type === type);
const sensorWidget = byType(tier1Widgets, 'sensor');
const thermostatWidget = byType(tier1Widgets, 'thermostat');
const weatherWidget = byType(tier2Widgets, 'weather');
const logbookWidget = byType(tier2Widgets, 'logbook');

const NOW = new Date('2026-07-15T10:30:00');

/* Is this node standing, or did the fit pass shed it?
 *
 * ANCESTORS, not the node. `.hd-shed` is `display: none !important`
 * (`runtime/css/tile/overflow-guard.css:28`), and the pass puts it on the
 * BODY — so five person rows whose container has just been hidden all pass a
 * test that only asks about the row. That is not hypothetical: it is how a
 * People card that rendered nothing but its own title on `phone-home/house`
 * got through this suite, the full matrix and two reviews. A helper that
 * cannot see the whole of "shed" is a helper that certifies a blank card. */
const standing = (node) => {
  for (let at = node; at && at.nodeType === 1; at = at.parentElement) {
    if (at.classList.contains(SHED_CLASS) || at.hidden) return false;
  }
  return true;
};
const visible = (root, selector) =>
  [...root.querySelectorAll(selector)].filter(standing);

/**
 * Describe the card's box, the way a browser would report it.
 *
 * `header` is what the tile's own chrome costs at each rung of the shed ladder
 * — the fluid circle and type really are smaller at `tight`, and that is the
 * whole reason the rung exists. `items` is the content underneath: a height per
 * kind of row, counted over the ones still standing.
 */
function constrain(root, { available, header = {}, items = [], scrolls = null }) {
  const rung = () => {
    const shed = root.dataset.shed;
    if (shed === 'minimal') return header.minimal ?? header.tight ?? header.full ?? 0;
    if (shed === 'tight') return header.tight ?? header.full ?? 0;
    return header.full ?? 0;
  };
  const body = () => {
    // A shed body contributes nothing — that is what shedding it means.
    const bodyNode = root.children[1];
    if (bodyNode && !standing(bodyNode)) return 0;
    const stack = items.reduce((total, { selector, height, denseHeight, under }) => {
      // A shed *container* takes its contents with it. Without this the model
      // counted five forecast days that were inside a strip the pass had
      // already dropped — so dropping the strip appeared to save nothing and
      // the ladder was judged on an arithmetic that could not be produced by
      // any real browser.
      if (under) {
        const holder = root.querySelector(under);
        if (!holder || !standing(holder)) return total;
      }
      const each = denseHeight !== undefined && root.querySelector('.is-dense')
        ? denseHeight
        : height;
      return total + visible(root, selector).length * each;
    }, 0);
    /* A scroller does not make its card taller.
     *
     * The model used to add every row's height to the root's `scrollHeight`
     * whatever the list did with its own overflow, so a card whose list
     * scrolls measured as overflowing by the whole length of the data and
     * the ladder ran to the end of itself. No browser produces that number:
     * `.hd-people` is `overflow: hidden auto` inside a `flex: 1; min-height:
     * 0` body, so it takes the room it is given and keeps the rest behind a
     * scroll. Modelling it is what lets this suite ask the only question
     * worth asking of a scrolling list — does the ladder leave it alone. */
    const scroller = scrolls ? root.querySelector(scrolls) : null;
    if (scroller && standing(scroller)) return Math.min(stack, Math.max(0, available - rung()));
    return stack;
  };
  Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => available });
  Object.defineProperty(root, 'scrollHeight', {
    configurable: true,
    get: () => rung() + body(),
  });
}

/** The invariant the whole exercise exists to hold. */
function expectNoSpill(root) {
  expect(root.scrollHeight).toBeLessThanOrEqual(root.clientHeight + 1);
}

const baseCtx = (overrides = {}) => ({
  config: {},
  state: null,
  states: {},
  actions: {},
  callService: vi.fn(),
  notify: vi.fn(),
  openMoreInfo: vi.fn(),
  ...overrides,
});

const stateOf = (entityId, state, attributes = {}) => ({
  entity_id: entityId, state, attributes, last_changed: NOW.toISOString(),
});

beforeEach(() => {
  document.body.replaceChildren();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(NOW);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// --- the shared ladder ------------------------------------------------------

describe('a compact tile with nothing but a header', () => {
  // The census's 26px and 165px cases: an entity tile and a lock tile whose
  // `.hd-tile__header` alone was taller than the card. Nothing to shed but the
  // chrome itself, which is why the ladder had to live in `createTile` rather
  // than in any one widget.
  const lock = stateOf('lock.front', 'locked', { friendly_name: 'Front Door Lock' });
  const ctx = () => baseCtx({
    config: { entity_id: 'lock.front' },
    state: lock,
    states: { 'lock.front': lock },
  });

  it('steps the chrome down rather than overflow the card', () => {
    const root = fallbackWidget.render(ctx());
    document.body.append(root);
    constrain(root, { available: 130, header: { full: 200, tight: 120, minimal: 70 } });

    root._fit.reflow();

    expect(root.dataset.shed).toBe('tight');
    expectNoSpill(root);
  });

  it('falls back to name and state before it ever shows a sliced header', () => {
    const root = fallbackWidget.render(ctx());
    document.body.append(root);
    constrain(root, { available: 80, header: { full: 200, tight: 120, minimal: 70 } });

    root._fit.reflow();

    expect(root.dataset.shed).toBe('minimal');
    expectNoSpill(root);
    // The smallest honest form is still honest: which thing, and what it is
    // doing. Neither of those is ever shed.
    expect(root.querySelector('.hd-tile__name').textContent).toBe('Front Door Lock');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Locked');
  });

  it('takes its full form back when the card grows again', () => {
    const root = fallbackWidget.render(ctx());
    document.body.append(root);
    constrain(root, { available: 80, header: { full: 200, tight: 120, minimal: 70 } });
    root._fit.reflow();
    expect(root.dataset.shed).toBe('minimal');

    constrain(root, { available: 400, header: { full: 200, tight: 120, minimal: 70 } });
    root._fit.reflow();

    expect(root.dataset.shed).toBeUndefined();
  });
});

// --- lists, which must count what they hide ---------------------------------

describe('the calendar sheds whole days and says how many events it hid', () => {
  const events = Array.from({ length: 9 }, (_, index) => {
    const day = 15 + Math.floor(index / 3);
    const hour = String(9 + (index % 3)).padStart(2, '0');
    const end = String(10 + (index % 3)).padStart(2, '0');
    return {
      summary: `Event ${index + 1}`,
      start: `2026-07-${day}T${hour}:00:00`,
      end: `2026-07-${day}T${end}:00:00`,
      entity_id: 'calendar.work',
    };
  });

  async function renderCalendar(available) {
    const ctx = baseCtx({
      config: { entities: ['calendar.work'], view: 'agenda', show_view_switcher: false },
      api: { getCalendarEvents: vi.fn().mockResolvedValue(events) },
    });
    const root = calendarWidget.render(ctx);
    document.body.append(root);
    await vi.waitFor(() => {
      if (root.textContent.includes('Loading')) throw new Error('still loading');
    });
    constrain(root, {
      available,
      header: { full: 40, tight: 30 },
      items: [
        { selector: '.hd-cal__event', height: 30 },
        { selector: '.hd-cal__day-title', height: 20 },
        { selector: '.hd-cal__overflow', height: 20 },
      ],
    });
    root._fit.reflow();
    return root;
  }

  it('keeps whole rows and counts the ones it dropped', async () => {
    const root = await renderCalendar(190);

    const shown = visible(root, '.hd-cal__event');
    expect(shown.length).toBeGreaterThan(0);
    expect(shown.length).toBeLessThan(9);
    expectNoSpill(root);

    const line = root.querySelector('.hd-cal__overflow');
    expect(line.hidden).toBe(false);
    expect(line.textContent).toBe(`+${9 - shown.length} more`);
  });

  it('drops the later days first, so today survives', async () => {
    const root = await renderCalendar(190);
    const days = [...root.querySelectorAll('.hd-cal__day')];

    // Whatever survives is a prefix of the week: no day may be standing after
    // one that was shed.
    const firstShed = days.findIndex((day) => !standing(day));
    if (firstShed !== -1) {
      expect(days.slice(firstShed).every((day) => !standing(day))).toBe(true);
    }
  });

  it('never leaves a heading with nothing under it', async () => {
    const root = await renderCalendar(190);

    for (const day of [...root.querySelectorAll('.hd-cal__day')].filter(standing)) {
      expect(visible(day, '.hd-cal__event').length, day.className).toBeGreaterThan(0);
    }
  });

  it('says nothing at all when everything fits', async () => {
    const root = await renderCalendar(2000);

    expect(visible(root, '.hd-cal__event')).toHaveLength(9);
    expect(root.querySelector('.hd-cal__overflow').hidden).toBe(true);
  });
});

describe('the logbook sheds the oldest entries and counts them', () => {
  async function renderLogbook(available) {
    const entries = Array.from({ length: 12 }, (_, index) => ({
      when: Math.floor(NOW.getTime() / 1000) - index * 600,
      name: 'Front Door',
      message: index % 2 ? 'was opened' : 'was closed',
    }));
    const ctx = baseCtx({
      config: { entity_id: 'lock.front' },
      state: stateOf('lock.front', 'locked'),
      states: {},
      api: { getLogbook: vi.fn().mockResolvedValue({ entries }) },
    });
    const root = logbookWidget.render(ctx);
    document.body.append(root);
    await vi.waitFor(() => {
      if (!root.querySelector('.hd-logbook__entry')) throw new Error('not loaded');
    });
    constrain(root, {
      available,
      header: { full: 40, tight: 30 },
      items: [
        { selector: '.hd-logbook__entry', height: 20 },
        { selector: '.hd-logbook__earlier', height: 20 },
      ],
    });
    root._fit.reflow();
    return root;
  }

  it('shows what fits and states the rest as a number', async () => {
    const root = await renderLogbook(130);

    const shown = visible(root, '.hd-logbook__entry');
    expect(shown.length).toBeGreaterThan(0);
    expect(shown.length).toBeLessThan(12);
    expectNoSpill(root);

    const earlier = root.querySelector('.hd-logbook__earlier');
    expect(earlier.hidden).toBe(false);
    expect(earlier.textContent).toBe(`${12 - shown.length} earlier`);
  });

  it('keeps the newest, because that is the end you came for', async () => {
    const root = await renderLogbook(130);
    const rows = [...root.querySelectorAll('.hd-logbook__entry')];
    const firstShed = rows.findIndex((row) => !standing(row));

    expect(firstShed).toBeGreaterThan(0);
    expect(rows.slice(firstShed).every((row) => !standing(row))).toBe(true);
  });
});

describe('the people card drops nobody, because the list is not the card\'s to cut', () => {
  const people = Array.from({ length: 5 }, (_, index) =>
    stateOf(`person.p${index}`, index % 2 ? 'home' : 'not_home',
      { friendly_name: `Person ${index}` }));
  const states = Object.fromEntries(people.map((state) => [state.entity_id, state]));

  const renderPeople = (available) => {
    const root = peopleWidget.render(baseCtx({
      config: { entity_ids: Object.keys(states), name: 'Family' },
      states,
    }));
    document.body.append(root);
    constrain(root, {
      available,
      header: { full: 60, tight: 40 },
      items: [{ selector: '.hd-people__person', height: 46 }],
      scrolls: '.hd-people',
    });
    root._fit.reflow();
    return root;
  };

  /* Rewritten with the mechanism, not widened around it (D16/D19). The card
   * used to shrink its portraits to a 38px pill — under every panel's touch
   * floor — then collapse to a band, then drop people into "+N more people".
   * All three answered a question about the CARD's height, which the music
   * band changes: a household got shorter when a speaker started. An item
   * count is a property of the data. */

  it('sheds nobody at any height, and counts nobody away', () => {
    for (const available of [232, 150, 90]) {
      const root = renderPeople(available);
      expect(visible(root, '.hd-people__person')).toHaveLength(5);
      expect(root.querySelector('.hd-people__more')).toBeNull();
      root.remove();
    }
  });

  /* Assert the RUNG, not the survivors. The count above cannot fall — the
   * widget builds five rows whatever happens — so on its own it passes a
   * card whose whole body has been hidden, which is exactly the card this
   * branch shipped. `data-shed='minimal'` is the ladder saying it ran out of
   * things to give up; on a roster it is never the right answer, because the
   * list is the card. */
  it('never falls through to the minimal rung, however short the card is', () => {
    for (const available of [232, 150, 90, 46]) {
      const root = renderPeople(available);
      expect(root.dataset.shed, `available ${available}`).not.toBe('minimal');
      expect(
        root.querySelector('.hd-people').classList.contains(SHED_CLASS),
        `available ${available}: the roster is the card's only face`,
      ).toBe(false);
      root.remove();
    }
  });

  it('has no ladder to run, because its list scrolls — and says so itself', () => {
    const root = renderPeople(150);
    // Not `undefined`. A plan that declares no regions is the widget saying
    // its list is a scroller, which is a fact no stylesheet can switch off;
    // an absent plan left `installFit` reading the computed overflow of
    // whatever the rung rules happened to leave on `.hd-people`.
    const plan = root._fitPlan();
    expect(plan.regions).toEqual([]);
    expect(plan.steps).toEqual([]);
    expect(root.querySelector('.hd-people').classList.contains('is-dense')).toBe(false);
    root.remove();
  });
});

/* The group roster left the face with the D grammar — the instrument shows
 * one figure and one track, and the members live behind the hold (the group
 * detail screen scrolls, so nothing sheds). The people and auto-list blocks
 * below still exercise the shared shed ladder. */

// --- widgets that shed by priority rather than by row -----------------------

describe('the weather card', () => {
  const forecast = Array.from({ length: 5 }, (_, index) => ({
    datetime: `2026-07-1${5 + index}T12:00:00`,
    condition: 'partlycloudy',
    temperature: 70 + index,
    templow: 50 + index,
  }));
  const sky = stateOf('weather.home', 'partlycloudy', {
    friendly_name: 'Forecast Home', temperature: 71, apparent_temperature: 78,
    humidity: 55, wind_speed: 8,
  });

  /*
   * The card as it is now: a header, two labelled readings, a day strip.
   *
   * This model used to name `.hd-weather__hero` and `.hd-weather__detail`,
   * which is what the card was built from before it became the artifact's two
   * columns. Neither class has been emitted since — so the model was costing
   * the card 100px it did not have and the ladder was being asked about a
   * composition that no longer existed. It still passed, because a fit test
   * asserts "does not spill" and a card whose parts all measure zero never
   * spills.
   *
   * `denseHeight` is the reading at `is-dense`: the pass's first move shrinks
   * the figure rather than dropping anything, and a model with no way to
   * express that can only ever conclude that shrinking is useless.
   */
  async function renderWeather(available) {
    const ctx = baseCtx({
      config: { entity_id: 'weather.home' },
      state: sky,
      states: { 'weather.home': sky },
      api: { getForecast: vi.fn().mockResolvedValue(forecast) },
    });
    const root = weatherWidget.render(ctx);
    document.body.append(root);
    await vi.waitFor(() => {
      if (!root.querySelector('.hd-weather__period')) throw new Error('no forecast yet');
    });
    constrain(root, {
      available,
      header: { full: 60, tight: 40, minimal: 40 },
      items: [
        { selector: '.hd-weather__now', height: 80, denseHeight: 50 },
        // Counted per day, which is the *narrow* card — the strip turns its
        // columns on their side and reads as rows (`.wxstrip.mini`). On a wide
        // card five columns share one row and the strip is one day tall, and
        // jsdom cannot tell the two apart because it lays nothing out. The
        // rows case is the one where shedding a day buys height, so it is the
        // one worth modelling: it is where the decision under test matters.
        { selector: '.hd-weather__period', height: 24, under: '.hd-weather__forecast' },
      ],
    });
    root._fit.reflow();
    return root;
  }

  it('shrinks the reading before it drops a day', async () => {
    // 60 + 80 + 5x24 = 260 in 200. Tight chrome and a dense reading get it to
    // 210; one day off the far end lands it at 186.
    const root = await renderWeather(200);

    expect(root.querySelector('.hd-weather').classList.contains('is-dense')).toBe(true);
    expect(visible(root, '.hd-weather__period').length).toBe(4);
    expectNoSpill(root);
  });

  it('sheds days from the far end of the week', async () => {
    const root = await renderWeather(160);
    const days = [...root.querySelectorAll('.hd-weather__period')];
    const firstShed = days.findIndex((day) => !standing(day));

    expect(firstShed).toBeGreaterThan(-1);
    expect(days.slice(firstShed).every((day) => !standing(day))).toBe(true);
    expectNoSpill(root);
  });

  it('still answers the question on a card too short for anything else', async () => {
    const root = await renderWeather(40);

    expect(root.dataset.shed).toBe('minimal');
    expectNoSpill(root);
    // "71° · Partly cloudy" — the reason anyone looked at the card, on the one
    // line the card has left.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('71° · Partly cloudy');
  });
});

describe('the thermostat', () => {
  const climate = stateOf('climate.house', 'heat', {
    friendly_name: 'House Climate', temperature: 71, current_temperature: 69,
    hvac_modes: ['off', 'heat', 'cool', 'heat_cool', 'auto'],
    hvac_action: 'heating', min_temp: 50, max_temp: 90,
  });

  const renderThermostat = (available) => {
    const root = thermostatWidget.render(baseCtx({
      // Both asked for: the shed order under test is the order among the
      // *controls* on a card that carries them, and neither is on the face by
      // default any more.
      config: { entity_id: 'climate.house', show_modes: true, show_detail: true },
      state: climate,
      states: { 'climate.house': climate },
    }));
    document.body.append(root);
    constrain(root, {
      available,
      header: { full: 80, tight: 50, minimal: 40 },
      items: [
        { selector: '.hd-thermostat__readout', height: 120 },
        { selector: '.hd-thermostat__detail', height: 20 },
        { selector: '.hd-thermostat__action', height: 20 },
        { selector: '.hd-thermostat__mode', height: 44 },
      ],
    });
    root._fit.reflow();
    return root;
  };

  it('gives up the gauge before it gives up a control', () => {
    const root = renderThermostat(280);

    expect(root.querySelector('.hd-thermostat__arc').style.display).toBe('none');
    expect(visible(root, '.hd-thermostat__mode').length).toBeGreaterThan(0);
    expectNoSpill(root);
  });

  it('never sheds the mode the unit is actually in', () => {
    const root = renderThermostat(230);
    const current = root.querySelector('.hd-thermostat__mode.is-current');

    expect(current).not.toBeNull();
    expect(standing(current)).toBe(true);
    expectNoSpill(root);
  });

  it('keeps the setpoint and the buttons that change it', () => {
    const root = renderThermostat(230);

    expect(standing(root.querySelector('.hd-thermostat__readout'))).toBe(true);
    expect(root.querySelectorAll('.hd-thermostat .hd-iconbtn')).toHaveLength(2);
    for (const button of root.querySelectorAll('.hd-thermostat .hd-iconbtn')) {
      expect(standing(button)).toBe(true);
    }
  });

  it('states the setpoint on the one line it has left', () => {
    const root = renderThermostat(45);

    expect(root.dataset.shed).toBe('minimal');
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Heat · 71°');
    expectNoSpill(root);
  });
});

describe('the prominent sensor', () => {
  const power = stateOf('sensor.power', '319', {
    friendly_name: 'House Power', unit_of_measurement: 'W',
  });

  it('puts its reading back on the state line when it loses its body', () => {
    const root = sensorWidget.render(baseCtx({
      config: { entity_id: 'sensor.power', prominent: true },
      state: power,
      states: { 'sensor.power': power },
    }));
    document.body.append(root);
    constrain(root, {
      available: 45,
      header: { full: 200, tight: 120, minimal: 40 },
      items: [{ selector: '.hd-sensor__value', height: 90 }],
    });

    root._fit.reflow();

    expect(root.dataset.shed).toBe('minimal');
    // Not "House Power" and nothing else: a card that names a sensor and
    // reports no reading is a card with no reason to exist.
    expect(root.querySelector('.hd-tile__value').textContent).toBe('319 W');
    expectNoSpill(root);
  });
});
