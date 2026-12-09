// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetAlarms, setAlarms } from '../core/alarms.js';
import { createAlarmSunrise, sunriseLight, sunriseOf } from './alarm-sunrise.js';

const MIN = 60_000;
/** 6:30 on some morning; the lead time is the twenty minutes before it. */
const AT = Date.UTC(2026, 10, 2, 14, 30);
const ALARM = {
  id: 'work', label: 'Work', time: '06:30', days: [], enabled: true, panels: ['bedside'],
  wake: { lights: [], brightness: 80, lead_minutes: 20, covers: [], screen: true },
};
/** An alarms body stamped at `now`: the page's clock and the server's agree. */
const body = (now, { alarm = ALARM, ringing = [], revision = 1 } = {}) => ({
  type: 'alarms', revision, now, alarms: [alarm], ringing,
  upcoming: [{ alarm_id: alarm.id, at: AT, panels: alarm.panels, sound: 'gentle' }],
});

/** A sunrise whose sheet is in (it draws nothing before), on a clock the test moves. */
async function setup(now, options = {}) {
  const clock = { now };
  const wake = vi.fn();
  const ticks = [];
  const sunrise = createAlarmSunrise({
    panelId: 'bedside', wake, host: document.body, clock: () => clock.now,
    every: (fn) => { ticks.push(fn); return 0; }, cancel: () => {}, sheet: () => Promise.resolve(),
    ...options,
  });
  await settle();
  return { sunrise, wake, clock, tick: () => ticks.forEach((fn) => fn()) };
}

const settle = () => new Promise((resolve) => { setTimeout(resolve, 0); });

const view = () => document.querySelector('.hd-sunrise');

afterEach(() => {
  resetAlarms();
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe('sunriseOf', () => {
  it('is the lead time before the next ring here, and nothing outside it', () => {
    const alarms = body(AT - 30 * MIN);
    setAlarms(alarms, AT - 30 * MIN);
    expect(sunriseOf('bedside', undefined, AT - 20 * MIN - 1)).toBeNull();
    expect(sunriseOf('bedside', undefined, AT - 20 * MIN)).toEqual({ alarm_id: 'work', at: AT, progress: 0 });
    expect(sunriseOf('bedside', undefined, AT - 5 * MIN).progress).toBeCloseTo(0.75);
    expect(sunriseOf('bedside', undefined, AT)).toBeNull();
    // Another screen's alarm is not this one's, and a browser (no panel) has none.
    expect(sunriseOf('kitchen', undefined, AT - 5 * MIN)).toBeNull();
    expect(sunriseOf('', undefined, AT - 5 * MIN)).toBeNull();
  });

  it('needs the alarm to ask for the screen, with a lead time', () => {
    for (const wake of [{ ...ALARM.wake, screen: false }, { ...ALARM.wake, lead_minutes: 0 }, undefined]) {
      resetAlarms();
      setAlarms(body(AT - 30 * MIN, { alarm: { ...ALARM, wake } }), AT - 30 * MIN);
      expect(sunriseOf('bedside', undefined, AT - 5 * MIN)).toBeNull();
    }
  });
});

describe('sunriseLight', () => {
  it('goes from a deep red to a warm white, and turns the type dark on the way', () => {
    expect(sunriseLight(0)).toEqual({ core: 'hsl(18 95% 6%)', edge: 'hsl(8 90% 2%)', bright: false });
    expect(sunriseLight(1)).toEqual({ core: 'hsl(42 95% 90%)', edge: 'hsl(34 90% 70%)', bright: true });
    expect(sunriseLight(0.59).bright).toBe(false);
    expect(sunriseLight(0.6).bright).toBe(true);
    // Out of range or not a number: the ends, never a broken color.
    expect(sunriseLight(7)).toEqual(sunriseLight(1));
    expect(sunriseLight(undefined)).toEqual(sunriseLight(0));
  });
});

describe('the glow', () => {
  it('comes up at the lead time, brightens on the clock and goes at the alarm', async () => {
    const { sunrise, wake, clock, tick } = await setup(AT - 30 * MIN);
    setAlarms(body(clock.now), clock.now);
    expect(view()).toBeNull();
    clock.now = AT - 20 * MIN;
    tick();
    expect(view()).toBeTruthy();
    expect(sunrise.shown).toBe(true);
    expect(wake).toHaveBeenCalledTimes(1);
    expect(view().style.getPropertyValue('--hd-sunrise-core')).toBe('hsl(18 95% 6%)');
    expect(view().classList.contains('is-bright')).toBe(false);
    expect(view().getAttribute('aria-label')).toBe('Wake light');
    expect(view().querySelector('.hd-sunrise__next').textContent).toMatch(/^Alarm at \S/);
    expect(view().querySelector('.hd-sunrise__time span').textContent).not.toBe('');
    clock.now = AT - 2 * MIN;
    tick();
    expect(view().style.getPropertyValue('--hd-sunrise-core')).toBe(sunriseLight(0.9).core);
    expect(view().classList.contains('is-bright')).toBe(true);
    expect(document.querySelectorAll('.hd-sunrise')).toHaveLength(1);
    // In use for as long as it glows: no idle rule rests the screen under it.
    expect(wake).toHaveBeenCalledTimes(2);
    clock.now = AT;
    tick();
    expect(view()).toBeNull();
    sunrise.destroy();
  });

  it('is hidden by a tap until that alarm has rung', async () => {
    const { clock, tick } = await setup(AT - 10 * MIN);
    setAlarms(body(clock.now), clock.now);
    expect(view()).toBeTruthy();
    view().querySelector('.hd-sunrise__hide').click();
    expect(view()).toBeNull();
    clock.now = AT - 5 * MIN;
    tick();
    expect(view()).toBeNull();
  });

  it('leaves the glass to a ring, and to an alarm that will not ring', async () => {
    const { clock } = await setup(AT - 10 * MIN);
    setAlarms(body(clock.now), clock.now);
    expect(view()).toBeTruthy();
    // Skipped (or its person left): the server names no next ring.
    setAlarms({ ...body(clock.now, { revision: 2 }), upcoming: [] }, clock.now);
    expect(view()).toBeNull();
    setAlarms(body(clock.now, { revision: 3 }), clock.now);
    expect(view()).toBeTruthy();
    const ringing = [{ alarm_id: 'nap', occurrence_at: clock.now, since: clock.now, snoozed_until: null, panels: ['bedside'] }];
    setAlarms(body(clock.now, { revision: 4, ringing }), clock.now);
    expect(view()).toBeNull();
  });

  it('waits for its sheet, and for somebody mid-task', async () => {
    let styled;
    let busy = true;
    const sheet = () => new Promise((resolve) => { styled = resolve; });
    setAlarms(body(AT - 10 * MIN), AT - 10 * MIN);
    const { tick, wake } = await setup(AT - 10 * MIN, { sheet, busy: () => busy });
    tick();
    expect(view()).toBeNull();
    styled();
    await settle();
    // Styled now, but a finger is down: it does not come over that, or wake anything.
    expect(view()).toBeNull();
    expect(wake).not.toHaveBeenCalled();
    busy = false;
    tick();
    expect(view()).toBeTruthy();
    // Once up it stays, whatever is touched under it.
    busy = true;
    tick();
    expect(view()).toBeTruthy();
  });

  it('is silent, moves nothing, and a failure in it stays in it', async () => {
    const play = vi.spyOn(globalThis.HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const { clock, tick } = await setup(AT - 10 * MIN);
    setAlarms(body(clock.now), clock.now);
    expect(view().querySelector('audio, video')).toBeNull();
    expect(play).not.toHaveBeenCalled();
    expect(view().getAnimations?.() ?? []).toEqual([]);
    // A host that cannot take it back: logged, gone, and the caller never hears of it.
    view().remove();
    vi.spyOn(document.body, 'appendChild').mockImplementation(() => { throw new Error('no host'); });
    expect(() => tick()).not.toThrow();
    expect(() => setAlarms(body(clock.now, { revision: 2 }), clock.now)).not.toThrow();
    expect(warn).toHaveBeenCalled();
    expect(view()).toBeNull();
  });
});
