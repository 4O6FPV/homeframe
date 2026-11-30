import { describe, expect, it } from 'vitest';
import { isRange, rangeOf, rangeServiceData, stepRange } from './setpoints.js';

describe('set points: one number or a heat/cool range', () => {
  it('a range is low and high with no single temperature', () => {
    expect(isRange({ temperature: null, target_temp_low: 66, target_temp_high: 74 })).toBe(true);
    expect(isRange({ temperature: 70, target_temp_low: 66, target_temp_high: 74 })).toBe(false);
    expect(rangeOf({ temperature: 70 })).toBeNull();
  });

  it('the ends stay a step apart and inside the unit\'s limits', () => {
    const a = { min_temp: 60, max_temp: 80 };
    expect(stepRange({ low: 70, high: 71 }, 'low', 1, 1, a)).toEqual({ low: 70, high: 71 });
    expect(stepRange({ low: 60, high: 75 }, 'low', -1, 1, a)).toEqual({ low: 60, high: 75 });
    expect(stepRange({ low: 65, high: 80 }, 'high', 2, 1, a)).toEqual({ low: 65, high: 80 });
    expect(stepRange({ low: 20, high: 24 }, 'high', -1, 0.5, {})).toEqual({ low: 20, high: 23.5 });
  });

  it('the service data names both ends', () => {
    expect(rangeServiceData({ low: 68, high: 74 })).toEqual({ target_temp_low: 68, target_temp_high: 74 });
  });
});
