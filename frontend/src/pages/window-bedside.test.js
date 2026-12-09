// @vitest-environment jsdom
import { readFileSync } from 'node:fs';

import { resolveWindowTokens, runtimeCssFiles } from '../../tools/runtime-css.mjs';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { resetAlarms, setAlarms, setLocalSnoozes } from '../core/alarms.js';
import { bedsideSheets, nextAlarmLine } from './window-bedside.js';

// The Alarms and Sleep sounds sheets are loaded on demand (./window-bedside-sheets.js);
// a bedside has them by the time anybody opens one (core/lazy.js prefetchParts).
beforeAll(() => bedsideSheets.load());

// Monday 2 November 2026, 22:00.
const NOW = new Date(2026, 10, 2, 22, 0);
const at = (day, hh, mm) => new Date(2026, 10, day, hh, mm).getTime();
const WORK = { id: 'work', label: 'Work', time: '06:30', days: [0, 1, 2, 3, 4], panels: ['bedside'], enabled: true };
const state = (extra = {}) => ({
  revision: 1, now: NOW.getTime(), alarms: [WORK], upcoming: [{ alarm_id: 'work', at: at(3, 6, 30), panels: ['bedside'] }], ringing: [], ...extra,
});

afterEach(() => {
  resetAlarms();
  vi.useRealTimers();
  document.body.replaceChildren();
});

describe('the next-alarm line', () => {
  it('names the time and label of the next alarm on this screen', () => {
    expect(nextAlarmLine(state(), 'bedside', NOW)).toEqual({ text: 'Alarm 6:30 AM · Work', kind: 'next' });
    expect(nextAlarmLine(state({ alarms: [{ ...WORK, label: '' }] }), 'bedside', NOW).text).toBe('Alarm 6:30 AM');
  });

  it('says the day when it is more than a day away, and "No alarm" when there is none here', () => {
    const later = state({ upcoming: [{ alarm_id: 'work', at: at(5, 6, 30), panels: ['bedside'] }] });
    expect(nextAlarmLine(later, 'bedside', NOW).text).toBe('Alarm Thu 6:30 AM · Work');
    expect(nextAlarmLine(state(), 'kitchen', NOW)).toEqual({ text: 'No alarm', kind: 'none' });
  });

  it('says "Alarm skipped" when the skipped one would have come first', () => {
    const skipped = state({
      alarms: [{ ...WORK, skip_next: true }],
      upcoming: [{ alarm_id: 'work', at: at(4, 6, 30), panels: ['bedside'] }],
    });
    // Wednesday's is more than a day off from Monday night: it names the day.
    expect(nextAlarmLine(skipped, 'bedside', NOW)).toEqual({ text: 'Alarm skipped · next Wed 6:30 AM', kind: 'skipped' });
    expect(nextAlarmLine({ ...skipped, upcoming: [] }, 'bedside', NOW).text).toBe('Alarm skipped');
  });

  it('names the next ring from the alarm\'s rule once the server has been away past the one it named (#217)', () => {
    // The last body, from Monday night, named Tuesday 6:30. It is Friday night now.
    const friday = new Date(2026, 10, 6, 22, 0);
    expect(nextAlarmLine(state(), 'bedside', friday)).toEqual({ text: 'Alarm Mon 6:30 AM · Work', kind: 'next' });
    // Thursday night: tomorrow's, by the time alone.
    expect(nextAlarmLine(state(), 'bedside', new Date(2026, 10, 5, 22, 0)).text).toBe('Alarm 6:30 AM · Work');
    // An alarm the server named no ring for (the house was away) is its word for 48 hours, then the rule's.
    expect(nextAlarmLine(state({ upcoming: [] }), 'bedside', new Date(2026, 10, 4, 21, 0)).text).toBe('No alarm');
    expect(nextAlarmLine(state({ upcoming: [] }), 'bedside', new Date(2026, 10, 4, 23, 0)).text).toBe('Alarm 6:30 AM · Work');
    // A skip the server already passed over is spent: the morning after is not "skipped".
    const skipped = state({ alarms: [{ ...WORK, skip_next: true }], upcoming: [{ alarm_id: 'work', at: at(4, 6, 30), panels: ['bedside'] }] });
    expect(nextAlarmLine(skipped, 'bedside', new Date(2026, 10, 4, 22, 0))).toEqual({ text: 'Alarm 6:30 AM · Work', kind: 'next' });
  });

  it('says a snoozed alarm is snoozed', () => {
    const snoozed = state({ ringing: [{ alarm_id: 'work', occurrence_at: at(2, 21, 50), since: 0, snoozed_until: at(2, 22, 5), panels: ['bedside'] }] });
    setAlarms(snoozed, NOW.getTime());
    expect(nextAlarmLine(snoozed, 'bedside', NOW)).toEqual({ text: 'Snoozed until 10:05 PM', kind: 'snoozed' });
  });

  it('says a snooze taken here with the server away, which the server does not know yet (#97)', () => {
    // The server's state (or none at all, after a reload) says nothing rings.
    const local = [{ id: 'work', until: at(2, 22, 9) }];
    expect(nextAlarmLine(state({ upcoming: [] }), 'bedside', NOW, local)).toEqual({ text: 'Snoozed until 10:09 PM', kind: 'snoozed' });
    // Run out: back to what the server says.
    expect(nextAlarmLine(state({ upcoming: [] }), 'bedside', NOW, [{ id: 'work', until: at(2, 21, 59) }]).text).toBe('No alarm');
  });
});

async function mount(config = {}, states = {}, ctx = {}) {
  const { default: widget } = await import('./window.js');
  const root = widget.render({ states, config: { tiles: [], ...config }, callService: () => {}, panelId: 'bedside', ...ctx });
  document.body.append(root);
  return root;
}

describe('the bedside face', () => {
  it('is only on a bedside board', async () => {
    const root = await mount();
    expect(root.querySelector('.hd-win--bedside')).toBeNull();
    expect(root.querySelector('.hd-win__alarm')).toBeNull();
    root._destroy();
  });

  it('puts the alarm line under the clock and follows the alarms', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    const root = await mount({ face: 'bedside' });
    const face = root.querySelector('.hd-win');
    expect(face.classList.contains('hd-win--bedside')).toBe(true);
    const line = root.querySelector('.hd-win__alarm');
    expect(line.textContent).toBe('No alarm');
    // Straight after the clock, before the date.
    expect(root.querySelector('.hd-win__time').nextElementSibling.classList.contains('hd-win__alarm-row')).toBe(true);
    setAlarms(state(), NOW.getTime());
    expect(line.textContent).toBe('Alarm 6:30 AM · Work');
    expect(line.dataset.kind).toBe('next');
    // An offline snooze taken on this board (runtime/alarm-ring.js) repaints the line (#97).
    setLocalSnoozes([{ id: 'work', until: at(2, 22, 9) }]);
    expect(line.textContent).toBe('Snoozed until 10:09 PM');
    expect(line.dataset.kind).toBe('snoozed');
    setLocalSnoozes([]);
    expect(line.textContent).toBe('Alarm 6:30 AM · Work');
    root._destroy();
  });

  it('goes to the night face by the window\'s own night', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    const night = { night: { entity: 'input_select.sleep_state', states: ['drowsy', 'asleep'] } };
    const root = await mount({ face: 'bedside', ...night }, { 'input_select.sleep_state': { state: 'drowsy' } });
    expect(root.querySelector('.hd-win').classList.contains('is-night')).toBe(true);
    root._destroy();
    vi.setSystemTime(new Date(2026, 10, 2, 12, 0));
    const day = await mount({ face: 'bedside', ...night }, { 'input_select.sleep_state': { state: 'awake' } });
    expect(day.querySelector('.hd-win').classList.contains('is-night')).toBe(false);
    day._destroy();
  });

  it('a tap on the line or the Alarms button opens the Alarms sheet', async () => {
    const root = await mount({ face: 'bedside' });
    root.querySelector('.hd-win__alarm').click();
    expect(root.querySelector('.hd-win__overlay .hd-alarms')).not.toBeNull();
    root.querySelector('.hd-win__close').click();
    root.querySelector('.hd-win__alarms-btn').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing) .hd-alarms')).not.toBeNull();
    root._destroy();
  });

  it('marks the root while a bedside face is mounted, counted across a republish', async () => {
    const html = document.documentElement;
    const plain = await mount({});
    expect(html.classList.contains('hd-bedside')).toBe(false);
    plain._destroy();
    const first = await mount({ face: 'bedside' });
    expect(html.classList.contains('hd-bedside')).toBe(true);
    // The renderer mounts the new window before it destroys the old one.
    const second = await mount({ face: 'bedside' });
    first._destroy();
    expect(html.classList.contains('hd-bedside')).toBe(true);
    second._destroy();
    expect(html.classList.contains('hd-bedside')).toBe(false);
  });
});

describe('the bedside photo at night', () => {
  const css = resolveWindowTokens(readFileSync(runtimeCssFiles().find((file) => file.endsWith('/alarms.css')), 'utf8').replace(/\/\*[\s\S]*?\*\//g, ''));
  const rule = css.match(/html\.hd-win-night\.hd-bedside:not\(\.hd-rest-window\) \.hd-backdrop \{([^}]*)\}/);

  it('dims the album far down when awake at night, by opacity rather than a filter', () => {
    expect(rule).not.toBeNull();
    const opacity = Number(rule[1].match(/opacity:\s*([\d.]+)/)[1]);
    expect(opacity).toBeGreaterThanOrEqual(0.2);
    expect(opacity).toBeLessThanOrEqual(0.5);   // visible but dim: the owner asked for "darker", not gone
    expect(rule[1]).not.toMatch(/filter/);
  });

  it('only on a bedside board and never at rest: every other night rule is untouched', () => {
    // The one rule that brings a photo back at night names the bedside and excludes rest.
    const nightPhoto = [...css.matchAll(/([^{}]*hd-win-night[^{}]*)\{[^}]*opacity:\s*[\d.]+/g)].map((m) => m[1].trim());
    expect(nightPhoto).toEqual(['html.hd-win-night.hd-bedside:not(.hd-rest-window) .hd-backdrop']);
  });
});

describe('the bedside clock has a scrim behind it', () => {
  const css = readFileSync(runtimeCssFiles().find((file) => file.endsWith('/alarms.css')), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rule = css.match(/\.hd-win--bedside \.hd-win__glance::before \{([^}]*)\}/);

  it('shades the glance with a floor that reads over a bright photo', () => {
    expect(rule).not.toBeNull();
    expect(rule[1]).toMatch(/radial-gradient/);
    const floors = [...rule[1].matchAll(/max\(\.(\d+)/g)].map((m) => Number(`.${m[1]}`));
    expect(floors.length).toBeGreaterThan(1);
    for (const floor of floors) expect(floor).toBeGreaterThanOrEqual(0.5);
  });
});

describe('the alarm line beside the Alarms button', () => {
  const css = resolveWindowTokens(readFileSync(runtimeCssFiles().find((file) => file.endsWith('/alarms.css')), 'utf8').replace(/\/\*[\s\S]*?\*\//g, ''));
  const block = (selector) => {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return css.match(new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`))?.[1] ?? '';
  };
  const alpha = (decl) => Number(decl.match(/color:\s*rgba\(255,\s*255,\s*255,\s*([\d.]+)\)/)?.[1] ?? 0);

  it('reads clearly by day: plain white, the quieter kinds too (the owner: the grey was too faint)', () => {
    expect(alpha(block('.hd-win__alarm'))).toBeGreaterThanOrEqual(0.85);
    expect(alpha(block(".hd-win__alarm[data-kind='none'], .hd-win__alarm[data-kind='skipped']"))).toBeGreaterThanOrEqual(0.85);
  });

  it('keeps the night red', () => {
    expect(block('.hd-win--bedside.is-night .hd-win__alarm')).toMatch(/color:\s*rgba\(230, 120, 70/);
  });

  it('never sits over the button: the row wraps, the line may wrap its words, the button never shrinks', () => {
    expect(block('.hd-win__alarm-row')).toMatch(/flex-wrap:\s*wrap/);
    expect(block('.hd-win__alarm')).toMatch(/min-width:\s*0/);
    expect(block('.hd-win__alarm')).toMatch(/white-space:\s*normal/);
    expect(block('.hd-win__alarms-btn')).toMatch(/flex:\s*none/);
    // Held upright, the line takes its own row and the buttons share the next one.
    expect(css).toMatch(/@media \(orientation: portrait\)\s*\{\s*\.hd-win__alarm-row > \.hd-win__alarm\s*\{[^}]*flex-basis:\s*100%/);
  });
});

