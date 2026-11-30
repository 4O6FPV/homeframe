import { describe, expect, it } from 'vitest';

import {
  countdownText,
  durationLabel,
  findDurations,
  formatDuration,
  MAX_TIMER_SECONDS,
  parseNumber,
  splitDurations,
} from './cook-time.js';

/** [seconds, low, label] for every duration in the sentence. */
const found = (text) => findDurations(text).map((d) => [d.seconds, d.low, d.label]);

describe('findDurations: what recipes actually say', () => {
  it.each([
    ['Cook for 30 min, stirring.', [[1800, null, '30 min']]],
    ['Simmer for 30 minutes.', [[1800, null, '30 min']]],
    ['Bake 25-30 minutes, until golden.', [[1800, 1500, '25–30 min']]],
    ['Bake 25–30 minutes.', [[1800, 1500, '25–30 min']]],
    ['Bake for 25 to 30 minutes.', [[1800, 1500, '25–30 min']]],
    ['Cook 2 to 3 minutes per side.', [[180, 120, '2–3 min']]],
    ['Cook 5 or 6 minutes.', [[360, 300, '5–6 min']]],
    ['Roast for 1 hour.', [[3600, null, '1 hr']]],
    ['Braise 1½ hours.', [[5400, null, '1 hr 30 min']]],
    ['Braise 1 1/2 hours.', [[5400, null, '1 hr 30 min']]],
    ['Braise 1.5 hours.', [[5400, null, '1 hr 30 min']]],
    ['Bake 1 hr 15 min.', [[4500, null, '1 hr 15 min']]],
    ['Bake 1 hour and 15 minutes.', [[4500, null, '1 hr 15 min']]],
    ['Bake 1 hour 15 minutes, then rest.', [[4500, null, '1 hr 15 min']]],
    ['Blend for 10 seconds.', [[10, null, '10 sec']]],
    ['Whisk 30 seconds to 1 minute.', [[60, 30, '30 sec–1 min']]],
    ['Toast 5 to 10 seconds.', [[10, 5, '5–10 sec']]],
    ['Let it rest a minute.', [[60, null, '1 min']]],
    ['Cook an hour and a half.', [[5400, null, '1 hr 30 min']]],
    ['Cook 1 and a half hours.', [[5400, null, '1 hr 30 min']]],
    ['Chill for half an hour.', [[1800, null, '30 min']]],
    ['Steep ten minutes.', [[600, null, '10 min']]],
    ['Steep twenty-five minutes.', [[1500, null, '25 min']]],
    ['Cook 2 more minutes.', [[120, null, '2 min']]],
    ['Cook for 2-3 more minutes.', [[180, 120, '2–3 min']]],
    ['Give it a 5-minute rest.', [[300, null, '5 min']]],
    ['Slow cook 6-8 hours.', [[28800, 21600, '6–8 hr']]],
    ['Cook 1 to 1½ hours.', [[5400, 3600, '1 hr–1 hr 30 min']]],
    ['Cook 3 mins.', [[180, null, '3 min']]],
    ['Simmer 45 MINUTES.', [[2700, null, '45 min']]],
    ['Boil 10 min, then drain and rest 5 min.', [[600, null, '10 min'], [300, null, '5 min']]],
    ['Bake at 350°F for 25 minutes.', [[1500, null, '25 min']]],
    ['Pour into a 9x13 pan and bake 40 minutes.', [[2400, null, '40 min']]],
    ['Microwave for 1 minute 30 seconds.', [[90, null, '1 min 30 sec']]],
  ])('%s', (text, expected) => {
    expect(found(text)).toEqual(expected);
  });
});

describe('findDurations: what is not a timer', () => {
  it.each([
    'Preheat the oven to 350 degrees.',
    'Grease a 9x13 pan.',
    'Add 2 cups of flour.',
    'Step 3: fold in the eggs.',
    'Serves 4-6.',
    'Chill overnight.',
    'Cook a few minutes until soft.',
    'Use a 12-inch skillet.',
    'Add 1/2 tsp salt and 2 tbsp oil.',
    'Cut into 2-inch pieces.',
    'Toss in the pan.',
    'Heat to 165°F.',
    'Season with 3 pinches of salt.',
    'Repeat with the remaining 4 tortillas.',
    'Bake until the internal temperature reads 200.',
  ])('%s', (text) => {
    expect(findDurations(text)).toEqual([]);
  });

  it('leaves out anything longer than a day', () => {
    expect(findDurations('Marinate 48 hours.')).toEqual([]);
    expect(findDurations('Marinate 24 hours.')[0].seconds).toBe(MAX_TIMER_SECONDS);
  });

  it('does not join two sentences into one time', () => {
    expect(found('Bake 1 hour. Rest 10 minutes.')).toEqual([[3600, null, '1 hr'], [600, null, '10 min']]);
  });
});

describe('splitDurations', () => {
  it('cuts the text at each duration and loses nothing', () => {
    const text = 'Simmer 20-25 minutes, then rest 5 min.';
    const parts = splitDurations(text);
    expect(parts.map((p) => (typeof p === 'string' ? p : p.text)).join('')).toBe(text);
    expect(parts.filter((p) => typeof p !== 'string').map((p) => p.duration.label)).toEqual(['20–25 min', '5 min']);
  });

  it('is the text alone when there is no time in it', () => {
    expect(splitDurations('Add the eggs.')).toEqual(['Add the eggs.']);
    expect(splitDurations('')).toEqual([]);
  });
});

describe('the small pieces', () => {
  it.each([
    ['1½', 1.5], ['1 1/2', 1.5], ['3/4', 0.75], ['2.5', 2.5], ['twenty', 20], ['an', 1], ['¼', 0.25],
  ])('parseNumber(%s)', (raw, value) => {
    expect(parseNumber(raw)).toBeCloseTo(value);
  });

  it('parseNumber is NaN for words it does not know', () => {
    expect(parseNumber('some')).toBeNaN();
    expect(parseNumber('constructor')).toBeNaN();
  });

  it('formats durations and ranges', () => {
    expect(formatDuration(4500)).toBe('1 hr 15 min');
    expect(formatDuration(90)).toBe('1 min 30 sec');
    expect(formatDuration(0)).toBe('0 sec');
    expect(durationLabel(1800, 1500)).toBe('25–30 min');
    expect(durationLabel(10800, 7200)).toBe('2–3 hr');
    expect(durationLabel(600)).toBe('10 min');
  });

  it('counts down like a kitchen clock', () => {
    expect(countdownText(245)).toBe('4:05');
    expect(countdownText(3729)).toBe('1:02:09');
    expect(countdownText(0)).toBe('0:00');
    expect(countdownText(-3)).toBe('0:00');
    expect(countdownText(59.2)).toBe('1:00');
  });
});
