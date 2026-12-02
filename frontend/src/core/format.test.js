/**
 * State formatting — FR-HA-9, NFR-9.
 *
 * Every widget's display text goes through `formatState`, so a mistake here is
 * a mistake on every tile at once. The device-class cases matter most: they are
 * the difference between "Front door — Off" and "Front door — Closed", and one
 * of those is a sentence.
 */

import { describe, expect, it, afterEach } from 'vitest';

import {
  brightnessToPercent,
  disambiguateNames,
  domainOf,
  formatState,
  friendlyName,
  isActive,
  isMissing,
  isUnavailable,
  isUnknown,
  percentToBrightness, formatTime, formatRelative, setClockFormat, _resetClockFormat, applyHousePalette, isolate, isolateIn, hasRtl, FSI, PDI } from './format.js';

const entity = (entity_id, state, attributes = {}) => ({ entity_id, state, attributes });

describe('formatState', () => {
  it('renders unavailable and unknown as words rather than blanks', () => {
    expect(formatState(entity('light.a', 'unavailable'))).toBe('Unavailable');
    expect(formatState(entity('light.a', 'unknown'))).toBe('Unknown');
    expect(formatState(null)).toBe('—');
    expect(formatState(undefined)).toBe('—');
  });

  it('appends the unit to a numeric state', () => {
    expect(formatState(entity('sensor.t', '21.5', { unit_of_measurement: '°C' })))
      .toBe('21.5 °C');
    expect(formatState(entity('sensor.t', '68', { unit_of_measurement: '%' }))).toBe('68 %');
  });

  it('keeps a whole number whole and rounds a fraction to one place', () => {
    expect(formatState(entity('sensor.t', '68'))).toBe('68');
    expect(formatState(entity('sensor.t', '68.34'))).toBe('68.3');
  });

  it('title-cases a multi-word state', () => {
    expect(formatState(entity('climate.a', 'heat_cool'))).toBe('Heat cool');
    expect(formatState(entity('cover.a', 'opening'))).toBe('Opening');
  });

  it('falls back to On/Off for a plain switch', () => {
    expect(formatState(entity('switch.a', 'on'))).toBe('On');
    expect(formatState(entity('switch.a', 'off'))).toBe('Off');
  });

  describe('binary sensor device classes', () => {
    it('reads a door as Open/Closed, not On/Off', () => {
      const door = (state) => entity('binary_sensor.front', state, { device_class: 'door' });
      expect(formatState(door('on'))).toBe('Open');
      expect(formatState(door('off'))).toBe('Closed');
    });

    it('reads `on` on a lock class as Unlocked', () => {
      // The one inversion in the table. Getting it backwards would be a
      // security tile that confidently reports the opposite of the truth.
      const latch = (state) => entity('binary_sensor.latch', state, { device_class: 'lock' });
      expect(formatState(latch('on'))).toBe('Unlocked');
      expect(formatState(latch('off'))).toBe('Locked');
    });

    it.each([
      ['motion', 'Detected', 'Clear'],
      ['moisture', 'Wet', 'Dry'],
      ['connectivity', 'Connected', 'Disconnected'],
      ['battery', 'Low', 'Normal'],
      ['problem', 'Problem', 'OK'],
      ['window', 'Open', 'Closed'],
      ['presence', 'Home', 'Away'],
      ['update', 'Update available', 'Up-to-date'],
    ])('reads %s as %s/%s', (deviceClass, onText, offText) => {
      const sensor = (state) =>
        entity('binary_sensor.x', state, { device_class: deviceClass });
      expect(formatState(sensor('on'))).toBe(onText);
      expect(formatState(sensor('off'))).toBe(offText);
    });

    it('falls back to On/Off for a class we have no wording for', () => {
      expect(formatState(entity('binary_sensor.x', 'on', { device_class: 'nonsense' })))
        .toBe('On');
      expect(formatState(entity('binary_sensor.x', 'off'))).toBe('Off');
    });

    it('does not apply the wording outside binary_sensor', () => {
      // `device_class: door` on a cover is legitimate and means something
      // else entirely — a cover already says `open`/`closed` itself.
      expect(formatState(entity('switch.x', 'on', { device_class: 'door' }))).toBe('On');
      expect(formatState(entity('sensor.x', 'off', { device_class: 'power' }))).toBe('Off');
    });

    it('survives an entity with no id, which is what a preview state looks like', () => {
      expect(formatState({ state: 'on', attributes: { device_class: 'door' } })).toBe('On');
    });
  });
});

describe('friendlyName', () => {
  it('prefers an explicit override over anything HA says', () => {
    expect(friendlyName(entity('light.a', 'on', { friendly_name: 'HA name' }), { name: 'Mine' }))
      .toBe('Mine');
  });

  it('falls back through friendly_name to a humanised object id', () => {
    expect(friendlyName(entity('light.a', 'on', { friendly_name: 'Lamp' }))).toBe('Lamp');
    expect(friendlyName(entity('light.kitchen_main', 'on'))).toBe('Kitchen main');
    expect(friendlyName(null, {}, 'light.back_porch')).toBe('Back porch');
    expect(friendlyName(null, {}, '')).toBe('');
  });
});

describe('availability', () => {
  it('treats a missing state object as unavailable', () => {
    expect(isUnavailable(null)).toBe(true);
    expect(isUnavailable(entity('light.a', 'unavailable'))).toBe(true);
    expect(isUnavailable(entity('light.a', 'off'))).toBe(false);
  });

  it('separates unknown from unavailable but groups both as missing', () => {
    expect(isUnknown(entity('light.a', 'unknown'))).toBe(true);
    expect(isUnavailable(entity('light.a', 'unknown'))).toBe(false);
    expect(isMissing(entity('light.a', 'unknown'))).toBe(true);
    expect(isMissing(entity('light.a', 'unavailable'))).toBe(true);
    expect(isMissing(entity('light.a', 'on'))).toBe(false);
  });
});

describe('brightness', () => {
  it('round-trips the ends of the range exactly', () => {
    expect(brightnessToPercent(0)).toBe(0);
    expect(brightnessToPercent(255)).toBe(100);
    expect(percentToBrightness(0)).toBe(0);
    expect(percentToBrightness(100)).toBe(255);
  });

  it('clamps rather than extrapolating out-of-range input', () => {
    expect(brightnessToPercent(400)).toBe(100);
    expect(brightnessToPercent(-5)).toBe(0);
    expect(percentToBrightness(150)).toBe(255);
    expect(percentToBrightness(-20)).toBe(0);
  });

  it('returns 0 rather than NaN for junk', () => {
    expect(brightnessToPercent(undefined)).toBe(0);
    expect(brightnessToPercent(Number.NaN)).toBe(0);
    expect(percentToBrightness('nope')).toBe(0);
  });
});

describe('isActive and domainOf', () => {
  it('counts the domain-specific "on" words, not just `on`', () => {
    expect(isActive(entity('cover.a', 'open'))).toBe(true);
    expect(isActive(entity('person.a', 'home'))).toBe(true);
    expect(isActive(entity('lock.a', 'unlocked'))).toBe(true);
    expect(isActive(entity('lock.a', 'locked'))).toBe(false);
    expect(isActive(null)).toBe(false);
  });

  it('a vacuum heading home is mid-job, not idle (#135)', () => {
    // Without `returning` the tile went dark the moment Dock was pressed.
    expect(isActive(entity('vacuum.robo', 'returning'))).toBe(true);
    expect(isActive(entity('vacuum.robo', 'cleaning'))).toBe(true);
    expect(isActive(entity('vacuum.robo', 'docked'))).toBe(false);
  });

  it('an armed alarm lights its tile; disarmed does not (#135)', () => {
    for (const armed of ['armed_home', 'armed_away', 'armed_night', 'armed_vacation',
      'armed_custom_bypass', 'triggered']) {
      expect(isActive(entity('alarm_control_panel.house', armed))).toBe(true);
    }
    expect(isActive(entity('alarm_control_panel.house', 'disarmed'))).toBe(false);
    expect(isActive(entity('alarm_control_panel.house', 'arming'))).toBe(false);
  });

  it('returns an empty domain for anything that is not an entity id', () => {
    expect(domainOf('light.kitchen')).toBe('light');
    expect(domainOf('nonsense')).toBe('');
    expect(domainOf(undefined)).toBe('');
  });
});

// --- clocks (#97) ------------------------------------------------------------

describe('how this house writes the time', () => {
  /**
   * Every clock used `toLocaleTimeString([], …)` — an empty locale, meaning
   * "whatever the browser thinks". Nobody expressed that preference; it is the
   * Pi's system locale leaking into the design. The desk panel showed 16:32 while
   * a browser on the same page showed 3:17 PM, and both were "correct".
   */
  const at = (h, m) => new Date(2026, 6, 29, h, m, 0);

  afterEach(() => _resetClockFormat());

  it('writes afternoon times with am/pm by default', () => {
    setClockFormat({ hour12: true });
    expect(formatTime(at(16, 32))).toMatch(/4:32/);
    expect(formatTime(at(16, 32)).toLowerCase()).toContain('pm');
  });

  it('writes 24-hour when asked', () => {
    setClockFormat({ hour12: false });
    const out = formatTime(at(16, 32));
    expect(out).toContain('16:32');
    expect(out.toLowerCase()).not.toContain('pm');
  });

  it('accepts a Date, epoch seconds or an ISO string', () => {
    setClockFormat({ hour12: false });
    const date = at(9, 5);
    const epoch = Math.floor(date.getTime() / 1000);
    expect(formatTime(date)).toBe(formatTime(epoch));
    expect(formatTime(date)).toBe(formatTime(date.toISOString()));
  });

  it('returns empty for a time it cannot read, rather than "Invalid Date"', () => {
    // A camera event with a null timestamp used to print "Invalid Date" on a
    // wall. Nothing is the honest rendering of nothing.
    expect(formatTime(null)).toBe('');
    expect(formatTime('not a time')).toBe('');
    expect(formatTime(undefined)).toBe('');
  });

  it('can add seconds without changing the format', () => {
    setClockFormat({ hour12: false });
    expect(formatTime(at(9, 5), { seconds: true })).toMatch(/09:05:00|9:05:00/);
  });
});

describe('relative times', () => {
  const now = new Date(2026, 6, 29, 12, 0, 0).getTime();
  const ago = (seconds) => formatRelative(new Date(now - seconds * 1000), now);

  it('says "just now" rather than "0 minutes ago"', () => {
    expect(ago(5)).toBe('just now');
    expect(ago(44)).toBe('just now');
  });

  it('counts in the largest unit that fits', () => {
    expect(ago(60)).toBe('1 minute ago');
    expect(ago(120)).toBe('2 minutes ago');
    expect(ago(7200)).toBe('2 hours ago');
    expect(ago(86_400 * 3)).toBe('3 days ago');
  });

  it('is empty for an unreadable timestamp', () => {
    expect(formatRelative('nonsense')).toBe('');
  });
});

describe('the household palette', () => {
  /**
   * The stylesheet declares an accent per theme, which is right as a default and
   * wrong as the last word — the accent is the one color a household is likely
   * to have an opinion about, and the design language names values nothing was
   * applying.
   */
  const fakeDoc = () => {
    const set = new Map();
    return {
      documentElement: { style: { setProperty: (k, v) => set.set(k, v) }, dataset: {} },
      _set: set,
    };
  };

  it('writes the accents and the night ink', () => {
    const doc = fakeDoc();
    applyHousePalette(
      { accent_light: '#c97a10', accent_dark: '#eda63f', night_ink: '#b9ab95' },
      { doc },
    );
    expect(doc._set.get('--hd-accent-day')).toBe('#c97a10');
    expect(doc._set.get('--hd-accent-dark')).toBe('#eda63f');
    expect(doc._set.get('--hd-night-ink')).toBe('#b9ab95');
  });

  it('ignores anything that is not a colour', () => {
    // An invalid custom property makes every rule using it invalid too, so one
    // bad value in the settings store would strip the accent off the panel.
    const doc = fakeDoc();
    applyHousePalette(
      { accent_light: 'red', accent_dark: '#fff', night_ink: 'javascript:alert(1)' },
      { doc },
    );
    expect(doc._set.size).toBe(0);
  });

  it('does nothing without an appearance record', () => {
    const doc = fakeDoc();
    applyHousePalette(null, { doc });
    applyHousePalette(undefined, { doc });
    expect(doc._set.size).toBe(0);
  });

  it('wears the face the house chose, and no face for the artifact', () => {
    // `bloom` selects the whole Bloom token block; the artifact is the
    // stylesheet's resting state, so it is the absence of the attribute — a
    // record from before faces existed leaves the panel as it was.
    const doc = fakeDoc();
    applyHousePalette({ face: 'bloom', accent_light: '#ee95d1', accent_dark: '#ee95d1' }, { doc });
    expect(doc.documentElement.dataset.face).toBe('bloom');
    applyHousePalette({ face: 'artifact' }, { doc });
    expect(doc.documentElement.dataset.face).toBeUndefined();
    applyHousePalette({ face: 'bloom' }, { doc });
    applyHousePalette({}, { doc });
    expect(doc.documentElement.dataset.face).toBeUndefined();
    // An unknown face is not a face.
    applyHousePalette({ face: 'neon' }, { doc });
    expect(doc.documentElement.dataset.face).toBeUndefined();
  });
});

describe('disambiguateNames', () => {
  // OWNER-REPORTED: the Living Room Lights group listed both members as "Living
  // Room" (light.living_room + light.living_room_2 share the friendly name),
  // indistinguishable. The distinguishing mark is in the ids.
  it('leaves a name only one member uses untouched', () => {
    expect(disambiguateNames(['Kitchen', 'Hall'], ['light.kitchen', 'light.hall']))
      .toEqual(['Kitchen', 'Hall']);
  });

  it('separates the owner’s two Living Rooms from the trailing id segment', () => {
    // living_room / living_room_2 share [living, room]; the first keeps the bare
    // name, the second earns the "2" that the id already carried.
    expect(disambiguateNames(
      ['Living Room', 'Living Room'],
      ['light.living_room', 'light.living_room_2'],
    )).toEqual(['Living Room', 'Living Room 2']);
  });

  it('reads left/right (or any word) straight out of the ids, not an ordinal', () => {
    expect(disambiguateNames(
      ['Living Room', 'Living Room'],
      ['light.living_room_left', 'light.living_room_right'],
    )).toEqual(['Living Room Left', 'Living Room Right']);
  });

  it('handles three collisions, keeping the first bare', () => {
    expect(disambiguateNames(
      ['Lamp', 'Lamp', 'Lamp'],
      ['light.lamp', 'light.lamp_2', 'light.lamp_3'],
    )).toEqual(['Lamp', 'Lamp 2', 'Lamp 3']);
  });

  it('separates a collision even when the ids share no leading word', () => {
    expect(disambiguateNames(
      ['Lamp', 'Lamp'],
      ['light.reading_nook', 'light.corner'],
    )).toEqual(['Lamp Reading nook', 'Lamp Corner']);
  });

  it('falls back to an ordinal when the ids offer nothing to tell apart', () => {
    // Degenerate (unique ids almost never reach here): identical object_ids
    // across domains leave no id-derived suffix, so the ordinal carries it.
    expect(disambiguateNames(
      ['Sensor', 'Sensor'],
      ['light.node', 'switch.node'],
    )).toEqual(['Sensor', 'Sensor 2']);
  });

  it('touches only the colliding group, not its neighbours', () => {
    expect(disambiguateNames(
      ['Living Room', 'Kitchen', 'Living Room'],
      ['light.living_room', 'light.kitchen', 'light.living_room_2'],
    )).toEqual(['Living Room', 'Kitchen', 'Living Room 2']);
  });
});

describe('isolate: right-to-left names in a left-to-right sentence', () => {
  it('wraps a name holding Hebrew or Arabic letters in FSI … PDI', () => {
    expect(isolate('שירה (אורחת)')).toBe('⁨שירה (אורחת)⁩');
    expect(isolate('غرفة المعيشة 2')).toBe('⁨غرفة المعيشة 2⁩');
    expect(`${isolate('سارة 2')} is home`).toBe('⁨سارة 2⁩ is home');
  });
  it('leaves every other name exactly as it was', () => {
    for (const name of ['Alex', '王小明', '🐶 Rex', 'Zoë-Åsa', 'Room 2 (upstairs)', '']) expect(isolate(name)).toBe(name);
    expect(isolate(null)).toBe('');
    expect(isolate(undefined)).toBe('');
    expect(isolate(7)).toBe('7');
  });
  it('never wraps twice', () => {
    expect(isolate(isolate('מטבח'))).toBe(`${FSI}מטבח${PDI}`);
  });
  it('on a right-to-left page, wraps a name written left to right as well', () => {
    document.documentElement.setAttribute('dir', 'rtl');
    try {
      expect(isolate('Living Room 2')).toBe(`${FSI}Living Room 2${PDI}`);
      expect(isolate('غرفة المعيشة')).toBe(`${FSI}غرفة المعيشة${PDI}`);
      // Digits and symbols alone have no direction of their own to defend.
      expect(isolate('21°')).toBe('21°');
    } finally {
      document.documentElement.removeAttribute('dir');
    }
  });
  it('knows which text holds a right-to-left letter', () => {
    expect(hasRtl('書斎 · مكتب')).toBe(true);
    expect(hasRtl('ﷺ')).toBe(true);
    expect(hasRtl('Kitchen 2')).toBe(false);
    expect(hasRtl(null)).toBe(false);
  });
});

describe('isolateIn: the name inside a sentence the server wrote', () => {
  it('isolates a right-to-left name where it appears and leaves the rest', () => {
    expect(isolateIn('שער אחורי 2 — open', 'שער אחורי 2')).toBe(`${FSI}שער אחורי 2${PDI} — open`);
  });
  it('changes nothing for a left-to-right name, a missing name, or a name not in the text', () => {
    expect(isolateIn('Back gate — open', 'Back gate')).toBe('Back gate — open');
    expect(isolateIn('Back gate — open', undefined)).toBe('Back gate — open');
    expect(isolateIn('Door — open', 'מטבח')).toBe('Door — open');
    expect(isolateIn(null, 'מטבח')).toBe('');
  });
});
