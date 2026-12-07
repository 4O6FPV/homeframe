// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { choreLine, choresSheet, fedWords, firstPerson, personColour, unlockWords, windowWords } from './window-chores.js';

/** A made-up family: Robin (a kid profile) and Alex (a grown-up with one chore). */
function today({ adult = false, robinPoints = 2 } = {}) {
  return {
    date: '2026-11-04',
    adult_here: adult,
    people: [
      { id: 'person_alex', name: 'Alex', kid: false, photo_url: null, crop: {}, points: 0, due: 1, missed_yesterday: 0,
        chores: [{ id: 'bins', name: 'Bins', points: 1, window: {}, state: 'open', once: false }], routines: [] },
      { id: 'local_robin', name: 'Robin', kid: true, photo_url: null, crop: {}, points: robinPoints, due: 2, missed_yesterday: 0,
        chores: [
          { id: 'dishes', name: 'Dishes', points: 3, window: { start: null, end: '18:00' }, state: 'open', once: false },
          { id: 'homework', name: 'Homework', points: 2, window: { start: null, end: '15:00' }, state: 'late', once: false },
        ],
        routines: [{ id: 'bedtime', name: 'Bedtime', points: 1, window: {}, done: false,
          steps: [{ text: 'Teeth', done: true }, { text: 'Story', done: false }] }] },
    ],
    rewards: [
      { id: 'film', name: 'Pick the film', cost: 3, people: [] },
      { id: 'park', name: 'Park trip', cost: 50, people: [] },
      { id: 'alexs', name: 'Lie-in', cost: 1, people: ['person_alex'] },
    ],
  };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

async function mount(io, opts = {}) {
  const say = vi.fn();
  const built = choresSheet(io, { say, ...opts });
  document.body.replaceChildren(...built.sections);
  built.start();
  await flush();
  return { built, say, root: document.body };
}

const items = (root) => [...root.querySelectorAll('.hd-chores__body .hd-chores__item')];
const chipNamed = (root, text) => [...root.querySelectorAll('.hd-win__chip')].find((c) => c.textContent.includes(text));

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
});

describe('the words', () => {
  it('says the window and the points', () => {
    expect(windowWords({ end: '18:00' })).toMatch(/^by 6:00/);
    expect(windowWords({ start: '15:00' })).toMatch(/^after 3:00/);
    expect(windowWords({})).toBe('');
    expect(choreLine({ state: 'late', once: false, window: { end: '15:00' }, points: 2 })).toBe('Late · +2');
    expect(choreLine({ state: 'late', once: true, window: {}, points: 0 })).toBe('Still to do');
    expect(choreLine({ state: 'open', window: {}, points: 1 })).toBe('+1');
  });

  it('opens on the kid with the most still to do', () => {
    expect(firstPerson(today().people)).toBe('local_robin');
    expect(firstPerson([])).toBeNull();
  });
});

describe('the chore chart', () => {
  it('shows a face per person and the chosen one’s day', async () => {
    const io = { today: vi.fn(async () => today()) };
    const { root, built } = await mount(io);
    const faces = [...root.querySelectorAll('.hd-chores__person')];
    expect(faces.map((f) => f.querySelector('b').textContent)).toEqual(['Alex', 'Robin']);
    expect(faces[1].classList.contains('is-chosen')).toBe(true);
    expect(root.querySelector('.hd-chores__points').textContent).toBe('2');
    const rows = items(root);
    expect(rows.map((r) => r.querySelector('.hd-win__row-name').textContent)).toEqual(['Dishes', 'Homework', 'Teeth', 'Story']);
    expect(rows[1].classList.contains('is-late')).toBe(true);
    expect(rows[2].classList.contains('is-done')).toBe(true);
    // Tapping a face is choosing whose chart: no server call.
    faces[0].click();
    expect(items(root).map((r) => r.textContent)).toEqual([expect.stringContaining('Bins')]);
    expect(io.today).toHaveBeenCalledTimes(1);
    built.destroy();
  });

  it('rings a face in the person’s colour from People, and only a real colour', async () => {
    const data = today();
    data.people[0].colour = '#e4572e';
    data.people[1].colour = 'red; background: url(x)';
    const { root, built } = await mount({ today: vi.fn(async () => data) });
    const circles = [...root.querySelectorAll('.hd-chores__person .hd-win__facecircle')];
    expect(circles[0].style.getPropertyValue('--hd-person-colour')).toBe('#e4572e');
    expect(circles[1].style.getPropertyValue('--hd-person-colour')).toBe('');
    expect(personColour({})).toBeNull();
    built.destroy();
  });

  it('a double tap ticks once; it does not take the tick back off (RESP-6)', async () => {
    const io = { today: vi.fn(async () => today()), done: vi.fn(async () => {
      const next = today();
      next.people[1].chores[0].state = 'done';
      return next;
    }) };
    const { root } = await mount(io);
    items(root)[0].click();
    await flush();
    // The second tap lands on the redrawn row, which now says done.
    items(root)[0].click();
    await flush();
    expect(io.done.mock.calls).toEqual([['dishes', true]]);
    expect(items(root)[0].classList.contains('is-done')).toBe(true);
  });

  it('ticks a chore at once, then shows what the server says', async () => {
    let answer;
    const io = { today: vi.fn(async () => today()), done: vi.fn(() => new Promise((resolve) => { answer = resolve; })) };
    const { root } = await mount(io);
    const dishes = items(root)[0];
    dishes.click();
    expect(io.done).toHaveBeenCalledWith('dishes', true);
    expect(dishes.classList.contains('is-done')).toBe(true);
    expect(dishes.classList.contains('is-pending')).toBe(true);
    const next = today({ robinPoints: 5 });
    next.people[1].chores[0].state = 'done';
    next.people[1].due = 1;
    answer(next);
    await flush();
    expect(root.querySelector('.hd-chores__points').textContent).toBe('5');
    expect(items(root)[0].classList.contains('is-done')).toBe(true);
    expect(items(root)[0].getAttribute('aria-pressed')).toBe('true');
  });

  it('puts a refused tick back and says why', async () => {
    const io = {
      today: vi.fn(async () => today()),
      done: vi.fn(async () => { throw Object.assign(new Error("That chore is not on today's list"), { status: 404 }); }),
    };
    const { root, say } = await mount(io);
    items(root)[0].click();
    await flush();
    expect(items(root)[0].classList.contains('is-done')).toBe(false);
    expect(say).toHaveBeenCalledWith("That chore is not on today's list");
  });

  it('ticks a routine step by its place in the list', async () => {
    const io = { today: vi.fn(async () => today()), step: vi.fn(async () => today()) };
    const { root } = await mount(io);
    items(root)[3].click();
    expect(io.step).toHaveBeenCalledWith('bedtime', 1, true);
    items(root)[2].click();
    expect(io.step).toHaveBeenCalledWith('bedtime', 0, false);
  });

  it('cheers, calmly, when everything is done', async () => {
    const view = today();
    view.people[1].chores.forEach((c) => { c.state = 'done'; });
    view.people[1].due = 0;
    const { root } = await mount({ today: async () => view });
    expect(root.querySelector('.hd-chores__cheer').textContent).toBe('Everything done today');
  });

  it('says when nothing is set up', async () => {
    const { root } = await mount({ today: async () => ({ date: '2026-11-04', people: [], rewards: [] }) });
    expect(root.querySelector('.hd-chores__empty').textContent).toMatch(/No chores yet/);
  });
});

describe('spending points', () => {
  it('offers only their rewards, and says how far off the dear ones are', async () => {
    const io = { today: vi.fn(async () => today()), redeem: vi.fn() };
    const { root, say } = await mount(io);
    expect(chipNamed(root, 'Lie-in')).toBeUndefined();
    const park = chipNamed(root, 'Park trip');
    expect(park.classList.contains('is-short')).toBe(true);
    park.click();
    expect(say).toHaveBeenCalledWith('48 points to go');
    expect(io.redeem).not.toHaveBeenCalled();
  });

  it('asks a wall for a grown-up’s PIN, keeps the pad on a wrong one, and spends on the right one', async () => {
    const wrong = Object.assign(new Error("That PIN is not a grown-up's"), { status: 403, code: 'pin_wrong' });
    const spent = today({ robinPoints: 0 });
    const io = {
      today: vi.fn(async () => today({ robinPoints: 3 })),
      redeem: vi.fn().mockRejectedValueOnce(wrong).mockResolvedValueOnce(spent),
    };
    const { root, say } = await mount(io);
    chipNamed(root, 'Pick the film').click();
    expect(root.querySelector('.hd-chores__pin')).not.toBeNull();
    // Too short is refused here, before the server is asked.
    chipNamed(root, '1').click();
    chipNamed(root, 'Spend').click();
    expect(say).toHaveBeenCalledWith('A PIN is at least four digits');
    for (const d of ['2', '3', '9']) chipNamed(root, d).click();
    root.querySelector('[aria-label="Delete"]').click();
    chipNamed(root, '4').click();
    expect(root.querySelector('.hd-chores__pin-dots').textContent).toBe('••••');
    chipNamed(root, 'Spend').click();
    expect(io.redeem).toHaveBeenLastCalledWith('film', 'local_robin', '1234');
    await flush();
    expect(say).toHaveBeenCalledWith("That PIN is not a grown-up's");
    expect(root.querySelector('.hd-chores__pin-dots').textContent.trim()).toBe('');
    for (const d of ['1', '2', '3', '4']) chipNamed(root, d).click();
    chipNamed(root, 'Spend').click();
    await flush();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    expect(root.querySelector('.hd-chores__points').textContent).toBe('0');
    expect(say).toHaveBeenLastCalledWith('Pick the film for Robin');
  });

  it('on a grown-up’s phone, a second tap is the approval', async () => {
    const io = { today: vi.fn(async () => today({ adult: true, robinPoints: 3 })), redeem: vi.fn(async () => today({ adult: true, robinPoints: 0 })) };
    const { root, say } = await mount(io);
    const film = chipNamed(root, 'Pick the film');
    film.click();
    expect(film.textContent).toBe('Tap again to spend 3');
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    film.click();
    expect(io.redeem).toHaveBeenCalledWith('film', 'local_robin');
    await flush();
    expect(say).toHaveBeenCalledWith('Pick the film for Robin');
  });
});

describe('right-to-left names', () => {
  it('isolates a person’s, a chore’s and a reward’s name from the words around them', async () => {
    const view = today();
    view.people[1].name = 'سارة';
    view.people[1].chores[0].name = 'غسل الصحون';
    view.rewards[0].name = 'اختيار الفيلم';
    const { root } = await mount({ today: vi.fn(async () => view) });
    const who = root.querySelectorAll('.hd-chores__person b')[1];
    expect(who.textContent).toBe('سارة');
    expect(who.getAttribute('dir')).toBe('auto');
    expect(items(root)[0].querySelector('.hd-win__row-name').getAttribute('dir')).toBe('auto');
    // "{reward} · 3": the name isolated inside the chip's line, which keeps the window's direction.
    const film = chipNamed(root, 'اختيار الفيلم').querySelector('span');
    expect(film.textContent).toBe('\u2068اختيار الفيلم\u2069 · 3');
    expect(film.hasAttribute('dir')).toBe(false);
  });
});

/** #145: Sam is away, Robin is at home; a dishwasher chore, an unlock and a dog. */
function house() {
  const data = today();
  const robin = data.people[1];
  robin.chores.push({ id: 'dishwasher', name: 'Empty the dishwasher', points: 2, window: { start: null, end: '18:00' }, state: 'open', once: false, sensor: true, due_at: '2026-11-04T18:00:00' });
  robin.grabs = [{ id: 'plants', name: 'Water the plants', points: 4, state: 'open', window: {}, from: 'person_sam', from_name: 'Sam' }];
  robin.unlocks = [{ id: 'screen-time', name: 'Screen time', state: 'locked', off_at: '20:00' }];
  data.pets = [{ id: 'biscuit', name: 'Biscuit', species: 'dog', fed: [] }];
  return data;
}

describe('chores the house knows about (#145)', () => {
  it('says what a sensor chore, an unlock and a feeding are', () => {
    expect(choreLine({ state: 'open', window: { start: null, end: null }, sensor: true, due_at: '2026-11-05T08:00:00', points: 2 }))
      .toMatch(/^by 8:00.* tomorrow · \+2$/);
    expect(choreLine({ state: 'open', window: {}, offered: true, points: 1 })).toBe('Up for grabs · +1');
    expect(unlockWords({ name: 'Screen time', state: 'locked', off_at: null })).toBe('Finish everything today to unlock Screen time');
    expect(unlockWords({ name: 'Screen time', state: 'unlocked', off_at: '20:00' })).toMatch(/^Screen time is unlocked until 8:00/);
    expect(unlockWords({ name: 'Screen time', state: 'unlocked', off_at: null })).toBe('Screen time is unlocked');
    expect(unlockWords({ name: 'Screen time', state: 'ended', off_at: '20:00' })).toBe('Screen time is over for today');
    expect(fedWords({ fed: [] })).toBe('Not fed yet today');
    expect(fedWords({ fed: [{ at: '2026-11-04T07:12:00', by: 'person_sam', by_name: 'Sam' }] })).toMatch(/^Fed at 7:12.* by Sam$/);
    expect(fedWords({ fed: [{ at: '2026-11-04T07:12:00', by: null, by_name: null }] })).toMatch(/^Fed at 7:12/);
  });

  it('offers an away person’s chore, and a tap claims it for the chosen face', async () => {
    const io = { today: vi.fn(async () => house()), claim: vi.fn(async () => {
      const next = house();
      next.people[1].grabs = [];
      next.people[1].chores.push({ id: 'plants', name: 'Water the plants', points: 4, window: {}, state: 'done', once: false, for: 'person_sam', for_name: 'Sam' });
      return next;
    }) };
    const { root, say } = await mount(io);
    expect(root.querySelector('.hd-chores__unlock').textContent).toBe('Finish everything today to unlock Screen time');
    const grab = root.querySelector('.hd-chores__item--grab');
    expect(grab.textContent).toContain('Water the plants');
    expect(grab.textContent).toContain('Sam is away · +4');
    grab.click();
    await flush();
    expect(io.claim).toHaveBeenCalledWith('plants', 'local_robin');
    expect(say).toHaveBeenCalledWith('Water the plants done by Robin');
    expect(root.querySelector('.hd-chores__item--grab')).toBeNull();
    const claimed = items(root).find((r) => r.textContent.includes('Water the plants'));
    expect(claimed.textContent).toContain('Done for Sam');
  });

  it('feeds a pet once: a second feeding inside two hours is asked for twice', async () => {
    let now = new Date('2026-11-04T07:12:00').getTime();
    const clock = vi.spyOn(Date, 'now').mockImplementation(() => now);
    const fedOnce = () => {
      const next = house();
      next.pets[0].fed = [{ at: '2026-11-04T07:12:00', by: 'local_robin', by_name: 'Robin' }];
      return next;
    };
    const io = { today: vi.fn(async () => house()), fed: vi.fn(async () => fedOnce()) };
    const { root, built } = await mount(io);
    const pet = () => root.querySelector('.hd-chores__pet');
    expect(pet().textContent).toContain('Not fed yet today');
    pet().click();
    await flush();
    expect(io.fed).toHaveBeenCalledWith('biscuit', 'local_robin', false);
    expect(pet().textContent).toMatch(/Fed at 7:12.* by Robin/);
    expect(pet().classList.contains('is-done')).toBe(true);

    // Twenty minutes on, somebody else goes to feed the dog.
    now += 20 * 60_000;
    pet().click();
    await flush();
    expect(io.fed).toHaveBeenCalledTimes(1);
    expect(pet().textContent).toContain('Tap again to feed anyway');
    now += 2000;
    pet().click();
    await flush();
    expect(io.fed).toHaveBeenLastCalledWith('biscuit', 'local_robin', true);
    built.destroy();
    clock.mockRestore();
  });
});
