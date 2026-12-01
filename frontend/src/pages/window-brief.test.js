// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  briefLeaveLine, briefNames, briefWeatherLine, commuteLine, joinNames, personBriefLines, roomBriefLines, sleepLine,
  tripLine, withBriefEvents,
} from './window-day.js';

// The morning brief (backend brief/assemble.py) as the window draws it. Made-up
// people and places throughout.
const at = (hhmm) => new Date(`2026-11-01T${hhmm}:00`);
const iso = (hhmm) => at(hhmm).toISOString();
const ALEX = {
  person: { entity_id: 'person.alex', id: 'person_alex', name: 'Alex Example' },
  date: '2026-11-01',
  weather: { condition: 'rainy', temperature: 54, high: 58, low: 47, rain_chance: 40 },
  events: [
    { title: 'Dentist', start: iso('09:00'), start_ms: at('09:00').getTime(), all_day: false, location: 'Main St' },
    { title: 'Swim', start: iso('17:30'), start_ms: at('17:30').getTime(), all_day: false },
  ],
  leave_by: [{ at: iso('08:35'), at_ms: at('08:35').getTime(), event: 'Dentist', minutes: 25 }],
  sleep: { minutes: 440 },
  notes: ['call the plumber'],
};
// Both of them in bed in the bedroom: their briefs together (backend room_brief).
const ROOM = {
  person: null,
  date: '2026-11-01',
  weather: ALEX.weather,
  events: [{ title: 'Bins', start: '2026-11-01', start_ms: at('00:00').getTime(), all_day: true }],
  people: [
    {
      person: ALEX.person,
      events: [ALEX.events[0]],
      leave_by: [{ ...ALEX.leave_by[0], name: 'Alex' }],
      sleep: ALEX.sleep,
    },
    {
      person: { entity_id: 'person.sam', id: 'person_sam', name: 'Sam' },
      events: [
        { title: 'Work', start: iso('08:00'), start_ms: at('08:00').getTime(), all_day: false },
        { title: 'Bins', start: '2026-11-01', start_ms: at('00:00').getTime(), all_day: true },
      ],
      notes: ['feed the cat'],
    },
  ],
  leave_by: [{ ...ALEX.leave_by[0], name: 'Alex' }],
};

describe('the brief in words', () => {
  it('says the weather, the sleep and the leave-by, and nothing for a missing piece', () => {
    expect(briefWeatherLine(ALEX.weather)).toBe('54°, rain · high 58°, low 47° · 40% rain');
    expect(briefWeatherLine({ high: 60 })).toBe('high 60°');
    expect(briefWeatherLine(undefined)).toBe('');
    expect(sleepLine({ minutes: 440 })).toBe('Slept 7h 20m');
    expect(sleepLine({ minutes: 480 })).toBe('Slept 8h');
    expect(sleepLine({ minutes: 45 }, 'Alex')).toBe('Alex slept 45m');
    expect(briefLeaveLine({ ...ALEX.leave_by[0], event: '', minutes: 0 }, at('08:40'))).toBe('Time to go: leave by 8:35 AM');
    expect(sleepLine(undefined)).toBe('');
    expect(briefLeaveLine(ALEX.leave_by[0], at('07:00'))).toMatch(/^Leave by 8:35 AM for Dentist · 25 min drive$/);
    expect(briefLeaveLine({ ...ALEX.leave_by[0], name: 'Sam' }, at('07:00'))).toMatch(/^Sam leaves by 8:35/);
    expect(briefLeaveLine(ALEX.leave_by[0], at('08:55')), 'twenty minutes late').toBe('');
  });

  it('is one person’s lines in order, and only the lines it has', () => {
    const lines = personBriefLines(ALEX, { now: at('07:00') });
    expect(lines.map(([icon]) => icon)).toEqual(['weather', 'sleep', 'car', 'calendar', 'calendar', 'textBox']);
    expect(lines[3][1]).toMatch(/^9 AM · Dentist$/);
    expect(lines[5][1]).toBe('call the plumber');
    // The face's own forecast line wins over the brief's.
    expect(personBriefLines(ALEX, { now: at('07:00'), dayWeather: 'Rain until 11 AM' })[0]).toEqual(['weather', 'Rain until 11 AM']);
    const bare = { person: ALEX.person, date: '2026-11-01' };
    expect(personBriefLines(bare, { now: at('07:00') })).toEqual([]);
  });

  it('names everyone whose brief it is', () => {
    expect(joinNames(['Alex'])).toBe('Alex');
    expect(joinNames(['Alex', 'Sam'])).toBe('Alex and Sam');
    expect(joinNames(['Alex', 'Sam', 'Kim'])).toBe('Alex, Sam and Kim');
    expect(joinNames([])).toBe('');
    expect(briefNames(ALEX)).toEqual(['Alex']);
    expect(briefNames(ROOM)).toEqual(['Alex', 'Sam']);
    expect(briefNames({ person: null })).toEqual([]);
  });

  it('is everyone in the room’s lines: the weather and the house once, then each person, named', () => {
    const lines = roomBriefLines(ROOM, { now: at('07:00'), budget: 6 });
    expect(lines.map(([, text]) => text)).toEqual([
      '54°, rain · high 58°, low 47° · 40% rain',
      'Today: Bins',
      'Alex slept 7h 20m',
      'Alex leaves by 8:35 AM for Dentist · 25 min drive',
      'Alex · 9 AM · Dentist',
      'Sam · 8 AM · Work',
      'Sam · feed the cat',
    ]);
    // The house's event is not said again as someone's.
    expect(lines.filter(([, text]) => /Bins/.test(text))).toHaveLength(1);
  });

  it('keeps to its line budget, everyone getting their most useful line first', () => {
    const busy = (name, hour) => ({
      person: { name },
      sleep: { minutes: 400 },
      leave_by: [{ at_ms: at(`0${hour}:00`).getTime(), event: 'Work', minutes: 20 }],
      events: ['10:00', '11:00', '12:00', '13:00'].map((t, i) => ({ title: `${name} thing ${i}`, start: iso(t), all_day: false })),
      notes: ['one', 'two', 'three'],
    });
    const room = { person: null, weather: { high: 60 }, people: [busy('Alex', 8), busy('Sam', 9), busy('Kim', 8)] };
    const small = roomBriefLines(room, { now: at('07:00'), budget: 4 });
    expect(small).toHaveLength(1 + 4);
    expect(small.filter(([icon]) => icon === 'car').map(([, text]) => text.split(' ')[0])).toEqual(['Alex', 'Sam', 'Kim']);
    const big = roomBriefLines(room, { now: at('07:00'), budget: 6 });
    expect(big).toHaveLength(1 + 6);
    // Grouped by person, in the brief's order.
    const who = big.slice(1).map(([, text]) => text.split(' ')[0]);
    expect(who).toEqual([...who].sort((a, b) => ['Alex', 'Sam', 'Kim'].indexOf(a) - ['Alex', 'Sam', 'Kim'].indexOf(b)));
  });

  it('is just the weather when nobody has anything else', () => {
    const quiet = { person: null, weather: ALEX.weather, people: [{ person: { name: 'Alex' } }, { person: { name: 'Sam' } }] };
    expect(roomBriefLines(quiet, { now: at('07:00'), budget: 6 })).toEqual([['weather', '54°, rain · high 58°, low 47° · 40% rain']]);
  });

  it('adds the brief’s events to the house’s once', () => {
    const house = [{ summary: 'Dentist', start: { dateTime: iso('09:00') }, end: { dateTime: iso('10:00') } }];
    const merged = withBriefEvents(house, ALEX);
    expect(merged.map((e) => e.summary)).toEqual(['Dentist', 'Swim']);
    expect(withBriefEvents(house, null)).toEqual(house);
  });
});

describe('commutes', () => {
  const OFFICE = { name: 'Office', minutes: 14 };
  const STUDIO = { name: 'Studio', minutes: 19.4 };

  it('shows every place compactly, the one the calendar names first as where they go', () => {
    expect(commuteLine([OFFICE, STUDIO])).toBe('Office 14 min · Studio 19 min');
    expect(commuteLine([{ ...STUDIO, today: true }, OFFICE])).toBe('To Studio today: 19 min · Office 14 min');
    expect(commuteLine([])).toBe('');
    expect(commuteLine([{ name: 'Gone', minutes: null }])).toBe('');
  });

  it('is one of the person’s lines, named in a room brief', () => {
    const lines = personBriefLines({ ...ALEX, leave_by: [], commutes: [OFFICE] }, { now: at('07:00') });
    expect(lines).toContainEqual(['car', 'Office 14 min']);
    const room = roomBriefLines({ person: null, people: [{ person: ALEX.person, commutes: [OFFICE] }] }, { now: at('07:00') });
    expect(room).toContainEqual(['car', 'Alex · Office 14 min']);
  });
});

describe('the trip countdown', () => {
  it('is the server’s line, or the brief’s, or nothing', () => {
    expect(tripLine({ text: 'Vietnam · day 3 of 15' }, { trip: 'Vietnam in 4 days' })).toBe('Vietnam · day 3 of 15');
    expect(tripLine(null, { trip: 'Las Vegas tomorrow' })).toBe('Las Vegas tomorrow');
    expect(tripLine(null, null)).toBe('');
  });
});

describe('the window’s morning', () => {
  afterEach(() => {
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  async function mount(brief, trip) {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(at('07:00'));
    const { default: widget } = await import('./window.js');
    const asked = [];
    const root = widget.render({
      states: { 'input_select.sleep_state': { state: 'awake' } },
      config: { tiles: [], calendars: ['calendar.house'] },
      callService: () => {},
      api: {
        brief: async () => { asked.push('brief'); return brief; },
        getCalendarEvents: async () => [],
        getForecast: async () => [],
        ...(trip === undefined ? {} : { trip: async () => trip }),
      },
    });
    document.body.append(root);
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
    const lines = [...root.querySelectorAll('.hd-win__line span')].map((n) => n.textContent);
    const date = root.querySelector('.hd-win__date').textContent;
    return { root, lines, date, asked };
  }

  it('greets the person whose brief it is and draws their day', async () => {
    const { root, lines, date, asked } = await mount(ALEX);
    expect(asked.length).toBeGreaterThan(0);
    expect(date).toMatch(/Good morning, Alex$/);
    expect(lines).toContain('Slept 7h 20m');
    expect(lines.some((l) => /^Leave by 8:35 AM for Dentist/.test(l))).toBe(true);
    expect(lines.some((l) => /Dentist$/.test(l) && /^9 AM/.test(l))).toBe(true);
    expect(lines).toContain('call the plumber');
    expect(root.querySelector('.hd-win.is-morning')).not.toBeNull();
    root._destroy();
  });

  it('greets everyone in the room and draws each one’s day, named', async () => {
    const { root, lines, date } = await mount(ROOM);
    expect(date).toMatch(/Good morning, Alex and Sam$/);
    // The desk's budget (four past the weather): the house's event, then a line each in turn.
    expect(lines).toEqual([
      '54°, rain · high 58°, low 47° · 40% rain',
      'Today: Bins',
      'Alex leaves by 8:35 AM for Dentist · 25 min drive',
      'Alex · 9 AM · Dentist',
      'Sam · 8 AM · Work',
    ]);
    root._destroy();
  });

  it('is the house’s with nobody to show: no name, a shared leave-by named', async () => {
    const house = {
      person: null,
      date: '2026-11-01',
      leave_by: [{ at: iso('08:10'), at_ms: at('08:10').getTime(), event: 'Work', minutes: 20, name: 'Sam' }],
    };
    const { root, lines, date } = await mount(house);
    expect(date).toMatch(/Good morning$/);
    expect(lines.some((l) => /^Sam leaves by 8:10 AM for Work/.test(l))).toBe(true);
    expect(lines).not.toContain('Slept 7h 20m');
    root._destroy();
  });

  it('says the house’s next trip, from the countdown or else the brief', async () => {
    const counted = await mount(null, { text: 'Vietnam in 4 days', name: 'Vietnam' });
    expect(counted.lines).toContain('Vietnam in 4 days');
    counted.root._destroy();
    const briefed = await mount({ person: null, date: '2026-11-01', trip: 'Vietnam in 4 days' }, null);
    expect(briefed.lines.filter((l) => l === 'Vietnam in 4 days')).toHaveLength(1);
    briefed.root._destroy();
    const none = await mount(null, null);
    expect(none.lines.some((l) => /Vietnam/.test(l))).toBe(false);
    none.root._destroy();
  });

  it('keeps the house’s morning when the brief cannot be read', async () => {
    const { root, date, lines } = await mount(null);
    expect(date).toMatch(/Good morning$/);
    expect(lines.every((l) => !/leaves by|Slept/.test(l))).toBe(true);
    root._destroy();
  });
});

// Right-to-left names (UI sign-off): each one isolated (U+2068 … U+2069) from
// the English words and numbers around it; a left-to-right name is untouched.
describe('right-to-left names in the brief', () => {
  const FSI = '⁨';
  const PDI = '⁩';
  it('isolates a name and a title inside a line, and leaves English alone', () => {
    expect(joinNames(['שירה', 'Sam'])).toBe(`${FSI}שירה${PDI} and Sam`);
    expect(briefLeaveLine({ ...ALEX.leave_by[0], name: 'سارة', event: 'طبيب' }, at('07:00')))
      .toBe(`${FSI}سارة${PDI} leaves by 8:35 AM for ${FSI}طبيب${PDI} · 25 min drive`);
    expect(briefLeaveLine({ ...ALEX.leave_by[0], name: 'Sam' }, at('07:00'))).not.toContain(FSI);
  });

  it('names a right-to-left person in the room’s lines isolated', () => {
    const room = { ...ROOM, people: [{ ...ROOM.people[1], person: { ...ROOM.people[1].person, name: 'נועה' } }] };
    const texts = roomBriefLines(room, { now: at('07:00'), budget: 6 }).map(([, text]) => text);
    expect(texts).toContain(`${FSI}נועה${PDI} · 8 AM · Work`);
    expect(texts).toContain(`${FSI}נועה${PDI} · feed the cat`);
  });
});
