// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  choreLine, choresSheet, fedWords, firstPerson, goalsReached, goalWords, grabWords, nextStep, personColour, stepPicture, streakNote, streakWords, tradeWorth, turnWords, unlockWords, windowWords,
} from './window-chores.js';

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

  it('says a chore for anyone is for anyone, with when it is due (#157)', () => {
    expect(grabWords({ open: true, state: 'open', window: {}, points: 2 }).filter(Boolean).join(' · ')).toBe('For anyone · +2');
    expect(grabWords({ open: true, state: 'late', window: { end: '17:00' }, points: 0 }).filter(Boolean).join(' · ')).toBe('For anyone · Late');
    expect(grabWords({ open: true, state: 'open', window: { start: null, end: '17:00' }, points: 1 }).filter(Boolean).join(' · ')).toMatch(/^For anyone · by 5:00.* · \+1$/);
    expect(grabWords({ state: 'open', window: {}, from_name: 'Sam', points: 4 }).filter(Boolean).join(' · ')).toBe('Sam is away · +4');
  });

  it('a tap on a chore for anyone claims it for the chosen face (#157)', async () => {
    const withOpen = () => {
      const data = house();
      data.people[1].grabs = [{ id: 'trash', name: 'Take out the trash', points: 2, state: 'open', window: {}, from: null, from_name: null, open: true }];
      return data;
    };
    const io = { today: vi.fn(async () => withOpen()), claim: vi.fn(async () => house()) };
    const { root } = await mount(io);
    const grab = root.querySelector('.hd-chores__item--grab');
    expect(grab.textContent).toContain('Take out the trash');
    expect(grab.textContent).toContain('For anyone · +2');
    grab.click();
    await flush();
    expect(io.claim).toHaveBeenCalledWith('trash', 'local_robin');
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

describe('goals (#136)', () => {
  /** Robin saving for the film (3 points), with `have` of them so far. */
  function saving(have, more = {}) {
    const data = today({ robinPoints: have, ...more });
    data.pick_goals = true;
    data.people[1].goal = { reward: 'film', name: 'Pick the film', cost: 3, have: Math.min(have, 3), to_go: Math.max(0, 3 - have), reached: have >= 3 };
    return data;
  }

  it('says how far there is to go, and when it is reached', () => {
    expect(goalWords({ to_go: 3, reached: false })).toBe('3 more to go');
    expect(goalWords({ to_go: 1, reached: false })).toBe('1 more to go');
    expect(goalWords({ to_go: 0, reached: true })).toMatch(/^Goal reached/);
  });

  it('a chart with no goals set up has no goal on it at all', async () => {
    const { root } = await mount({ today: vi.fn(async () => today()) });
    expect(root.querySelector('.hd-chores__goal')).toBeNull();
    expect(chipNamed(root, 'Choose a goal')).toBeUndefined();
    expect(root.querySelector('[role="progressbar"]')).toBeNull();
  });

  it('draws a bar and the words beside the balance', async () => {
    const { root } = await mount({ today: vi.fn(async () => saving(2)) });
    const goal = root.querySelector('.hd-chores__goal');
    expect(goal.textContent).toContain('Goal: Pick the film');
    expect(goal.textContent).toContain('2 of 3');
    expect(goal.textContent).toContain('1 more to go');
    const bar = goal.querySelector('[role="progressbar"]');
    expect([bar.getAttribute('aria-valuenow'), bar.getAttribute('aria-valuemax')]).toEqual(['2', '3']);
    expect(bar.firstChild.style.getPropertyValue('--hd-chores-progress')).toBe('67%');
    expect(goal.classList.contains('is-reached')).toBe(false);
    // It sits above the day's rows, under the points.
    expect(goal.previousElementSibling.classList.contains('hd-chores__total')).toBe(true);
  });

  it('says so once, calmly, when a tick reaches the goal, and marks the reward to approve', async () => {
    const io = { today: vi.fn(async () => saving(0)), done: vi.fn(async () => saving(3)) };
    const { root, say } = await mount(io);
    items(root)[0].click();
    await flush();
    expect(say).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenCalledWith('Robin reached a goal: Pick the film');
    const goal = root.querySelector('.hd-chores__goal');
    expect(goal.classList.contains('is-reached')).toBe(true);
    expect(goal.textContent).toMatch(/Goal reached/);
    expect(chipNamed(root, 'Pick the film · 3').classList.contains('is-goal')).toBe(true);
    // Reached before and reached still is not news.
    expect(goalsReached(saving(3), saving(3))).toEqual([]);
    expect(goalsReached(null, saving(3))).toEqual([]);
  });

  it('offers a goal to pick where the house uses goals, from their own rewards', async () => {
    const data = today();
    data.pick_goals = true;
    const io = { today: vi.fn(async () => data), goal: vi.fn(async () => saving(2)) };
    const { root } = await mount(io);
    chipNamed(root, 'Choose a goal').click();
    const offered = [...root.querySelectorAll('.hd-chores__reward')].map((c) => c.textContent);
    expect(offered).toEqual(['Pick the film · 3', 'Park trip · 50']);
    expect(chipNamed(root, 'No goal')).toBeUndefined();
    chipNamed(root, 'Pick the film').click();
    await flush();
    expect(io.goal).toHaveBeenCalledWith('local_robin', 'film');
    expect(root.querySelector('.hd-chores__goal')).not.toBeNull();
    expect(items(root).length).toBeGreaterThan(0);
  });

  it('changes the goal or drops it, and Cancel leaves it', async () => {
    const io = { today: vi.fn(async () => saving(2)), goal: vi.fn(async () => today()) };
    const { root } = await mount(io);
    chipNamed(root, 'Change goal').click();
    chipNamed(root, 'Cancel').click();
    expect(io.goal).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-chores__goal')).not.toBeNull();
    chipNamed(root, 'Change goal').click();
    chipNamed(root, 'No goal').click();
    await flush();
    expect(io.goal).toHaveBeenCalledWith('local_robin', null);
    expect(root.querySelector('.hd-chores__goal')).toBeNull();
  });

  it('says why when the goal did not save, and keeps the chart', async () => {
    const io = { today: vi.fn(async () => saving(2)), goal: vi.fn(async () => { throw Object.assign(new Error('That reward is not offered any more'), { status: 404 }); }) };
    const { root, say } = await mount(io);
    chipNamed(root, 'Change goal').click();
    chipNamed(root, 'Park trip').click();
    await flush();
    expect(say).toHaveBeenCalledWith('That reward is not offered any more');
    expect(root.querySelector('.hd-chores__goal').textContent).toContain('Pick the film');
  });
});

describe('streaks (#136)', () => {
  it('says the days in a row, the next bonus and a day off', () => {
    expect(streakWords({ days: 5 })).toBe('5 days in a row');
    expect(streakNote({ days: 5, next: { days: 7, points: 3 } })).toBe('Bonus at 7 days in a row: +3');
    expect(streakNote({ days: 5, day_off: true, next: { days: 7, points: 3 } })).toBe('Today is a day off. The streak is safe.');
    expect(streakNote({ days: 5 })).toBe('');
    expect(streakNote(undefined)).toBe('');
  });

  it('shows a streak small beside the child, and nothing where there is none', async () => {
    const data = today();
    data.people[1].streak = { days: 4, best: 6, next: { days: 7, points: 3 } };
    const { root } = await mount({ today: vi.fn(async () => data) });
    const [alex, robin] = [...root.querySelectorAll('.hd-chores__person')];
    expect(robin.querySelector('.hd-chores__streak').textContent).toBe('4 days in a row');
    expect(alex.querySelector('.hd-chores__streak')).toBeNull();
    expect(root.querySelector('.hd-chores__streak-note').textContent).toBe('Bonus at 7 days in a row: +3');
    alex.click();
    expect(root.querySelector('.hd-chores__streak-note')).toBeNull();
  });

  it('never says a streak was lost: one that ended is just not drawn', async () => {
    const before = today();
    before.people[1].streak = { days: 9, best: 9 };
    const io = { today: vi.fn(async () => before), done: vi.fn(async () => today()) };
    const { root, say } = await mount(io);
    items(root)[0].click();
    await flush();
    expect(root.querySelector('.hd-chores__streak')).toBeNull();
    expect(say).not.toHaveBeenCalled();
    expect(root.textContent).not.toMatch(/lost|broke|reset/i);
  });
});

describe('whose turn (#136)', () => {
  it('says who is next, a swap and who is away, and nothing for a chore that does not go round', () => {
    expect(turnWords(undefined)).toEqual([]);
    expect(turnWords({})).toEqual([]);
    expect(turnWords({ next_name: 'Sam' })).toEqual(['Sam is next']);
    expect(turnWords({ next_name: 'Alex', swapped: true, away_name: 'Sam' })).toEqual(['Sam is away', 'Swapped for this turn', 'Alex is next']);
    expect(choreLine({ state: 'open', window: { end: '18:00' }, points: 2, turn: { next_name: 'Sam' } })).toMatch(/^by 6:00.* · Sam is next · \+2$/);
    expect(choreLine({ state: 'open', window: {}, points: 1, rotation: true })).toBe('+1');
  });

  it('shows it on the row of whoever has the turn', async () => {
    const data = today();
    data.people[1].chores[0].turn = { next_name: 'Alex' };
    const { root } = await mount({ today: vi.fn(async () => data) });
    expect(items(root)[0].querySelector('.hd-win__row-level').textContent).toContain('Alex is next');
    expect(items(root)[1].querySelector('.hd-win__row-level').textContent).not.toContain('is next');
  });
});

describe('swapping a turn (#136)', () => {
  /** Robin has the dishes this turn; they go round Robin and Sam. */
  const turning = ({ adult = false } = {}) => {
    const data = today({ adult });
    data.people[1].chores[0].turn = { next_name: 'Sam' };
    data.people[1].chores[0].swap_with = [{ id: 'person_sam', name: 'Sam' }];
    return data;
  };
  const names = (root) => items(root).map((node) => node.querySelector('.hd-win__row-name').textContent);
  const swappedView = () => {
    const data = today();
    data.people[1].chores = data.people[1].chores.slice(1);
    return data;
  };

  it('offers it only for a chore that goes round and is not done', async () => {
    const data = turning();
    data.people[1].chores[1].swap_with = [{ id: 'person_sam', name: 'Sam' }];
    data.people[1].chores[1].state = 'done';
    const { root } = await mount({ today: vi.fn(async () => data) });
    const offered = [...root.querySelectorAll('.hd-win__chip')].filter((c) => c.textContent.startsWith('Swap turn'));
    expect(offered.map((c) => c.textContent)).toEqual(['Swap turn: Dishes']);
  });

  it('picks who takes it, then a grown-up’s PIN on a wall; a wrong PIN keeps the pad', async () => {
    const wrong = Object.assign(new Error("That PIN is not a grown-up's"), { status: 403, code: 'pin_wrong' });
    const io = {
      today: vi.fn(async () => turning()),
      swap: vi.fn().mockRejectedValueOnce(wrong).mockResolvedValueOnce(swappedView()),
    };
    const { root, say } = await mount(io);
    chipNamed(root, 'Swap turn').click();
    expect(root.querySelector('.hd-chores__body .hd-win__label').textContent).toContain('Who takes');
    chipNamed(root, 'Sam').click();
    expect(io.swap).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-chores__pin .hd-win__label').textContent).toContain("this time: a grown-up's PIN");
    for (const d of ['1', '2', '3', '4']) chipNamed(root, d).click();
    chipNamed(root, 'Swap').click();
    expect(io.swap).toHaveBeenLastCalledWith('dishes', 'person_sam', '1234');
    await flush();
    expect(say).toHaveBeenLastCalledWith("That PIN is not a grown-up's");
    expect(root.querySelector('.hd-chores__pin')).not.toBeNull();
    for (const d of ['4', '8', '2', '6']) chipNamed(root, d).click();
    chipNamed(root, 'Swap').click();
    await flush();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    expect(say).toHaveBeenLastCalledWith('Sam takes Dishes this time. Robin takes Sam’s next turn.');
    expect(names(root)).not.toContain('Dishes');
  });

  it('on a grown-up’s phone, picking is the approval, and Cancel leaves it', async () => {
    const io = { today: vi.fn(async () => turning({ adult: true })), swap: vi.fn(async () => swappedView()) };
    const { root } = await mount(io);
    chipNamed(root, 'Swap turn').click();
    chipNamed(root, 'Cancel').click();
    expect(names(root)).toContain('Dishes');
    chipNamed(root, 'Swap turn').click();
    chipNamed(root, 'Sam').click();
    expect(io.swap).toHaveBeenCalledWith('dishes', 'person_sam');
    await flush();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    expect(names(root)).not.toContain('Dishes');
  });
});

describe('allowance wallets (#136)', () => {
  it('asks for no money in a house without wallets', async () => {
    const io = { today: vi.fn(async () => today()), wallets: vi.fn() };
    const { root } = await mount(io);
    expect(io.wallets).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-chores__wallet')).toBeNull();
  });

  it('says what a wallet holds, only for the people this screen was told about', async () => {
    const data = { ...today(), wallets: true };
    const io = { today: vi.fn(async () => data), wallets: vi.fn(async () => ({ currency: 'USD', wallets: { local_robin: { balance: 450, point_value: 10 } } })) };
    const { root } = await mount(io);
    await flush();
    expect(io.wallets).toHaveBeenCalledTimes(1);
    expect(root.querySelector('.hd-chores__wallet').textContent).toBe('In the wallet: $4.50');
    root.querySelectorAll('.hd-chores__person')[0].click();
    expect(root.querySelector('.hd-chores__wallet')).toBeNull();
  });

  it('shows nothing where the server gave no amounts (a wall), and the chart is whole when it fails', async () => {
    const data = { ...today(), wallets: true };
    const wall = await mount({ today: vi.fn(async () => data), wallets: vi.fn(async () => ({ currency: 'USD', wallets: {} })) });
    await flush();
    expect(wall.root.querySelector('.hd-chores__wallet')).toBeNull();
    const broken = await mount({ today: vi.fn(async () => data), wallets: vi.fn(async () => { throw new Error('offline'); }) });
    await flush();
    expect(broken.root.querySelector('.hd-chores__wallet')).toBeNull();
    expect(items(broken.root).length).toBeGreaterThan(0);
    expect(broken.say).not.toHaveBeenCalled();
  });
});

describe('trading points for money (#136)', () => {
  /** Robin's points are worth 10 cents each; the house counts in dollars. */
  function priced({ adult = false, robinPoints = 12 } = {}) {
    const view = { ...today({ adult, robinPoints }), wallets: true, currency: 'USD' };
    view.people[1].point_value = 10;
    return view;
  }
  const wallets = async () => ({ currency: 'USD', wallets: {} });

  it('says what points are worth', () => {
    expect(tradeWorth({ point_value: 10 }, 12, 'USD')).toBe('$1.20');
    expect(tradeWorth({ point_value: 0 }, 12, 'USD')).toBe('');
  });

  it('offers it only to someone whose points have a worth, and who has some', async () => {
    const { root } = await mount({ today: vi.fn(async () => priced()), wallets });
    expect(chipNamed(root, 'Trade points for money')).toBeTruthy();
    root.querySelectorAll('.hd-chores__person')[0].click();
    expect(chipNamed(root, 'Trade points for money')).toBeUndefined();
    const none = await mount({ today: vi.fn(async () => priced({ robinPoints: 0 })), wallets });
    expect(chipNamed(none.root, 'Trade points for money')).toBeUndefined();
  });

  it('asks how many, then a grown-up’s PIN on a wall; a wrong PIN keeps the pad', async () => {
    const wrong = Object.assign(new Error("That PIN is not a grown-up's"), { status: 403, code: 'pin_wrong' });
    const after = { ...priced({ robinPoints: 7 }), traded: { amount: 50 } };
    const io = {
      // The chart is read again after a trade: by then it says what the server did.
      today: vi.fn().mockResolvedValueOnce(priced()).mockResolvedValue(priced({ robinPoints: 7 })),
      wallets: vi.fn(wallets),
      trade: vi.fn().mockRejectedValueOnce(wrong).mockResolvedValueOnce(after),
    };
    const { root, say } = await mount(io);
    chipNamed(root, 'Trade points for money').click();
    expect(root.querySelector('.hd-chores__trade-worth').textContent).toBe('How many points?');
    chipNamed(root, 'Next').click();
    expect(say).toHaveBeenLastCalledWith('How many points?');
    // More than they have is said here; the server would refuse it too.
    for (const d of ['2', '0']) chipNamed(root, d).click();
    chipNamed(root, 'Next').click();
    expect(say).toHaveBeenLastCalledWith('Robin has only 12 points');
    root.querySelector('[aria-label="Delete"]').click();
    root.querySelector('[aria-label="Delete"]').click();
    chipNamed(root, '5').click();
    expect(root.querySelector('.hd-chores__trade-worth').textContent).toBe('5 points = $0.50');
    chipNamed(root, 'Next').click();
    expect(io.trade).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-chores__pin .hd-win__label').textContent).toContain("Trade 5 points for $0.50 for Robin: a grown-up's PIN");
    for (const d of ['1', '2', '3', '4']) chipNamed(root, d).click();
    chipNamed(root, 'Trade').click();
    expect(io.trade).toHaveBeenLastCalledWith('local_robin', 5, '1234');
    await flush();
    expect(say).toHaveBeenLastCalledWith("That PIN is not a grown-up's");
    expect(root.querySelector('.hd-chores__pin-dots').textContent.trim()).toBe('');
    for (const d of ['4', '8', '2', '6']) chipNamed(root, d).click();
    chipNamed(root, 'Trade').click();
    await flush();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    expect(root.querySelector('.hd-chores__points').textContent).toBe('7');
    expect(say).toHaveBeenCalledWith('Robin traded 5 points for $0.50');
    await flush();
    expect(io.wallets).toHaveBeenCalledTimes(2);
  });

  it('on a grown-up’s phone, choosing how many is the approval, and Cancel leaves it', async () => {
    const io = { today: vi.fn(async () => priced({ adult: true })), wallets, trade: vi.fn(async () => {
      const answer = priced({ robinPoints: 3 });
      delete answer.adult_here;
      return answer;
    }) };
    const { root, say } = await mount(io);
    chipNamed(root, 'Trade points for money').click();
    chipNamed(root, 'Cancel').click();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    chipNamed(root, 'Trade points for money').click();
    chipNamed(root, 'All 12').click();
    expect(root.querySelector('.hd-chores__trade-worth').textContent).toBe('12 points = $1.20');
    chipNamed(root, 'Trade').click();
    expect(io.trade).toHaveBeenCalledWith('local_robin', 12);
    await flush();
    expect(say).toHaveBeenCalledWith('Robin traded 12 points for $1.20');
    // The write's answer does not say who is looking: the phone is still a grown-up's.
    const film = chipNamed(root, 'Pick the film');
    film.click();
    expect(film.textContent).toBe('Tap again to spend 3');
  });
});

describe('picture routines (#136)', () => {
  /** Robin's bedtime, one step at a time, with a drawing, a photo and a plain step. */
  function walked(done = []) {
    const view = today();
    const robin = view.people[1];
    robin.routines = [{ id: 'bedtime', name: 'Bedtime', points: 1, window: {}, one_at_a_time: true,
      done: done.length === 3,
      steps: [
        { text: 'Teeth', done: done.includes(0), picture: { icon: 'teeth' } },
        { text: 'Pajamas', done: done.includes(1), picture: { url: '/api/wallpapers/img/u/pajamas.jpg?size=sd' } },
        { text: 'Story', done: done.includes(2) },
      ] }];
    return view;
  }

  it('draws a built-in picture or a library photo, and nothing for a name it does not know', () => {
    expect(stepPicture({ icon: 'teeth' }).querySelector('svg')).not.toBeNull();
    expect(stepPicture({ url: '/api/wallpapers/img/u/a.jpg?size=sd' }).querySelector('img').getAttribute('src')).toBe('/api/wallpapers/img/u/a.jpg?size=sd');
    expect(stepPicture({ icon: 'not-drawn-yet' })).toBeNull();
    expect(stepPicture(undefined)).toBeNull();
    expect(nextStep({ steps: [{ done: true }, { done: false }] })).toBe(1);
    expect(nextStep({ steps: [{ done: true }] })).toBe(-1);
  });

  it('a routine that uses neither looks as it always did', async () => {
    const { root } = await mount({ today: vi.fn(async () => today()) });
    expect(root.querySelector('.hd-chores__pic')).toBeNull();
    expect(chipNamed(root, 'Start')).toBeUndefined();
    expect(root.querySelector('.hd-chores__stepper')).toBeNull();
  });

  it('shows a step\u2019s picture small on its row, and offers to start', async () => {
    const { root } = await mount({ today: vi.fn(async () => walked()) });
    expect(root.querySelectorAll('.hd-chores__item--step .hd-chores__pic')).toHaveLength(2);
    expect(chipNamed(root, 'Start')).toBeDefined();
  });

  it('walks one step at a time with one big Done, then goes back to the chart', async () => {
    const answers = [walked([0]), walked([0, 1]), walked([0, 1, 2])];
    const io = { today: vi.fn(async () => walked()), step: vi.fn(async () => answers.shift()) };
    const { root, say } = await mount(io);
    chipNamed(root, 'Start').click();
    const stepper = () => root.querySelector('.hd-chores__stepper');
    expect(stepper().querySelector('.hd-chores__step-text').textContent).toBe('Teeth');
    expect(stepper().textContent).toContain('step 1 of 3');
    expect(stepper().querySelector('.hd-chores__pic--big svg')).not.toBeNull();
    expect(items(root)).toHaveLength(0);
    stepper().querySelector('.hd-chores__step-done').click();
    await flush();
    expect(io.step).toHaveBeenLastCalledWith('bedtime', 0, true);
    expect(stepper().querySelector('.hd-chores__step-text').textContent).toBe('Pajamas');
    expect(stepper().querySelector('.hd-chores__pic--big img')).not.toBeNull();
    stepper().querySelector('.hd-chores__step-done').click();
    await flush();
    expect(stepper().querySelector('.hd-chores__step-text').textContent).toBe('Story');
    expect(stepper().querySelector('.hd-chores__pic')).toBeNull();
    stepper().querySelector('.hd-chores__step-done').click();
    await flush();
    expect(io.step).toHaveBeenLastCalledWith('bedtime', 2, true);
    expect(stepper()).toBeNull();
    expect(say).toHaveBeenCalledWith(expect.stringContaining('is all done'));
    expect(items(root).length).toBeGreaterThan(0);
  });

  it('picks up where it was left, and the rows are one tap away', async () => {
    const { root } = await mount({ today: vi.fn(async () => walked([0])) });
    const resume = chipNamed(root, 'Carry on');
    expect(resume.textContent).toContain('step 2');
    resume.click();
    expect(root.querySelector('.hd-chores__step-text').textContent).toBe('Pajamas');
    chipNamed(root, 'See every step').click();
    expect(root.querySelector('.hd-chores__stepper')).toBeNull();
    expect(items(root).length).toBeGreaterThan(0);
  });
});

describe('homework a grown-up checks (#136)', () => {
  /** Robin's homework: both subjects ticked, waiting for a grown-up. */
  function waiting({ adult = false, checked = false } = {}) {
    const view = today({ adult });
    view.people[1].routines = [{ id: 'homework', name: 'Homework', points: 2, window: { start: '15:00', end: '19:00' },
      kind: 'homework', check: true, waiting: !checked, done: checked,
      steps: [{ text: 'Math', done: true }, { text: 'Reading', done: true }] }];
    return view;
  }

  it('says it waits, and a wall asks for a grown-up’s PIN to check it', async () => {
    const io = { today: vi.fn(async () => waiting()), check: vi.fn(async () => waiting({ checked: true })) };
    const { root, say } = await mount(io);
    expect(root.querySelector('.hd-chores__routine .hd-win__label').textContent).toContain('Waiting for a grown-up to check');
    chipNamed(root, 'Checked').click();
    expect(root.querySelector('.hd-chores__pin .hd-win__label').textContent).toContain("Homework for Robin: a grown-up's PIN");
    for (const d of ['1', '2', '3', '4']) chipNamed(root, d).click();
    chipNamed(root, 'Checked').click();
    expect(io.check).toHaveBeenCalledWith('homework', '1234');
    await flush();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    expect(say).toHaveBeenLastCalledWith('Homework for Robin is checked');
    expect(chipNamed(root, 'Checked')).toBeUndefined();
  });

  it('on a grown-up’s phone the tap is the check, and nothing waits once it is done', async () => {
    const io = { today: vi.fn(async () => waiting({ adult: true })), check: vi.fn(async () => waiting({ adult: true, checked: true })) };
    const { root } = await mount(io);
    chipNamed(root, 'Checked').click();
    expect(root.querySelector('.hd-chores__pin')).toBeNull();
    expect(io.check).toHaveBeenCalledWith('homework');
    await flush();
    expect(root.querySelector('.hd-chores__routine').classList.contains('is-done')).toBe(true);
  });
});
