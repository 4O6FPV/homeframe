// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { eventEditor } from './window-house.js';
import { calendarSheet } from './window-calendar.js';

// The family view's stylesheet never loads in jsdom: ready at once here.
vi.mock('../widgets/calendar-people.js', async (original) => ({ ...(await original()), styled: () => Promise.resolve() }));
import {
  draftFor, eventSheet, isRepeating, localDate, localIso, payloadFor, setAllDay, shiftDay, shiftEnd, shiftStart,
} from './window-event.js';

const now = new Date(2026, 6, 29, 10, 20); // Wednesday 29 Jul, 10:20 AM, here
const at = (h, m = 0, d = 29) => new Date(2026, 6, d, h, m);

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const chipNamed = (root, text) => [...root.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === text);

afterEach(() => { document.body.replaceChildren(); });

describe('the draft', () => {
  it('a new event starts at the next whole hour, for an hour', () => {
    const d = draftFor(null, now);
    expect(d.start).toEqual(at(11));
    expect(d.end).toEqual(at(12));
    expect(d.allDay).toBe(false);
  });

  it('an existing event is read as it is; a bare date is a whole day here', () => {
    const allDay = draftFor({ summary: 'Fair', start: '2026-07-31', end: '2026-08-02' }, now);
    expect(allDay).toMatchObject({ summary: 'Fair', allDay: true });
    expect(allDay.start).toEqual(new Date(2026, 6, 31));
    expect(allDay.end).toEqual(new Date(2026, 7, 2));
    const timed = draftFor({ summary: 'Call', start: at(9).toISOString(), end: at(9, 30).toISOString(), location: 'Office' }, now);
    expect(timed).toMatchObject({ allDay: false, location: 'Office', description: '' });
    expect(timed.end - timed.start).toBe(30 * 60_000);
  });

  it('moves keep the event possible', () => {
    const d = draftFor(null, now);
    expect(shiftStart(d, 15).start).toEqual(at(11, 15));
    expect(shiftStart(d, 15).end).toEqual(at(12, 15));
    expect(shiftDay(d, 1).start).toEqual(at(11, 0, 30));
    // The end never reaches the start: a quarter hour is the shortest event.
    let short = d;
    for (let i = 0; i < 10; i += 1) short = shiftEnd(short, -15);
    expect(short.end - short.start).toBe(15 * 60_000);
    const day = setAllDay(d, true, now);
    expect(shiftEnd(day, -1)).toBe(day);
    expect(shiftEnd(day, 1).end).toEqual(new Date(2026, 6, 31));
  });

  it('all day keeps the day, and timed again starts at the next hour today or nine', () => {
    const day = setAllDay(draftFor(null, now), true, now);
    expect(day.start).toEqual(new Date(2026, 6, 29));
    expect(day.end).toEqual(new Date(2026, 6, 30));
    expect(setAllDay(day, false, now).start).toEqual(at(11));
    expect(setAllDay(shiftDay(day, 2), false, now).start).toEqual(at(9, 0, 31));
  });
});

describe('what is sent', () => {
  it('dates for all day (end exclusive), times with this screen’s offset otherwise', () => {
    const timed = { ...draftFor(null, now), summary: '  Dentist ', location: ' Main St ' };
    const body = payloadFor(timed, 'calendar.family');
    expect(body).toMatchObject({ entity_id: 'calendar.family', summary: 'Dentist', all_day: false, location: 'Main St' });
    expect(body.start).toBe(localIso(at(11)));
    expect(body.start).toMatch(/^2026-07-29T11:00:00[+-]\d\d:\d\d$/);
    expect(new Date(body.start)).toEqual(at(11));
    expect(body).not.toHaveProperty('uid');

    const allDay = payloadFor({ ...setAllDay(timed, true, now) }, 'calendar.family');
    expect([allDay.start, allDay.end]).toEqual(['2026-07-29', '2026-07-30']);
    expect(localDate(new Date(2026, 0, 5))).toBe('2026-01-05');
  });

  it('a change names the event and its occurrence', () => {
    const event = { uid: 'u1', recurrence_id: '20260729T160000Z', start: at(9).toISOString(), end: at(10).toISOString(), summary: 'Swim' };
    expect(payloadFor(draftFor(event, now), 'calendar.family', event)).toMatchObject({ uid: 'u1', recurrence_id: '20260729T160000Z' });
    expect(isRepeating(event)).toBe(true);
    expect(isRepeating({ uid: 'u2' })).toBe(false);
  });
});

function mount(built) {
  const host = document.createElement('div');
  host.append(...built.sections);
  document.body.append(host);
  return host;
}

describe('the event sheet', () => {
  it('adds nothing until it has a name, then sends it to the chosen calendar', async () => {
    const api = { createCalendarEvent: vi.fn().mockResolvedValue({ ok: true }) };
    const onDone = vi.fn();
    const built = eventSheet({ api, calendars: ['calendar.family', 'calendar.school'], nameOf: (id) => id.slice(9), onDone, now });
    expect(built.title).toBe('New event');
    const root = mount(built);
    const add = chipNamed(root, 'Add');
    expect(add.disabled).toBe(true);
    const title = root.querySelector('input[aria-label="Event"]');
    title.value = 'Bake sale';
    title.dispatchEvent(new Event('input'));
    expect(add.disabled).toBe(false);
    chipNamed(root, 'school').click();
    chipNamed(root, '+').click(); // a day later
    add.click();
    await flush();
    expect(api.createCalendarEvent).toHaveBeenCalledTimes(1);
    const body = api.createCalendarEvent.mock.calls[0][0];
    expect(body).toMatchObject({ entity_id: 'calendar.school', summary: 'Bake sale', all_day: false });
    expect(new Date(body.start)).toEqual(at(11, 0, 30));
    expect(onDone).toHaveBeenCalled();
  });

  it('the all-day switch hides the start and sends dates', async () => {
    const api = { createCalendarEvent: vi.fn().mockResolvedValue({ ok: true }) };
    const root = mount(eventSheet({ api, calendars: ['calendar.family'], now }));
    // One calendar: no choice to make.
    expect([...root.querySelectorAll('.hd-win__label')].map((n) => n.textContent)).not.toContain('Calendar');
    const title = root.querySelector('input[aria-label="Event"]');
    title.value = 'Holiday';
    title.dispatchEvent(new Event('input'));
    root.querySelector('.hd-win__switch').click();
    const steps = root.querySelectorAll('.hd-win__row--step');
    expect(steps[1].hidden).toBe(true);
    chipNamed(root, 'Add').click();
    await flush();
    expect(api.createCalendarEvent.mock.calls[0][0]).toMatchObject({ all_day: true, start: '2026-07-29', end: '2026-07-30' });
  });

  it('says what went wrong and stays open', async () => {
    const api = { createCalendarEvent: vi.fn().mockRejectedValue(new Error('This screen cannot change that calendar')) };
    const onDone = vi.fn();
    const root = mount(eventSheet({ api, calendars: ['calendar.family'], onDone, now }));
    const title = root.querySelector('input[aria-label="Event"]');
    title.value = 'Party';
    title.dispatchEvent(new Event('input'));
    chipNamed(root, 'Add').click();
    await flush();
    expect(root.querySelector('.hd-win__event-status').textContent).toBe('This screen cannot change that calendar');
    expect(onDone).not.toHaveBeenCalled();
    expect(chipNamed(root, 'Add').disabled).toBe(false);
  });

  const series = () => ({
    entity_id: 'calendar.family', uid: 'u1', recurrence_id: '20260729T160000Z', rrule: 'FREQ=WEEKLY;BYDAY=WE',
    summary: 'Swimming', start: at(9).toISOString(), end: at(10).toISOString(),
  });

  it('a repeating event says how it repeats, and deletes this one on the second tap', async () => {
    const api = { updateCalendarEvent: vi.fn().mockResolvedValue({}), deleteCalendarEvent: vi.fn().mockResolvedValue({}) };
    const onDone = vi.fn();
    const root = mount(eventSheet({ api, event: series(), rights: ['delete', 'update'], onDone, now }));
    expect(root.querySelector('.hd-win__event-repeats').textContent).toBe('Repeats: Every week on Wednesday');
    // "This event" is the change's scope at first: the repeat is not offered for one occurrence.
    expect(chipNamed(root, 'This event').getAttribute('aria-pressed')).toBe('true');
    expect(root.querySelector('.hd-win__repeat').hidden).toBe(true);
    const del = chipNamed(root, 'Delete this one');
    del.click();
    expect(api.deleteCalendarEvent).not.toHaveBeenCalled();
    del.click();
    await flush();
    expect(api.deleteCalendarEvent).toHaveBeenCalledWith({ entity_id: 'calendar.family', uid: 'u1', recurrence_id: '20260729T160000Z' });
    expect(onDone).toHaveBeenCalled();
  });

  it('this one only: an update of the occurrence with no rule and no range', async () => {
    const api = { updateCalendarEvent: vi.fn().mockResolvedValue({}) };
    const root = mount(eventSheet({ api, event: series(), rights: ['update'], now }));
    chipNamed(root, 'Save').click();
    await flush();
    const body = api.updateCalendarEvent.mock.calls[0][0];
    expect(body).toMatchObject({ uid: 'u1', recurrence_id: '20260729T160000Z' });
    expect(body).not.toHaveProperty('recurrence_range');
    expect(body).not.toHaveProperty('rrule');
  });

  it('this and following: the range, and a new rule when the repeat changed', async () => {
    const api = { updateCalendarEvent: vi.fn().mockResolvedValue({}) };
    const root = mount(eventSheet({ api, event: series(), rights: ['update'], now }));
    chipNamed(root, 'This and following').click();
    expect(root.querySelector('.hd-win__repeat').hidden).toBe(false);
    // Wednesdays and Fridays from here on.
    const fri = [...root.querySelectorAll('.hd-win__repeat-days .hd-win__chip')].find((c) => c.getAttribute('aria-label') === 'Friday');
    fri.click();
    chipNamed(root, 'Save').click();
    await flush();
    expect(api.updateCalendarEvent.mock.calls[0][0]).toMatchObject({
      uid: 'u1', recurrence_id: '20260729T160000Z', recurrence_range: 'THISANDFUTURE', rrule: 'FREQ=WEEKLY;BYDAY=WE,FR',
    });
  });

  it('this and following, the repeat unchanged: the series keeps its own rule', async () => {
    const api = { updateCalendarEvent: vi.fn().mockResolvedValue({}) };
    const root = mount(eventSheet({ api, event: series(), rights: ['update'], now }));
    chipNamed(root, 'This and following').click();
    chipNamed(root, 'Save').click();
    await flush();
    const body = api.updateCalendarEvent.mock.calls[0][0];
    expect(body.recurrence_range).toBe('THISANDFUTURE');
    expect(body).not.toHaveProperty('rrule');
  });

  it('stopping the repeat from here is the occurrence alone', async () => {
    const api = { updateCalendarEvent: vi.fn().mockResolvedValue({}) };
    const root = mount(eventSheet({ api, event: series(), rights: ['update'], now }));
    chipNamed(root, 'This and following').click();
    const never = [...root.querySelectorAll('.hd-win__repeat .hd-win__chip')].find((c) => c.textContent === 'Never');
    never.click();
    chipNamed(root, 'Save').click();
    await flush();
    expect(api.updateCalendarEvent.mock.calls[0][0]).toMatchObject({ recurrence_range: 'THISANDFUTURE', rrule: 'FREQ=DAILY;COUNT=1' });
  });

  it('a calendar without "this and following" offers this one and every one only (#239)', async () => {
    const api = { deleteCalendarEvent: vi.fn().mockResolvedValue({}) };
    const limitsOf = (id) => (id === 'calendar.family' ? ['following'] : []);
    const root = mount(eventSheet({ api, event: series(), rights: ['delete', 'update'], limitsOf, now }));
    expect(chipNamed(root, 'This and following')).toBeUndefined();
    expect(chipNamed(root, 'Delete this and following')).toBeUndefined();
    expect(chipNamed(root, 'Delete this one')).toBeTruthy();
    expect(chipNamed(root, 'Delete every one')).toBeTruthy();
    expect(root.querySelector('.hd-win__repeat').hidden).toBe(true);
  });

  it('a new event offers a repeat only on a calendar that takes one (#239)', async () => {
    const api = { createCalendarEvent: vi.fn().mockResolvedValue({}) };
    const limitsOf = (id) => (id === 'calendar.work' ? ['following', 'repeat'] : []);
    const root = mount(eventSheet({ api, calendars: ['calendar.family', 'calendar.work'], nameOf: (id) => id.slice(9), limitsOf, now }));
    expect(root.querySelector('.hd-win__repeat').hidden).toBe(false);
    chipNamed(root, 'work').click();
    expect(root.querySelector('.hd-win__repeat').hidden).toBe(true);
    chipNamed(root, 'family').click();
    expect(root.querySelector('.hd-win__repeat').hidden).toBe(false);
  });

  it('deletes this and following, or every one', async () => {
    const api = { deleteCalendarEvent: vi.fn().mockResolvedValue({}) };
    const root = mount(eventSheet({ api, event: series(), rights: ['delete'], now }));
    chipNamed(root, 'This and following').click();
    const following = chipNamed(root, 'Delete this and following');
    following.click();
    following.click();
    await flush();
    expect(api.deleteCalendarEvent).toHaveBeenLastCalledWith({
      entity_id: 'calendar.family', uid: 'u1', recurrence_id: '20260729T160000Z', recurrence_range: 'THISANDFUTURE',
    });
    // A delete closes the sheet: the whole series from a sheet opened again.
    document.body.replaceChildren();
    const again = mount(eventSheet({ api, event: series(), rights: ['delete'], now }));
    const every = chipNamed(again, 'Delete every one');
    every.click();
    every.click();
    await flush();
    expect(api.deleteCalendarEvent).toHaveBeenLastCalledWith({ entity_id: 'calendar.family', uid: 'u1', recurrence_id: null });
  });

  it('a new event repeats weekly on the days picked, until a date', async () => {
    const api = { createCalendarEvent: vi.fn().mockResolvedValue({ ok: true }) };
    const root = mount(eventSheet({ api, calendars: ['calendar.family'], now }));
    const title = root.querySelector('input[aria-label="Event"]');
    title.value = 'Soccer';
    title.dispatchEvent(new Event('input'));
    const repeat = root.querySelector('.hd-win__repeat');
    const pick = (text) => [...repeat.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === text).click();
    pick('Weekly');
    // The start's own day (Wednesday) is picked; Monday added.
    [...repeat.querySelectorAll('.hd-win__repeat-days .hd-win__chip')].find((c) => c.getAttribute('aria-label') === 'Monday').click();
    pick('On a date');
    chipNamed(root, 'Add').click();
    await flush();
    const body = api.createCalendarEvent.mock.calls[0][0];
    // UNTIL: the end of October 29th here, in UTC (the 30th west of Greenwich).
    expect(body.rrule).toMatch(/^FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=202610(29|30)T\d{6}Z$/);
  });

  it('a new event that does not repeat sends no rule', async () => {
    const api = { createCalendarEvent: vi.fn().mockResolvedValue({ ok: true }) };
    const root = mount(eventSheet({ api, calendars: ['calendar.family'], now }));
    const title = root.querySelector('input[aria-label="Event"]');
    title.value = 'Once';
    title.dispatchEvent(new Event('input'));
    chipNamed(root, 'Add').click();
    await flush();
    expect(api.createCalendarEvent.mock.calls[0][0]).not.toHaveProperty('rrule');
  });

  it('a change is saved as an update of the same event', async () => {
    const api = { updateCalendarEvent: vi.fn().mockResolvedValue({}) };
    const event = { entity_id: 'calendar.family', uid: 'u9', summary: 'Call', start: at(9).toISOString(), end: at(10).toISOString() };
    const root = mount(eventSheet({ api, event, rights: ['update'], now }));
    // No delete where the calendar does not allow it, and no calendar choice.
    expect(chipNamed(root, 'Delete')).toBeUndefined();
    expect([...root.querySelectorAll('.hd-win__label')].map((n) => n.textContent)).not.toContain('Calendar');
    const where = root.querySelector('input[aria-label="Where"]');
    where.value = 'Kitchen';
    where.dispatchEvent(new Event('input'));
    chipNamed(root, 'Save').click();
    await flush();
    expect(api.updateCalendarEvent.mock.calls[0][0]).toMatchObject({
      entity_id: 'calendar.family', uid: 'u9', recurrence_id: null, summary: 'Call', location: 'Kitchen',
    });
  });

  it('an event that may only be deleted cannot be edited', () => {
    const event = { entity_id: 'calendar.family', uid: 'u9', summary: 'Call', start: at(9).toISOString(), end: at(10).toISOString() };
    const root = mount(eventSheet({ api: {}, event, rights: ['delete'], now }));
    expect(chipNamed(root, 'Save')).toBeUndefined();
    expect(root.querySelector('input[aria-label="Event"]').disabled).toBe(true);
    expect(chipNamed(root, 'Delete')).toBeDefined();
  });
});

describe('the calendar sheet', () => {
  const soon = (h) => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(h, 0, 0, 0);
    return d.toISOString();
  };
  const events = () => [
    { entity_id: 'calendar.family', uid: 'a', summary: 'Piano', start: soon(16), end: soon(17) },
    { entity_id: 'calendar.holidays', summary: 'Bank holiday', start: soon(0).slice(0, 10), end: soon(0).slice(0, 10) },
    { entity_id: 'calendar.family', summary: 'No uid', start: soon(18), end: soon(19) },
  ];

  async function opened(editable, extra = {}) {
    const api = {
      getCalendarEditable: vi.fn().mockResolvedValue({ events: events(), editable }),
      getCalendarEvents: vi.fn().mockResolvedValue(events()),
      ...extra,
    };
    const open = vi.fn();
    const built = calendarSheet(api, ['calendar.family', 'calendar.holidays'], (id) => id, { open, reopen: vi.fn() });
    const root = mount(built);
    await built.start();
    return { api, open, root };
  }

  it('offers Add event only where a calendar takes new events', async () => {
    const yes = await opened({ 'calendar.family': ['create', 'delete', 'update'] });
    expect(yes.root.querySelector('.hd-win__agenda-actions').hidden).toBe(false);
    chipNamed(yes.root, 'Add event').click();
    // The editor is code loaded on demand (issue 75): it opens once that is in.
    await eventEditor.load();
    await flush();
    expect(yes.open.mock.calls[0][0].title).toBe('New event');
    document.body.replaceChildren();

    const no = await opened({});
    expect(no.root.querySelector('.hd-win__agenda-actions').hidden).toBe(true);
    expect(no.root.querySelector('.hd-win__row-open')).toBeNull();
  });

  it('an event opens only on a calendar it may be changed on, and only with its uid', async () => {
    const { root, open } = await opened({ 'calendar.family': ['update'], 'calendar.holidays': [] });
    const openers = [...root.querySelectorAll('.hd-win__row-open')];
    expect(openers.map((b) => b.querySelector('.hd-win__row-name').textContent)).toEqual(['Piano']);
    openers[0].click();
    expect(open.mock.calls[0][0].title).toBe('Event');
  });

  it('without an editor to open it reads as it always did', async () => {
    const api = { getCalendarEvents: vi.fn().mockResolvedValue(events()), getCalendarEditable: vi.fn() };
    const built = calendarSheet(api, ['calendar.family'], (id) => id);
    const root = mount(built);
    await built.start();
    expect(api.getCalendarEditable).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-win__row-open')).toBeNull();
  });
});
