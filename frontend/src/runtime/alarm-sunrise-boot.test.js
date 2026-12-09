// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { resetAlarms, setAlarms } from '../core/alarms.js';
import { wantsSunrise, wireAlarmSunrise } from './alarm-sunrise-boot.js';

const alarm = (extra = {}) => ({
  id: 'work', label: 'Work', time: '06:30', days: [], enabled: true, panels: ['bedside'],
  wake: { lights: [], brightness: 80, lead_minutes: 20, covers: [], screen: true },
  ...extra,
});
const body = (alarms, revision = 1) => ({ type: 'alarms', revision, now: 1000 + revision, alarms, upcoming: [], ringing: [] });
const settle = () => new Promise((resolve) => { setTimeout(resolve, 0); });

/** A part that counts its fetches and the sunrises made from it. */
function part({ fail = 0 } = {}) {
  const made = [];
  let left = fail;
  const load = vi.fn(() => {
    if (left > 0) {
      left -= 1;
      return Promise.reject(new Error('offline'));
    }
    return Promise.resolve({
      createAlarmSunrise: (options) => {
        const sunrise = { options, destroy: vi.fn() };
        made.push(sunrise);
        return sunrise;
      },
    });
  });
  return { load, made };
}

afterEach(() => {
  resetAlarms();
  vi.restoreAllMocks();
});

describe('wantsSunrise', () => {
  it('is an alarm on this screen that asks for the screen, with a lead time', () => {
    expect(wantsSunrise('bedside', body([alarm()]))).toBe(true);
    expect(wantsSunrise('kitchen', body([alarm()]))).toBe(false);
    expect(wantsSunrise('', body([alarm()]))).toBe(false);
    expect(wantsSunrise('bedside', body([alarm({ enabled: false })]))).toBe(false);
    expect(wantsSunrise('bedside', body([alarm({ wake: { ...alarm().wake, screen: false } })]))).toBe(false);
    expect(wantsSunrise('bedside', body([alarm({ wake: { ...alarm().wake, lead_minutes: 0 } })]))).toBe(false);
    expect(wantsSunrise('bedside', body([alarm({ wake: undefined })]))).toBe(false);
    expect(wantsSunrise('bedside', {})).toBe(false);
  });
});

describe('the sunrise at start', () => {
  it('is not fetched on a screen with no alarm that asks for it', async () => {
    const lazy = part();
    wireAlarmSunrise({ panelId: 'bedside', part: lazy });
    setAlarms(body([alarm({ wake: { ...alarm().wake, screen: false } })]));
    setAlarms(body([alarm({ panels: ['kitchen'] })], 2));
    await settle();
    expect(lazy.load).not.toHaveBeenCalled();
  });

  it('is fetched and made once, when such an alarm arrives', async () => {
    const lazy = part();
    const wake = () => {};
    const busy = () => false;
    const stop = wireAlarmSunrise({ panelId: 'bedside', wake, busy, part: lazy });
    setAlarms(body([alarm()]));
    setAlarms(body([alarm()], 2));
    await settle();
    setAlarms(body([alarm()], 3));
    await settle();
    expect(lazy.load).toHaveBeenCalledTimes(1);
    expect(lazy.made).toHaveLength(1);
    expect(lazy.made[0].options).toEqual({ panelId: 'bedside', wake, busy });
    stop();
    expect(lazy.made[0].destroy).toHaveBeenCalled();
  });

  it('takes the body a page before this one kept', async () => {
    const lazy = part();
    setAlarms(body([alarm()]));
    wireAlarmSunrise({ panelId: 'bedside', part: lazy });
    await settle();
    expect(lazy.made).toHaveLength(1);
  });

  it('is tried again after a failed fetch, and never throws at whoever sent the alarms', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const lazy = part({ fail: 1 });
    wireAlarmSunrise({ panelId: 'bedside', part: lazy });
    expect(() => setAlarms(body([alarm()]))).not.toThrow();
    await settle();
    expect(lazy.made).toHaveLength(0);
    expect(warn).toHaveBeenCalled();
    setAlarms(body([alarm()], 2));
    await settle();
    expect(lazy.load).toHaveBeenCalledTimes(2);
    expect(lazy.made).toHaveLength(1);
  });
});
