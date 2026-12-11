import { describe, expect, it } from 'vitest';

import { EARLY_MINUTES, petMeal } from './pets.js';

// A pet's meals (#157): whether it is fed for the meal it is on now.
const at = (h, m = 0) => new Date(2026, 11, 14, h, m);
const fedAt = (h, m = 0, by_name = null) => ({ at: at(h, m).toISOString(), by: by_name ? 'person_x' : null, by_name });

describe('a pet with no meal times', () => {
  it('is fed for the day by one feeding', () => {
    expect(petMeal({ fed: [] }, at(9))).toEqual({ fed: false, last: null, next: null, waiting: false });
    const morning = fedAt(7, 12, 'Sam');
    expect(petMeal({ fed: [morning] }, at(22))).toEqual({ fed: true, last: morning, next: null, waiting: false });
    expect(petMeal({ fed: [morning], meals: [] }, at(22)).fed).toBe(true);
  });

  it('reads nothing as not fed', () => {
    expect(petMeal(null).fed).toBe(false);
    expect(petMeal({}).fed).toBe(false);
  });
});

describe('a pet with meal times', () => {
  const meals = ['07:00', '18:00'];

  it('waits for the first meal, then is due until it is fed', () => {
    expect(petMeal({ fed: [], meals }, at(5))).toEqual({ fed: false, last: null, next: '07:00', waiting: true });
    // Inside the early hour it is not due yet, and a feeding would count.
    expect(petMeal({ fed: [], meals }, at(6, 30))).toMatchObject({ fed: false, waiting: true, next: '07:00' });
    expect(petMeal({ fed: [], meals }, at(7))).toMatchObject({ fed: false, waiting: false, next: '18:00' });
    const breakfast = fedAt(7, 12, 'Sam');
    expect(petMeal({ fed: [breakfast], meals }, at(9))).toMatchObject({ fed: true, last: breakfast, next: '18:00' });
  });

  it('starts again at the next meal', () => {
    const breakfast = fedAt(7, 12);
    expect(petMeal({ fed: [breakfast], meals }, at(16, 59)).fed).toBe(true);
    // An hour before dinner the mark is dinner's: not fed, and not due until 6.
    expect(petMeal({ fed: [breakfast], meals }, at(17))).toMatchObject({ fed: false, last: null, waiting: true, next: '18:00' });
    expect(petMeal({ fed: [breakfast], meals }, at(18, 5))).toMatchObject({ fed: false, waiting: false, next: null });
    const dinner = fedAt(18, 10, 'Robin');
    expect(petMeal({ fed: [breakfast, dinner], meals }, at(23))).toMatchObject({ fed: true, last: dinner, next: null });
  });

  it('counts a feeding up to an hour early for the meal it comes before', () => {
    expect(EARLY_MINUTES).toBe(60);
    const early = fedAt(6, 20);
    expect(petMeal({ fed: [early], meals }, at(8)).fed).toBe(true);
    // Earlier than that is not breakfast.
    expect(petMeal({ fed: [fedAt(5, 30)], meals }, at(8)).fed).toBe(false);
  });

  it('takes meal times in any order and skips what is not a time', () => {
    expect(petMeal({ fed: [], meals: ['18:00', 'soon', '07:00'] }, at(8)).next).toBe('18:00');
    // A meal just after midnight has no early hour before the day began.
    expect(petMeal({ fed: [fedAt(0, 5)], meals: ['00:30'] }, at(1)).fed).toBe(true);
  });
});
