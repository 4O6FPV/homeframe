/**
 * Chores & rewards — the admin's job chart. A made-up family: Alex (a grown-up
 * in Home Assistant) and Robin (a kid profile). Lists are tables; an item's
 * form opens under its table and saves on purpose.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  choreSetup: vi.fn(),
  ledger: vi.fn(),
  saveChore: vi.fn(async (item: unknown) => item),
  saveRoutine: vi.fn(async (item: unknown) => item),
  saveReward: vi.fn(async (item: unknown) => item),
  saveUnlock: vi.fn(async (item: unknown) => item),
  savePet: vi.fn(async (item: unknown) => item),
  saveChoreOptions: vi.fn(async (options: unknown) => options),
  choreSuggestions: vi.fn(),
  deleteChoreItem: vi.fn(async () => ({ deleted: 'x' })),
  newChoreId: vi.fn(async () => ({ id: 'feed-the-cat' })),
  adjustPoints: vi.fn(async () => ({})),
  addKidProfile: vi.fn(async () => ({ id: 'local_sky', name: 'Sky', kid: true })),
  setGoal: vi.fn(async () => ({})),
  streakSkip: vi.fn(async () => ({})),
  saveWallet: vi.fn(async (wallet: unknown) => wallet),
  deleteWallet: vi.fn(async () => ({ deleted: 'x' })),
  walletLedger: vi.fn(),
  walletPayout: vi.fn(async () => ({})),
  walletAdjust: vi.fn(async () => ({})),
  walletConvert: vi.fn(async () => ({})),
  setTurn: vi.fn(async (_chore: string, person: string | null) => ({ person: person ?? 'local_robin', next: 'person_alex', next_name: 'Alex' })),
  setStreak: vi.fn(async () => ({})),
  setAway: vi.fn(async (person: string, days: string[]) => ({ person, days })),
  history: vi.fn(),
  confirmDialog: vi.fn(async () => true),
}));

vi.mock('../api/chores', () => ({ choresApi: mocks }));
vi.mock('./ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));
vi.mock('../api', () => ({ ApiError: class extends Error {} }));
// The entity picker is its own component with its own tests: here, a plain field.
vi.mock('./EntityPicker', () => ({
  EntityPicker: ({ label, value, onChange }: { label: string; value: string | null; onChange: (id: string | null) => void }) => (
    <label>{label}<input value={value ?? ''} onChange={(event) => onChange(event.target.value || null)} /></label>
  ),
}));

import { Chores } from './Chores';
import { scheduleWords } from './chores/ChoreForms';
import { choose } from './menu.testutil';

const daily = { kind: 'daily', days: [], date: null };

function setup() {
  return {
    people: [
      { id: 'person_alex', name: 'Alex', kid: false, local: false, photo_url: null, points: 0, sensor: 'sensor.homeframe_alex_points' },
      { id: 'local_robin', name: 'Robin', kid: true, local: true, photo_url: null, points: 12, sensor: 'sensor.homeframe_robin_points' },
    ],
    chores: [{ id: 'dishes', name: 'Dishes', assignee: 'local_robin', schedule: daily, window: { start: null, end: '18:00' }, points: 3, active: true }],
    routines: [{ id: 'bedtime', name: 'Bedtime', person: 'local_robin', steps: ['Teeth', 'Story'], schedule: daily, window: { start: null, end: null }, points: 1, active: true }],
    rewards: [{ id: 'film', name: 'Pick the film', cost: 10, people: [], active: true }],
    unlocks: [] as Array<Record<string, unknown>>,
    pets: [] as Array<Record<string, unknown>>,
    offer_away: true,
  };
}

/** What the server found in the house (#145): a dishwasher, and two things to switch. */
function suggestions() {
  return {
    triggers: [{ entity_id: 'sensor.dishwasher_status', name: 'Dishwasher', kind: 'dishwasher', states: ['clean'], options: ['standby', 'running', 'clean'], state: 'running' }],
    unlockable: [
      { entity_id: 'input_boolean.screen_time', name: 'Screen time' },
      { entity_id: 'switch.tv_plug', name: 'TV plug' },
    ],
  };
}

beforeEach(() => {
  mocks.choreSetup.mockResolvedValue(setup());
  mocks.choreSuggestions.mockResolvedValue(suggestions());
  mocks.walletLedger.mockResolvedValue({ currency: 'USD', owed: {}, entries: [] });
  mocks.history.mockResolvedValue({ entries: [
    { id: 'h2', chore: 'dishes', name: 'Dishes', day: '2026-11-05', at: '2026-11-05T17:10:00', person: 'person_alex', person_name: 'Alex', by: 'panel:kitchen', for: 'local_robin', for_name: 'Robin' },
    { id: 'h1', chore: 'dishes', name: 'Dishes', day: '2026-11-04', at: '2026-11-04T17:12:00', person: 'local_robin', person_name: 'Robin', by: 'panel:kitchen' },
  ] });
  mocks.ledger.mockResolvedValue({ entries: [
    { id: 'e1', at: '2026-11-04T16:00:00', day: '2026-11-04', person: 'local_robin', points: -10, kind: 'reward', ref: 'film', label: 'Pick the film', by: 'panel:kitchen', approved_by: 'admin' },
  ] });
});
afterEach(() => {
  for (const mock of Object.values(mocks)) mock.mockClear();
});

describe('schedule words', () => {
  it('reads a schedule the way a person says it', () => {
    expect(scheduleWords({ kind: 'daily', days: [], date: null })).toBe('Every day');
    expect(scheduleWords({ kind: 'weekdays', days: [], date: null })).toBe('Weekdays');
    expect(scheduleWords({ kind: 'weekly', days: [5, 6], date: null })).toBe('Sat, Sun');
    expect(scheduleWords({ kind: 'weekly', days: [1], date: null, every: 2, starts: '2026-11-05' })).toBe('Tue, every other week');
    expect(scheduleWords({ kind: 'weekly', days: [0], date: null, every: 3, starts: '2026-11-05' })).toBe('Mon, every 3 weeks');
    expect(scheduleWords({ kind: 'once', days: [], date: '2026-11-07' })).toMatch(/^On .*7/);
  });
});

/** A person's row in the points table, by the name in its first cell. */
async function personRow(name: string): Promise<HTMLElement> {
  await screen.findAllByText(name);
  const cell = [...document.querySelectorAll('td .hda-table__name')].find((el) => el.textContent === name);
  if (!cell) throw new Error(`no row for ${name}`);
  return cell.closest('tr') as HTMLElement;
}

describe('Chores & rewards', () => {
  it('lists the family, their points and sensors, and every list', async () => {
    render(<Chores />);
    const robin = await personRow('Robin');
    // The points sensor is Home Assistant's business, not the household's.
    expect(screen.queryByText('sensor.homeframe_robin_points')).toBeNull();
    expect(within(robin).getByText('kid')).toBeTruthy();
    expect(within(robin).getByText('12')).toBeTruthy();
    const dishes = screen.getByText('Dishes').closest('tr')!;
    expect(dishes.textContent).toContain('Every day, by 18:00');
    expect(screen.getByText('Teeth → Story')).toBeTruthy();
    expect(screen.getByText('Anybody')).toBeTruthy();
    const spent = screen.getByText('-10').closest('tr')!;
    expect(within(spent).getByText('admin')).toBeTruthy();
  });

  it('adds a chore only once its schedule can happen, under a fresh id', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    fireEvent.click(screen.getByRole('button', { name: 'Add a chore' }));
    fireEvent.change(screen.getByLabelText('Chore'), { target: { value: 'Feed the cat' } });
    fireEvent.change(screen.getByLabelText('Points'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Some days' }));
    const add = screen.getByRole('button', { name: 'Add' }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    expect(screen.getByText('Pick at least one day')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Sat'));
    fireEvent.change(screen.getByLabelText(/^Done by/), { target: { value: '17:30' } });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    await waitFor(() => expect(mocks.saveChore).toHaveBeenCalled());
    expect(mocks.newChoreId).toHaveBeenCalledWith('Feed the cat');
    expect(mocks.saveChore).toHaveBeenCalledWith(expect.objectContaining({
      id: 'feed-the-cat', name: 'Feed the cat', assignee: 'local_robin', points: 2,
      schedule: { kind: 'weekly', days: [5], date: null }, window: { start: null, end: '17:30' },
    }));
  });

  it('sets a chore for every other week from the week it starts', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    fireEvent.click(screen.getByRole('button', { name: 'Add a chore' }));
    fireEvent.change(screen.getByLabelText('Chore'), { target: { value: 'Bins out' } });
    fireEvent.click(screen.getByRole('button', { name: 'Some days' }));
    fireEvent.click(screen.getByLabelText('Tue'));
    fireEvent.change(screen.getByLabelText('Repeats'), { target: { value: '2' } });
    const starts = screen.getByLabelText(/^Starting the week of/) as HTMLInputElement;
    expect(starts.value).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    fireEvent.change(starts, { target: { value: '' } });
    const add = screen.getByRole('button', { name: 'Add' }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    fireEvent.change(starts, { target: { value: '2026-11-05' } });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    await waitFor(() => expect(mocks.saveChore).toHaveBeenCalled());
    expect(mocks.saveChore).toHaveBeenCalledWith(expect.objectContaining({
      schedule: { kind: 'weekly', days: [1], date: null, every: 2, starts: '2026-11-05' },
    }));
  });

  it('refuses a window that ends before it starts', async () => {
    render(<Chores />);
    fireEvent.click((await screen.findAllByRole('button', { name: 'Edit' }))[0]!);
    fireEvent.change(screen.getByLabelText(/^From/), { target: { value: '19:00' } });
    expect(screen.getByText('Done by has to be after From')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('edits a routine’s steps one a line', async () => {
    render(<Chores />);
    await screen.findByText('Bedtime');
    fireEvent.click(within(screen.getByText('Bedtime').closest('tr')!).getByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText(/^Steps/), { target: { value: 'Pyjamas\n\nTeeth\n Story ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveRoutine).toHaveBeenCalledWith(expect.objectContaining({
      id: 'bedtime', steps: ['Pyjamas', 'Teeth', 'Story'],
    })));
    expect(mocks.newChoreId).not.toHaveBeenCalled();
  });

  it('limits a reward to the people ticked', async () => {
    render(<Chores />);
    await screen.findByText('Teeth → Story');
    // The reward's row, not the ledger's line about spending on it.
    fireEvent.click(within(screen.getAllByText('Pick the film')[0]!.closest('tr')!).getByRole('button', { name: 'Edit' }));
    fireEvent.click(screen.getByLabelText('Robin'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveReward).toHaveBeenCalledWith(expect.objectContaining({ people: ['local_robin'] })));
  });

  it('pauses and deletes from the row’s menu, deleting only once confirmed', async () => {
    render(<Chores />);
    const row = (await screen.findByText('Dishes')).closest('tr')!;
    choose(row, 'Pause');
    await waitFor(() => expect(mocks.saveChore).toHaveBeenCalledWith(expect.objectContaining({ id: 'dishes', active: false })));
    mocks.confirmDialog.mockResolvedValueOnce(false);
    choose(screen.getByText('Dishes').closest('tr')!, 'Delete');
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalled());
    expect(mocks.deleteChoreItem).not.toHaveBeenCalled();
    choose(screen.getByText('Dishes').closest('tr')!, 'Delete');
    await waitFor(() => expect(mocks.deleteChoreItem).toHaveBeenCalledWith('chores', 'dishes'));
  });

  it('isolates a right-to-left name in its cell and in the delete confirm', async () => {
    const rtl = setup();
    rtl.people[1]!.name = 'שירה (אורחת)';
    rtl.chores[0]!.name = 'غسل الصحون 2';
    mocks.choreSetup.mockResolvedValueOnce(rtl);
    render(<Chores />);
    const name = await screen.findByText('غسل الصحون 2');
    expect(name.getAttribute('dir')).toBe('auto');
    const row = name.closest('tr')!;
    expect(within(row).getByText('שירה (אורחת)').getAttribute('dir')).toBe('auto');
    mocks.confirmDialog.mockResolvedValueOnce(false);
    choose(row, 'Delete');
    await waitFor(() => expect(mocks.confirmDialog).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'Delete chore “\u2068غسل الصحون 2\u2069”?' })));
  });

  it('adds a kid profile and adjusts a balance', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    fireEvent.change(screen.getByLabelText(/Add a kid profile/), { target: { value: 'Sky' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add profile' }));
    await waitFor(() => expect(mocks.addKidProfile).toHaveBeenCalledWith('Sky'));
    const robin = await personRow('Robin');
    fireEvent.click(within(robin).getByRole('button', { name: 'Adjust points' }));
    const adjust = screen.getByRole('button', { name: 'Adjust' }) as HTMLButtonElement;
    expect(adjust.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Points for Robin/), { target: { value: '-2' } });
    fireEvent.change(screen.getByLabelText('Why'), { target: { value: 'Correction' } });
    fireEvent.click(adjust);
    await waitFor(() => expect(mocks.adjustPoints).toHaveBeenCalledWith('local_robin', -2, 'Correction'));
  });

  it('makes a chore from the dishwasher: one tap picks the entity and its finished state', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    fireEvent.click(screen.getByRole('button', { name: 'Add a chore' }));
    fireEvent.change(screen.getByLabelText('Chore'), { target: { value: 'Empty the dishwasher' } });
    fireEvent.click(screen.getByRole('button', { name: 'A sensor' }));
    const add = screen.getByRole('button', { name: 'Add' }) as HTMLButtonElement;
    // No schedule to fill in, and nothing to save until there is a trigger.
    expect(screen.queryByRole('button', { name: 'Some days' })).toBeNull();
    expect(add.disabled).toBe(true);
    fireEvent.click(await screen.findByRole('button', { name: 'Dishwasher' }));
    expect((screen.getByLabelText(/^To the state/) as HTMLInputElement).value).toBe('clean');
    expect(screen.getByText(/It reports: standby, running, clean/)).toBeTruthy();
    // Whoever's turn it is: Robin, then Alex.
    const turns = screen.getByRole('group', { name: 'Takes turns' });
    fireEvent.click(within(turns).getByLabelText('Robin'));
    fireEvent.click(within(turns).getByLabelText('Alex'));
    fireEvent.change(screen.getByLabelText(/^Due within/), { target: { value: '60' } });
    expect(add.disabled).toBe(false);
    fireEvent.click(add);
    await waitFor(() => expect(mocks.saveChore).toHaveBeenCalledWith(expect.objectContaining({
      name: 'Empty the dishwasher', assignee: 'local_robin', rotation: ['local_robin', 'person_alex'],
      trigger: { entity_id: 'sensor.dishwasher_status', to: ['clean'], due_minutes: 60 },
    })));
  });

  it('says in the table what makes a sensor chore and who takes turns', async () => {
    const house = setup();
    house.chores.push({
      id: 'dishwasher', name: 'Empty the dishwasher', assignee: 'local_robin', schedule: daily, window: { start: null, end: null }, points: 2, active: true,
      rotation: ['local_robin', 'person_alex'], trigger: { entity_id: 'sensor.dishwasher_status', to: ['clean'], due_minutes: 120 },
    } as never);
    mocks.choreSetup.mockResolvedValue(house);
    render(<Chores />);
    const row = (await screen.findByText('Empty the dishwasher')).closest('tr')!;
    await waitFor(() => expect(row.textContent).toContain('When Dishwasher is clean'));
    expect(row.textContent).toContain('Robin, Alex, in turn');
  });

  it('unlocks a switch when a child is done, and never offers what guards the house', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    fireEvent.click(screen.getAllByRole('button', { name: 'Add a reward switch' })[0]!);
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    // Typed by hand, a garage relay is refused here as the server would refuse it.
    fireEvent.change(screen.getByLabelText('Turn on'), { target: { value: 'switch.garage_relay' } });
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('can’t be a reward'));
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Turn on'), { target: { value: 'input_boolean.screen_time' } });
    fireEvent.change(screen.getByLabelText(/^Turn it off at/), { target: { value: '20:00' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.saveUnlock).toHaveBeenCalledWith({
      id: 'feed-the-cat', person: 'local_robin', entity_id: 'input_boolean.screen_time', off_at: '20:00', active: true,
    }));
    expect(mocks.newChoreId).toHaveBeenCalledWith('Robin Screen time');
  });

  it('adds a pet, and a chore can be a feeding for them', async () => {
    const house = setup();
    house.pets.push({ id: 'biscuit', name: 'Biscuit', species: 'dog' });
    mocks.choreSetup.mockResolvedValue(house);
    render(<Chores />);
    const pet = (await screen.findByText('Biscuit')).closest('tr')!;
    expect(pet.textContent).toContain('Dog');
    fireEvent.click(screen.getByRole('button', { name: 'Add a pet' }));
    fireEvent.change(screen.getByLabelText('Pet'), { target: { value: ' Mog ' } });
    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'cat' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.savePet).toHaveBeenCalledWith({ id: 'feed-the-cat', name: 'Mog', species: 'cat' }));
    // The pet's form closes once it is saved.
    await waitFor(() => expect(screen.queryByLabelText('Kind')).toBeNull());

    fireEvent.click(within(screen.getByText('Dishes').closest('tr')!).getByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText('For a pet'), { target: { value: 'biscuit' } });
    fireEvent.click(screen.getByLabelText('Doing this chore feeds them'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveChore).toHaveBeenCalledWith(expect.objectContaining({ id: 'dishes', pet: 'biscuit', feeds: true })));
  });

  it('switches off offering an away person’s chores', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    const offer = screen.getByLabelText('Offer their chores to people at home') as HTMLInputElement;
    expect(offer.checked).toBe(true);
    fireEvent.click(offer);
    await waitFor(() => expect(mocks.saveChoreOptions).toHaveBeenCalledWith({ offer_away: false }));
  });

  it('shows what each person is saving for, and sets or clears a goal (#136)', async () => {
    mocks.choreSetup.mockResolvedValue({ ...setup(), goals: { local_robin: 'film' } });
    render(<Chores />);
    const robin = await personRow('Robin');
    // 12 points against a reward of 10: reached, and still theirs to approve.
    expect(robin.textContent).toContain('Pick the film · reached');
    expect((await personRow('Alex')).textContent).toContain('—');
    fireEvent.click(within(await personRow('Alex')).getByRole('button', { name: 'Set goal' }));
    const pick = screen.getByLabelText('Saving for') as HTMLSelectElement;
    expect([...pick.options].map((o) => o.textContent)).toEqual(['No goal', 'Pick the film (10 points)']);
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(pick, { target: { value: 'film' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.setGoal).toHaveBeenCalledWith('person_alex', 'film'));
    fireEvent.click(within(await personRow('Robin')).getByRole('button', { name: 'Set goal' }));
    fireEvent.change(screen.getByLabelText('Saving for'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.setGoal).toHaveBeenCalledWith('local_robin', null));
  });

  it('says how far along a goal is, and lets the chart offer goals', async () => {
    mocks.choreSetup.mockResolvedValue({ ...setup(), goals: { person_alex: 'film' } });
    render(<Chores />);
    expect((await personRow('Alex')).textContent).toContain('Pick the film · 0 of 10');
    const pick = screen.getByLabelText('Let people choose their own goal on the chart') as HTMLInputElement;
    expect(pick.checked).toBe(false);
    fireEvent.click(pick);
    await waitFor(() => expect(mocks.saveChoreOptions).toHaveBeenCalledWith({ pick_goals: true }));
  });

  it('has no goal column or option while there are no rewards', async () => {
    mocks.choreSetup.mockResolvedValue({ ...setup(), rewards: [] });
    render(<Chores />);
    const robin = await personRow('Robin');
    expect(within(robin).queryByRole('button', { name: 'Set goal' })).toBeNull();
    expect(screen.queryByLabelText('Let people choose their own goal on the chart')).toBeNull();
  });

  it('shows each streak, gives a day off and sets one by hand (#136)', async () => {
    const data = { ...setup(), streaks: true };
    Object.assign(data.people[1]!, { streak: { days: 4, best: 9 } });
    mocks.choreSetup.mockResolvedValue(data);
    render(<Chores />);
    const robin = await personRow('Robin');
    expect(robin.textContent).toContain('4 days · best 9');
    fireEvent.click(within(robin).getByRole('button', { name: 'Streak' }));
    fireEvent.click(screen.getByRole('button', { name: 'Give today off' }));
    await waitFor(() => expect(mocks.streakSkip).toHaveBeenCalledWith('local_robin', 'today', true));
    const set = screen.getByRole('button', { name: 'Set' }) as HTMLButtonElement;
    expect(set.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/^Days in a row/), { target: { value: '6' } });
    fireEvent.click(set);
    await waitFor(() => expect(mocks.setStreak).toHaveBeenCalledWith('local_robin', 6));
  });

  it('offers to put back a streak that ended yesterday, and to take today’s day off back', async () => {
    const data = { ...setup(), streaks: true };
    Object.assign(data.people[1]!, { streak: { days: 0, best: 5, restorable: 5, day_off: true } });
    mocks.choreSetup.mockResolvedValue(data);
    render(<Chores />);
    const robin = await personRow('Robin');
    expect(within(robin).getByText('day off today')).toBeTruthy();
    fireEvent.click(within(robin).getByRole('button', { name: 'Streak' }));
    expect(screen.getByText(/Yesterday ended a streak of 5 days/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Give yesterday off' }));
    await waitFor(() => expect(mocks.streakSkip).toHaveBeenCalledWith('local_robin', 'yesterday', true));
    fireEvent.click(screen.getByRole('button', { name: 'Take today’s day off back' }));
    await waitFor(() => expect(mocks.streakSkip).toHaveBeenCalledWith('local_robin', 'today', false));
  });

  it('has no streak bonuses until a parent adds one, and streaks are off until turned on', async () => {
    render(<Chores />);
    await screen.findByText('Dishes');
    const save = screen.getByRole('button', { name: 'Save bonuses' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(screen.queryByLabelText('Bonus points')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add a bonus' }));
    fireEvent.change(screen.getByLabelText('Bonus points'), { target: { value: '8' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.saveChoreOptions).toHaveBeenCalledWith({ streak_bonuses: [{ days: 7, points: 8 }] }));
    const show = screen.getByLabelText('Show streaks on the chart') as HTMLInputElement;
    expect(show.checked).toBe(false);
    fireEvent.click(show);
    await waitFor(() => expect(mocks.saveChoreOptions).toHaveBeenCalledWith({ streaks: true }));
  });

  it('leaves streaks out of the family table until they are turned on', async () => {
    render(<Chores />);
    const robin = await personRow('Robin');
    expect(within(robin).queryByRole('button', { name: 'Streak' })).toBeNull();
    expect((screen.getByLabelText('Show streaks on the chart') as HTMLInputElement).checked).toBe(false);
  });

  /** Bins go round Robin and Alex; it is Robin's turn. */
  function rota(turn: Record<string, unknown> = {}) {
    const house = setup();
    house.chores.push({ id: 'bins', name: 'Bins', assignee: 'local_robin', schedule: daily, window: { start: null, end: null }, points: 1, active: true, rotation: ['local_robin', 'person_alex'] } as never);
    return { ...house, turns: { bins: { person: 'local_robin', next: 'person_alex', next_name: 'Alex', ...turn } } };
  }

  it('says whose turn a chore that goes round is, and swaps one turn (#136)', async () => {
    mocks.choreSetup.mockResolvedValue(rota());
    render(<Chores />);
    const bins = (await screen.findByText('Bins')).closest('tr')!;
    expect(bins.textContent).toContain('Robin, Alex, in turn · now Robin');
    // A chore for one person has nothing to swap.
    expect(screen.getByText('Dishes').closest('tr')!.textContent).not.toContain('now');
    choose(bins, 'Swap this turn');
    const who = screen.getByLabelText('Who takes this turn') as HTMLSelectElement;
    expect([...who.options].map((o) => o.textContent)).toEqual(['Robin', 'Alex']);
    const swap = screen.getByRole('button', { name: 'Swap' }) as HTMLButtonElement;
    expect(swap.disabled).toBe(true);
    fireEvent.change(who, { target: { value: 'person_alex' } });
    fireEvent.click(swap);
    await waitFor(() => expect(mocks.setTurn).toHaveBeenCalledWith('bins', 'person_alex', true));
  });

  it('shows who did a chore when, and what a person did (#136)', async () => {
    render(<Chores />);
    const dishes = (await screen.findByText('Dishes')).closest('tr')!;
    choose(dishes, 'History');
    const chore = await screen.findByRole('group', { name: 'Who did Dishes' });
    await waitFor(() => expect(within(chore).getAllByRole('listitem')).toHaveLength(2));
    expect(mocks.history).toHaveBeenCalledWith({ chore: 'dishes', person: undefined });
    const [latest, first] = within(chore).getAllByRole('listitem');
    expect(latest!.textContent).toMatch(/^Alex · .*, for Robin$/);
    expect(first!.textContent).toMatch(/^Robin · /);
    fireEvent.click(within(chore).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('group', { name: 'Who did Dishes' })).toBeNull();

    fireEvent.click(within(await personRow('Robin')).getByRole('button', { name: 'History' }));
    const person = await screen.findByRole('group', { name: 'Chores Robin did' });
    await waitFor(() => expect(mocks.history).toHaveBeenCalledWith({ chore: undefined, person: 'local_robin' }));
    await waitFor(() => expect(within(person).getAllByRole('listitem')[0]!.textContent).toMatch(/^Dishes · /));
  });

  it('swaps without a trade, and puts the usual order back', async () => {
    mocks.choreSetup.mockResolvedValue(rota({ person: 'person_alex', next: 'local_robin', next_name: 'Robin', swapped: true }));
    render(<Chores />);
    const bins = (await screen.findByText('Bins')).closest('tr')!;
    expect(bins.textContent).toContain('now Alex (swapped)');
    choose(bins, 'Swap this turn');
    fireEvent.click(screen.getByLabelText('They trade turns'));
    fireEvent.change(screen.getByLabelText('Who takes this turn'), { target: { value: 'local_robin' } });
    fireEvent.click(screen.getByRole('button', { name: 'Swap' }));
    await waitFor(() => expect(mocks.setTurn).toHaveBeenCalledWith('bins', 'local_robin', false));
    choose((await screen.findByText('Bins')).closest('tr')!, 'Swap this turn');
    fireEvent.click(screen.getByRole('button', { name: 'Back to the usual order' }));
    await waitFor(() => expect(mocks.setTurn).toHaveBeenCalledWith('bins', null, expect.any(Boolean)));
  });

  it('sets when a rotation moves on and whether it passes over someone away', async () => {
    mocks.choreSetup.mockResolvedValue(rota());
    render(<Chores />);
    const bins = (await screen.findByText('Bins')).closest('tr')!;
    fireEvent.click(within(bins).getByRole('button', { name: 'Edit' }));
    const moves = screen.getByLabelText(/^Moves on/) as HTMLSelectElement;
    expect(moves.value).toBe('done');
    expect([...moves.options].map((o) => o.textContent)).toEqual(['Each time it is done', 'Every day it is on', 'Every week']);
    fireEvent.change(moves, { target: { value: 'weekly' } });
    fireEvent.click(screen.getByLabelText('Pass it to the next person'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveChore).toHaveBeenCalledWith(expect.objectContaining({ id: 'bins', rotate: 'weekly', skip_away: true })));
  });

  it('asks how a rotation moves on only once two people take turns', async () => {
    render(<Chores />);
    const dishes = (await screen.findByText('Dishes')).closest('tr')!;
    fireEvent.click(within(dishes).getByRole('button', { name: 'Edit' }));
    expect(screen.queryByLabelText(/^Moves on/)).toBeNull();
    expect(screen.queryByLabelText('Pass it to the next person')).toBeNull();
  });

  /** Robin has a wallet: 10 cents a point, $5.00 on Saturdays for half the chores, $12.50 owed. */
  function banked() {
    mocks.choreSetup.mockResolvedValue({ ...setup(), wallets: [
      { person: 'local_robin', active: true, point_value: 10, allowance: 500, every: 'weekly', day: 5, needs_share: 50 },
    ] });
    mocks.walletLedger.mockResolvedValue({ currency: 'USD', owed: { local_robin: 1250 }, entries: [
      { id: 'w1', at: '2026-11-07T00:00:00', day: '2026-11-07', person: 'local_robin', amount: 500, kind: 'allowance', note: 'Weekly allowance', points: null, by: 'server' },
    ] });
  }
  const walletRow = async () => (await screen.findByText('$12.50')).closest('tr') as HTMLElement;

  it('has no wallet until a parent adds one, and says it moves no money (#136)', async () => {
    render(<Chores />);
    await screen.findByText('No wallets yet');
    expect(screen.getByText(/record keeping only/).textContent).toMatch(/no bank or payment service/);
    expect(screen.queryByLabelText(/^Currency/)).toBeNull();
    fireEvent.click(screen.getAllByRole('button', { name: 'Add a wallet' })[0]!);
    // Offered to the kid first, as chores are.
    expect((screen.getByLabelText('For') as HTMLSelectElement).value).toBe('local_robin');
    fireEvent.change(screen.getByLabelText(/^Allowance \(USD\)/), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocks.saveWallet).toHaveBeenCalledWith(
      { person: 'local_robin', active: true, point_value: 0, allowance: 500, every: 'weekly', day: 5, needs_share: 0 }));
  });

  it('refuses an amount that is not money', async () => {
    render(<Chores />);
    await screen.findByText('No wallets yet');
    fireEvent.click(screen.getAllByRole('button', { name: 'Add a wallet' })[0]!);
    fireEvent.change(screen.getByLabelText(/^A point is worth/), { target: { value: 'lots' } });
    expect(screen.getByText('Type an amount, such as 5 or 2.50')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows what is owed in the house currency, and records a payout', async () => {
    banked();
    render(<Chores />);
    const row = await walletRow();
    expect(row.textContent).toContain('$0.10 a point');
    expect(row.textContent).toContain('$5.00 every Saturday, if 50% of chores were done');
    expect(screen.getByText('Allowance · Weekly allowance').closest('tr')!.textContent).toContain('$5.00');
    fireEvent.click(within(row).getByRole('button', { name: 'Paid out' }));
    expect(screen.getByText('Paid out $12.50 to Robin')).toBeTruthy();
    expect(screen.getByText(/Homeframe pays nobody/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Note (optional)'), { target: { value: 'Cash' } });
    fireEvent.click(screen.getByRole('button', { name: 'Mark as paid out' }));
    await waitFor(() => expect(mocks.walletPayout).toHaveBeenCalledWith('local_robin', 'Cash'));
  });

  it('adjusts a wallet only with a note, and trades points at the rate', async () => {
    banked();
    render(<Chores />);
    choose(await walletRow(), 'Adjust');
    const adjust = screen.getByRole('button', { name: 'Adjust' }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText(/^Amount \(USD\)/), { target: { value: '-2' } });
    expect(adjust.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Why'), { target: { value: 'Lost book' } });
    fireEvent.click(adjust);
    await waitFor(() => expect(mocks.walletAdjust).toHaveBeenCalledWith('local_robin', -200, 'Lost book'));
    choose(await walletRow(), 'Trade points for money');
    const trade = screen.getByRole('button', { name: 'Trade' }) as HTMLButtonElement;
    fireEvent.change(screen.getByLabelText(/^Points to trade/), { target: { value: '13' } });
    expect(trade.disabled).toBe(true); // Robin has 12
    fireEvent.change(screen.getByLabelText(/^Points to trade/), { target: { value: '5' } });
    expect(screen.getByText(/They have 12 points\. Worth \$0\.50\./)).toBeTruthy();
    fireEvent.click(trade);
    await waitFor(() => expect(mocks.walletConvert).toHaveBeenCalledWith('local_robin', 5));
  });

  it('sets the currency, and keeps balances off the walls unless asked', async () => {
    banked();
    render(<Chores />);
    await walletRow();
    const walls = screen.getByLabelText('Show wallet balances on wall screens') as HTMLInputElement;
    expect(walls.checked).toBe(false);
    fireEvent.click(walls);
    await waitFor(() => expect(mocks.saveChoreOptions).toHaveBeenCalledWith({ wallets_on_walls: true }));
    const save = screen.getByRole('button', { name: 'Save currency' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    // A list of currencies by name, never a code to type; first, the house's own.
    const picker = screen.getByLabelText(/^Currency/) as HTMLSelectElement;
    expect(picker.tagName).toBe('SELECT');
    expect(picker.options[0]?.value).toBe('');
    expect(picker.options[0]?.textContent).toMatch(/USD/);
    const euro = [...picker.options].find((option) => option.value === 'EUR');
    expect(euro?.textContent).toMatch(/Euro.*\(EUR\)/);
    fireEvent.change(picker, { target: { value: 'EUR' } });
    fireEvent.click(save);
    await waitFor(() => expect(mocks.saveChoreOptions).toHaveBeenCalledWith({ currency: 'EUR' }));
  });

  it('pauses and removes a wallet from its menu', async () => {
    banked();
    render(<Chores />);
    choose(await walletRow(), 'Pause');
    await waitFor(() => expect(mocks.saveWallet).toHaveBeenCalledWith(expect.objectContaining({ person: 'local_robin', active: false })));
    choose(await walletRow(), 'Remove the wallet');
    await waitFor(() => expect(mocks.deleteWallet).toHaveBeenCalledWith('local_robin'));
  });
});

describe('away days and turns in the history (#136)', () => {
  /** A day `n` from today, as the form writes it (the admin's own date). */
  const day = (n: number) => {
    const at = new Date();
    at.setDate(at.getDate() + n);
    return `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, '0')}-${String(at.getDate()).padStart(2, '0')}`;
  };

  it('marks the days someone is away, and takes them back', async () => {
    const data = setup();
    (data.people[1] as { away?: string[] }).away = [day(3), day(4)];
    mocks.choreSetup.mockResolvedValue(data);
    render(<Chores />);
    const robin = await personRow('Robin');
    expect(robin.textContent).toContain('Away 2 days');
    fireEvent.click(within(robin).getByRole('button', { name: 'Away days' }));
    expect(screen.getByText('Days Robin is away')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Remove / }));
    await waitFor(() => expect(mocks.setAway).toHaveBeenCalledWith('local_robin', []));
    fireEvent.change(screen.getByLabelText('From'), { target: { value: day(1) } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: day(2) } });
    fireEvent.click(screen.getByRole('button', { name: 'Mark away' }));
    await waitFor(() => expect(mocks.setAway).toHaveBeenLastCalledWith('local_robin', [day(1), day(2), day(3), day(4)]));
  });

  it('says when a turn was swapped or somebody was away', async () => {
    mocks.history.mockResolvedValue({ entries: [
      { id: 'h2', chore: 'dishes', name: 'Dishes', day: '2026-11-05', at: '2026-11-05T17:10:00', person: 'person_alex', person_name: 'Alex', by: 'panel:kitchen', for: 'local_robin', for_name: 'Robin', why: 'swap' },
      { id: 'h1', chore: 'dishes', name: 'Dishes', day: '2026-11-04', at: '2026-11-04T17:12:00', person: 'local_robin', person_name: 'Robin', by: 'panel:kitchen', for: 'person_alex', for_name: 'Alex', why: 'away' },
    ] });
    render(<Chores />);
    choose((await screen.findByText('Dishes')).closest('tr')!, 'History');
    const chore = await screen.findByRole('group', { name: 'Who did Dishes' });
    await waitFor(() => expect(within(chore).getAllByRole('listitem')).toHaveLength(2));
    const [swapped, away] = within(chore).getAllByRole('listitem');
    expect(swapped!.textContent).toMatch(/^Alex · .*, swapped with Robin$/);
    expect(away!.textContent).toMatch(/^Robin · .*, as Alex was away$/);
  });
});
