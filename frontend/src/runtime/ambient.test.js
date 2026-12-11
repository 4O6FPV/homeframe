/**
 * Ambient mode — the panel's resting state.
 *
 * The thing worth testing about a screen nobody touches is what it says when
 * there is nothing to say. A row that is always present, sometimes reading
 * "all secure", is a row people stop reading — and then it is not there on the
 * night it matters. So most of these check for *absence*.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { resetAlerts, setAlertScope, setAlerts, setSelfPanel } from '../core/alerts.js';
import { _resetIgnored, loadIgnored } from '../core/ignored.js';
import { setNowPlayingShown } from '../core/now-playing-pref.js';
import { AmbientScreen, forecastOf, listOf, whenText } from './ambient.js';
import { settleRepaint } from '../core/motion.js';

// The settle is a real rAF chain in a browser; here it is a spy, so a test can
// say WHICH node the composition settles rather than count frames.
vi.mock('../core/motion.js', async (importOriginal) => ({
  ...(await importOriginal()),
  settleRepaint: vi.fn(),
}));

const STATES = {
  'weather.home': {
    entity_id: 'weather.home',
    state: 'partlycloudy',
    attributes: { temperature: 64.4, temperature_unit: '°F', friendly_name: 'Home' },
  },
  'person.alex': {
    entity_id: 'person.alex',
    state: 'home',
    attributes: { friendly_name: 'Alex Eastwood' },
  },
  'person.sam': {
    entity_id: 'person.sam',
    state: 'not_home',
    attributes: { friendly_name: 'Sam Eastwood' },
  },
  'lock.front_door': {
    entity_id: 'lock.front_door',
    state: 'locked',
    attributes: { friendly_name: 'Front door' },
  },
};

function mount(states = STATES, config = {}) {
  const screen = new AmbientScreen({ getStates: () => states, config: () => config });
  const root = screen.render();
  document.body.append(root);
  return { screen, root };
}

const text = (root, selector) => root.querySelector(selector)?.textContent ?? '';
/** Just the names and places, without the initials the avatars contribute. */
const peopleText = (root) => [...root.querySelectorAll('.hd-ambient__pt')]
  .map((n) => n.textContent).join(' ');

beforeEach(() => {
  document.body.replaceChildren();
  // Module-level, and shared by three surfaces on purpose — so a test that
  // left alerts set would leak into the next one.
  resetAlerts();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date('2026-07-27T14:05:00'));
});

afterEach(() => {
  vi.useRealTimers();
});

describe('the clock', () => {
  it('shows the time and a written-out date', () => {
    const { root } = mount();
    expect(text(root, '.hd-ambient__time')).toMatch(/2:05/);
    expect(text(root, '.hd-ambient__date')).toContain('Monday');
    expect(text(root, '.hd-ambient__date')).toContain('July');
  });

  it('repaints on its own', () => {
    const { root } = mount();
    vi.setSystemTime(new Date('2026-07-27T14:31:00'));
    vi.advanceTimersByTime(60_000);
    expect(text(root, '.hd-ambient__time')).toMatch(/2:32/);
  });

  it('repaints on the minute boundary, not on a phase of its own', () => {
    // MEASURED on the kitchen (2026-09-15): a 20s interval armed when the
    // face went up put the tick at :18.45/:38.45/:58.45, so the new minute
    // arrived up to twenty seconds late — and the strip's own boundary
    // repaint underneath presented the stale digit in between.
    vi.setSystemTime(new Date('2026-07-27T14:05:37'));
    const { root } = mount();
    vi.advanceTimersByTime(22_500);
    expect(text(root, '.hd-ambient__time')).toMatch(/2:05/);
    vi.advanceTimersByTime(1000);
    expect(text(root, '.hd-ambient__time')).toMatch(/2:06/);
  });

  it('settles the whole composition on the tick, not the digits alone', () => {
    // paint() rebuilds seven regions and any of them can be presented from a
    // stale buffer; the wrap's transparency group is exactly their union.
    settleRepaint.mockClear();
    const { root } = mount();
    vi.advanceTimersByTime(60_500);
    const wrap = root.querySelector('.hd-ambient__wrap');
    const time = root.querySelector('.hd-ambient__time');
    expect(settleRepaint).toHaveBeenCalledWith(wrap);
    expect(settleRepaint.mock.calls.map(([node]) => node)).not.toContain(time);
  });
});

describe('the weather', () => {
  it('shows the temperature and condition', () => {
    const { root } = mount();
    const weather = text(root, '.hd-ambient__wx');
    expect(weather).toContain('64°F');
    // Through `conditionLabel`, the one place that turns "partlycloudy" into
    // prose and knows "sunny" after dark is "Clear". Two spellings of the
    // weather on two surfaces is exactly the drift it exists to stop.
    expect(weather).toContain('partly cloudy');
  });

  it('takes the entity it was configured with', () => {
    const states = {
      ...STATES,
      'weather.other': {
        entity_id: 'weather.other',
        state: 'sunny',
        attributes: { temperature: 90, temperature_unit: '°F' },
      },
    };
    const { root } = mount(states, { weather: 'weather.other' });
    expect(text(root, '.hd-ambient__wx')).toContain('90°F');
  });

  it('says an official weather alert in effect in a line under the readings (#240)', () => {
    const alert = {
      id: 'example-1', event: 'Winter Storm Warning', headline: '', severity: 'severe',
      until: new Date(Date.now() + 3 * 3600_000).toISOString(),
    };
    const home = STATES['weather.home'];
    const { root } = mount({ ...STATES, 'weather.home': { ...home, attributes: { ...home.attributes, alerts: [alert] } } });
    expect(text(root, '.hd-ambient__wx .hd-wxalert')).toMatch(/^Winter Storm Warning · Severe · until /);
    expect(mount().root.querySelector('.hd-wxalert')).toBeNull();
  });

  it('shows nothing at all when there is no weather entity', () => {
    const { root } = mount({ 'person.alex': STATES['person.alex'] });
    expect(text(root, '.hd-ambient__wx')).toBe('');
  });

  it('shows nothing when the weather entity is unavailable', () => {
    const { root } = mount({
      'weather.home': { entity_id: 'weather.home', state: 'unavailable', attributes: {} },
    });
    expect(text(root, '.hd-ambient__wx')).toBe('');
  });
});

describe('the two readings are spelled the same way', () => {
  it('puts no space before the degree on the room reading either', () => {
    // `formatState` gives "77 °F"; the outdoor figure is built as "64°F". Side
    // by side in one row that is two houses' worth of typography.
    const { root } = mount(
      { ...STATES, 'sensor.kitchen_temp': { entity_id: 'sensor.kitchen_temp',
        state: '77.2', attributes: { unit_of_measurement: '°F' } } },
      { inside: 'sensor.kitchen_temp' },
    );
    const values = [...root.querySelectorAll('.hd-ambient__v')].map((n) => n.textContent);
    expect(values).toContain('77°F');
    for (const value of values) expect(value).not.toMatch(/\s°/);
  });

  it('shows only the outdoor block when no room sensor is named', () => {
    const { root } = mount();
    expect(root.querySelectorAll('.hd-ambient__b')).toHaveLength(1);
  });
});

describe('the days ahead fill the lower third', () => {
  /* The forecast came out with the two-column composition, and then the bottom
   * of a 1920x1080 wall read as empty — which it was. Content, rather than
   * bigger type. */
  const FORECAST = {
    ...STATES,
    'weather.home': {
      ...STATES['weather.home'],
      attributes: {
        ...STATES['weather.home'].attributes,
        forecast: [
          { datetime: '2026-07-28T12:00:00Z', temperature: 74, templow: 62 },
          { datetime: '2026-07-29T12:00:00Z', temperature: 74, templow: 55 },
          { datetime: '2026-07-30T12:00:00Z', temperature: 76, templow: 54 },
          { datetime: '2026-07-31T12:00:00Z', temperature: 82, templow: 56 },
        ],
      },
    },
  };

  it('shows the days ahead as one row, not today again', () => {
    const { root } = mount(FORECAST);
    const days = [...root.querySelectorAll('.hd-ambient__day')];
    expect(days.length).toBeGreaterThan(0);
    // Today is already the block above; saying it twice is noise.
    expect(days.map((d) => d.textContent).join(' ')).not.toContain('Today');
  });

  it('sets the low back behind the high, which is what you plan around', () => {
    const { root } = mount(FORECAST);
    const first = root.querySelector('.hd-ambient__day');
    expect(first.querySelector('.hd-ambient__dayhigh')).not.toBeNull();
    expect(first.querySelector('.hd-ambient__daylow')).not.toBeNull();
  });

  it('shows no row at all when the entity carries no forecast', () => {
    // HA moved forecasts out of attributes into a service, so this is the
    // common case. A row of empty slots is worse than no row.
    const { root } = mount(STATES);
    expect(text(root, '.hd-ambient__days')).toBe('');
  });
});

describe('who is home', () => {
  /* A pill each, in the artifact's shape, rather than one sentence.
   *
   * "2 of 3 home" makes you work out which two, and on a family panel which two
   * is the entire question — but a *sentence* naming them is still one line to
   * parse. A chip with a face, a name and where they are is recognized before
   * it is read, and it lets somebody who is out still appear with their zone,
   * which the sentence could only do by growing. */
  const pills = (root) => [...root.querySelectorAll('.hd-ambient__person')].map((n) => ({
    name: n.querySelector('.hd-ambient__pt b')?.textContent,
    where: n.querySelector('.hd-ambient__pt span')?.textContent,
    home: n.classList.contains('is-home'),
  }));

  it('gives every person a chip, home or not', () => {
    const seen = pills(mount().root);
    expect(seen.map((p) => p.name).sort()).toEqual(['Alex', 'Sam']);
  });

  it('marks who is actually in', () => {
    const seen = pills(mount().root);
    expect(seen.find((p) => p.name === 'Alex').home).toBe(true);
    expect(seen.find((p) => p.name === 'Sam').home).toBe(false);
  });

  it('says where somebody out actually is, not just "away"', () => {
    // A zone name is the fact worth having; "not home" is the fact you already
    // had from the chip not being lit.
    const states = {
      ...STATES,
      'person.sam': { ...STATES['person.sam'], state: 'Work' },
    };
    expect(pills(mount(states).root).find((p) => p.name === 'Sam').where)
      .toContain('Work');
  });

  it('lists two with "and", and three with commas', () => {
    // Still used by the alert and summary lines elsewhere.
    expect(listOf(['Alex'])).toBe('Alex');
    expect(listOf(['Alex', 'Sam'])).toBe('Alex and Sam');
    expect(listOf(['Alex', 'Sam', 'Jo'])).toBe('Alex, Sam and Jo');
    expect(listOf([])).toBe('');
  });

  it('uses first names, because a wall panel is not an address book', () => {
    expect(peopleText(mount().root)).not.toContain('Eastwood');
  });

  it('shows nothing when there are no people entities', () => {
    const { root } = mount({ 'weather.home': STATES['weather.home'] });
    expect(peopleText(root)).toBe('');
  });
});

describe('alerts', () => {
  // The screen no longer derives these. An alert is a state plus a *duration*
  // and a duration needs one clock, so the server keeps it and the panel is
  // told — see `core/alerts.js`. What is left to test here is the drawing.

  const alert = (text, extra = {}) => ({
    rule_id: 'r', entity_id: 'lock.front_door', text, severity: 'warning', seconds: 0, ...extra,
  });

  it('says nothing when nothing is wrong', () => {
    setAlerts([]);
    const { root } = mount();
    expect(root.querySelectorAll('.hd-ambient__exline')).toHaveLength(0);
  });

  it('says what the server said', () => {
    setAlerts([alert('Front Door is unlocked')]);
    const { root } = mount();
    expect(text(root, '.hd-ambient__exline')).toContain('Front Door is unlocked');
  });

  it('says a dark panel, with how long', () => {
    /* D12: the fleet's own health, on the faces that are up. A panel offline
     * reached the wire and every surface dropped it — which is how a wall sat
     * dark for six and a half hours while the server knew within a minute. */
    setAlerts([alert('Bedroom has stopped reporting', {
      rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom', seconds: 7500,
    })]);
    const { root } = mount();
    expect(text(root, '.hd-ambient__exline')).toContain('Bedroom has stopped reporting');
    expect(text(root, '.hd-ambient__exline')).toContain('for 2 hours');
  });

  it('never says it about the panel you are reading', () => {
    // The right value about the wrong subject: `liveness_seen` is the keeper's
    // clock, so a dead agent under a healthy Chromium would make that Chromium
    // the one screen in the house announcing its own death.
    setAlerts([alert('Bedroom has stopped reporting', {
      rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom', seconds: 7500,
    })]);
    setSelfPanel('bedroom');
    const { root } = mount();
    expect(root.querySelectorAll('.hd-ambient__exline')).toHaveLength(0);
  });

  it('says how long, because that is the whole point', () => {
    // "Unlocked" is a door somebody is walking through. "Unlocked for 20
    // minutes" is a door that was left.
    setAlerts([alert('Front Door is unlocked', { seconds: 1200 })]);
    const { root } = mount();
    expect(text(root, '.hd-ambient__exline')).toContain('for 20 min');
  });

  it('leaves the age off something that just happened', () => {
    // "for 0 min" is noise, and worse, it reads as broken.
    setAlerts([alert('Smoke detected', { seconds: 4 })]);
    const { root } = mount();
    expect(root.querySelector('.hd-ambient__alert-age')).toBeNull();
  });

  it('carries the severity through, so critical can look critical', () => {
    setAlerts([alert('Smoke detected', { severity: 'critical' })]);
    const { root } = mount();
    expect(root.querySelector('.hd-ambient__exline').classList.contains('is-critical')).toBe(true);
  });

  it('stops at three, so the block never becomes a list', () => {
    // A resting screen is read across a room in about a second; a fourth line
    // is one nobody gets to.
    setAlerts(Array.from({ length: 8 }, (_, index) => alert(`Door ${index}`)));
    const { root } = mount();
    expect(root.querySelectorAll('.hd-ambient__exline')).toHaveLength(3);
  });

  it('repaints when the server changes its mind', () => {
    // Not on the minute tick: a door unlocking at 3am should show up now.
    setAlerts([]);
    const { root } = mount();
    setAlerts([alert('Back Door is unlocked')]);
    expect(text(root, '.hd-ambient__exline')).toContain('Back Door');
  });

  it('can be turned off entirely for this dashboard', () => {
    // Set on the module rather than passed to the screen: three surfaces show
    // alerts and they must not be able to disagree about which.
    setAlerts([alert('Front Door is unlocked')]);
    setAlertScope({ alerts: false });
    const { root } = mount();
    expect(root.querySelectorAll('.hd-ambient__exline')).toHaveLength(0);
  });

  it('shows only the rules this dashboard asked for', () => {
    // The bedroom wants the garage and the front door promptly; the workshop
    // wants neither.
    setAlerts([
      alert('Front Door is unlocked', { rule_id: 'doors_unlocked' }),
      alert('Garage has been open a while', { rule_id: 'garage_open' }),
    ]);
    setAlertScope({ alert_rules: ['garage_open'] });
    const { root } = mount();
    expect(text(root, '.hd-ambient__exline')).toContain('Garage');
    expect(root.querySelectorAll('.hd-ambient__exline')).toHaveLength(1);
  });

  it('shows all of them when none has been chosen', () => {
    // An empty list is the unconfigured default, not a selection of nothing —
    // the mistake `people: []` made, which silently emptied this same block.
    setAlerts([
      alert('Front Door is unlocked', { rule_id: 'doors_unlocked' }),
      alert('Garage has been open a while', { rule_id: 'garage_open' }),
    ]);
    setAlertScope({ alert_rules: [] });
    const { root } = mount();
    expect(root.querySelectorAll('.hd-ambient__exline')).toHaveLength(2);
  });
});

describe('burn-in drift', () => {
  /* The composition is centered now, per the artifact, so the drift is a nudge
   * around center rather than a walk across the left-hand third. An always-on
   * panel showing the same pixels for months will keep them; the amplitude only
   * has to beat a pixel, not compose the screen. */
  const offsetOf = (root) =>
    root.querySelector('.hd-ambient__wrap').style.transform;

  it('starts somewhere and moves on its own', () => {
    const { root } = mount();
    const first = offsetOf(root);
    vi.advanceTimersByTime(5 * 60 * 1000 + 1000);
    expect(offsetOf(root)).not.toBe(first);
  });

  it('never puts the block twice in a row in the same place', () => {
    const { root } = mount();
    const seen = [];
    for (let step = 0; step < 9; step += 1) {
      seen.push(offsetOf(root));
      vi.advanceTimersByTime(5 * 60 * 1000 + 1000);
    }
    for (let index = 1; index < seen.length; index += 1) {
      expect(seen[index]).not.toBe(seen[index - 1]);
    }
  });

  it('stays a nudge in pixels — never a hop across the glass', () => {
    /* MEASURED on the kitchen (2026-09-15): the anchors were percentages of
     * the wrap, and the wrap is `inset: 0` — the whole 1920x1080 glass. ±2.5%
     * was ±48px and the anchor-to-anchor hop up to 86x70px over three seconds:
     * the "screen bounces around" the owner reported. The bound is the thing
     * the eye sees, in pixels of the glyphs and not multiplied by the desk's
     * 2.2 scale: small enough that nobody catches it, large enough — a 259px
     * clock's strokes are well over 8px wide — that no pixel keeps its ink. */
    const { root } = mount();
    let previous = null;
    for (let step = 0; step < 9; step += 1) {
      const match = offsetOf(root).match(/^translate\((-?\d+)px,\s*(-?\d+)px\)$/);
      expect(match, offsetOf(root)).not.toBeNull();
      const x = Number(match[1]);
      const y = Number(match[2]);
      expect(Math.abs(x)).toBeLessThanOrEqual(24);
      expect(Math.abs(y)).toBeLessThanOrEqual(24);
      if (previous) {
        expect(Math.hypot(x - previous.x, y - previous.y)).toBeLessThanOrEqual(48);
      }
      previous = { x, y };
      vi.advanceTimersByTime(5 * 60 * 1000 + 1000);
    }
  });
});

describe('lifecycle', () => {
  it('stops its timers when destroyed', () => {
    const states = { ...STATES };
    const screen = new AmbientScreen({ getStates: () => states, config: () => ({}) });
    const root = screen.render();
    document.body.append(root);

    screen.destroy();
    // A panel enters and leaves ambient many times a day; a timer left running
    // per entry is a leak that only shows up after a week of uptime.
    vi.setSystemTime(new Date('2026-07-27T18:00:00'));
    vi.advanceTimersByTime(60_000);
    expect(document.querySelector('.hd-ambient')).toBeNull();
  });

  it('survives being destroyed twice', () => {
    const screen = new AmbientScreen({ getStates: () => ({}), config: () => ({}) });
    screen.render();
    screen.destroy();
    expect(() => screen.destroy()).not.toThrow();
  });

  it('renders with no state at all', () => {
    const screen = new AmbientScreen({ getStates: () => ({}), config: () => ({}) });
    const root = screen.render();
    // A panel that boots before its first state snapshot shows the time, which
    // is better than showing nothing and is the one thing it always knows.
    expect(root.querySelector('.hd-ambient__time').textContent).not.toBe('');
  });
});

// --- the aside ---------------------------------------------------------------

describe('what is next, and what the week looks like', () => {
  const WITH_EXTRAS = {
    'weather.home': {
      state: 'partlycloudy',
      attributes: {
        temperature: 65,
        temperature_unit: '°F',
        forecast: [
          { datetime: '2026-07-28T12:00:00Z', temperature: 74, templow: 62 },
          { datetime: '2026-07-29T12:00:00Z', temperature: 74, templow: 55 },
          { datetime: '2026-07-30T12:00:00Z', temperature: 76, templow: 54 },
          { datetime: '2026-07-31T12:00:00Z', temperature: 82, templow: 56 },
        ],
      },
    },
    'calendar.family': {
      state: 'on',
      attributes: {
        friendly_name: 'Family',
        message: 'Bin day',
        start_time: '2026-07-28T08:00:00',
      },
    },
  };

  it('says what is coming and when, from the configured calendar', () => {
    // Configured, not guessed: this test used to pin the `findFirst` fallback,
    // and that fallback is now deliberately gone — sixteen calendars live in
    // this house and the first found is "birthdays". The decision lives in
    // `Ambient.calendars` on the server and here in the same shape.
    const { root } = mount(WITH_EXTRAS, { calendars: ['calendar.family'] });
    const cal = root.querySelector('.hd-ambient__cal');
    expect(cal.textContent).toContain('Bin day');
    expect(cal.textContent).toContain('Next up');
  });

  it('puts the time in its own column so the rows line up', () => {
    // The artifact right-aligns the times in a fixed column; three events of
    // differing name length otherwise read as three sentences.
    const { root } = mount(WITH_EXTRAS, { calendars: ['calendar.family'] });
    const row = root.querySelector('.hd-ambient__e');
    expect(row.querySelector('.hd-ambient__ew')).not.toBeNull();
    expect(row.querySelector('.hd-ambient__ex').textContent).toBe('Bin day');
  });

  it('says nothing at all when there is nothing to say', () => {
    // A card reading "no events" is a card teaching you to stop looking.
    const { root } = mount(STATES);
    expect(text(root, '.hd-ambient__cal')).toBe('');
  });
});

describe('reading a forecast', () => {
  it('labels today as today and the rest by weekday', () => {
    const days = forecastOf({
      attributes: {
        forecast: [
          { datetime: '2026-07-28T12:00:00Z', temperature: 74, templow: 62 },
          { datetime: '2026-07-29T12:00:00Z', temperature: 70, templow: 55 },
        ],
      },
    });
    expect(days[0].label).toBe('Today');
    expect(days[0]).toMatchObject({ low: 62, high: 74 });
    expect(days[1].label).not.toBe('Today');
  });

  it('has nothing to say when nothing fetched one', () => {
    // Home Assistant moved forecasts out of attributes and into a service, so
    // reaching for the network here would cost the resting screen its one
    // repaint a minute.
    expect(forecastOf({ attributes: {} })).toEqual([]);
    expect(forecastOf(null)).toEqual([]);
  });
});

describe('saying when something is', () => {
  const NOW = Date.parse('2026-07-28T07:42:00');

  it('counts down when it is close', () => {
    expect(whenText('2026-07-28T08:00:00', NOW)).toContain('in 18 minutes');
  });

  it('says just the time when it is not', () => {
    expect(whenText('2026-07-28T19:00:00', NOW)).not.toContain('in ');
  });

  it('does not count down to something already past', () => {
    expect(whenText('2026-07-28T06:00:00', NOW)).not.toContain('in ');
  });

  it('gets the singular right', () => {
    expect(whenText('2026-07-28T07:43:00', NOW)).toContain('in 1 minute');
  });

  it('copes with nothing, or nonsense', () => {
    expect(whenText(null)).toBe('');
    expect(whenText('not a date')).toBe('');
  });
});

describe('who is home, when nobody has configured it', () => {
  it('finds every person rather than treating the default as a selection', () => {
    // The model defaults `people` to `[]` and promises that an unconfigured
    // dashboard finds them all. An `Array.isArray` check treats that default
    // as an explicit empty selection, so the resting screen said nothing about
    // who was home on every dashboard nobody had configured — which is all of
    // them.
    const { root } = mount(STATES, { people: [] });
    expect(peopleText(root)).toContain('home');
  });

  it('still honours a list somebody actually chose', () => {
    const { root } = mount(STATES, { people: ['person.sam'] });
    expect(peopleText(root)).not.toContain('Alex');
  });
});

describe('what is next, across several calendars', () => {
  /**
   * "on the timeout dark screen maybe add weather / forecast / calendar maybe
   * some useful info" — the calendar half. A calendar entity carries only its
   * *own* next event, so "what is next" across the family calendar and a personal
   * one is the soonest of their nexts, and the resting screen has to do that
   * comparison rather than show whichever entity it looked at first.
   */
  const calendarState = (message, startIso) => ({
    state: 'off',
    attributes: { message, start_time: startIso },
  });

  const mount = (states, config) => {
    const screen = new AmbientScreen({ getStates: () => states, config: () => config });
    const root = screen.render();
    document.body.appendChild(root);
    return { screen, root };
  };

  afterEach(() => {
    document.body.replaceChildren();
  });

  it('shows the soonest event, not the first calendar', () => {
    const { root } = mount(
      {
        'calendar.family': calendarState('Dentist', '2026-07-30T15:00:00-07:00'),
        'calendar.personal': calendarState('Standup', '2026-07-30T09:00:00-07:00'),
      },
      { calendars: ['calendar.family', 'calendar.personal'] },
    );
    // Soonest first — and since the "next few things" ask, the later one
    // shows beneath it rather than being discarded.
    const events = [...root.querySelectorAll('.hd-ambient__ex')].map((n) => n.textContent);
    expect(events[0]).toBe('Standup');
    expect(events).toContain('Dentist');
  });

  it('never guesses a calendar the way it guesses weather', () => {
    // Sixteen `calendar.` entities live in this house and fourteen are sports
    // fixtures, moon phases and holidays. The first found is "birthdays".
    // Unconfigured means no card, not the wrong card.
    const { root } = mount(
      { 'calendar.birthdays': calendarState('Someone you forgot', '2026-07-30T00:00:00Z') },
      {},
    );
    const next = [...root.querySelectorAll('.hd-ambient__card em')]
      .find((em) => em.textContent === 'Next');
    expect(next).toBeUndefined();
  });

  it('skips a calendar that is unavailable rather than showing nothing at all', () => {
    const { root } = mount(
      {
        'calendar.family': { state: 'unavailable', attributes: {} },
        'calendar.personal': calendarState('Standup', '2026-07-30T09:00:00-07:00'),
      },
      { calendars: ['calendar.family', 'calendar.personal'] },
    );
    expect(root.querySelector('.hd-ambient__ex')?.textContent).toBe('Standup');
  });

  it('still honours the old singular field from an unmigrated board', () => {
    const { root } = mount(
      { 'calendar.family': calendarState('Dinner', '2026-07-30T18:00:00-07:00') },
      { calendar: 'calendar.family' },
    );
    expect(root.querySelector('.hd-ambient__ex')?.textContent).toBe('Dinner');
  });
});


describe('what is playing, on a screen with no controls', () => {
  /* USER-REPORTED: "the bar at the bottom shouldn't be there — maybe show if
   * something is playing lightly at the bottom, progress and where and what,
   * not the normal play bar."
   *
   * The dock being here was an earlier direct ask and the information is worth
   * keeping; what changed is the instrument. A resting screen has no controls
   * by design — the first touch wakes the panel and is swallowed — so a row of
   * transport buttons is a row of buttons that cannot be pressed. */
  const playing = (over = {}) => ({
    'media_player.kitchen': {
      entity_id: 'media_player.kitchen',
      state: 'playing',
      attributes: {
        friendly_name: 'Kitchen',
        media_title: 'Birdland',
        media_artist: 'Weather Report',
        media_position: 30,
        media_duration: 120,
        media_position_updated_at: new Date().toISOString(),
        ...over,
      },
    },
  });

  it('says what and where, in one line', () => {
    const { root } = mount({ ...STATES, ...playing() });
    expect(text(root, '.hd-ambient__nptext')).toContain('Birdland');
    expect(text(root, '.hd-ambient__nptext')).toContain('Weather Report');
  });

  it('reports progress as a hairline, not a scrubber', () => {
    const { root } = mount({ ...STATES, ...playing() });
    const bar = root.querySelector('.hd-ambient__npbar');
    expect(bar).not.toBeNull();
    expect(bar.style.getPropertyValue('--np')).toBe('25%');
    // Nothing here is pressable: a control on a screen whose first touch is
    // swallowed is a control that does not work.
    expect(root.querySelectorAll('.hd-ambient__np button')).toHaveLength(0);
  });

  it('draws no bar for a player with no position to report', () => {
    // A radio stream pinned at zero is a bar that says the wrong thing all
    // evening.
    const { root } = mount({
      ...STATES,
      ...playing({ media_position: undefined, media_duration: undefined,
                   media_position_updated_at: undefined }),
    });
    expect(root.querySelector('.hd-ambient__npbar')).toBeNull();
    expect(text(root, '.hd-ambient__nptext')).toContain('Birdland');
    /* And the line says *only* that. `replaceChildren` stringifies what it is
     * handed, so the absent bar came through as the literal word "null" under
     * the track on the kitchen wall — which the two assertions above were both
     * perfectly happy with. */
    expect(text(root, '.hd-ambient__np')).not.toContain('null');
    expect(root.querySelector('.hd-ambient__np').children).toHaveLength(1);
  });

  it('says nothing at all when nothing is playing', () => {
    const { root } = mount(STATES);
    expect(text(root, '.hd-ambient__np')).toBe('');
  });

  it('says nothing on a screen whose Now Playing is switched off, and hears the switch at once (#202)', () => {
    const { root } = mount({ ...STATES, ...playing() });
    expect(text(root, '.hd-ambient__nptext')).toContain('Birdland');
    try {
      setNowPlayingShown(false);
      expect(text(root, '.hd-ambient__np')).toBe('');
      setNowPlayingShown(true);
      expect(text(root, '.hd-ambient__nptext')).toContain('Birdland');
    } finally {
      setNowPlayingShown(true);
    }
  });

  it('does not speak for a player that is merely paused', () => {
    const { root } = mount({
      ...STATES,
      'media_player.kitchen': { entity_id: 'media_player.kitchen', state: 'paused',
        attributes: { media_title: 'Birdland' } },
    });
    expect(text(root, '.hd-ambient__np')).toBe('');
  });

  it('does not surface a player the house has hidden', async () => {
    /* The resting screen auto-surfaces a player the same way the dock does, so
     * it owes the same house-wide ignore list. The car's media_player the
     * owner hid was reaching this line because it read the raw state map — an
     * ignored player that is playing must be filtered out before the picker,
     * exactly as the status strip filters. */
    _resetIgnored();
    await loadIgnored(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: ['media_player.car'] }) }),
    );
    const { root } = mount({
      ...STATES,
      'media_player.car': { entity_id: 'media_player.car', state: 'playing',
        attributes: { media_title: 'A podcast in the car' } },
    });
    expect(text(root, '.hd-ambient__np')).toBe('');
    _resetIgnored();
  });

  it('still surfaces an ordinary player once the ignore list is loaded', async () => {
    // The filter is a pass on everything not hidden — a normal speaker still
    // shows, so the guard is not silently blanking the line for everyone.
    _resetIgnored();
    await loadIgnored(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: ['media_player.car'] }) }),
    );
    const { root } = mount({ ...STATES, ...playing() });
    expect(text(root, '.hd-ambient__nptext')).toContain('Birdland');
    _resetIgnored();
  });
});
