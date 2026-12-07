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
});
