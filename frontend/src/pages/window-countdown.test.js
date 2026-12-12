import { describe, expect, it } from 'vitest';

import { countdownLines, trashLine } from './window-day.js';

// The household's countdowns (backend standalone/countdowns.py) as the glance says them.
const strip = (text) => text.replace(/[⁦-⁩]/g, '');

describe('countdown lines', () => {
  it('says today, tomorrow and in N days, soonest first, up to the room there is', () => {
    const items = [
      { title: "Mia's birthday", emoji: '🎂', days: 0 },
      { title: 'Lisbon', days: 1 },
      { title: 'Exams', days: 12 },
    ];
    expect(countdownLines(items, 3).map(strip)).toEqual([
      "Today: 🎂 Mia's birthday", 'Tomorrow: Lisbon', 'Exams in 12 days',
    ]);
    expect(countdownLines(items).length).toBe(1);
  });

  it('says nothing for nothing, and skips what cannot be said', () => {
    expect(countdownLines(null)).toEqual([]);
    expect(countdownLines({})).toEqual([]);
    expect(countdownLines([{ title: '', days: 2 }, { title: 'x', days: -1 }, { title: 'Ok', days: 'soon' }])).toEqual([]);
  });
});

// Trash day (backend standalone/trash.py, #157) as the glance says it.
describe('the trash day line', () => {
  it('says the evening before and the day, with recycling when it goes too', () => {
    expect(trashLine({ when: 'tomorrow', recycling: false })).toBe('Trash goes out tomorrow');
    expect(trashLine({ when: 'tomorrow', recycling: true })).toBe('Trash and recycling go out tomorrow');
    expect(trashLine({ when: 'today', recycling: false })).toBe('Trash day today');
    expect(trashLine({ when: 'today', recycling: true })).toBe('Trash and recycling day today');
  });

  it('says when a holiday moved it a day', () => {
    expect(trashLine({ when: 'tomorrow', recycling: false, moved: true })).toBe('Trash goes out tomorrow, moved for a holiday');
  });

  it('says nothing when nothing is due', () => {
    expect(trashLine(null)).toBe('');
    expect(trashLine({})).toBe('');
    expect(trashLine({ when: 'friday' })).toBe('');
  });
});
