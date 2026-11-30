// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetAlarms, setAlarms } from '../core/alarms.js';
import { _resetClockFormat, setClockFormat } from '../core/format.js';
import {
  alarmBody, daysSummary, draftOf, newDraft, setHalf, shiftTime, stepHour, stepMinute, usesHour12,
} from './window-alarm-form.js';
import { ADMIN_HINT, alarmsSheet } from './window-alarms.js';

const WORK = {
  id: 'work', label: 'Work', time: '06:30', days: [0, 1, 2, 3, 4], enabled: true, person: 'alex', panels: ['bedside'],
  snooze_minutes: 9, sound: 'birdsong', sounds: [], rise_seconds: 300, volume: 60, skip_when_away: true, skip_next: false,
  wake: { lights: ['light.bed'], brightness: 80, lead_minutes: 15, covers: [] },
};
const reply = (alarms = [WORK], revision = 2) => ({ type: 'alarms', revision, now: Date.now(), alarms, upcoming: [], ringing: [] });

function sheet({ api = {}, panelId = 'bedside' } = {}) {
  const w = { live: { panelId, states: {}, config: { tiles: [] }, api }, showNote: vi.fn() };
  const built = alarmsSheet(w);
  document.body.append(built.body);
  return { built, w, root: built.body };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const click = (root, selector) => root.querySelector(selector).click();
const shown = (root) => [
  root.querySelector('[data-name="time-hour"] .hd-alarm-form__digits').textContent,
  root.querySelector('[data-name="time-minute"] .hd-alarm-form__digits').textContent,
  root.querySelector('[data-half][aria-pressed="true"]')?.dataset.half ?? null,
];

afterEach(() => {
  resetAlarms();
  _resetClockFormat();
  vi.useRealTimers();
  document.body.replaceChildren();
});

describe('the form, in words', () => {
  it('summarises days as a person says them', () => {
    expect(daysSummary([])).toBe('Once');
    expect(daysSummary([0, 1, 2, 3, 4])).toBe('Weekdays');
    expect(daysSummary([6, 5])).toBe('Weekends');
    expect(daysSummary([0, 1, 2, 3, 4, 5, 6])).toBe('Every day');
    expect(daysSummary([0, 2, 4])).toBe('Mon, Wed, Fri');
  });

  it('steps the time round the clock', () => {
    expect(shiftTime('23:55', 10)).toBe('00:05');
    expect(shiftTime('00:00', -60)).toBe('23:00');
  });

  it('turns the hour like a clock\'s wheel: round twelve inside AM or PM, or round twenty-four', () => {
    expect(stepHour('11:30', 1)).toBe('00:30');
    expect(stepHour('00:30', -1)).toBe('11:30');
    expect(stepHour('12:05', -1)).toBe('23:05');
    expect(stepHour('23:05', 1)).toBe('12:05');
    expect(stepHour('23:05', 1, false)).toBe('00:05');
    expect(stepHour('00:05', -1, false)).toBe('23:05');
  });

  it('turns the minutes round the hour, the hour left as it is; AM and PM keep the hour', () => {
    expect(stepMinute('06:59', 1)).toBe('06:00');
    expect(stepMinute('06:00', -1)).toBe('06:59');
    expect(setHalf('06:30', true)).toBe('18:30');
    expect(setHalf('18:30', false)).toBe('06:30');
    expect(setHalf('12:15', false)).toBe('00:15');
  });

  it('knows a 12-hour house from a 24-hour one', () => {
    expect(usesHour12()).toBe(true);
    setClockFormat({ hour12: false });
    expect(usesHour12()).toBe(false);
  });

  it('a new alarm sends its time, days and label and nothing else: the server\'s defaults do the rest', () => {
    const draft = { ...newDraft(), days: [4, 0, 4], label: '  Gym ' };
    expect(alarmBody(draft)).toEqual({ time: '07:00', days: [0, 4], label: 'Gym', enabled: true });
  });

  it('a changed alarm sends only what changed, so nothing set in the admin is undone', () => {
    const draft = draftOf(WORK);
    expect(draft).toEqual({ id: 'work', time: '06:30', days: [0, 1, 2, 3, 4], label: 'Work', enabled: true, source: undefined });
    expect(alarmBody(draft, WORK)).toEqual({});
    draft.time = '06:45';
    draft.days = [4, 3, 2, 1, 0];
    expect(alarmBody(draft, WORK)).toEqual({ time: '06:45' });
    draft.label = 'Early';
    draft.days = [0];
    expect(alarmBody(draft, WORK)).toEqual({ time: '06:45', days: [0], label: 'Early' });
  });
});

describe('the Alarms sheet', () => {
  it('lists each alarm: the time big, days and label small, a switch, and where the rest is set', () => {
    setAlarms(reply([WORK, { ...WORK, id: 'gym', time: '05:45', label: 'Gym', days: [], enabled: false }]));
    const { root } = sheet();
    const rows = [...root.querySelectorAll('.hd-alarms__row')];
    expect(rows.map((r) => r.dataset.alarm)).toEqual(['gym', 'work']);
    expect(rows[1].querySelector('.hd-alarms__time').textContent).toBe('6:30 AM');
    expect(rows[1].querySelector('.hd-alarms__details').textContent).toBe('Weekdays · Work');
    expect(rows[0].classList.contains('is-off')).toBe(true);
    expect(rows[0].querySelector('.hd-win__switch').classList.contains('is-on')).toBe(false);
    expect(root.querySelector('.hd-alarms__hint').textContent).toBe(ADMIN_HINT);
    expect(root.querySelector('[data-add]')).not.toBeNull();
  });

  it('the switch turns an alarm off with a PATCH, and the reply is the state', async () => {
    setAlarms(reply());
    const api = { alarmUpdate: vi.fn(async () => reply([{ ...WORK, enabled: false }], 3)) };
    const { root } = sheet({ api });
    click(root, '.hd-alarms__row .hd-win__switch');
    await flush();
    expect(api.alarmUpdate).toHaveBeenCalledWith('work', { enabled: false });
    expect(root.querySelector('.hd-alarms__row').classList.contains('is-off')).toBe(true);
  });

  it('Skip next is on the row of a repeating alarm, through its own route; not on a one-off', async () => {
    setAlarms(reply([WORK, { ...WORK, id: 'nap', days: [] }]));
    const api = { alarmAction: vi.fn(async () => reply([{ ...WORK, skip_next: true }], 3)) };
    const { root } = sheet({ api });
    expect(root.querySelector('[data-skip="nap"]')).toBeNull();
    click(root, '[data-skip="work"]');
    await flush();
    expect(api.alarmAction).toHaveBeenCalledWith('work', 'skip-next');
    expect(root.querySelector('[data-skip="work"]').textContent).toBe('Skipping next');
    expect(root.querySelector('[data-skip="work"]').getAttribute('aria-pressed')).toBe('true');
  });

  it('the form has the time, days and label only: none of the admin\'s settings', () => {
    setAlarms(reply([]));
    const { root } = sheet();
    click(root, '[data-add]');
    const form = root.querySelector('.hd-alarm-form');
    const groups = [...form.querySelectorAll('.hd-alarm-form__group .hd-win__label')].map((n) => n.textContent);
    expect(groups).toEqual(['Days', 'Label']);
    for (const gone of ['[data-person]', '[data-panel]', '[data-sound]', '[data-preview]', '[data-light]', '[data-cover]', '[data-rule]', '[data-name="snooze"]']) {
      expect(form.querySelector(gone)).toBeNull();
    }
  });

  it('adds an alarm: hours and minutes, PM, a quarter, days, a label → a POST of just those', async () => {
    setAlarms(reply([]));
    const api = { alarmCreate: vi.fn(async () => reply([WORK], 3)) };
    const { root } = sheet({ api });
    click(root, '[data-add]');
    expect(shown(root)).toEqual(['7', '00', 'am']);
    const step = (name, by) => root.querySelector(`[data-name="${name}"] [data-step="${by}"]`).click();
    step('time-hour', -1);
    step('time-minute', 1);
    step('time-minute', 1);
    expect(shown(root)).toEqual(['6', '02', 'am']);
    step('time-minute', -1);
    step('time-minute', -1);
    step('time-minute', -1);
    expect(shown(root)).toEqual(['6', '59', 'am']);
    click(root, '[data-minute="15"]');
    click(root, '[data-half="pm"]');
    expect(shown(root)).toEqual(['6', '15', 'pm']);
    expect(root.querySelector('.hd-alarm-form__time').getAttribute('aria-label')).toBe('Time 6:15 PM');
    click(root, '[data-day="5"]');
    click(root, '[data-day="0"]');
    const input = root.querySelector('.hd-alarm-form__input');
    input.value = 'Run';
    input.dispatchEvent(new Event('input'));
    click(root, '[data-save]');
    await flush();
    expect(api.alarmCreate).toHaveBeenCalledWith({ time: '18:15', days: [1, 2, 3, 4, 5], label: 'Run', enabled: true, panels: ['bedside'] });
    // Back to the list, which the reply filled.
    expect(root.querySelector('.hd-alarms__row').dataset.alarm).toBe('work');
  });

  it('a screen with no panel (a phone) lets the server say where it rings', async () => {
    setAlarms(reply([]));
    const api = { alarmCreate: vi.fn(async () => reply([WORK], 3)) };
    const { root } = sheet({ api, panelId: null });
    click(root, '[data-add]');
    click(root, '[data-save]');
    await flush();
    expect(api.alarmCreate).toHaveBeenCalledWith({ time: '07:00', days: [0, 1, 2, 3, 4], label: '', enabled: true });
  });

  it('a 24-hour house has no AM/PM, and the hour runs round twenty-four', () => {
    setClockFormat({ hour12: false });
    setAlarms(reply([]));
    const { root } = sheet();
    click(root, '[data-add]');
    expect(root.querySelector('[data-half]')).toBeNull();
    expect(shown(root)).toEqual(['07', '00', null]);
    for (let i = 0; i < 8; i += 1) root.querySelector('[data-name="time-hour"] [data-step="-1"]').click();
    expect(shown(root)).toEqual(['23', '00', null]);
  });

  it('holding a step repeats it, and a pointer press is not counted twice by its click', () => {
    vi.useFakeTimers();
    setAlarms(reply([]));
    const { root } = sheet();
    click(root, '[data-add]');
    const up = root.querySelector('[data-name="time-minute"] [data-step="1"]');
    up.dispatchEvent(new Event('pointerdown'));
    expect(shown(root)[1]).toBe('01');
    vi.advanceTimersByTime(420 + 110 * 4);
    expect(shown(root)[1]).toBe('05');
    up.dispatchEvent(new Event('pointerup'));
    up.click();
    vi.advanceTimersByTime(2000);
    expect(shown(root)[1]).toBe('05');
  });

  it('the day shortcuts set the days at once', () => {
    setAlarms(reply([]));
    const { root } = sheet();
    click(root, '[data-add]');
    const on = () => [...root.querySelectorAll('[data-day][aria-pressed="true"]')].map((n) => Number(n.dataset.day));
    expect(root.querySelector('[data-days="weekdays"]').getAttribute('aria-pressed')).toBe('true');
    click(root, '[data-days="every"]');
    expect(on()).toEqual([0, 1, 2, 3, 4, 5, 6]);
    click(root, '[data-days="once"]');
    expect(on()).toEqual([]);
    expect(root.querySelector('[data-days="once"]').getAttribute('aria-pressed')).toBe('true');
  });

  it('edits an alarm with a PATCH of only what changed, and deletes only on the second tap', async () => {
    setAlarms(reply());
    const api = {
      alarmUpdate: vi.fn(async () => reply([{ ...WORK, time: '07:30' }], 3)),
      alarmDelete: vi.fn(async () => reply([], 4)),
    };
    const { root } = sheet({ api });
    click(root, '.hd-alarms__open');
    expect(shown(root)).toEqual(['6', '30', 'am']);
    root.querySelector('[data-name="time-hour"] [data-step="1"]').click();
    click(root, '[data-save]');
    await flush();
    expect(api.alarmUpdate).toHaveBeenCalledWith('work', { time: '07:30' });

    click(root, '.hd-alarms__open');
    click(root, '[data-delete]');
    expect(api.alarmDelete).not.toHaveBeenCalled();
    expect(root.querySelector('[data-delete]').textContent).toBe('Tap again to delete');
    click(root, '[data-delete]');
    await flush();
    expect(api.alarmDelete).toHaveBeenCalledWith('work');
    expect(root.querySelector('.hd-alarms__empty')).not.toBeNull();
  });

  it('Save with nothing changed sends nothing', async () => {
    setAlarms(reply());
    const api = { alarmUpdate: vi.fn() };
    const { root } = sheet({ api });
    click(root, '.hd-alarms__open');
    click(root, '[data-save]');
    await flush();
    expect(api.alarmUpdate).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-alarms__row')).not.toBeNull();
  });

  it('a voice alarm is shown, not edited: no switch, no Skip next, a form with only Delete and Back', async () => {
    const voice = { ...WORK, id: 'v1', source: 'voice', label: '' };
    setAlarms(reply([voice]));
    const api = { alarmDelete: vi.fn(async () => reply([], 3)) };
    const { root } = sheet({ api });
    expect(root.querySelector('.hd-alarms__row .hd-win__switch')).toBeNull();
    expect(root.querySelector('[data-skip]')).toBeNull();
    expect(root.querySelector('.hd-alarms__details').textContent).toBe('Weekdays · Set by voice');
    click(root, '.hd-alarms__open');
    expect(root.querySelector('.hd-alarm-form.is-voice')).not.toBeNull();
    expect(root.querySelector('[data-step]')).toBeNull();
    expect(root.querySelector('[data-save]')).toBeNull();
    click(root, '[data-delete]');
    click(root, '[data-delete]');
    await flush();
    expect(api.alarmDelete).toHaveBeenCalledWith('v1');
  });

  it('a refused save stays in the form and says why', async () => {
    setAlarms(reply([]));
    const api = { alarmCreate: vi.fn(async () => { throw new Error('Pick a time'); }) };
    const { root, w } = sheet({ api });
    click(root, '[data-add]');
    click(root, '[data-save]');
    await flush();
    expect(w.showNote).toHaveBeenCalledWith('Pick a time', 'warning');
    expect(root.querySelector('.hd-alarm-form')).not.toBeNull();
  });

  it('a push while the form is open keeps the draft; the alarm deleted elsewhere closes it', () => {
    setAlarms(reply([WORK]));
    const { root } = sheet();
    click(root, '[data-add]');
    root.querySelector('[data-name="time-minute"] [data-step="1"]').click();
    setAlarms(reply([WORK, { ...WORK, id: 'gym' }], 5));
    expect(shown(root)[1]).toBe('01');
    click(root, '.hd-alarm-form__end .hd-win__chip:nth-child(2)');
    click(root, '[data-alarm="work"] .hd-alarms__open');
    setAlarms(reply([{ ...WORK, id: 'gym' }], 6));
    expect(root.querySelector('.hd-alarm-form')).toBeNull();
  });
});
